"""Everything a dossier or a plot page says about one plot, gathered from the database. Nothing is computed here
that the pipeline did not already record, apart from re-checking the hash chain."""
from __future__ import annotations

import base64
from datetime import UTC, datetime

from sqlalchemy import Connection

from ..config import region_pack, settings
from ..db import store
from ..geo.validate import as_polygon, geodesic_area_ha
from .claims import Fact

IMAGE_TYPES = ("image/png", "image/jpeg")
SYNTHETIC_NOTICE = ("Synthetic sample data: growers, member numbers and land records are generated for demonstration "
                    "and describe no real person or office. Satellite imagery and map layers are real.")
STANDING_LIMITATIONS = (
    "Sentinel-2 pixels are ten metres wide: single trees, small openings and plot edges are not resolved.",
    "Satellite imagery shows canopy, not ownership, land use under shade, or legality of production.",
    "Documents were read from photographs; they were not checked with the office that issued them.",
)


class NotReady(Exception):
    """The plot exists but has not been assessed, so there is nothing to put in a dossier."""


def iso(at: datetime | None) -> str | None:
    return at.astimezone(UTC).isoformat() if at else None


def load(c: Connection, plot_id: str) -> dict | None:
    """The plot and its rows. `evidence` holds only what applies to the boundary as it stands."""
    p = store.plot(c, plot_id)
    if p is None:
        return None
    key = store.geometry_key(p)
    events, evidence = store.plot_events(c, plot_id), store.evidence(c, plot_id)
    # The chain covers the events; each names the hash of the evidence it added, so the stored items are held to it.
    sealed = {(e["payload"].get("evidence_id"), e["payload"].get("payload_sha256")) for e in events}
    untouched = all((e["id"], store.sha256(store.canonical(e["payload"]))) in sealed for e in evidence)
    return {"plot": p, "cohort": store.cohort(c, p["cohort_id"]), "events": events,
            "evidence": [e for e in evidence if e["payload"].get("geometry_key") in (None, key)],
            "facts": store.facts(c, plot_id), "messages": store.messages(c, plot_id),
            "reviews": store.reviews(c, plot_id), "revisions": store.revisions(c, plot_id),
            "chain_verified": store.verify_chain(events) and untouched,
            "chain_head": events[-1]["hash"] if events else None}


def mapped_area_ha(geometry: dict | None) -> float | None:
    if not geometry or geometry.get("type") == "Point":
        return None
    try:
        return round(geodesic_area_ha(as_polygon(geometry)), 4)
    except (ValueError, TypeError, IndexError, KeyError):
        return None


def fact_out(f: dict) -> dict:
    return {"id": f["id"], "value": f["value"], "unit": f["unit"], "source": f["evidence_id"],
            "rendered": Fact(f["id"], f["value"], f["unit"], f["decimals"]).render()}


def _data_uri(c: Connection, blob_id: str | None) -> str | None:
    blob = store.blob(c, blob_id) if blob_id else None
    if not blob or blob["media_type"] not in IMAGE_TYPES:
        return None
    return f"data:{blob['media_type']};base64,{base64.b64encode(bytes(blob['bytes'])).decode()}"


def _nth(items: list, n: int):
    return items[n] if n < len(items) else None


def _narrative_absent(p: dict) -> str:
    decision = p["decision"] or {}
    if why := decision.get("narrative_unavailable"):
        return f"No narrative was written: {why}."
    if not p["ever_flagged"]:
        return "No narrative was written: the plot was not flagged, so there was nothing to adjudicate."
    if p["verdict"] == "NEEDS_EVIDENCE":
        return "No narrative is written while the evidence needed for a decision is still missing."
    return "No narrative has been written for this plot."


