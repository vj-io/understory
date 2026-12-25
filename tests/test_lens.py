"""Screening on small made-up rasters: area shares, which layer decides, and what happens when one is missing."""
import importlib.util
import io
from pathlib import Path

import httpx
import numpy as np
import pytest
import yaml
from PIL import Image
from pyproj import Transformer
from rasterio import open as rio_open
from rasterio.transform import from_origin
from shapely.geometry import box, mapping
from tenacity import wait_none

from understory.eo import lens
from understory.geo.validate import geodesic_area_ha
from understory.policy.engine import load_policy
from understory.workflow.context import StepContext, ToolUnavailable

LON, LAT = 75.90, 12.40                 # north-west corner of the made-up rasters
DEG10, DEG30 = 0.0001, 0.00025          # cell sizes of WorldCover and the loss layer, near enough
HTTPX_CLIENT = httpx.Client
JRC, ESA = "jrc_gfc2020_v3", "esa_worldcover_2020_tree"


def write(path: Path, data: np.ndarray, crs: str, transform) -> None:
    path.parent.mkdir(exist_ok=True)
    with rio_open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1, dtype="uint8",
                  crs=crs, transform=transform) as dst:
        dst.write(data.astype("uint8"), 1)


@pytest.fixture
def region(tmp_path):
    """The real region file over a 0.02 degree square: forest in the west half, tree cover everywhere, no loss."""
    pack = yaml.safe_load(Path("regions/kodagu/region.yaml").read_text())
    pack["_dir"] = str(tmp_path)
    x0, y1 = Transformer.from_crs(4326, 3857, always_xy=True).transform(LON, LAT)
    forest = np.zeros((230, 230))
    forest[:, :115] = 1                 # 115 cells of 10 m: the edge is at x0 + 1150
    write(tmp_path / "rasters/jrc_gfc2020_v3.tif", forest, "EPSG:3857", from_origin(x0, y1, 10, 10))
    write(tmp_path / "rasters/esa_worldcover_2020.tif", np.full((200, 200), 10), "EPSG:4326",
          from_origin(LON, LAT, DEG10, DEG10))
    write(tmp_path / "rasters/umd_gfc_lossyear.tif", np.zeros((80, 80)), "EPSG:4326",
          from_origin(LON, LAT, DEG30, DEG30))
    return pack


def set_loss(region, codes: dict[tuple[int, int], int]) -> None:
    data = np.zeros((80, 80))
    for (row, col), code in codes.items():
        data[row, col] = code
    write(Path(region["_dir"]) / "rasters/umd_gfc_lossyear.tif", data, "EPSG:4326",
          from_origin(LON, LAT, DEG30, DEG30))


def context(region, geometry, declared=None) -> StepContext:
    plot = {"id": "plt_1", "cohort_id": "coh_1", "geometry": geometry, "declared_area_ha": declared}
    return StepContext(plot, {}, region, load_policy("policy/adjudication.v1.yaml"), {}, {})


def rect(col0, row0, col1, row1, cell=DEG30) -> dict:
    """A plot given in cells of the loss raster."""
    return mapping(box(LON + col0 * cell, LAT - row1 * cell, LON + col1 * cell, LAT - row0 * cell))


def straddling(share: float) -> dict:
    """A 200 m wide plot with the given share of it west of the forest edge."""
    back = Transformer.from_crs(3857, 4326, always_xy=True).transform
    x0, y1 = Transformer.from_crs(4326, 3857, always_xy=True).transform(LON, LAT)
    edge = x0 + 1150
    west, south = back(edge - 200 * share, y1 - 700)
    east, north = back(edge + 200 * (1 - share), y1 - 503)
    return mapping(box(west, south, east, north))


# ---------------------------------------------------------------- shares ----

def test_a_cell_counts_by_the_part_of_it_inside_the_plot(region):
    set_loss(region, {(0, 0): 23})
    path = Path(region["_dir"]) / "rasters/umd_gfc_lossyear.tif"
    # Columns 0.6 to 2: 0.4 of the first cell and all of the second. By cell centres the first would not count at all.
    shares, covered = lens.cell_shares(path, box(LON + 0.6 * DEG30, LAT - DEG30, LON + 2 * DEG30, LAT))
    assert shares[23] == pytest.approx(0.4 / 1.4, abs=1e-6)
    assert shares[0] == pytest.approx(1 / 1.4, abs=1e-6)
    assert covered == pytest.approx(1)


