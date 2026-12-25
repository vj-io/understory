"""Screening the way a buyer's tool would do it, and what other maps and neighbours say.

Reads the clipped rasters of a region pack from disk; nothing here uses the network. Shares are exact: each map
cell counts by the part of it that lies inside the plot, because a one-hectare farm is only eleven 30 m cells.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import Geod
from rasterio.windows import Window
from rasterio.windows import bounds as window_bounds
from shapely.errors import ShapelyError
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry

from ..db import store
from ..geo.validate import as_polygon, geodesic_area_ha
from ..policy.engine import REBUTTAL_READY
from ..workflow.context import StepContext, Tool, ToolResult, ToolUnavailable
from .sources import project

NEIGHBOUR_M = 500
WORLDCOVER_CLASSES = {10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland", 50: "built-up",
                      60: "bare or sparse vegetation", 70: "snow and ice", 80: "permanent water",
                      90: "herbaceous wetland", 95: "mangroves", 100: "moss and lichen"}
_GEOD = Geod(ellps="WGS84")


# ---------------------------------------------------------------- the plot on a map ----

@dataclass(frozen=True)
class Footprint:
    """The ground a plot covers. A point stands for a circle of the declared area; without one it stays a point."""
    geom: BaseGeometry
    shape: str                    # polygon | circle | point
    area_ha: float | None


def footprint(plot: dict) -> Footprint:
    g, declared = plot["geometry"], plot["declared_area_ha"]
    if g["type"] != "Point":
        geom = as_polygon(g)
        return Footprint(geom, "polygon", geodesic_area_ha(geom))
    lon, lat = g["coordinates"][:2]
    if not declared:
        return Footprint(Point(lon, lat), "point", None)
    n, radius = 128, math.sqrt(declared * 10_000 / math.pi)
    lons, lats, _ = _GEOD.fwd([lon] * n, [lat] * n, np.linspace(0, -360, n, endpoint=False), [radius] * n)
    return Footprint(Polygon(zip(lons, lats, strict=True)), "circle", declared)


def cell_shares(path: Path, geom: BaseGeometry) -> tuple[dict[int, float], float]:
    """Share of the plot per cell value, and the share of the plot that the raster covers.

    Values are weighted by the exact overlap of cell and plot, in the raster's own projection: over one farm its
    scale is constant. A point takes the value of the cell it falls in."""
    with rasterio.open(path) as src:
        shape = project(geom, "EPSG:4326", src.crs)
        left, bottom, right, top = shape.bounds
        t = src.transform
        c0, c1 = math.floor((left - t.c) / t.a), math.floor((right - t.c) / t.a) + 1
        r0, r1 = math.floor((top - t.f) / t.e), math.floor((bottom - t.f) / t.e) + 1
        rows, cols = (i.ravel() for i in np.mgrid[r0:r1, c0:c1])
        inside = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
        values = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), boundless=True, fill_value=0).ravel()
    if geom.geom_type == "Point":
        weights = np.ones(1)
    else:
        shapely.prepare(shape)
        cells = shapely.box(t.c + cols * t.a, t.f + (rows + 1) * t.e, t.c + (cols + 1) * t.a, t.f + rows * t.e)
        weights = shapely.area(shapely.intersection(shape, cells))
    known = weights[inside].sum()
    if not known:
        raise ValueError(f"the plot lies outside {path.name}")
    shares = {int(v): float(weights[inside & (values == v)].sum() / known) for v in np.unique(values[inside])}
    return shares, float(known / weights.sum())


# ---------------------------------------------------------------- region pack ----

@dataclass(frozen=True)
class Layer:
    id: str
    path: Path
    forest_values: tuple[int, ...] = ()


@dataclass(frozen=True)
class Pack:
    forest: list[Layer]           # those present, primary first
    loss: Layer
    stand_in: dict[str, str]      # missing layer id -> the layer used instead


def load_pack(region: dict) -> Pack:
    """The rasters on disk. Raises when a screening result would be missing a whole test, not when a stand-in exists."""
    folder, layers = Path(region["_dir"]), region["screening_layers"]
    how = f"Run: python scripts/build_region_pack.py --region {folder.name}"
    specs = [layers["forest_2020"]["primary"], layers["forest_2020"]["fallback"]]
    forest = [Layer(s["id"], folder / s["file"], tuple(s["forest_values"])) for s in specs]
    present = [f for f in forest if f.path.is_file()]
    if not present:
        raise FileNotFoundError(f"{folder} has no forest layer ({', '.join(f.path.name for f in forest)}). {how}")
    loss = layers["tree_cover_loss"]["primary"]
    if not (folder / loss["file"]).is_file():
        raise FileNotFoundError(f"{folder} has no tree-cover-loss layer ({Path(loss['file']).name}). {how}")
    return Pack(present, Layer(loss["id"], folder / loss["file"]),
                {f.id: present[0].id for f in forest if f not in present})


# ---------------------------------------------------------------- tools ----

def screen(ctx: StepContext, args: dict) -> ToolResult:
    pack, fp, rule = load_pack(ctx.region), footprint(ctx.plot), ctx.policy["screening"]
    profiles = ctx.region["screening_profiles"]
    profile = args.get("profile") or next(iter(profiles))

    frac, notes = {}, []
    for layer in pack.forest:
        shares, covered = cell_shares(layer.path, fp.geom)
        frac[layer.id] = sum(shares.get(v, 0.0) for v in layer.forest_values)
    shares, covered_loss = cell_shares(pack.loss.path, fp.geom)
    if min(covered, covered_loss) < 0.999:
        notes.append("Part of the plot lies outside the mapped region. Shares are of the part inside it.")

    ground_ha = fp.area_ha
    if ground_ha is None:
        notes.append("No declared area for this point: only the map cell that contains it was read.")
        with rasterio.open(pack.loss.path) as src:
            ground_ha = _cell_area_ha(src, fp.geom)
    first = ctx.region["screening_layers"]["tree_cover_loss"]["primary"]["first_year_code"]
    loss = {str(rule["loss_first_year"] + code - first): share * ground_ha
            for code, share in sorted(shares.items()) if code >= first and share > 0}
    loss_ha = sum(loss.values())

    def flags(layer_id: str) -> list[str]:
        # The tiny allowance keeps "at least 10%" true for a share that is 10% up to rounding in the sum.
        forest = ["FOREST_2020_OVERLAP"] if frac[layer_id] >= rule["forest_overlap_min_frac"] - 1e-9 else []
        return forest + (["LOSS_AFTER_CUTOFF"] if loss_ha >= rule["loss_min_ha"] - 1e-9 else [])

    asked = profiles[profile]
    used = pack.stand_in.get(asked, asked)
    payload = {
        "flags": flags(used), "profile": profile, "forest_layer": used, "shape": fp.shape,
        "area_ha": None if fp.area_ha is None else round(fp.area_ha, 4),
        "forest_frac": {k: round(v, 4) for k, v in frac.items()},
        # A profile whose own layer is missing is left out: another map cannot say what it would have flagged.
        "flagged_under": {name: flags(layer_id) for name, layer_id in profiles.items() if layer_id in frac},
        "loss_after_cutoff_ha": round(loss_ha, 4), "loss_ha_by_year": {y: round(v, 4) for y, v in loss.items()},
        "loss_layer": pack.loss.id}
    if used != asked:
        notes.append(f"{asked} is not in the region pack; {used} was used instead.")
    if notes:
        payload["note"] = " ".join(notes)
    facts = [("screen.forest_overlap_pct", frac[used] * 100, "%", 1), ("screen.loss_after_cutoff_ha", loss_ha, "ha"),
             ("screen.forest_layer", used)]
    if fp.area_ha is not None:
        facts.append(("screen.area_ha", fp.area_ha, "ha"))
    return ToolResult("screening", payload, facts, source=f"{used}, {pack.loss.id}",
                      outcome="ok" if used == asked else "fallback")


def _cell_area_ha(src: rasterio.DatasetReader, point: Point) -> float:
    at = project(point, "EPSG:4326", src.crs)
    row, col = src.index(at.x, at.y)
    cell = shapely.box(*window_bounds(Window(col, row, 1, 1), src.transform))
    return geodesic_area_ha(project(cell, src.crs, "EPSG:4326"))


def landcover_context(ctx: StepContext, args: dict) -> ToolResult:
    layer = next((f for f in load_pack(ctx.region).forest if f.id.startswith("esa_worldcover")), None)
    if layer is None:
        raise ToolUnavailable("the region pack has no WorldCover raster")
    shares, _ = cell_shares(layer.path, footprint(ctx.plot).geom)
    named = {WORLDCOVER_CLASSES[v]: round(s, 4) for v, s in sorted(shares.items(), key=lambda i: -i[1])
             if v in WORLDCOVER_CLASSES and s > 0}
    # No land-use map of plantations is in the pack, and the reader is told so.
    return ToolResult("landcover", {"worldcover": named, "mapped_landuse_nearby": None},
                      [("ctx.worldcover_tree_pct", shares.get(10, 0.0) * 100, "%", 1)], source=layer.id)


def neighbour_consistency(ctx: StepContext, args: dict) -> ToolResult:
    """Plots of the same cohort within 500 m, measured boundary to boundary, nearest first."""
    here = footprint(ctx.plot).geom
    local = f"+proj=aeqd +lat_0={here.centroid.y} +lon_0={here.centroid.x} +units=m"
    with store.tx() as c:
        others = [p for p in store.cohort_plots(c, ctx.plot["cohort_id"]) if p["id"] != ctx.id and p["geometry"]]
    mine, found = project(here, "EPSG:4326", local), []
    for p in others:
        try:
            distance = mine.distance(project(footprint(p).geom, "EPSG:4326", local))
        except (ShapelyError, ValueError):      # its boundary is still being repaired
            continue
        if distance <= NEIGHBOUR_M:
            found.append({"plot_id": p["id"], "distance_m": round(distance), "flagged": p["ever_flagged"],
                          "verdict": p["verdict"]})
    found.sort(key=lambda n: (n["distance_m"], n["plot_id"]))
    return ToolResult("neighbours", {"neighbours": found}, [
        ("ctx.neighbours_flagged", sum(n["flagged"] for n in found)),
        ("ctx.neighbours_rebutted", sum(n["verdict"] == REBUTTAL_READY for n in found))], source="this cohort")


TOOLS: list[Tool] = [Tool("screen", "1", screen), Tool("landcover_context", "1", landcover_context),
                     Tool("neighbour_consistency", "1", neighbour_consistency)]
