"""Sentinel-2 seasonal NDVI stacks for one plot, read by HTTP range request.

STATUS: REFERENCE IMPLEMENTATION, NOT RUN AGAINST LIVE ENDPOINTS.
It was written without network access. Spike S2 (docs/day1-spikes.md) exists to
run it against one plot, fix whatever differs, and only then build on it. The
pure classification it feeds (eo/change.py) is tested.

Design notes that matter for correctness:
  * One MGRS tile per plot. Scenes from one tile share a pixel grid, so seasons
    stack without resampling. If a plot straddles tiles, use the tile that
    covers its centroid.
  * Processing baseline 04.00 (late January 2022) added a +1000 offset to L2A
    digital numbers. A series from 2019 to 2026 crosses that boundary. If the
    offset is not removed consistently, NDVI shifts in 2022 and looks like canopy
    change. Earth Search items state whether the offset is already applied in
    `earthsearch:boa_offset_applied`; `_offset()` handles both cases. Spike S2
    checks an unchanged target before and after the boundary.
  * Cloud, shadow and cirrus are masked with the scene classification layer
    (SCL); masked pixels become NaN and count against `min_valid_frac`.
"""
from __future__ import annotations

import logging
import warnings
from collections import Counter
from dataclasses import dataclass

import numpy as np
import rasterio
from pyproj import Transformer
from pystac_client import Client
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from shapely.geometry import mapping, shape
from shapely.ops import transform as shp_transform
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

log = logging.getLogger(__name__)

SCL_MASKED = (0, 1, 3, 8, 9, 10, 11)  # no data, saturated, shadow, cloud medium/high, cirrus, snow
PAD_M = 30.0
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "1",
            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif", "GDAL_HTTP_TIMEOUT": "20"}


@dataclass
class SeasonStack:
    ndvi: np.ndarray          # [T, H, W], NaN where masked
    seasons: list[int]
    inside: np.ndarray        # [H, W] bool
    pixel_area_ha: float
    scene_ids: dict[int, list[str]]   # provenance: which scenes built each season
    tile: str
    crs: str
    transform: tuple


def _offset(item) -> float:
    baseline = float(item.properties.get("s2:processing_baseline", "0") or 0)
    applied = bool(item.properties.get("earthsearch:boa_offset_applied", False))
    return -1000.0 if baseline >= 4.0 and not applied else 0.0


@retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=1, max=20), reraise=True)
def _search(stac_url: str, collection: str, geom: dict, start: str, end: str, max_cloud: float):
    client = Client.open(stac_url)
    search = client.search(collections=[collection], intersects=geom, datetime=f"{start}/{end}",
                           query={"eo:cloud_cover": {"lt": max_cloud}}, max_items=60)
    return list(search.items())


def _tile_of(item) -> str:
    p = item.properties
    return p.get("s2:mgrs_tile") or f"{p.get('mgrs:utm_zone')}{p.get('mgrs:latitude_band')}{p.get('mgrs:grid_square')}"


@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=10), reraise=True)
def _read(href: str, window: Window, out_shape: tuple[int, int] | None = None) -> np.ndarray:
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        kwargs = {"window": window, "boundless": True, "fill_value": 0}
        if out_shape is not None:
            kwargs.update(out_shape=out_shape, resampling=Resampling.nearest)
        return src.read(1, **kwargs).astype("float32")


def season_stack(plot_geometry: dict, seasons: list[int], region: dict) -> SeasonStack:
    """Dry-season median NDVI for each season label, on one common 10 m grid."""
    s2, dry = region["sentinel2"], region["dry_season"]
    geom = shape(plot_geometry)
    items_by_season: dict[int, list] = {}
    for y in seasons:
        start = f"{y}-{dry['start_month']:02d}-01"
        end = f"{y}-{dry['end_month']:02d}-28"
        items_by_season[y] = _search(s2["stac_url"], s2["collection"], mapping(geom.centroid), start, end,
                                     s2["max_cloud_cover"])
    all_items = [i for items in items_by_season.values() for i in items]
    if not all_items:
        raise RuntimeError("no Sentinel-2 scenes found for this plot")
    tile = Counter(_tile_of(i) for i in all_items).most_common(1)[0][0]

    # Grid: take it from one red band of the chosen tile.
    ref = next(i for i in all_items if _tile_of(i) == tile)
    with rasterio.Env(**GDAL_ENV), rasterio.open(ref.assets["red"].href) as src:
        crs, res = src.crs, src.res[0]
        to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
        geom_utm = shp_transform(to_utm, geom)
        minx, miny, maxx, maxy = geom_utm.buffer(PAD_M).bounds
        window = from_bounds(minx, miny, maxx, maxy, src.transform).round_offsets().round_lengths()
        win_transform = src.window_transform(window)
    h, w = int(window.height), int(window.width)
    inside = geometry_mask([mapping(geom_utm)], out_shape=(h, w), transform=win_transform, invert=True,
                           all_touched=False)
    if not inside.any():  # plots smaller than a pixel: take touched pixels
        inside = geometry_mask([mapping(geom_utm)], out_shape=(h, w), transform=win_transform, invert=True,
                               all_touched=True)
    scl_window = Window(window.col_off / 2, window.row_off / 2, window.width / 2, window.height / 2)

    layers, used = [], {}
    for y in seasons:
        candidates = sorted((i for i in items_by_season[y] if _tile_of(i) == tile),
                            key=lambda i: i.properties.get("eo:cloud_cover", 100))[: s2["scenes_per_season"]]
        ndvis = []
        for item in candidates:
            try:
                off = _offset(item)
                red = _read(item.assets["red"].href, window) + off
                nir = _read(item.assets["nir"].href, window) + off
                scl = _read(item.assets["scl"].href, scl_window, out_shape=(h, w))
            except (RasterioError, OSError) as exc:  # one bad scene must not sink the season
                log.warning("scene %s skipped: %s", item.id, exc)
                continue
            with np.errstate(divide="ignore", invalid="ignore"):
                ndvi = (nir - red) / (nir + red)
            ndvi[np.isin(scl, SCL_MASKED) | (red <= 0) | (nir <= 0)] = np.nan
            ndvis.append(ndvi)
            used.setdefault(y, []).append(item.id)
        if ndvis:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                layers.append(np.nanmedian(np.stack(ndvis), axis=0))
        else:
            layers.append(np.full((h, w), np.nan, dtype="float32"))
            used[y] = []

    return SeasonStack(np.stack(layers), list(seasons), inside, (res * res) / 10_000.0, used, tile,
                       crs.to_string(), tuple(win_transform)[:6])
