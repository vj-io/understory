"""Sentinel-2 seasonal NDVI stacks for one plot, read by HTTP range request.

Run against the live Earth Search endpoint in spike S2 (docs/spikes.md). The pure
classification it feeds (eo/change.py) has its own tests.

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
  * The archive holds the same acquisition more than once when ESA reprocessed it
    (`..._0_L2A`, `..._1_L2A`). `_one_per_acquisition()` keeps the newest baseline,
    so a season's median is taken over distinct dates and not over copies of one.
  * Cloud, shadow and cirrus are masked with the scene classification layer
    (SCL); masked pixels become NaN and count against `min_valid_frac`.
"""
from __future__ import annotations

import logging
import os
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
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
            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif", "GDAL_HTTP_TIMEOUT": "20",
            # Neighbouring plots share 1024 px source blocks: keep them in memory between reads.
            "CPL_VSIL_CURL_CACHE_SIZE": str(256 * 1024 * 1024)}
# One pool for the whole process, so the limit on imagery requests holds across worker threads.
_POOL = ThreadPoolExecutor(max_workers=int(os.environ.get("STAC_MAX_CONCURRENCY", "16")), thread_name_prefix="stac")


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
    applied = bool(item.properties.get("earthsearch:boa_offset_applied", False))
    return -1000.0 if _baseline(item) >= 4.0 and not applied else 0.0


@retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=1, max=20), reraise=True)
def _search(stac_url: str, collection: str, geom: dict, start: str, end: str, max_cloud: float):
    client = Client.open(stac_url)
    search = client.search(collections=[collection], intersects=geom, datetime=f"{start}/{end}",
                           query={"eo:cloud_cover": {"lt": max_cloud}}, max_items=60)
    return list(search.items())


def _baseline(item) -> float:
    return float(item.properties.get("s2:processing_baseline", "0") or 0)


def _one_per_acquisition(items: list) -> list:
    """Drop reprocessed copies of a scene, keeping the newest processing baseline of each."""
    best: dict[tuple, object] = {}
    for i in items:
        key = (_tile_of(i), i.properties["datetime"][:16])
        if key not in best or _baseline(i) > _baseline(best[key]):
            best[key] = i
    return list(best.values())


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


def _scene_ndvi(item, window: Window, scl_window: Window, shape_hw: tuple[int, int]) -> np.ndarray | None:
    off = _offset(item)
    try:
        red = _read(item.assets["red"].href, window) + off
        nir = _read(item.assets["nir"].href, window) + off
        scl = _read(item.assets["scl"].href, scl_window, out_shape=shape_hw)
    except (RasterioError, OSError) as exc:  # one bad scene must not sink the season
        log.warning("scene %s skipped: %s", item.id, exc)
        return None
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (nir - red) / (nir + red)
    ndvi[np.isin(scl, SCL_MASKED) | (red <= 0) | (nir <= 0)] = np.nan
    return ndvi


def season_items(geom, seasons: list[int], region: dict, widen_months: int = 0) -> dict[int, list]:
    """Clear scenes per season, one per acquisition, clearest first, all from the plot's main tile."""
    s2, dry = region["sentinel2"], region["dry_season"]
    # The window only widens at its end: earlier would cross into the previous calendar year.
    end_month = min(12, dry["end_month"] + widen_months)
    found = _POOL.map(lambda y: _search(s2["stac_url"], s2["collection"], mapping(geom.centroid),
                                        f"{y}-{dry['start_month']:02d}-01", f"{y}-{end_month:02d}-28",
                                        s2["max_cloud_cover"]), seasons)
    by_season = {y: _one_per_acquisition(items) for y, items in zip(seasons, found, strict=True)}
    tiles = Counter(_tile_of(i) for items in by_season.values() for i in items)
    if not tiles:
        raise RuntimeError("no Sentinel-2 scenes found for this plot")
    tile = tiles.most_common(1)[0][0]
    return {y: sorted((i for i in items if _tile_of(i) == tile), key=lambda i: i.properties.get("eo:cloud_cover", 100))
            for y, items in by_season.items()}


def plot_grid(geom, item, pad_m: float = PAD_M):
    """(crs, resolution, plot in that crs, window, window transform) on the 10 m grid of `item`."""
    with rasterio.Env(**GDAL_ENV), rasterio.open(item.assets["red"].href) as src:
        to_utm = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True).transform
        geom_utm = shp_transform(to_utm, geom)
        window = from_bounds(*geom_utm.buffer(pad_m).bounds, src.transform).round_offsets().round_lengths()
        return src.crs, src.res[0], geom_utm, window, src.window_transform(window)


def season_stack(plot_geometry: dict, seasons: list[int], region: dict, widen_months: int = 0) -> SeasonStack:
    """Dry-season median NDVI for each season label, on one common 10 m grid."""
    geom = shape(plot_geometry)
    items = season_items(geom, seasons, region, widen_months)
    ref = next(i for found in items.values() for i in found)
    crs, res, geom_utm, window, win_transform = plot_grid(geom, ref)
    h, w = int(window.height), int(window.width)
    inside = geometry_mask([mapping(geom_utm)], out_shape=(h, w), transform=win_transform, invert=True,
                           all_touched=False)
    if not inside.any():  # plots smaller than a pixel: take touched pixels
        inside = geometry_mask([mapping(geom_utm)], out_shape=(h, w), transform=win_transform, invert=True,
                               all_touched=True)
    scl_window = Window(window.col_off / 2, window.row_off / 2, window.width / 2, window.height / 2)

    chosen = [(y, i) for y in seasons for i in items[y][: region["sentinel2"]["scenes_per_season"]]]
    results = _POOL.map(lambda c: _scene_ndvi(c[1], window, scl_window, (h, w)), chosen)
    ndvis: dict[int, list[np.ndarray]] = {y: [] for y in seasons}
    used: dict[int, list[str]] = {y: [] for y in seasons}
    for (y, item), ndvi in zip(chosen, results, strict=True):
        if ndvi is not None:
            ndvis[y].append(ndvi)
            used[y].append(item.id)
    layers = []
    for y in seasons:
        if ndvis[y]:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                layers.append(np.nanmedian(np.stack(ndvis[y]), axis=0))
        else:
            layers.append(np.full((h, w), np.nan, dtype="float32"))
    return SeasonStack(np.stack(layers), list(seasons), inside, (res * res) / 10_000.0, used, _tile_of(ref),
                       crs.to_string(), tuple(win_transform)[:6])