def test_a_plot_smaller_than_a_cell_and_off_its_centre_is_still_measured(region):
    set_loss(region, {(4, 4): 24})
    small = rect(4.05, 4.05, 4.35, 4.35)                # about 8 m across, in one corner of the cell
    assert lens.cell_shares(Path(region["_dir"]) / "rasters/umd_gfc_lossyear.tif",
                            box(*_bounds(small)))[0] == {24: pytest.approx(1)}


def _bounds(g):
    lons, lats = zip(*g["coordinates"][0], strict=True)
    return min(lons), min(lats), max(lons), max(lats)


# ---------------------------------------------------------------- screen ----

@pytest.mark.parametrize("share, flagged", [(0.0, False), (0.095, False), (0.105, True), (1.0, True)])
def test_forest_flag_turns_at_ten_percent_of_the_plot(region, share, flagged):
    r = lens.screen(context(region, straddling(share)), {"profile": "eu_map"})
    assert r.payload["forest_frac"][JRC] == pytest.approx(share, abs=1e-3)
    assert ("FOREST_2020_OVERLAP" in r.payload["flags"]) is flagged
    assert r.outcome == "ok" and r.kind == "screening"


def test_the_profile_decides_the_flag_and_both_layers_are_reported(region):
    outside = straddling(0.0)
    eu = lens.screen(context(region, outside), {"profile": "eu_map"})
    tree = lens.screen(context(region, outside), {"profile": "tree_cover"})
    assert (eu.payload["flags"], eu.payload["forest_layer"]) == ([], JRC)
    assert (tree.payload["flags"], tree.payload["forest_layer"]) == (["FOREST_2020_OVERLAP"], ESA)
    for r in (eu, tree):
        assert r.payload["forest_frac"] == {JRC: 0.0, ESA: 1.0}
        assert r.payload["flagged_under"] == {"eu_map": [], "tree_cover": ["FOREST_2020_OVERLAP"]}
    facts = {f[0]: f[1:] for f in tree.facts}
    assert facts["screen.forest_overlap_pct"] == (100.0, "%", 1)
    assert facts["screen.forest_layer"] == (ESA,)


def test_loss_counts_only_after_the_cutoff_and_in_hectares_on_the_ground(region):
    set_loss(region, {(10, 60): 20, (10, 61): 21, (10, 62): 23, (11, 62): 23})
    g = rect(60, 10, 63, 12)
    p = lens.screen(context(region, g), {"profile": "eu_map"}).payload
    cell = geodesic_area_ha(box(*_bounds(rect(61, 10, 62, 11))))
    assert set(p["loss_ha_by_year"]) == {"2021", "2023"}            # code 20 is the cutoff year itself
    assert p["loss_ha_by_year"]["2021"] == pytest.approx(cell, abs=2e-4)
    assert p["loss_after_cutoff_ha"] == pytest.approx(3 * cell, abs=3e-4)
    assert p["area_ha"] == pytest.approx(6 * cell, abs=5e-4)
    assert p["flags"] == ["LOSS_AFTER_CUTOFF"] and p["loss_layer"] == "umd_gfc_v1_13_lossyear"


@pytest.mark.parametrize("width, flagged", [(0.6, False), (0.72, True)])      # 0.045 ha and 0.054 ha of a 0.075 ha cell
def test_loss_flag_turns_at_a_twentieth_of_a_hectare(region, width, flagged):
    set_loss(region, {(10, 60): 22})
    p = lens.screen(context(region, rect(61 - width, 10, 63, 11)), {"profile": "eu_map"}).payload
    assert (p["loss_after_cutoff_ha"] >= 0.05) is flagged
    assert p["flags"] == (["LOSS_AFTER_CUTOFF"] if flagged else [])


def test_a_point_is_a_circle_of_the_declared_area(region):
    fp = lens.footprint({"geometry": {"type": "Point", "coordinates": [75.91, 12.39]}, "declared_area_ha": 1.6})
    assert fp.shape == "circle" and geodesic_area_ha(fp.geom) == pytest.approx(1.6, rel=1e-3)
    p = lens.screen(context(region, {"type": "Point", "coordinates": [75.91, 12.39]}, 1.6), {"profile": "eu_map"})
    assert (p.payload["shape"], p.payload["area_ha"]) == ("circle", 1.6)
    # The point is 40 m west of the forest edge and the circle has a radius of 71 m: most of it is forest, not all.
    assert 0.5 < p.payload["forest_frac"][JRC] < 1


