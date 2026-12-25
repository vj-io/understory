"""The satellite tools on made-up scenes: real GeoTIFFs on disk and real catalogue items, with only the search replaced.

The items carry the property and asset fields of a live Earth Search answer (checked 25 December 2026).
"""
import io
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml
from PIL import Image
from pystac import Asset, Item
from pystac_client import Client
from pystac_client.exceptions import APIError
from rasterio.errors import RasterioIOError
from rasterio.transform import Affine, from_origin
from shapely.geometry import box, mapping
from tenacity import wait_none

from understory.config import settings
from understory.eo import evidence, sources
from understory.eo.change import ChangeParams, classify_change
from understory.policy.engine import load_policy
from understory.workflow.context import StepContext, ToolUnavailable

POLICY = load_policy("policy/adjudication.v1.yaml")
PARAMS = ChangeParams.from_policy(POLICY)
REGION = yaml.safe_load(Path("regions/kodagu/region.yaml").read_text())
CRS, N = "EPSG:32643", 120                                    # a 1.2 km square of a real tile's grid
GRID = from_origin(600_000, 1_380_000, 10, 10)
SEASONS = list(range(2019, 2027))
BLOCK = (slice(50, 60), slice(50, 60))                        # one hectare in the middle of the plot
PLOT = mapping(sources.project(box(*(GRID * (40, 70)), *(GRID * (70, 40))), CRS, "EPSG:4326"))      # 9 ha


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(settings(), "imagery_cache_dir", None)
    for fn in (sources._ask_catalogue, sources._read, sources.read_visual):
        monkeypatch.setattr(fn.retry, "wait", wait_none())
    monkeypatch.setattr(evidence, "date", type("Today", (date,), {"today": classmethod(lambda c: date(2026, 12, 25))}))


