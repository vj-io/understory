"""Export plots as the GeoJSON FeatureCollection the EUDR Information System imports.

Property names and the six-decimal rule follow the Commission's "EUDR GeoJSON
File Description" (v1.5, May 2025; online edition updated May 2026). Re-read the
current edition before the first real upload: the specification is revised.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..geo.repair import round6
from ..geo.validate import EUDR_POLYGON_THRESHOLD_HA


@dataclass(frozen=True)
class ExportPlot:
    plot_id: str
    geometry: dict              # validated GeoJSON Point or Polygon, [lon, lat]
    producer_name: str
    producer_country: str       # ISO 3166-1 alpha-2, e.g. "IN"
    production_place: str
    area_ha: float | None       # declared area; required for points


class ExportError(ValueError):
    pass


def build_feature_collection(plots: list[ExportPlot]) -> dict:
    features = []
    for p in plots:
        gtype = p.geometry["type"]
        if gtype not in ("Point", "Polygon"):
            raise ExportError(f"{p.plot_id}: only Point and Polygon are exported (got {gtype})")
        if len(p.producer_country) != 2 or not p.producer_country.isalpha():
            raise ExportError(f"{p.plot_id}: ProducerCountry must be an ISO 3166-1 alpha-2 code")
        props = {
            "ProducerName": p.producer_name,
            "ProducerCountry": p.producer_country.upper(),
            "ProductionPlace": p.production_place,
        }
        if gtype == "Point":
            if p.area_ha is None:
                raise ExportError(f"{p.plot_id}: a point needs an Area in hectares")
            if p.area_ha > EUDR_POLYGON_THRESHOLD_HA:
                raise ExportError(f"{p.plot_id}: plots above four hectares must be polygons")
            props["Area"] = round(p.area_ha, 4)
        features.append({"type": "Feature", "properties": props, "geometry": round6(p.geometry)})
    return {"type": "FeatureCollection", "features": features}


def check_feature_collection(fc: dict) -> list[str]:
    """Conformance problems in an export, as human-readable strings (empty list = clean)."""
    problems: list[str] = []
    if fc.get("type") != "FeatureCollection":
        return ["root is not a FeatureCollection"]
    for n, f in enumerate(fc.get("features", [])):
        g, props = f.get("geometry", {}), f.get("properties", {})
        where = f"feature {n}"
        for key in ("ProducerName", "ProducerCountry", "ProductionPlace"):
            if not props.get(key):
                problems.append(f"{where}: missing {key}")
        if g.get("type") == "Point":
            if "Area" not in props:
                problems.append(f"{where}: point without Area")
            positions = [g["coordinates"]]
        elif g.get("type") == "Polygon":
            ring = g["coordinates"][0]
            if ring[0] != ring[-1]:
                problems.append(f"{where}: ring not closed")
            positions = ring
        else:
            problems.append(f"{where}: unsupported geometry {g.get('type')}")
            continue
        for lon, lat in positions:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                problems.append(f"{where}: position out of range")
                break
            if round(lon, 6) != lon or round(lat, 6) != lat:
                problems.append(f"{where}: more than six decimals")
                break
    return problems
