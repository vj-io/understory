"""Sentinel-2 seasonal NDVI stacks for one plot, read by HTTP range request.

Run against the live Earth Search endpoint in spike S2 (docs/spikes.md). The pure
classification it feeds (eo/change.py) has its own tests.

Design notes that matter for correctness:
  * One MGRS tile per plot. Scenes from one tile share a pixel grid, so seasons
    stack without resampling. Neighbouring tiles overlap by 10 km: a plot at the
    edge of one lies well inside the other, and that one is used.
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
  * A scene that cannot be read is replaced by the next clearest one of its
    season and named in `scenes_failed`. A failed download is never treated as
    cloud: when a season stays unseen because its scenes could not be read, the
    loss may be in that season, so `ToolUnavailable` asks the Supervisor to
    come back instead of storing a series that would clear the plot.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
import warnings
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import islice
from uuid import uuid4

import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from pystac import Item
from pystac_client import Client
from pystac_client.exceptions import APIError
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window, from_bounds
from rasterio.windows import transform as window_transform
from shapely.geometry import mapping, shape
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from ..config import settings
from ..db import store
from ..workflow.context import ToolUnavailable

log = logging.getLogger(__name__)

SCL_MASKED = (0, 1, 3, 8, 9, 10, 11)  # no data, saturated, shadow, cloud medium/high, cirrus, snow
PAD_M = 30.0
CHIP_MARGIN_M = 300.0     # ground shown around a plot in pictures; also the room a plot needs inside its tile
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
            # Drop a stalled transfer after 10 s below 1 kB/s; let a slow one that still delivers finish.
            "GDAL_HTTP_CONNECTTIMEOUT": "10", "GDAL_HTTP_LOW_SPEED_LIMIT": "1000", "GDAL_HTTP_LOW_SPEED_TIME": "10",
            "GDAL_HTTP_TIMEOUT": "60", "GDAL_HTTP_MAX_RETRY": "1", "GDAL_HTTP_RETRY_DELAY": "1",
            # Neighbouring plots share 1024 px source blocks: keep them in memory between reads.
            "CPL_VSIL_CURL_CACHE_SIZE": str(settings().imagery_memory_mb * 1024 * 1024)}
# One pool for the whole process, so the limit on imagery requests holds across worker threads.
_POOL = ThreadPoolExecutor(max_workers=settings().stac_max_concurrency, thread_name_prefix="stac")


class Budget:
    """What one tool call may spend on imagery. The queue takes a job from its worker after 600 s without a sign of
    life, so a call gives up well before that, and early when the source is clearly not answering."""

    def __init__(self, seconds: float = 420, failures: int = 10):
        self.until, self.most, self.failed = time.monotonic() + seconds, failures, []

    def check(self) -> None:
        if len(self.failed) >= self.most:
            raise ToolUnavailable(f"{len(self.failed)} Sentinel-2 scenes could not be read")
        if time.monotonic() > self.until:
            raise ToolUnavailable("imagery did not arrive in time")

    def failure(self, scene_id: str, exc: Exception) -> None:
        while exc.__cause__:                      # the first cause says how far the transfer got
            exc = exc.__cause__
        log.warning("scene %s could not be read: %s", scene_id, exc)
        self.failed.append(scene_id)
        self.check()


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
    scenes_failed: list[str]  # could not be read, twice; the next clearest scene stood in


def project(geom, src_crs, dst_crs):
    to = Transformer.from_crs(src_crs, dst_crs, always_xy=True)
    return shapely.transform(geom, lambda p: np.column_stack(to.transform(p[:, 0], p[:, 1])))


def latest_season(region: dict, today: date) -> int:
    """The last dry season that is over. One still running has fewer scenes to choose from and would look cloudier."""
    return today.year if today.month > region["dry_season"]["end_month"] else today.year - 1


def _offset(item) -> float:
    applied = bool(item.properties.get("earthsearch:boa_offset_applied", False))
    return -1000.0 if _baseline(item) >= 4.0 and not applied else 0.0


@retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=1, max=20), reraise=True)
def _ask_catalogue(region: dict, geom: dict, start: str, end: str, max_cloud: float) -> list:
    s2 = region["sentinel2"]

    def ask() -> np.ndarray:
        client = Client.open(s2["stac_url"], timeout=30)
        search = client.search(collections=[s2["collection"]], intersects=geom, datetime=f"{start}/{end}",
                               query={"eo:cloud_cover": {"lt": max_cloud}}, max_items=400, limit=100)
        found = [i.to_dict(include_self_link=False, transform_hrefs=False) for i in search.items()]
        return np.frombuffer(json.dumps(found).encode(), np.uint8)
    # A period that ended two months ago gets no new scenes: its answer is kept beside the images. An empty list is not
    # kept: it may be a fault of the catalogue, and would read as a season without imagery for ever.
    over = date.fromisoformat(end) < date.today() - timedelta(days=60)
    key = ("search", s2["stac_url"], s2["collection"], store.canonical(geom), start, end, max_cloud)
    answer = _cached(key, ask, least=len("[]") + 1) if over else ask()
    return [Item.from_dict(d) for d in json.loads(answer.tobytes())]


def _search(region: dict, geom: dict, start: str, end: str, max_cloud: float) -> list:
    try:
        return _one_per_acquisition(_ask_catalogue(region, geom, start, end, max_cloud))
    except (APIError, ValueError) as exc:     # ValueError: an error page where JSON was expected
        raise ToolUnavailable(f"the Sentinel-2 catalogue did not answer: {exc}"[:300]) from exc


def _baseline(item) -> float:
    return float(item.properties.get("s2:processing_baseline", "0") or 0)


def _one_per_acquisition(items: list) -> list:
    """Drop reprocessed copies of a scene, keeping the newest processing baseline of each. Copies share satellite,
    tile and day (`S2A_43PEP_20190328`) but can differ in their time of day by up to ten minutes."""
    def rank(i) -> tuple:
        return _baseline(i), -(i.properties.get("s2:nodata_pixel_percentage") or 0)

    best: dict[str, object] = {}
    for i in items:
        key = i.id.rsplit("_", 2)[0]
        if key not in best or rank(i) > rank(best[key]):
            best[key] = i
    return list(best.values())


def _tile_of(item) -> str:
    p = item.properties
    return p.get("s2:mgrs_tile") or f"{p.get('mgrs:utm_zone')}{p.get('mgrs:latitude_band')}{p.get('mgrs:grid_square')}"


def _cached(key: tuple, read: Callable[[], np.ndarray], least: int = 0) -> np.ndarray:
    """The array `read` returns, kept in `imagery_cache_dir` when that is set. Scenes never change, so nothing expires.
    Written under a temporary name and renamed: another thread or process sees a whole file or none. An answer smaller
    than `least` is returned and not kept."""
    folder = settings().imagery_cache_dir
    if not folder:
        return read()
    path = folder / f"{hashlib.sha256(repr(key).encode()).hexdigest()}.npz"
    try:
        with np.load(path) as f:
            return f["a"]
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
        pass                                      # absent or damaged: read it from the source
    data = read()
    if data.size < least:
        return data
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as fh:
            np.savez_compressed(fh, a=data)
        tmp.replace(path)
    except OSError as exc:                        # a full disk must not cost the evidence
        log.warning("imagery cache not written: %s", exc)
        tmp.unlink(missing_ok=True)
    return data


_FAILED: Counter[str] = Counter()                 # failed reads in this process, by address


@contextmanager
def _open(href: str):
    """Open a source file. Once a transfer was cut, GDAL refuses that address from memory for as long as the process
    lives, so the next try uses a new name for it. What follows the # is not sent to the server."""
    n = _FAILED[href]
    try:
        with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{href}#{n}.tif" if n else href) as src:
            yield src
    except (RasterioError, OSError):
        if href.startswith("http"):
            _FAILED[href] += 1
        raise


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=3), reraise=True)
def _read(href: str, window: Window, out_shape: tuple[int, int] | None = None) -> np.ndarray:
    def read() -> np.ndarray:
        with _open(href) as src:
            kwargs = {"window": window, "boundless": True, "fill_value": 0}
            if out_shape is not None:
                kwargs.update(out_shape=out_shape, resampling=Resampling.nearest)
            return src.read(1, **kwargs)
    return _cached((href, window.flatten(), out_shape), read).astype("float32")