class Archive:
    """Scenes written to disk. `season_items` and everything after it run for real."""

    def __init__(self, folder: Path):
        self.folder, self.items = folder, []

    def add(self, day: str, ndvi=0.8, scl=4, cloud=1.0, baseline="05.00", sequence=1, readable=True, offset=0,
            tci=None, square="EP", grid=GRID) -> str:
        sid = f"S2A_43P{square}_{day.replace('-', '')}_{sequence}_L2A"
        folder = self.folder / sid
        folder.mkdir()
        ndvi = np.broadcast_to(np.asarray(ndvi, "float64"), (N, N))
        red = np.full((N, N), 1000.0)
        self._tif(folder / "B04.tif", red + offset, "uint16", grid)
        self._tif(folder / "B08.tif", red * (1 + ndvi) / (1 - ndvi) + offset, "uint16", grid)
        self._tif(folder / "SCL.tif", np.broadcast_to(scl, (N // 2, N // 2)), "uint8", grid * Affine.scale(2))
        self._tif(folder / "TCI.tif", np.full((3, N, N), 60) if tci is None else tci, "uint8", grid)
        if not readable:
            for f in folder.iterdir():
                f.unlink()
        item = Item(sid, mapping(box(75, 12, 77, 13)), [75, 12, 77, 13], datetime.fromisoformat(day), {
            "eo:cloud_cover": cloud, "s2:processing_baseline": baseline,
            "earthsearch:boa_offset_applied": offset == 0, "proj:code": CRS, "mgrs:utm_zone": 43,
            "mgrs:latitude_band": "P", "mgrs:grid_square": square, "s2:nodata_pixel_percentage": 0})
        item.properties["datetime"] = f"{day}T05:35:34Z"
        for name, f in (("red", "B04"), ("nir", "B08"), ("scl", "SCL"), ("visual", "TCI")):
            item.add_asset(name, Asset(str(folder / f"{f}.tif"), extra_fields={
                "proj:transform": list(grid)[:6], "proj:shape": [N, N]}))
        self.items.append(item)
        return sid

    @staticmethod
    def _tif(path, data, dtype, transform):
        data = np.atleast_3d(data) if data.ndim == 3 else data[None]
        with rasterio.open(path, "w", driver="GTiff", height=data.shape[1], width=data.shape[2], count=data.shape[0],
                           dtype=dtype, crs=CRS, transform=transform) as dst:
            dst.write(np.round(data).astype(dtype))

    def search(self, region, geom, start, end, max_cloud):
        return [i for i in self.items if start <= i.properties["datetime"][:10] <= end
                and i.properties["eo:cloud_cover"] < max_cloud]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    a = Archive(tmp_path)
    monkeypatch.setattr(sources, "_ask_catalogue", a.search)
    return a


class Ctx(StepContext):
    items: tuple = ()

    def evidence(self):
        return list(self.items)


def ctx(geometry=PLOT, declared=None) -> StepContext:
    return Ctx({"id": "plt_1", "geometry": geometry, "declared_area_ha": declared}, {}, REGION, POLICY, {}, {})


def with_block(value: float, rest: float = 0.8, block=BLOCK) -> np.ndarray:
    a = np.full((N, N), rest)
    a[block] = value
    return a


def yearly(archive, block_by_year: dict[int, float], **kw) -> None:
    for y in SEASONS:
        archive.add(f"{y}-02-05", with_block(block_by_year.get(y, 0.8), **kw))


# ---------------------------------------------------------------- seasons and scenes ----

@pytest.mark.parametrize("today, latest", [((2026, 12, 25), 2026), ((2027, 1, 10), 2026), ((2027, 3, 31), 2026),
                                           ((2027, 4, 1), 2027)])
def test_the_latest_season_is_one_that_is_over(today, latest):
    assert sources.latest_season(REGION, date(*today)) == latest


def test_reprocessed_copies_count_once_even_when_their_clock_differs(archive):
    archive.add("2020-02-05", baseline="02.13", sequence=0)
    archive.add("2020-02-05", baseline="05.00", sequence=1)
    archive.items[0].properties["datetime"] = "2020-02-05T05:45:10Z"          # seen live on 2019-03-28
    archive.add("2020-02-15", sequence=0)
    kept = sources._one_per_acquisition(archive.items)
    assert [i.id for i in kept] == ["S2A_43PEP_20200205_1_L2A", "S2A_43PEP_20200215_0_L2A"]


def test_a_plot_at_the_edge_of_one_tile_is_read_from_the_tile_it_lies_inside(archive):
    over_the_edge = GRID * Affine.translation(-60, 0)         # this tile ends in the middle of the plot
    for y in SEASONS:
        for d in ("05", "15"):
            archive.add(f"{y}-02-{d}", grid=over_the_edge)
        archive.add(f"{y}-02-10", square="FP")
    assert evidence.s2_timeseries(ctx(), {}).payload["tile"] == "43PFP"
    assert len(evidence.s2_chips(ctx(), {}).payload["chips"]) == len(SEASONS)
    archive.items = [i for i in archive.items if "43PEP" in i.id]
    p = evidence.s2_timeseries(ctx(), {}).payload             # no better tile: the part that was seen is what counts
    assert p["tile"] == "43PEP" and p["change"]["valid_frac_by_season"][2024] == pytest.approx(2 / 3, abs=0.02)


def test_a_failed_scene_is_replaced_by_the_next_clearest(archive):
    for n, day in enumerate(("01-05", "01-15", "01-25", "02-05", "02-15")):
        archive.add(f"2019-{day}", ndvi=0.8 if n < 4 else 0.1, cloud=n, readable=n != 1)
    archive.add("2020-02-05")
    s = sources.season_stack(PLOT, [2019, 2020], REGION)
    assert s.scenes_failed == ["S2A_43PEP_20190115_1_L2A"]
    assert s.scene_ids[2019] == [f"S2A_43PEP_2019{d}_1_L2A" for d in ("0105", "0125", "0205")]
    assert np.nanmean(s.ndvi[0][s.inside]) == pytest.approx(0.8, abs=1e-3)


def test_a_scene_is_read_once_more_before_it_is_given_up(archive, monkeypatch):
    archive.add("2019-02-05")
    calls, real = [], rasterio.open

    def flaky(path, *a, **kw):
        calls.append(Path(str(path)).name)
        if calls == ["B04.tif"]:
            raise RasterioIOError("HTTP response code: 503")
        return real(path, *a, **kw)
    monkeypatch.setattr(sources.rasterio, "open", flaky)
    s = sources.season_stack(PLOT, [2019], REGION)
    assert s.scenes_failed == [] and calls.count("B04.tif") == 2


@pytest.mark.parametrize("last_season, outcome", [("unread", "unavailable"), ("clouded", 5), ("no scenes", 5)])
def test_a_season_that_could_not_be_read_is_not_a_clouded_season(archive, last_season, outcome):
    """The loss may be in the season nobody could read. Cloud is an observation of the sky; a failed download is not."""
    for y in SEASONS[:-1]:
        archive.add(f"{y}-02-05")
    if last_season != "no scenes":
        for d in ("05", "15", "25"):
            archive.add(f"2026-02-{d}", readable=last_season != "unread", scl=9 if last_season == "clouded" else 4)
    if outcome == "unavailable":
        with pytest.raises(ToolUnavailable, match="season 2026"):
            evidence.s2_timeseries(ctx(), {})
    else:
        assert evidence.s2_timeseries(ctx(), {}).payload["change"]["post_seasons_valid"] == outcome


def test_a_clouded_scene_does_not_stand_in_for_the_unread_ones_of_its_season(archive):
    yearly(archive, {})
    archive.items.pop()
    archive.add("2026-02-15", readable=False)
    archive.add("2026-02-25", scl=9, cloud=20)
    with pytest.raises(ToolUnavailable, match="season 2026"):
        evidence.s2_timeseries(ctx(), {})


def test_one_call_stops_after_ten_failed_scenes(archive, monkeypatch):
    for y in SEASONS:
        for d in range(10, 28):
            archive.add(f"{y}-02-{d}", readable=False)
    opened, real = set(), rasterio.open

    def counting(path, *a, **kw):
        opened.add(Path(str(path)).parent.name)
        return real(path, *a, **kw)
    monkeypatch.setattr(sources.rasterio, "open", counting)
    for tool in (evidence.s2_timeseries, evidence.s2_chips):
        opened.clear()
        with pytest.raises(ToolUnavailable, match="Sentinel-2 scenes could not be read"):
            tool(ctx(), {})
        assert 10 <= len(opened) <= 10 + sources._POOL._max_workers       # those already under way may finish


def test_a_call_that_runs_out_of_time_is_unavailable():
    with pytest.raises(ToolUnavailable, match="in time"):
        sources.parallel(time.sleep, [0.5], sources.Budget(seconds=0.05))
    with pytest.raises(ToolUnavailable, match="in time"):
        sources.Budget(seconds=-1).check()


def test_the_log_names_the_first_cause_of_a_failed_read(caplog):
    budget = sources.Budget()
    first, middle = OSError("got 67221 bytes, expected 1614789"), OSError("IReadBlock failed")
    middle.__cause__ = first
    try:
        raise RasterioIOError("Read failed. See previous exception for details.") from middle
    except RasterioIOError as exc:
        budget.failure("S2A_X", exc)
    assert "got 67221 bytes" in caplog.text and "IReadBlock" not in caplog.text and budget.failed == ["S2A_X"]


def test_an_address_that_failed_is_asked_for_under_a_new_name(monkeypatch):
    """GDAL answers from memory once a transfer was cut, seen live on 25 December 2026: the same name fails in 0.01 s
    until the process ends. The part after # reaches GDAL only behind /vsicurl/, and never reaches the server."""
    url, names = "https://bucket.example/scene/B04.tif", []

    def gdal(name):
        names.append(name)
        if name == url:
            raise RasterioIOError("cut")
        return rasterio.MemoryFile(_tiny_tif()).open()
    monkeypatch.setattr(sources, "_FAILED", Counter())
    monkeypatch.setattr(sources.rasterio, "open", gdal)
    window = rasterio.windows.Window(0, 0, 2, 2)
    assert sources._read(url, window).tolist() == [[7, 7], [7, 7]]       # the built-in second try already recovers
    assert sources._read(url, window).tolist() == [[7, 7], [7, 7]]
    assert names == [url, f"/vsicurl/{url}#1.tif", f"/vsicurl/{url}#1.tif"]


def _tiny_tif() -> bytes:
    with rasterio.MemoryFile() as mem:
        with mem.open(driver="GTiff", width=4, height=4, count=1, dtype="uint16", crs=CRS, transform=GRID) as dst:
            dst.write(np.full((1, 4, 4), 7, "uint16"))
        return mem.read()


# ---------------------------------------------------------------- disk cache ----

def opens_during(monkeypatch, call) -> int:
    count, real = [], rasterio.open
    with monkeypatch.context() as m:
        m.setattr(sources.rasterio, "open", lambda *a, **kw: count.append(1) or real(*a, **kw))
        call()
    return len(count)


def test_windows_are_read_once_when_a_cache_folder_is_set(archive, monkeypatch, tmp_path):
    yearly(archive, {2023: 0.36})
    results = []

    def both():
        results.append((evidence.s2_timeseries(ctx(), {}), evidence.s2_chips(ctx(), {})))
    assert opens_during(monkeypatch, both) == opens_during(monkeypatch, both) > 0      # unset: every read is a read
    cache = tmp_path / "cache"
    monkeypatch.setattr(settings(), "imagery_cache_dir", cache)
    assert opens_during(monkeypatch, both) > 0 and opens_during(monkeypatch, both) == 0
    assert all(r == results[0] for r in results[1:])                                   # same answer either way
    files = sorted(cache.iterdir())
    assert {f.suffix for f in files} == {".npz"}                                       # no temporary file left behind
    with np.load(files[0]) as f:
        assert f["a"].dtype in ("uint16", "uint8")

    files[0].write_bytes(files[0].read_bytes()[:40])                                   # cut short by a full disk
    assert opens_during(monkeypatch, both) == 1 and results[-1] == results[0]
    assert opens_during(monkeypatch, both) == 0                                        # and repaired


def test_the_catalogue_is_asked_once_about_a_season_that_is_over(monkeypatch, tmp_path):
    a = Archive(tmp_path)
    a.add("2023-02-05")
    asked = []

    class Catalogue:
        def search(self, **query):
            asked.append(query["datetime"])
            year = query["datetime"][:4]
            return type("Found", (), {"items": lambda _: [i for i in a.items if i.id[10:14] == year]})()
    monkeypatch.setattr(Client, "open", lambda *_, **__: Catalogue())

    def ask(year):
        return sources._ask_catalogue(REGION, {"type": "Point", "coordinates": (75.7, 12.4)}, f"{year}-01-01",
                                      f"{year}-03-28", 40)
    ask(2023), ask(2023)
    assert len(asked) == 2                                     # no folder set: nothing is kept
    monkeypatch.setattr(settings(), "imagery_cache_dir", tmp_path / "cache")
    first, again = ask(2023), ask(2023)
    assert len(asked) == 3 and first[0].id == again[0].id == a.items[0].id
    assert again[0].assets["nir"].href == a.items[0].assets["nir"].href and sources._tile_of(again[0]) == "43PEP"
    ask(2022), ask(2022)
    assert len(asked) == 5                                     # an empty answer is not kept
    year = date.today().year
    ask(year + 1), ask(year + 1)
    assert len(asked) == 7                                     # nor one about a season that may still get scenes


def test_a_failed_read_is_not_cached(archive, monkeypatch, tmp_path):
    sid = archive.add("2024-02-05", readable=False)
    monkeypatch.setattr(settings(), "imagery_cache_dir", tmp_path / "cache")
    with pytest.raises(ToolUnavailable):
        evidence.s2_timeseries(ctx(), {})
    assert not list((tmp_path / "cache").glob("*"))
    archive.items.clear()
    for f in (tmp_path / sid).iterdir():
        f.unlink()
    (tmp_path / sid).rmdir()
    archive.add("2024-02-05")                                  # the same address, readable now
    assert evidence.s2_timeseries(ctx(), {}).payload["mean_ndvi"][2024] == pytest.approx(0.8, abs=1e-3)


def test_no_scene_over_the_plot_means_unavailable(archive):
    with pytest.raises(ToolUnavailable, match="no Sentinel-2 scene"):
        evidence.s2_timeseries(ctx(), {})


def test_a_catalogue_that_stays_down_means_unavailable(monkeypatch):
    calls = []

    def down(url, **kw):
        calls.append(url)
        raise APIError("503 Server Error")                    # what pystac_client raises for any failed request
    monkeypatch.setattr(Client, "open", down)
    with pytest.raises(ToolUnavailable, match="catalogue did not answer"):
        sources._search(REGION, PLOT, "2019-01-01", "2019-03-28", 30)
    assert len(calls) == 4


def test_the_offset_is_removed_when_the_catalogue_says_it_is_still_in(archive):
    archive.add("2024-02-05", offset=1000)
    archive.add("2025-02-05", offset=0)
    s = sources.season_stack(PLOT, [2024, 2025], REGION)
    assert [round(float(np.nanmean(x)), 3) for x in s.ndvi] == [0.8, 0.8]


# ---------------------------------------------------------------- series ----

def test_a_stable_plot_has_the_payload_and_facts_of_the_contract(archive):
    yearly(archive, {})
    r = evidence.s2_timeseries(ctx(), {})
    p = r.payload
    assert set(p) == {"change", "seasons", "mean_ndvi", "opened_then_greened_ha", "contradictions", "low_pixel_warning",
                      "scene_ids", "scenes_failed", "tile", "bounds", "outline_px", "size_px"}
    assert p["change"]["persistent_loss_ha"] == 0 and p["change"]["canopy_frac_baseline"] == 1
    assert p["change"]["plot_area_ha"] == pytest.approx(9) and "persistent_mask" not in p["change"]
    assert (p["seasons"], p["contradictions"], p["tile"]) == (SEASONS, [], "43PEP")
    facts = {f[0]: f[1] for f in r.facts}
    assert facts["s2.latest_season"] == 2026 and facts["s2.ndvi_latest"] == pytest.approx(0.8, abs=1e-3)
    assert "s2.first_loss_season" not in facts
    [(png, media)] = r.blobs
    with Image.open(io.BytesIO(png)) as img:
        assert media == "image/png" and list(img.size) == p["size_px"] and np.asarray(img)[..., 3].max() == 0


def test_persistent_loss_is_not_called_greened(archive):
    yearly(archive, {2023: 0.3, 2024: 0.35, 2025: 0.4, 2026: 0.42})
    r = evidence.s2_timeseries(ctx(), {})
    assert r.payload["change"]["persistent_loss_ha"] == pytest.approx(1)
    assert (r.payload["change"]["first_loss_season"], r.payload["contradictions"]) == (2023, [])
    red = np.asarray(Image.open(io.BytesIO(r.blobs[0][0])))[..., :3] == evidence.MAP_COLOURS["persistent"][:3]
    assert red.all(axis=2).sum() == 100                       # one map pixel per 10 m cell


CASES = {
    "cleared, then green again": ({2023: 0.36, 2024: 0.55, 2025: 0.76, 2026: 0.73}, BLOCK, 1.0),
    "green again only in part": ({2023: 0.30, 2024: 0.50, 2025: 0.68, 2026: 0.68}, BLOCK, 1.0),
    "bare in the first season after the cutoff": ({2021: 0.30}, BLOCK, 1.0),
    "bare in the last season": ({2026: 0.30}, BLOCK, 1.0),
    "thinned, not bare": ({2023: 0.50, 2024: 0.78}, BLOCK, 0),
    "nine cells": ({2023: 0.36}, (slice(50, 53), slice(50, 53)), 0),
    "ten cells": ({2023: 0.36}, (slice(50, 52), slice(50, 55)), 0.1),
    "outside the plot": ({2023: 0.36}, (slice(5, 20), slice(5, 20)), 0),
}


@pytest.mark.parametrize("series, block, hectares", CASES.values(), ids=CASES)
def test_opened_then_greened(archive, series, block, hectares):
    yearly(archive, series, block=block)
    p = evidence.s2_timeseries(ctx(), {}).payload
    assert p["opened_then_greened_ha"] == pytest.approx(hectares)
    assert p["contradictions"] == (["CANOPY_OPENED_THEN_GREENED"] if hectares else [])
    assert p["change"]["material_persistent_loss"] is False


def test_ground_without_canopy_before_the_cutoff_cannot_open(archive):
    yearly(archive, {2019: 0.5, 2020: 0.5, 2023: 0.3})
    assert evidence.s2_timeseries(ctx(), {}).payload["contradictions"] == []


def test_the_baseline_here_is_the_one_the_classifier_uses():
    rng = np.random.default_rng(7)
    ndvi = rng.uniform(0.3, 0.9, (8, 20, 20))
    ndvi[rng.random(ndvi.shape) < 0.3] = np.nan
    s = sources.SeasonStack(ndvi, SEASONS, np.ones((20, 20), bool), 0.01, {}, "43PEP", CRS, tuple(GRID)[:6], [])
    canopy = (evidence.canopy_baseline(s, PARAMS) >= PARAMS.canopy_ndvi_min).mean()
    assert canopy == classify_change(ndvi, SEASONS, s.inside, 0.01, PARAMS).canopy_frac_baseline and 0 < canopy < 1


def test_a_clouded_season_has_no_mean_and_does_not_count(archive):
    for y in SEASONS:
        archive.add(f"{y}-02-05", scl=9 if y == 2026 else 4)
    r = evidence.s2_timeseries(ctx(), {})
    assert r.payload["mean_ndvi"][2026] is None and r.payload["change"]["post_seasons_valid"] == 5
    assert {f[0]: f[1] for f in r.facts}["s2.latest_season"] == 2025


def test_widening_reaches_later_months(archive):
    for y in SEASONS:
        archive.add(f"{y}-02-05", scl=9 if y == 2024 else 4)
    archive.add("2024-04-20")
    assert evidence.s2_timeseries(ctx(), {}).payload["mean_ndvi"][2024] is None
    wide = evidence.s2_timeseries(ctx(), {"widen_months": 1}).payload
    assert wide["mean_ndvi"][2024] == pytest.approx(0.8, abs=1e-3) and len(wide["scene_ids"][2024]) == 2


def test_a_point_plot_is_measured_over_its_circle(archive):
    yearly(archive, {})
    lon, lat = np.mean(PLOT["coordinates"][0][:4], axis=0)
    p = evidence.s2_timeseries(ctx({"type": "Point", "coordinates": [lon, lat]}, 1.5), {}).payload
    assert p["change"]["plot_area_ha"] == pytest.approx(1.5, abs=0.06) and p["low_pixel_warning"] is False
    bare = evidence.s2_timeseries(ctx({"type": "Point", "coordinates": [lon, lat]}), {}).payload
    assert (bare["change"]["plot_area_ha"], bare["low_pixel_warning"], bare["outline_px"]) == (0.01, True, [])


def test_change_map_bounds_are_within_half_a_cell(archive):
    yearly(archive, {})
    p = evidence.s2_timeseries(ctx(), {}).payload
    assert _worst_offset_m(p) < 5


# ---------------------------------------------------------------- chips ----

def _worst_offset_m(p) -> float:
    """Largest distance on the ground between the plot's corners and where `outline_px` puts them through `bounds`."""
    (west, south, east, north), (w, h) = p["bounds"], p["size_px"]
    worst = 0.0
    for (px, py), (lon, lat) in zip(p["outline_px"][0], PLOT["coordinates"][0], strict=True):
        worst = max(worst, np.hypot((west + px / w * (east - west) - lon) * 108_700,
                                    (north - py / h * (north - south) - lat) * 110_600))
    return worst


def test_chips_share_one_ground_area_and_line_up_with_the_outline(archive):
    tci = np.full((3, N, N), 20)
    tci[:, 40:70, 40:70] = 220                                # the plot itself, painted bright
    for y in (2019, 2020, 2026):
        archive.add(f"{y}-02-05", tci=tci)
    r = evidence.s2_chips(ctx(), {})
    p = r.payload
    assert [c["season"] for c in p["chips"]] == [2019, 2020, 2026] and len(r.blobs) == 3
    assert min(p["size_px"]) >= 480 and p["chips"][0] == {"season": 2019, "scene_id": "S2A_43PEP_20190205_1_L2A",
                                                          "date": "2019-02-05", "cloud_pct": 0.0}
    assert ("s2.chip.2026.scene_date", "2026-02-05") in r.facts
    assert _worst_offset_m(p) < 0.05

    img = np.asarray(Image.open(io.BytesIO(r.blobs[0][0])).convert("L")).astype(float)
    assert [img.shape[1], img.shape[0]] == p["size_px"]
    px_per_cell = p["size_px"][0] / 90                        # 300 m of plot and 300 m on each side, in 10 m cells
    xs, ys = np.array(p["outline_px"][0]).T
    rows, cols = np.nonzero(img > 150)                        # halfway between the two greys, after brightening
    edges = (cols.min(), cols.max() + 1, rows.min(), rows.max() + 1)
    for painted, drawn in zip(edges, (xs.min(), xs.max(), ys.min(), ys.max()), strict=True):
        assert abs(painted - drawn) < 0.5 * px_per_cell


def test_chip_is_the_first_scene_clear_over_the_plot(archive):
    cloud_on_plot = np.full((N // 2, N // 2), 4)
    cloud_on_plot[20:35, 20:35] = 9
    archive.add("2024-01-05", scl=cloud_on_plot, cloud=0.1)
    archive.add("2024-01-15", readable=False, cloud=0.2)
    archive.add("2024-01-25", cloud=5)
    archive.add("2025-01-05", scl=9)                          # a season with cloud only: no picture
    archive.add("2026-01-05", readable=False)                 # a season that could not be downloaded: no picture either
    p = evidence.s2_chips(ctx(), {}).payload
    assert [c["scene_id"] for c in p["chips"]] == ["S2A_43PEP_20240125_1_L2A"] and p["seasons_unread"] == [2026]


def test_no_picture_at_all_because_of_failed_reads_is_unavailable(archive):
    archive.add("2024-01-05", readable=False)
    archive.add("2025-01-05", scl=9)
    with pytest.raises(ToolUnavailable, match="no picture"):
        evidence.s2_chips(ctx(), {})


# ---------------------------------------------------------------- dating ----

CUTOFF = date(2020, 12, 31)


def dated(*pairs):
    return [(date.fromisoformat(d), v) for d, v in pairs]


DATING = {
    "canopy seen after the cutoff": (dated(("2020-11-02", 0.8), ("2021-01-16", 0.78), ("2021-02-10", 0.3)),
                                     ("post_cutoff", 1, 2)),
    "gone before the cutoff, seen twice": (dated(("2020-04-12", 0.8), ("2020-11-20", 0.4), ("2020-12-20", 0.35),
                                                 ("2021-02-10", 0.3)), ("pre_cutoff", 0, 1)),
    "one low scene before the cutoff": (dated(("2020-04-12", 0.8), ("2020-12-20", 0.35), ("2021-02-10", 0.3)),
                                        ("unresolved", 0, 1)),
    "monsoon gap across the cutoff": (dated(("2020-05-20", 0.8), ("2021-01-26", 0.3)), ("unresolved", 0, 1)),
    "haze before the real change": (dated(("2020-04-12", 0.8), ("2020-05-02", 0.4), ("2020-05-12", 0.4),
                                          ("2021-01-06", 0.79), ("2021-02-10", 0.3)), ("post_cutoff", 3, 4)),
    "slow fall through the middle": (dated(("2020-04-12", 0.8), ("2020-12-02", 0.65), ("2021-01-26", 0.5)),
                                     ("unresolved", 0, 2)),
    "never seen with canopy": (dated(("2020-11-20", 0.4), ("2020-12-20", 0.35)), ("unresolved", None, 0)),
    "never seen without": (dated(("2020-11-20", 0.8), ("2021-03-20", 0.79)), ("unresolved", 1, None)),
    "seen on the cutoff day itself": (dated(("2020-12-31", 0.8), ("2021-01-05", 0.3)), ("unresolved", 0, 1)),
    "no clear scene": ([], ("unresolved", None, None)),
}


@pytest.mark.parametrize("scenes, expected", DATING.values(), ids=DATING)
def test_date_change(scenes, expected):
    assert evidence.date_change(scenes, 0.8, CUTOFF, PARAMS) == expected


def change_2021(archive, later=None):
    for y in SEASONS:
        a = with_block(0.8 if y < 2021 else 0.3)
        if later and y >= later:
            a[50:60, 60:70] = 0.3                             # a second hectare beside the first
        archive.add(f"{y}-02-05", a)


def test_change_date_reads_the_scenes_across_the_cutoff(archive):
    change_2021(archive)
    archive.add("2020-10-10", with_block(0.79), cloud=60)
    archive.add("2020-11-10", with_block(0.2), scl=9, cloud=80)         # cloud over the patch: not a clear view
    archive.add("2021-01-16", with_block(0.78))
    archive.add("2020-12-06", readable=False)                 # before the last scene with canopy: changes nothing
    r = evidence.s2_change_date(ctx(), {})
    assert r.payload["change_date_class"] == "post_cutoff"
    assert r.payload["last_before"] == {"scene_id": "S2A_43PEP_20210116_1_L2A", "date": "2021-01-16"}
    assert r.payload["first_after"]["date"] == "2021-02-05"
    assert [s["date"] for s in r.payload["scenes"]] == ["2020-10-10", "2021-01-16", "2021-02-05"]
    assert r.payload["scenes"][0]["ndvi"] == pytest.approx(0.79, abs=1e-3)
    assert r.facts == [("s2.change_date_class", "post_cutoff"), ("s2.change_after", "2021-01-16"),
                       ("s2.change_before", "2021-02-05")]


@pytest.mark.parametrize("later, expected", [(None, "pre_cutoff"), (2023, "unresolved")])
def test_a_change_before_the_cutoff_does_not_excuse_a_later_one_beside_it(archive, later, expected):
    change_2021(archive, later)
    for day, v in (("2020-05-10", 0.8), ("2020-11-10", 0.3), ("2020-12-10", 0.3)):
        archive.add(day, with_block(v))
    p = evidence.s2_change_date(ctx(), {}).payload
    assert p["change_date_class"] == expected and ("note" in p) is (later is not None)


@pytest.mark.parametrize("unread_day, class_", [("2020-04-20", "pre_cutoff"), ("2021-01-20", None)])
def test_a_change_is_not_dated_before_the_cutoff_past_a_scene_nobody_read(archive, unread_day, class_):
    """Canopy in the unread January scene would make it a change after the cutoff. The April one cannot matter."""
    change_2021(archive)
    for day, v in (("2020-05-10", 0.8), ("2020-11-10", 0.3), ("2020-12-10", 0.3)):
        archive.add(day, with_block(v))
    archive.add(unread_day, cloud=60, readable=False)         # too cloudy for the series: only dating asks for it
    if class_:
        assert evidence.s2_change_date(ctx(), {}).payload["change_date_class"] == class_
    else:
        with pytest.raises(ToolUnavailable, match="2021-01-20"):
            evidence.s2_change_date(ctx(), {})


def test_no_loss_to_date_is_unresolved(archive):
    yearly(archive, {})
    p = evidence.s2_change_date(ctx(), {}).payload
    assert p == {"change_date_class": "unresolved", "last_before": None, "first_after": None, "scenes": []}