def test_a_point_without_an_area_reads_its_own_cell_and_says_so(region):
    set_loss(region, {(10, 40): 22})
    at = {"type": "Point", "coordinates": [LON + 40.5 * DEG30, LAT - 10.5 * DEG30]}
    r = lens.screen(context(region, at), {"profile": "eu_map"})
    assert (r.payload["shape"], r.payload["area_ha"]) == ("point", None)
    assert "No declared area" in r.payload["note"]
    assert r.payload["flags"] == ["FOREST_2020_OVERLAP", "LOSS_AFTER_CUTOFF"]
    assert r.payload["loss_after_cutoff_ha"] == pytest.approx(0.0752, abs=2e-3)
    assert "screen.area_ha" not in {f[0] for f in r.facts}


# ---------------------------------------------------------------- missing rasters ----

def test_missing_primary_falls_back_and_names_the_layer(region):
    (Path(region["_dir"]) / "rasters/jrc_gfc2020_v3.tif").unlink()
    r = lens.screen(context(region, straddling(0.0)), {"profile": "eu_map"})
    assert r.outcome == "fallback" and r.payload["forest_layer"] == ESA and ESA in r.source
    assert r.payload["flags"] == ["FOREST_2020_OVERLAP"] and JRC in r.payload["note"]
    assert r.payload["flagged_under"] == {"tree_cover": ["FOREST_2020_OVERLAP"]}      # nothing said for the EU map


@pytest.mark.parametrize("gone, word", [(("jrc_gfc2020_v3", "esa_worldcover_2020"), "no forest layer"),
                                        (("umd_gfc_lossyear",), "no tree-cover-loss layer")])
def test_a_pack_that_cannot_answer_raises_with_the_command_to_build_it(region, gone, word):
    for name in gone:
        (Path(region["_dir"]) / f"rasters/{name}.tif").unlink()
    with pytest.raises(FileNotFoundError, match=f"{word}.*build_region_pack.py"):
        lens.load_pack(region)


def test_a_plot_over_the_edge_of_the_map_is_measured_on_the_mapped_part(region):
    half = lens.screen(context(region, rect(-1, 10, 1, 11)), {"profile": "eu_map"}).payload
    assert half["forest_frac"][JRC] == pytest.approx(1) and "outside the mapped region" in half["note"]
    with pytest.raises(ValueError, match="lies outside"):
        lens.screen(context(region, rect(-9, 10, -8, 11)), {"profile": "eu_map"})


# ---------------------------------------------------------------- context ----

def test_landcover_names_the_classes(region):
    data = np.full((200, 200), 10)
    data[:, 100:] = 40
    path = Path(region["_dir"]) / "rasters/esa_worldcover_2020.tif"
    write(path, data, "EPSG:4326", from_origin(LON, LAT, DEG10, DEG10))
    ctx = context(region, rect(97, 10, 101, 14, DEG10))
    r = lens.landcover_context(ctx, {})
    assert r.payload == {"worldcover": {"tree cover": 0.75, "cropland": 0.25}, "mapped_landuse_nearby": None}
    assert r.facts == [("ctx.worldcover_tree_pct", pytest.approx(75), "%", 1)]
    path.unlink()
    with pytest.raises(ToolUnavailable):
        lens.landcover_context(ctx, {})


