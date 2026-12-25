import math

import pytest

from understory.eudr.geojson import ExportError, ExportPlot, build_feature_collection, check_feature_collection
from understory.geo.coords import CoordinateError, looks_swapped, parse_coordinate_pair
from understory.geo.repair import auto_repair, swap_axes
from understory.geo.units import ACRE_HA, AmbiguousUnit, parse_acre_gunta, to_hectares
from understory.geo.validate import as_polygon, find_overlaps, geodesic_area_ha, validate_geometry

KODAGU = (75.35, 12.00, 76.20, 12.85)


def square(lon=75.74, lat=12.42, side_m=150.0):
    dlat = side_m / 111_320.0
    dlon = side_m / (111_320.0 * math.cos(math.radians(lat)))
    ring = [[lon, lat], [lon + dlon, lat], [lon + dlon, lat + dlat], [lon, lat + dlat], [lon, lat]]
    return {"type": "Polygon", "coordinates": [[[round(x, 6), round(y, 6)] for x, y in ring]]}


def codes(issues):
    return {i.code for i in issues}


# ---- coordinates ---------------------------------------------------------

@pytest.mark.parametrize("text", [
    "12.420800, 75.739700",
    "12.420800 75.739700",
    "12,420800; 75,739700",
    "12°25'14.88\"N 75°44'22.92\"E",
    "N 12 25.248 E 75 44.382",
    "75°44'22.92\"E, 12°25'14.88\"N",
    "Lat: 12°25′14.88″ N, Long: 75°44′22.92″ E",
    "12-25-14.88 N 75-44-22.92 E",
    "12 25 14.88 North 75 44 22.92 East",
])
def test_parse_formats_agree(text):
    c = parse_coordinate_pair(text)
    assert c.lat == pytest.approx(12.4208, abs=1e-5)
    assert c.lon == pytest.approx(75.7397, abs=1e-5)


def test_parse_southern_and_western_hemispheres():
    c = parse_coordinate_pair("15°46'48.45\"S 47°55'45.35\"W")
    assert c.lat == pytest.approx(-15.780125, abs=1e-6)
    assert c.lon == pytest.approx(-47.929264, abs=1e-6)


def test_decimal_pair_with_impossible_latitude_is_swapped():
    c = parse_coordinate_pair("175.5, 12.4")
    assert (c.lat, c.lon) == (12.4, 175.5)
    assert c.notes


def test_decimals_are_counted():
    assert parse_coordinate_pair("12.42, 75.739700").decimals == 2


@pytest.mark.parametrize("text", ["", "abc", "12.4", "12°75'00\"N 75°00'00\"E", "12 N 13 N", "95.0, 200.0"])
def test_parse_rejects_garbage(text):
    with pytest.raises(CoordinateError):
        parse_coordinate_pair(text)


def test_looks_swapped():
    assert looks_swapped(75.74, 12.42, KODAGU)
    assert not looks_swapped(12.42, 75.74, KODAGU)
    assert not looks_swapped(40.0, 3.0, KODAGU)


# ---- units ----------------------------------------------------------------

def test_units():
    assert to_hectares(1, "acre") == pytest.approx(ACRE_HA)
    assert to_hectares(40, "guntas") == pytest.approx(ACRE_HA)
    assert to_hectares(100, "cents") == pytest.approx(ACRE_HA)
    assert to_hectares(2, "ಎಕರೆ") == pytest.approx(2 * ACRE_HA)
    assert parse_acre_gunta("2-20") == pytest.approx(2.5 * ACRE_HA)
    assert parse_acre_gunta("1-00-08") == pytest.approx((1 + 0.5 / 40) * ACRE_HA)
    with pytest.raises(AmbiguousUnit):
        to_hectares(1, "bigha")
    with pytest.raises(ValueError):
        parse_acre_gunta("2-45")


# ---- validation -----------------------------------------------------------

def test_valid_square_is_clean():
    g = square()
    area = geodesic_area_ha(as_polygon(g))
    assert area == pytest.approx(2.25, rel=0.02)
    assert validate_geometry(g, declared_area_ha=2.25, region_bbox=KODAGU) == []


def test_swapped_axes_detected_and_repaired():
    g = swap_axes(square())
    assert codes(validate_geometry(g, region_bbox=KODAGU)) == {"AXES_SWAPPED_SUSPECTED"}
    res = auto_repair(g, declared_area_ha=2.25, region_bbox=KODAGU)
    assert res.ok and res.ops[0] == "swap_axes"
    assert res.geometry == square() or as_polygon(res.geometry).equals(as_polygon(square()))