def build(plot_id: str) -> dict:
    with store.tx() as c:
        d = load(c, plot_id)
        if d is None:
            raise KeyError(plot_id)
        p, cohort = d["plot"], d["cohort"]
        latest: dict[str, dict] = {e["kind"]: e for e in d["evidence"]}
        if "screening" not in latest:
            raise NotReady("the plot has not been screened on its current boundary")
        decision = p["decision"] or {}

        chips_ev, series_ev = latest.get("s2_chips"), latest.get("s2_timeseries")
        chips, series, change_map = [], [], None
        if chips_ev:
            pay = chips_ev["payload"]
            for n, chip in enumerate(pay.get("chips", [])):
                chips.append(chip | {"image": _data_uri(c, _nth(chips_ev["blob_ids"], n)),
                                     "outline_px": pay.get("outline_px", []), "size_px": pay.get("size_px")})
        canopy = series_ev["payload"] if series_ev else None
        if canopy:
            valid = (canopy.get("change") or {}).get("valid_frac_by_season", {})
            series = [{"season": s, "mean_ndvi": (canopy.get("mean_ndvi") or {}).get(str(s)),
                       "valid_frac": valid.get(str(s))} for s in canopy.get("seasons", [])]
            change_map = _data_uri(c, _nth(series_ev["blob_ids"], 0))

        documents = []
        for doc in decision.get("documents", []):
            item = next((e for e in d["evidence"] if e["id"] == doc.get("evidence_id")), None)
            read = item["payload"] if item else {}
            documents.append(doc | {"image": _data_uri(c, doc.get("blob_id")), "extraction": read.get("extraction"),
                                    "assessment": read.get("assessment"), "reason": read.get("reason")})

        region = region_pack(cohort["region"])
        narrative = p["narrative"]
        limitations = list((narrative or {}).get("limitations", []))
        if canopy and canopy.get("low_pixel_warning"):
            limitations.append("This plot covers very few satellite pixels, so the canopy figures are coarse.")
        if canopy and canopy.get("scenes_failed"):
            limitations.append("Some satellite scenes could not be read and are missing from the series.")
        limitations += STANDING_LIMITATIONS
        synthetic = settings().demo_mode or cohort["is_demo"] or any(x.get("synthetic") for x in documents)
        screening = latest["screening"]["payload"]
        return {
            "generated_at": iso(datetime.now(UTC)),
            "synthetic_notice": SYNTHETIC_NOTICE if synthetic else None,
            "plot": {k: p[k] for k in ("id", "producer_name", "producer_ref", "village", "subdistrict", "district",
                                       "country", "commodity", "declared_area_ha", "geometry", "state", "flags",
                                       "ever_flagged", "revision")} | {"mapped_area_ha": mapped_area_ha(p["geometry"])},
            "cohort": {"id": cohort["id"], "name": cohort["name"], "region": region["name"],
                       "profile": cohort["screening_profile"]},
            "summary": {k: decision.get(k) for k in ("verdict", "rule", "reasons", "actions", "policy_verdict",
                                                     "moved_by_model", "evidence_score", "contradictions", "stopped")},
            "screening": screening,
            "canopy": canopy and {"change": canopy.get("change"), "series": series, "change_map": change_map,
                                  "size_px": canopy.get("size_px"), "contradictions": canopy.get("contradictions", []),
                                  "change_date": latest.get("s2_change_date", {}).get("payload")},
            "chips": chips,
            "documents": documents,
            "narrative": narrative,
            "narrative_absent": None if narrative else _narrative_absent(p),
            "limitations": limitations,
            "challenge": p["challenge"],
            "reviews": [{k: r[k] for k in ("reviewer", "decision", "justification", "verdict_at_review")}
                        | {"created_at": iso(r["created_at"])} for r in d["reviews"]],
            "facts": [fact_out(f) for f in d["facts"]],
            "method": {
                "policy_version": decision.get("policy_version") or cohort["policy_version"],
                "tools": sorted({(e["tool"], e["payload"].get("source") or "") for e in d["evidence"]}),
                "layers": [x for x in (screening.get("forest_layer"), screening.get("loss_layer")) if x],
                "scene_ids": sorted({s for ids in ((canopy or {}).get("scene_ids") or {}).values() for s in ids}
                                    | {chip["scene_id"] for chip in chips if chip.get("scene_id")}),
                "tile": (canopy or {}).get("tile"),
            },
            "chain_head": d["chain_head"],
            "chain_intact": d["chain_verified"],
        }
