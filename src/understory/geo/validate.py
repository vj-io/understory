"""Deterministic geometry checks for EUDR plot geolocation.

Input is a GeoJSON geometry dict (RFC 7946: positions are [lon, lat]).
Every check returns Issue objects with stable codes; nothing here calls a model.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from pyproj import Geod
from shapely.geometry import Polygon, box, shape
from shapely.strtree import STRtree
from shapely.validation import explain_validity

from .coords import BBox, inside_bbox

_GEOD = Geod(ellps="WGS84")
EUDR_POLYGON_THRESHOLD_HA = 4.0  # Reg. (EU) 2023/1115 Art. 2(28): polygons above four hectares


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str  # "error" | "warning"
    message: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GeoPolicy:
    area_ratio_min: float = 0.67   # computed / declared
    area_ratio_max: float = 1.50
    min_area_ha: float = 0.01
    max_area_ha: float = 500.0
    min_decimals: int = 6
    check_precision: bool = True


def geodesic_area_ha(geom) -> float:
    area_m2, _ = _GEOD.geometry_area_perimeter(geom)
    return abs(area_m2) / 10_000.0


def _rings(geometry: dict) -> list[list[list[float]]]:
    t = geometry["type"]
    if t == "Polygon":
        return list(geometry["coordinates"])
    if t == "MultiPolygon":
        return [ring for poly in geometry["coordinates"] for ring in poly]
    return []


def _positions(geometry: dict) -> list[list[float]]:
    if geometry["type"] == "Point":
        return [geometry["coordinates"]]
    return [p for ring in _rings(geometry) for p in ring]


def _decimals(x: float) -> int:
    s = repr(float(x))
    if "e" in s or "E" in s:
        return 0
    return len(s.split(".")[1]) if "." in s and s.split(".")[1] != "0" else 0


def as_polygon(geometry: dict):
    """Shapely geometry with rings closed for analysis (source data is not modified)."""
    if geometry["type"] == "Polygon":
        rings = [r if r[0] == r[-1] else r + [r[0]] for r in geometry["coordinates"]]
        return Polygon(rings[0], rings[1:])
    return shape(geometry)


def validate_geometry(
    geometry: dict,
    *,
    declared_area_ha: float | None = None,
    region_bbox: BBox | None = None,
    policy: GeoPolicy | None = None,
    source_decimals: int | None = None,
) -> list[Issue]:
    """`source_decimals` is the decimal-digit count Intake read from the original text
    (coords.ParsedCoordinate.decimals). Pass it whenever the source was text: a float
    cannot tell 12.420000 from 12.42.
    """
    policy = policy or GeoPolicy()
    issues: list[Issue] = []
    gtype = geometry.get("type")
    if gtype not in ("Point", "Polygon", "MultiPolygon"):
        return [Issue("GEOM_TYPE_UNSUPPORTED", "error", f"geometry type {gtype!r} is not accepted")]

    positions = _positions(geometry)
    if not positions:
        return [Issue("GEOM_EMPTY", "error", "geometry has no coordinates")]

    # 1. Coordinate ranges. A latitude beyond 90 that would be a valid longitude signals swapped axes.
    bad = [p for p in positions if not (-180.0 <= p[0] <= 180.0 and -90.0 <= p[1] <= 90.0)]
    if bad:
        swap_fixes = all(-180.0 <= p[1] <= 180.0 and -90.0 <= p[0] <= 90.0 for p in positions)
        return [Issue("COORD_OUT_OF_RANGE", "error", "coordinate outside valid latitude/longitude range",
                      {"swap_would_fix": swap_fixes, "count": len(bad)})]

    # 2. Region plausibility (centre of the positions).
    if region_bbox is not None:
        lon_c = sum(p[0] for p in positions) / len(positions)
        lat_c = sum(p[1] for p in positions) / len(positions)
        if not inside_bbox(lat_c, lon_c, region_bbox):
            if inside_bbox(lon_c, lat_c, region_bbox):
                return [Issue("AXES_SWAPPED_SUSPECTED", "error",
                              "plot lies inside the region only when latitude and longitude are exchanged")]
            return [Issue("OUTSIDE_REGION", "error", "plot lies outside the declared production region",
                          {"centre": [lon_c, lat_c]})]

    # 3. Ring structure on the raw coordinates (shapely would silently close rings).
    structural_error = False
    for i, ring in enumerate(_rings(geometry)):
        closed = len(ring) >= 2 and ring[0] == ring[-1]
        if not closed:
            issues.append(Issue("RING_NOT_CLOSED", "error", "first and last positions differ", {"ring": i}))
        distinct = len(ring) - 1 if closed else len(ring)
        if distinct < 3:
            issues.append(Issue("TOO_FEW_VERTICES", "error", "a ring needs at least three distinct positions",
                                {"ring": i}))
            structural_error = True
        if any(ring[j] == ring[j + 1] for j in range(len(ring) - 1)):
            issues.append(Issue("DUPLICATE_VERTICES", "warning", "consecutive duplicate positions", {"ring": i}))

    # 4. Precision of the source numbers. Never "fixed" by padding zeros: that would invent accuracy.
    if policy.check_precision:
        d = source_decimals
        if d is None:
            # Most precise number in the plot: a trailing zero on one value is not low precision.
            d = max(max(_decimals(p[0]), _decimals(p[1])) for p in positions)
        if d < policy.min_decimals:
            issues.append(Issue("PRECISION_BELOW_6DP", "error",
                                f"coordinates carry {d} decimal digits; EUDR geolocation requires at least six",
                                {"decimals": d}))

    # 5. Point rules.
    if gtype == "Point":
        if declared_area_ha is None:
            issues.append(Issue("DECLARED_AREA_MISSING", "warning",
                                "a point plot needs a declared area for screening and export"))
        elif declared_area_ha > EUDR_POLYGON_THRESHOLD_HA:
            issues.append(Issue("POINT_FOR_PLOT_OVER_4HA", "error",
                                "plots above four hectares must be described by a polygon",
                                {"declared_area_ha": declared_area_ha}))
        return issues

    if structural_error:
        return issues

    # 6. Topology.
    geom = as_polygon(geometry)
    if not geom.is_valid:
        issues.append(Issue("SELF_INTERSECTION", "error", explain_validity(geom)))
        return issues

    # 7. Winding order (RFC 7946: exterior rings counter-clockwise).
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    if any(not p.exterior.is_ccw for p in polys):
        issues.append(Issue("WINDING_ORDER", "warning",
                            "exterior ring is clockwise; RFC 7946 expects counter-clockwise"))

    # 8. Area plausibility and agreement with the declared area.
    area = geodesic_area_ha(geom)
    # Screening and imagery cost grows with the box around the plot, so a long sliver is as bad as a huge square.
    too_big = area > policy.max_area_ha or geodesic_area_ha(box(*geom.bounds)) > 2 * policy.max_area_ha
    if too_big or area < policy.min_area_ha:
        issues.append(Issue("AREA_IMPLAUSIBLE", "error" if too_big else "warning",
                            f"computed area {area:.3f} ha, or the box around it, is outside the expected range",
                            {"computed_area_ha": area}))
    if declared_area_ha:
        ratio = area / declared_area_ha
        if not policy.area_ratio_min <= ratio <= policy.area_ratio_max:
            issues.append(Issue("AREA_MISMATCH", "error",
                                f"polygon area {area:.2f} ha vs declared {declared_area_ha:.2f} ha",
                                {"computed_area_ha": area, "declared_area_ha": declared_area_ha, "ratio": ratio}))
    return issues


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)


def find_overlaps(plots: list[tuple[str, Any]], *, min_frac: float = 0.05, duplicate_iou: float = 0.90) -> list[Issue]:
    """Pairwise overlap between polygon plots. `plots` is [(plot_id, shapely geometry)]."""
    geoms = [g for _, g in plots]
    tree = STRtree(geoms)
    issues: list[Issue] = []
    for i, g in enumerate(geoms):
        if g.geom_type == "Point" or not g.is_valid:
            continue
        for j in tree.query(g):
            j = int(j)
            if j <= i:
                continue
            h = geoms[j]
            if h.geom_type == "Point" or not h.is_valid:
                continue
            inter = g.intersection(h).area
            if inter == 0.0:
                continue
            iou = inter / g.union(h).area
            frac = inter / min(g.area, h.area)
            pair = {"plots": [plots[i][0], plots[j][0]], "iou": iou, "overlap_frac_of_smaller": frac}
            if iou >= duplicate_iou:
                issues.append(Issue("DUPLICATE_OF", "error", "two submissions describe the same land", pair))
            elif frac >= min_frac:
                issues.append(Issue("OVERLAPS_OTHER_PLOT", "warning", "plots overlap", pair))
    return issues