def test_neighbours_within_500_m_are_listed_nearest_first(db, region):
    m = 1 / 108_900                                    # degrees of longitude per metre at this latitude

    def square(west_m):
        lon = LON + west_m * m
        return mapping(box(lon, LAT - 0.001, lon + 100 * m, LAT))
    with db.tx() as c:
        coh = db.create_cohort(c, "Test", "kodagu", "coffee", 1)
        other = db.create_cohort(c, "Another", "kodagu", "coffee", 1)

        def add(geometry, cohort=coh, **fields):
            pid = db.create_plot(c, cohort, {}, "IN", "coffee")
            db.update_plot(c, pid, {"geometry": geometry} | fields)
            return pid
        me = add(square(0))
        far = add(square(590), ever_flagged=True)      # 490 m from edge to edge, 590 m from centre to centre
        near = add(square(240), ever_flagged=True, verdict="REBUTTAL_READY")
        touching = add(square(100))
        add(square(620), ever_flagged=True)            # 520 m away
        add(square(240), cohort=other, ever_flagged=True)
        add({"type": "Polygon", "coordinates": [[[LON, LAT], [LON, LAT]]]})        # not repaired yet
        plot = db.plot(c, me)
        add(None)
    r = lens.neighbour_consistency(StepContext(plot, {}, region, {}, {}, {}), {})
    assert [n["plot_id"] for n in r.payload["neighbours"]] == [touching, near, far]
    assert [n["distance_m"] for n in r.payload["neighbours"]] == [0, pytest.approx(140, abs=1),
                                                                 pytest.approx(490, abs=2)]
    assert r.payload["neighbours"][1] | {"distance_m": 0} == {"plot_id": near, "distance_m": 0, "flagged": True,
                                                             "verdict": "REBUTTAL_READY"}
    assert r.facts == [("ctx.neighbours_flagged", 2), ("ctx.neighbours_rebutted", 1)]


# ---------------------------------------------------------------- building the pack ----

@pytest.fixture
def build(monkeypatch):
    spec = importlib.util.spec_from_file_location("build_region_pack", "scripts/build_region_pack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.fetch_tile.retry, "wait", wait_none())
    return module


def tile_server(module, monkeypatch, status_of=lambda x, y: 200, forest_from=100) -> None:
    """Answers like the live service on 25 December 2026: RGBA tiles, and status 200 with alpha 0 where empty."""
    rgba = np.zeros((256, 256, 4), "uint8")
    rgba[:, forest_from:] = (114, 102, 249, 255)
    png = io.BytesIO()
    Image.fromarray(rgba).save(png, "PNG")

    def answer(request):
        x, y = (int(v) for v in request.url.path.removesuffix(".png").split("/")[-2:])
        return httpx.Response(status_of(x, y), content=png.getvalue())
    monkeypatch.setattr(module.httpx, "Client", lambda **kw: HTTPX_CLIENT(transport=httpx.MockTransport(answer)))


SMALL = (75.90, 12.40, 75.93, 12.43)
URL = "https://tiles.example/{z}/{x}/{y}.png"


def test_tiles_become_one_mask_on_their_own_grid(build, monkeypatch, tmp_path):
    tile_server(build, monkeypatch)
    assert build.fetch_tiles(URL, SMALL, tmp_path / "f.tif") == {"tiles": 6, "zoom": 14}
    shares, covered = lens.cell_shares(tmp_path / "f.tif", box(*SMALL))
    assert covered == pytest.approx(1) and 0 < shares[1] < 1
    with rio_open(tmp_path / "f.tif") as src:
        assert (src.width, src.height, src.crs.to_epsg()) == (512, 768, 3857)
        assert src.read(1).mean() == pytest.approx(156 / 256)


@pytest.mark.parametrize("status", [404, 500])
def test_a_missing_tile_stops_the_build_and_is_never_read_as_no_forest(build, monkeypatch, tmp_path, status):
    first = build.tile_range(SMALL, 14)[0][0]
    tile_server(build, monkeypatch, lambda x, y: status if x == first else 200)
    with pytest.raises(SystemExit, match="3 of 6 tiles could not be read, nothing written"):
        build.fetch_tiles(URL, SMALL, tmp_path / "f.tif")
    assert not (tmp_path / "f.tif").exists()


def test_changed_source_data_is_refused_until_refresh(build, monkeypatch, tmp_path):
    region = {"bbox": SMALL, "sources": {"jrc_gfc2020": URL}}
    spec = {"id": JRC, "file": "rasters/f.tif", "forest_values": [1]}
    tile_server(build, monkeypatch)
    entry = build.build_raster(spec, region, tmp_path, None, refresh=False)
    (tmp_path / "rasters/f.tif").unlink()
    assert build.build_raster(spec, region, tmp_path, entry, refresh=False) == entry      # rebuilt, same pixels
    (tmp_path / "rasters/f.tif").unlink()
    tile_server(build, monkeypatch, forest_from=101)
    with pytest.raises(SystemExit, match="no longer matches MANIFEST.json"):
        build.build_raster(spec, region, tmp_path, entry, refresh=False)
    assert list((tmp_path / "rasters").glob("*.tif")) == []
    assert build.build_raster(spec, region, tmp_path, entry, refresh=True)["pixels_sha256"] != entry["pixels_sha256"]
