"""Evaluation suite E1: mutation testing for geolocation data.

We know the ground truth because we plant the defect. Start from valid synthetic
plots, apply one named corruption, and measure (a) whether the validators raise
the expected issue code, (b) whether auto-repair restores the original parcel,
and (c) how often clean plots raise a false alarm.
"""
from __future__ import annotations

import copy
import math
import random
from collections.abc import Callable
from dataclasses import dataclass

from shapely.geometry import shape
from shapely.geometry.polygon import orient

from ..geo.coords import BBox
from ..geo.repair import auto_repair, swap_axes
from ..geo.validate import as_polygon, geodesic_area_ha, validate_geometry

KODAGU_BBOX: BBox = (75.35, 12.00, 76.20, 12.85)


@dataclass
class Sample:
    plot_id: str
    geometry: dict
    declared_area_ha: float


@dataclass
class Mutant:
    operator: str
    sample: Sample
    expected: str            # issue code the validators must raise
    repairable: bool         # auto_repair is expected to restore the parcel


def synthetic_plot(rng: random.Random, plot_id: str, bbox: BBox = KODAGU_BBOX) -> Sample:
    """A simple (non self-intersecting) polygon of roughly 0.3-12 ha inside the region."""
    min_lon, min_lat, max_lon, max_lat = bbox
    lat0 = rng.uniform(min_lat + 0.05, max_lat - 0.05)
    lon0 = rng.uniform(min_lon + 0.05, max_lon - 0.05)
    target_ha = math.exp(rng.uniform(math.log(0.3), math.log(12.0)))
    radius_m = math.sqrt(target_ha * 10_000.0 / math.pi)
    convex = rng.random() < 0.5            # half the parcels are convex, half have re-entrant boundaries
    n = rng.randint(5, 9) if convex else rng.randint(8, 12)
    start = rng.uniform(0, 2 * math.pi)
    ring = []
    for k in range(n):
        ang = start + 2 * math.pi * k / n + rng.uniform(-0.15, 0.15)
        r = radius_m if convex else radius_m * rng.uniform(0.55, 1.25)
        dlat = r * math.sin(ang) / 111_320.0
        dlon = r * math.cos(ang) / (111_320.0 * math.cos(math.radians(lat0)))
        ring.append([round(lon0 + dlon, 6), round(lat0 + dlat, 6)])
    ring.append(ring[0])
    geom = {"type": "Polygon", "coordinates": [ring]}
    poly = orient(shape(geom), sign=1.0)
    geom = {"type": "Polygon", "coordinates": [[list(c) for c in poly.exterior.coords]]}
    declared = geodesic_area_ha(poly) * rng.uniform(0.92, 1.08)
    return Sample(plot_id, geom, round(declared, 3))


def _ring(s: Sample) -> list[list[float]]:
    return s.geometry["coordinates"][0]


def m_swap_axes(s: Sample, rng) -> Mutant:
    return Mutant("swap_axes", Sample(s.plot_id, swap_axes(s.geometry), s.declared_area_ha),
                  "AXES_SWAPPED_SUSPECTED", True)