def test_out_of_range_latitude_reports_swap_hint():
    g = {"type": "Point", "coordinates": [12.42, 175.74]}
    issues = validate_geometry(g, declared_area_ha=1.0)
    assert codes(issues) == {"COORD_OUT_OF_RANGE"} and issues[0].data["swap_would_fix"]


def test_unclosed_ring_detected_and_repaired():
    g = square()
    g["coordinates"][0] = g["coordinates"][0][:-1]
    assert "RING_NOT_CLOSED" in codes(validate_geometry(g, region_bbox=KODAGU))
    res = auto_repair(g, declared_area_ha=2.25, region_bbox=KODAGU)
    assert res.ok and "close_rings" in res.ops


def test_bowtie_detected_and_untangled_without_loss():
    g = square()
    r = g["coordinates"][0]
    r[1], r[2] = r[2], r[1]
    assert "SELF_INTERSECTION" in codes(validate_geometry(g, region_bbox=KODAGU))
    res = auto_repair(g, declared_area_ha=2.25, region_bbox=KODAGU)
    assert res.ok and not res.lossy and "untangle_convex" in res.ops
    assert as_polygon(res.geometry).equals(as_polygon(square()))


def test_clockwise_ring_warns_and_is_fixed():
    g = square()
    g["coordinates"][0].reverse()
    assert codes(validate_geometry(g, declared_area_ha=2.25, region_bbox=KODAGU)) == {"WINDING_ORDER"}
    res = auto_repair(g, declared_area_ha=2.25, region_bbox=KODAGU)
    assert res.issues == [] and res.ops == ["fix_winding"]


def test_point_rules():
    p = {"type": "Point", "coordinates": [75.739700, 12.420801]}
    assert validate_geometry(p, declared_area_ha=1.2, region_bbox=KODAGU) == []
    assert "POINT_FOR_PLOT_OVER_4HA" in codes(validate_geometry(p, declared_area_ha=4.5, region_bbox=KODAGU))
    assert "DECLARED_AREA_MISSING" in codes(validate_geometry(p, region_bbox=KODAGU))


def test_area_mismatch_is_not_auto_repaired():
    res = auto_repair(square(), declared_area_ha=9.0, region_bbox=KODAGU)
    assert not res.ok and codes(res.issues) == {"AREA_MISMATCH"} and res.ops == []


def test_outside_region_and_low_precision():
    g = square(lon=80.74)
    assert codes(validate_geometry(g, region_bbox=KODAGU)) == {"OUTSIDE_REGION"}
    low = {"type": "Point", "coordinates": [75.74, 12.42]}
    assert "PRECISION_BELOW_6DP" in codes(validate_geometry(low, declared_area_ha=1.0, region_bbox=KODAGU))
    # Intake knows the text said 75.740000, 12.420000: six decimals, no issue.
    assert validate_geometry(low, declared_area_ha=1.0, region_bbox=KODAGU, source_decimals=6) == []
    # Low precision is never auto-repaired (padding zeros would invent accuracy).
    res = auto_repair(low, declared_area_ha=1.0, region_bbox=KODAGU)
    assert not res.ok and res.ops == [] and res.geometry == low


def test_overlap_and_duplicate_detection():
    a, b = as_polygon(square()), as_polygon(square(lon=75.7401))
    far = as_polygon(square(lon=75.80))
    issues = find_overlaps([("A", a), ("A2", a), ("B", b), ("C", far)])
    kinds = {(i.code, tuple(i.data["plots"])) for i in issues}
    assert ("DUPLICATE_OF", ("A", "A2")) in kinds
    assert any(c == "OVERLAPS_OTHER_PLOT" and "B" in p for c, p in kinds)
    assert not any("C" in p for _, p in kinds)


# ---- export ---------------------------------------------------------------

def test_export_round_trip():
    plots = [
        ExportPlot("p1", square(), "Synthetic Grower 01", "IN", "Madikeri taluk", 2.25),
        ExportPlot("p2", {"type": "Point", "coordinates": [75.7397001234, 12.4208009876]},
                   "Synthetic Grower 02", "in", "Virajpet taluk", 1.4),
    ]
    fc = build_feature_collection(plots)
    assert check_feature_collection(fc) == []
    assert fc["features"][1]["geometry"]["coordinates"] == [75.7397, 12.420801]
    assert fc["features"][1]["properties"] == {
        "ProducerName": "Synthetic Grower 02", "ProducerCountry": "IN",
        "ProductionPlace": "Virajpet taluk", "Area": 1.4,
    }
    assert "Area" not in fc["features"][0]["properties"]


def test_export_refuses_point_over_four_hectares():
    with pytest.raises(ExportError):
        build_feature_collection([ExportPlot("p", {"type": "Point", "coordinates": [75.7, 12.4]}, "x", "IN", "y", 5.0)])