def _room_m(geom, item) -> float:
    """Distance from the plot to the nearest edge of the scene's tile; negative when it reaches over."""
    red = item.assets["red"].extra_fields
    (rows, cols), t = red["proj:shape"], Affine(*red["proj:transform"][:6])
    left, bottom, right, top = project(geom, "EPSG:4326", item.properties["proj:code"]).bounds
    return min(left - t.c, t.c + cols * t.a - right, t.f - top, bottom - (t.f + rows * t.e))


@dataclass(frozen=True)
class Grid:
    """The 10 m cells of one Sentinel-2 tile around a plot."""
    crs: str
    res: float
    window: Window
    transform: Affine
    inside: np.ndarray        # [H, W] bool, cells of the plot

    @property
    def shape(self) -> tuple[int, int]:
        return self.inside.shape


def plot_grid(geom, item, pad_m: float = PAD_M) -> Grid:
    """Read from the catalogue entry, so an unreadable scene cannot stop the others."""
    crs, full = item.properties["proj:code"], Affine(*item.assets["red"].extra_fields["proj:transform"][:6])
    geom_utm = project(geom, "EPSG:4326", crs)
    window = from_bounds(*geom_utm.buffer(pad_m).bounds, full).round_offsets().round_lengths()
    transform = window_transform(window, full)

    def cells(all_touched: bool) -> np.ndarray:
        return geometry_mask([mapping(geom_utm)], out_shape=(int(window.height), int(window.width)),
                             transform=transform, invert=True, all_touched=all_touched)
    inside = cells(False)
    if not inside.any():      # plots smaller than a pixel: take touched pixels
        inside = cells(True)
    return Grid(crs, full.a, window, transform, inside)


