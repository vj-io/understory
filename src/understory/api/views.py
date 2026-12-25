"""Database rows to the shapes in docs/openapi.yaml."""
from __future__ import annotations

from sqlalchemy import Connection

from ..config import region_pack
from ..db import store
from ..dossier.build import fact_out, iso, load, mapped_area_ha

EVENT_KEYS = ("plot_id", "seq", "type", "actor", "from_state", "to_state", "payload", "prev_hash", "hash")


def event(e: dict) -> dict:
    return {k: e[k] for k in EVENT_KEYS} | {"created_at": iso(e["created_at"])}


def cohort(c: Connection, row: dict) -> dict:
    return {"id": row["id"], "name": row["name"], "region": row["region"], "commodity": row["commodity"],
            "is_demo": row["is_demo"], "profile": row["screening_profile"], "policy_version": row["policy_version"],
            "recorded_at": iso(row["recorded_at"]), "created_at": iso(row["created_at"])} \
        | store.cohort_counts(c, row["id"])


def card(p: dict) -> dict:
    return {"id": p["id"], "producer_name": p["producer_name"], "village": p["village"],
            "declared_area_ha": p["declared_area_ha"], "state": p["state"], "flags": list(p["flags"]),
            "verdict": p["verdict"], "rule": (p["decision"] or {}).get("rule"), "updated_at": iso(p["updated_at"]),
            "ever_flagged": p["ever_flagged"]}


def blob_urls(ids: list[str]) -> list[str]:
    return [f"/api/blobs/{b}" for b in ids]


def plot_detail(c: Connection, plot_id: str) -> dict | None:
    d = load(c, plot_id)
    if d is None:
        return None
    p, row = d["plot"], d["cohort"]
    rule = (p["decision"] or {}).get("rule")
    known = store.precedents(c, row["region"], row["id"]) if rule else []
    similar = [x for x in known if x["features"].get("rule") == rule][:3]
    return {
        "card": card(p), "cohort_id": row["id"], "region": region_pack(row["region"])["id"],
        "producer_ref": p["producer_ref"], "subdistrict": p["subdistrict"], "district": p["district"],
        "mapped_area_ha": mapped_area_ha(p["geometry"]), "geometry": p["geometry"], "submission": p["submission"],
        "decision": p["decision"], "narrative": p["narrative"], "challenge": p["challenge"],
        "open_requests": p["open_requests"],
        "revisions": [{k: r[k] for k in ("revision", "geometry", "declared_area_ha", "origin")}
                      | {"created_at": iso(r["created_at"])} for r in d["revisions"]],
        "reviews": [{k: r[k] for k in ("reviewer", "decision", "justification", "verdict_at_review")}
                    | {"created_at": iso(r["created_at"])} for r in d["reviews"]],
        "precedents": [{k: x[k] for k in ("features", "verdict", "decision", "justification")} for x in similar],
        "facts": [fact_out(f) for f in d["facts"]],
        "evidence": [{"id": e["id"], "kind": e["kind"], "tool": e["tool"], "payload": e["payload"],
                      "blob_urls": blob_urls(e["blob_ids"]), "created_at": iso(e["created_at"])}
                     for e in d["evidence"]],
        "events": [event(e) for e in d["events"]],
        "messages": [{"direction": m["direction"], "language": m["language"], "body": m["body"],
                      "english_gloss": m["english_gloss"], "blob_urls": blob_urls(m["blob_ids"]),
                      "created_at": iso(m["created_at"])} for m in d["messages"]],
        "chain_verified": d["chain_verified"], "chain_head": d["chain_head"],
    }