def m_unclose_ring(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    g["coordinates"][0] = g["coordinates"][0][:-1]
    return Mutant("unclose_ring", Sample(s.plot_id, g, s.declared_area_ha), "RING_NOT_CLOSED", True)


def m_duplicate_vertex(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    ring = g["coordinates"][0]
    k = rng.randrange(1, len(ring) - 1)
    ring.insert(k, list(ring[k]))
    return Mutant("duplicate_vertex", Sample(s.plot_id, g, s.declared_area_ha), "DUPLICATE_VERTICES", True)


def m_reverse_winding(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    g["coordinates"][0] = list(reversed(g["coordinates"][0]))
    return Mutant("reverse_winding", Sample(s.plot_id, g, s.declared_area_ha), "WINDING_ORDER", True)


def m_bowtie(s: Sample, rng) -> Mutant | None:
    """Exchange two neighbouring corners, as happens when a boundary walk is logged out of order."""
    base = _ring(s)[:-1]
    order = list(range(len(base)))
    rng.shuffle(order)
    for k in order:
        pts = [list(p) for p in base]
        j = (k + 1) % len(pts)
        pts[k], pts[j] = pts[j], pts[k]
        g = {"type": "Polygon", "coordinates": [pts + [pts[0]]]}
        if not as_polygon(g).is_valid:
            original = as_polygon(s.geometry)
            hull_ok = original.convex_hull.equals(original)   # corner order is recoverable only for convex parcels
            return Mutant("bowtie", Sample(s.plot_id, g, s.declared_area_ha), "SELF_INTERSECTION", hull_ok)
    return None


def m_reduce_precision(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    g["coordinates"][0] = [[round(x, 3), round(y, 3)] for x, y in g["coordinates"][0]]
    return Mutant("reduce_precision", Sample(s.plot_id, g, s.declared_area_ha), "PRECISION_BELOW_6DP", False)


def m_point_for_large_plot(s: Sample, rng) -> Mutant | None:
    if s.declared_area_ha <= 4.0:
        return None
    c = as_polygon(s.geometry).centroid
    g = {"type": "Point", "coordinates": [round(c.x, 6), round(c.y, 6)]}
    return Mutant("point_for_large_plot", Sample(s.plot_id, g, s.declared_area_ha), "POINT_FOR_PLOT_OVER_4HA", False)


def m_inflate_declared_area(s: Sample, rng) -> Mutant:
    inflated = Sample(s.plot_id, copy.deepcopy(s.geometry), round(s.declared_area_ha * 3, 3))
    return Mutant("inflate_declared_area", inflated, "AREA_MISMATCH", False)


def m_shift_outside_region(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    g["coordinates"][0] = [[round(x + 5.0, 6), y] for x, y in g["coordinates"][0]]
    return Mutant("shift_outside_region", Sample(s.plot_id, g, s.declared_area_ha), "OUTSIDE_REGION", False)


def m_hemisphere_flip(s: Sample, rng) -> Mutant:
    g = copy.deepcopy(s.geometry)
    g["coordinates"][0] = [[x, -y] for x, y in g["coordinates"][0]]
    return Mutant("hemisphere_flip", Sample(s.plot_id, g, s.declared_area_ha), "OUTSIDE_REGION", False)


OPERATORS: tuple[Callable, ...] = (
    m_swap_axes, m_unclose_ring, m_duplicate_vertex, m_reverse_winding, m_bowtie, m_reduce_precision,
    m_point_for_large_plot, m_inflate_declared_area, m_shift_outside_region, m_hemisphere_flip,
)


def iou(a: dict, b: dict) -> float:
    ga, gb = as_polygon(a), as_polygon(b)
    if not ga.is_valid or not gb.is_valid:
        return 0.0
    union = ga.union(gb).area
    return ga.intersection(gb).area / union if union else 0.0


def run(n_plots: int = 200, seed: int = 20261225, bbox: BBox = KODAGU_BBOX) -> dict:
    rng = random.Random(seed)
    samples = [synthetic_plot(rng, f"P{i:04d}", bbox) for i in range(n_plots)]
    kw = {"region_bbox": bbox}

    false_alarms = sum(
        1 for s in samples
        if any(i.severity == "error" for i in validate_geometry(s.geometry, declared_area_ha=s.declared_area_ha, **kw))
    )
    per_op: dict[str, dict] = {}
    for op in OPERATORS:
        made = detected = repair_expected = repaired = lossy = silent_wrong = 0
        for s in samples:
            mutant = op(s, rng)
            if mutant is None:
                continue
            made += 1
            m = mutant.sample
            codes = {i.code for i in validate_geometry(m.geometry, declared_area_ha=m.declared_area_ha, **kw)}
            detected += mutant.expected in codes
            res = auto_repair(m.geometry, declared_area_ha=m.declared_area_ha, **kw)
            exact = res.ok and not res.lossy and iou(res.geometry, s.geometry) >= 0.99
            lossy += res.lossy
            # The failure that matters: a repair that reports success but changed the parcel.
            silent_wrong += bool(res.ops) and res.ok and not res.lossy and not exact
            if mutant.repairable:
                repair_expected += 1
                repaired += exact
        per_op[op.__name__[2:]] = {
            "mutants": made, "detected": detected,
            "detection_rate": round(detected / made, 4) if made else None,
            "repair_expected": repair_expected, "repaired_exactly": repaired,
            "repair_rate": round(repaired / repair_expected, 4) if repair_expected else None,
            "flagged_lossy_for_confirmation": lossy, "silent_wrong_repairs": silent_wrong,
        }
    return {
        "suite": "E1-geo-mutation", "seed": seed, "clean_plots": n_plots,
        "clean_false_alarms": false_alarms,
        "clean_false_alarm_rate": round(false_alarms / n_plots, 4),
        "operators": per_op,
    }