def scene_ndvi(item, grid: Grid, budget: Budget) -> np.ndarray | None:
    """NDVI on the grid, NaN where masked. None when the scene cannot be read."""
    off, bands = _offset(item), {}
    try:
        for name in ("red", "nir"):
            budget.check()
            bands[name] = _read(item.assets[name].href, grid.window) + off
        budget.check()
        scl = scene_classes(item, grid)
    except (RasterioError, OSError) as exc:  # one bad scene must not sink the season
        budget.failure(item.id, exc)
        return None
    red, nir = bands["red"], bands["nir"]
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (nir - red) / (nir + red)
    ndvi[np.isin(scl, SCL_MASKED) | (red <= 0) | (nir <= 0)] = np.nan
    return ndvi


def scene_classes(item, grid: Grid) -> np.ndarray:
    """The 20 m scene classification, repeated onto the 10 m grid."""
    w = grid.window
    return _read(item.assets["scl"].href, Window(w.col_off / 2, w.row_off / 2, w.width / 2, w.height / 2),
                 out_shape=grid.shape)


@retry(stop=stop_after_attempt(2), wait=wait_exponential_jitter(initial=1, max=3), reraise=True)
def read_visual(item, transform: Affine, size: tuple[int, int]) -> np.ndarray:
    """True colour on an EPSG:4326 grid, [H, W, 3]. Smooth when enlarging: blocks of 10 m would read as detail."""
    href = item.assets["visual"].href

    def read() -> np.ndarray:
        with _open(href) as src, \
                WarpedVRT(src, crs="EPSG:4326", transform=transform, width=size[0], height=size[1],
                          resampling=Resampling.cubic) as vrt:
            return vrt.read().transpose(1, 2, 0)
    return _cached((href, tuple(transform)[:6], size), read)


