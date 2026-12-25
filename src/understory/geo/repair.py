"""Verified geometry repairs.

Each operation is small and reversible in the audit log. `auto_repair` applies an
operation only when a validator issue calls for it, then re-validates; a repair
that does not clear its issue is never kept. Problems with no safe mechanical
fix (area mismatch, plot outside the region, a point for a plot above four
hectares) are left for the farmer or surveyor.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import make_valid
from shapely.geometry import MultiPoint, mapping
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree

from .coords import BBox
from .validate import GeoPolicy, Issue, as_polygon, has_errors, validate_geometry


@dataclass
class RepairResult:
    geometry: dict
    ops: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    lossy: bool = False

    @property
    def ok(self) -> bool:
        return not has_errors(self.issues)


def _map_positions(geometry: dict, fn) -> dict:
    g = copy.deepcopy(geometry)
    if g["type"] == "Point":
        g["coordinates"] = fn(g["coordinates"])
    elif g["type"] == "Polygon":
        g["coordinates"] = [[fn(p) for p in ring] for ring in g["coordinates"]]
    else:
        g["coordinates"] = [[[fn(p) for p in ring] for ring in poly] for poly in g["coordinates"]]
    return g


def swap_axes(geometry: dict) -> dict:
    return _map_positions(geometry, lambda p: [p[1], p[0], *p[2:]])


def round6(geometry: dict) -> dict:
    return _map_positions(geometry, lambda p: [round(p[0], 6), round(p[1], 6)])


def _map_rings(geometry: dict, fn) -> dict:
    g = copy.deepcopy(geometry)
    if g["type"] == "Polygon":
        g["coordinates"] = [fn(r) for r in g["coordinates"]]
    elif g["type"] == "MultiPolygon":
        g["coordinates"] = [[fn(r) for r in poly] for poly in g["coordinates"]]
    return g


def close_rings(geometry: dict) -> dict:
    return _map_rings(geometry, lambda r: r if r[0] == r[-1] else r + [r[0]])


def dedupe_vertices(geometry: dict) -> dict:
    def fn(ring):
        out = [ring[0]]
        for p in ring[1:]:
            if p != out[-1]:
                out.append(p)
        return out
    return _map_rings(geometry, fn)


def fix_winding(geometry: dict) -> dict:
    geom = as_polygon(geometry)
    if geom.geom_type == "Polygon":
        return _plain(mapping(orient(geom, sign=1.0)))
    return _plain(mapping(type(geom)([orient(p, sign=1.0) for p in geom.geoms])))


MAX_CROSSINGS = 50                   # a walked boundary crosses itself once or twice; make_valid slows down steeply


def _crossings(pts: list) -> int:
    """How often the sides of a ring meet, apart from each side with itself and its two neighbours."""
    a = np.asarray(pts, dtype=float)[:, :2]
    sides = shapely.linestrings(np.stack([a, np.roll(a, -1, axis=0)], axis=1))
    return max(0, STRtree(sides).query(sides, predicate="intersects").shape[1] - 3 * len(sides)) // 2


def untangle(geometry: dict) -> tuple[dict, bool]:
    """Fix a self-intersecting single polygon. Returns (geometry, lossy).

    If every vertex sits on the convex hull the surveyor recorded the corners in
    the wrong order, and the hull is the intended parcel (lossless). Otherwise
    fall back to make_valid and keep the largest part, flagged as lossy so the
    boundary is confirmed with the farmer.
    """
    if geometry["type"] != "Polygon":
        return geometry, False
    ring = geometry["coordinates"][0]
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    hull = MultiPoint(pts).convex_hull
    if hull.geom_type == "Polygon" and len(hull.exterior.coords) - 1 == len({tuple(p) for p in pts}):
        return _plain(mapping(orient(hull, sign=1.0))), False
    if _crossings(pts) > MAX_CROSSINGS:                  # a scribble, not a boundary: the grower walks it again
        return geometry, False
    fixed = make_valid(as_polygon(geometry))
    parts = [g for g in getattr(fixed, "geoms", [fixed]) if g.geom_type == "Polygon"]
    if not parts:
        return geometry, False
    return _plain(mapping(orient(max(parts, key=lambda g: g.area), sign=1.0))), True


def _plain(m: dict) -> dict:
    """shapely.mapping returns tuples; GeoJSON wants lists."""
    def conv(x):
        return [conv(i) for i in x] if isinstance(x, (list, tuple)) else x
    return {"type": m["type"], "coordinates": conv(m["coordinates"])}


_ORDER = ("COORD_OUT_OF_RANGE", "AXES_SWAPPED_SUSPECTED", "RING_NOT_CLOSED", "DUPLICATE_VERTICES",
          "SELF_INTERSECTION", "WINDING_ORDER")


def auto_repair(
    geometry: dict,
    *,
    declared_area_ha: float | None = None,
    region_bbox: BBox | None = None,
    policy: GeoPolicy | None = None,
    max_rounds: int = 6,
) -> RepairResult:
    kwargs = {"declared_area_ha": declared_area_ha, "region_bbox": region_bbox, "policy": policy or GeoPolicy()}
    result = RepairResult(geometry=copy.deepcopy(geometry), issues=validate_geometry(geometry, **kwargs))
    for _ in range(max_rounds):
        target = next((i for code in _ORDER for i in result.issues if i.code == code), None)
        if target is None:
            break
        lossy = False
        if target.code == "COORD_OUT_OF_RANGE":
            if not target.data.get("swap_would_fix"):
                break
            candidate, op = swap_axes(result.geometry), "swap_axes"
        elif target.code == "AXES_SWAPPED_SUSPECTED":
            candidate, op = swap_axes(result.geometry), "swap_axes"
        elif target.code == "RING_NOT_CLOSED":
            candidate, op = close_rings(result.geometry), "close_rings"
        elif target.code == "DUPLICATE_VERTICES":
            candidate, op = dedupe_vertices(result.geometry), "dedupe_vertices"
        elif target.code == "SELF_INTERSECTION":
            candidate, lossy = untangle(result.geometry)
            op = "untangle_lossy" if lossy else "untangle_convex"
        else:
            candidate, op = fix_winding(result.geometry), "fix_winding"
        new_issues = validate_geometry(candidate, **kwargs)
        if any(i.code == target.code for i in new_issues):
            break  # the repair did not clear its issue: keep the original and stop
        result.geometry, result.issues = candidate, new_issues
        result.ops.append(op)
        result.lossy = result.lossy or lossy
    if result.lossy:
        result.issues.append(Issue("REPAIR_LOSSY", "warning",
                                   "boundary was reconstructed and must be confirmed with the farmer"))
    return result