def season_items(geom, seasons: list[int], region: dict, budget: Budget, widen_months: int = 0) -> dict[int, list]:
    """Clear scenes per season, one per acquisition, clearest first, all from the plot's main tile."""
    dry = region["dry_season"]
    # The window only widens at its end: earlier would cross into the previous calendar year.
    end_month = min(12, dry["end_month"] + widen_months)
    most_cloud = region["sentinel2"]["max_cloud_cover"]
    found = parallel(lambda y: _search(region, mapping(geom.centroid), f"{y}-{dry['start_month']:02d}-01",
                                       f"{y}-{end_month:02d}-28", most_cloud), seasons, budget)
    by_season = dict(zip(seasons, found, strict=True))
    scenes = [i for items in by_season.values() for i in items]
    if not scenes:
        raise ToolUnavailable("no Sentinel-2 scene was found over this plot")
    count, one_of = Counter(map(_tile_of, scenes)), {_tile_of(i): i for i in scenes}
    tile = max(sorted(count), key=lambda t: (_room_m(geom, one_of[t]) >= CHIP_MARGIN_M, count[t]))
    return {y: sorted((i for i in items if _tile_of(i) == tile), key=lambda i: i.properties.get("eo:cloud_cover", 100))
            for y, items in by_season.items()}


def scenes_between(geom, start: str, end: str, region: dict, tile: str, max_cloud: float, budget: Budget) -> list:
    """Every scene of one tile in a period, in order of date."""
    [found] = parallel(lambda g: _search(region, g, start, end, max_cloud), [mapping(geom.centroid)], budget)
    return sorted((i for i in found if _tile_of(i) == tile), key=lambda i: i.properties["datetime"])


def parallel(fn: Callable, items: list, budget: Budget) -> list:
    """Run `fn` over the items inside the shared request limit and the time left. `fn` must not call this itself."""
    try:
        return list(_POOL.map(fn, items, timeout=max(0, budget.until - time.monotonic())))
    except TimeoutError as exc:
        raise ToolUnavailable("imagery did not arrive in time") from exc


def season_stack(plot_geometry: dict, seasons: list[int], region: dict, widen_months: int = 0,
                 min_valid_frac: float = 0.6, budget: Budget | None = None) -> SeasonStack:
    """Dry-season median NDVI for each season label, on one common 10 m grid.

    `min_valid_frac` is the policy's: the share of the plot a season must show to count."""
    geom, budget = shape(plot_geometry), budget or Budget()
    items = season_items(geom, seasons, region, budget, widen_months)
    ref = next(i for found in items.values() for i in found)
    grid = plot_grid(geom, ref)

    per_season = region["sentinel2"]["scenes_per_season"]
    waiting = {y: iter(items[y]) for y in seasons}
    read: dict[int, list[np.ndarray]] = {y: [] for y in seasons}
    used: dict[int, list[str]] = {y: [] for y in seasons}
    unread: set[int] = set()
    while batch := [(y, i) for y in seasons for i in islice(waiting[y], per_season - len(read[y]))]:
        results = parallel(lambda b: scene_ndvi(b[1], grid, budget), batch, budget)
        for (y, item), ndvi in zip(batch, results, strict=True):
            if ndvi is None:
                unread.add(y)
            else:
                read[y].append(ndvi)
                used[y].append(item.id)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # pixels masked in every scene stay NaN
        layers = [np.nanmedian(np.stack(read[y]), axis=0) if read[y] else np.full(grid.shape, np.nan) for y in seasons]
    for y, layer in zip(seasons, layers, strict=True):
        if y in unread and np.isfinite(layer[grid.inside]).mean() < min_valid_frac:
            raise ToolUnavailable(f"season {y} was not seen: its scenes could not be read")
    return SeasonStack(np.stack(layers), list(seasons), grid.inside, grid.res ** 2 / 10_000.0, used, _tile_of(ref),
                       grid.crs, tuple(grid.transform)[:6], budget.failed)
