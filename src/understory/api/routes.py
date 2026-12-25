"""The routes of docs/openapi.yaml. Plain functions, because the database driver is synchronous."""
from __future__ import annotations

import re
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .. import intake_files
from ..config import Settings, policy, region_pack, settings
from ..db import store
from ..dossier import build as dossier_build
from ..dossier import claims
from ..dossier.html import render_html
from ..eudr.geojson import build_feature_collection, check_feature_collection
from ..policy.engine import ChangeSummary, DocEvidence, EvidenceSummary, apply_model_opinion, decide
from ..workflow import inbox
from ..workflow import states as st
from ..workflow.steps import export_plot
from . import guards, queries, stream, views
from .problems import Problem

router = APIRouter(prefix="/api")

Commodity = Literal["coffee", "cocoa", "rubber", "oil_palm", "soy", "cattle", "wood"]
Verdict = Literal["REBUTTAL_READY", "NEEDS_EVIDENCE", "INCONCLUSIVE", "FLAG_UPHELD"]
MAX_PLOTS_OUTSIDE_DEMO = 5000
MAX_FILES = 100
LIVE_RUN_PLOTS = 5
MAX_FILES_DEMO, MAX_FILES_PER_MESSAGE, MAX_MESSAGES = 12, 5, 12
IMMUTABLE = "private, max-age=31536000, immutable"     # growers' documents: never in a shared cache
DOSSIER_CSP = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
               "frame-ancestors 'self'")
GEOJSON = "application/geo+json"
ATTRIBUTION = ["Contains modified Copernicus Sentinel data", "Forest map 2020: European Commission, JRC",
               "Tree cover: ESA WorldCover 2020", "Tree-cover loss: Hansen/UMD/Google/USGS/NASA"]
_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _missing(what: str) -> Problem:
    return Problem(404, f"{what.upper()}_NOT_FOUND", f"No such {what}")


def _cohort(c, cohort_id: str) -> dict:
    row = store.cohort(c, cohort_id) if _SAFE_NAME.fullmatch(cohort_id) else None
    if row is None:
        raise _missing("cohort")
    return row


def _plot(c, plot_id: str) -> dict:
    row = store.plot(c, plot_id) if _SAFE_NAME.fullmatch(plot_id) else None
    if row is None:
        raise _missing("plot")
    return row


def _writable_plot(c, request: Request, plot_id: str) -> None:
    p = _plot(c, plot_id)
    guards.require_writer(c, request, store.cohort(c, p["cohort_id"]))


def _not_recorded(cohort: dict) -> None:
    if cohort["recorded_at"]:
        raise guards.read_only()


def _refused(exc: inbox.Refused) -> Problem:
    status = {"PLOT_NOT_FOUND": 404, "JUSTIFICATION_REQUIRED": 422, "UNKNOWN_DECISION": 422}.get(exc.code, 409)
    return Problem(status, exc.code, "The request was refused", exc.detail)


def _bad_upload(exc: intake_files.BadUpload, name: str = "") -> Problem:
    status = 413 if exc.code == "FILE_TOO_LARGE" else 422
    return Problem(status, exc.code, "The file cannot be used", f"{name}: {exc.detail}" if name else exc.detail)


def _attached(files: list[UploadFile] | None, most: int) -> list[UploadFile]:
    files = [f for f in files or [] if f.filename]
    if len(files) > most:
        raise Problem(422, "TOO_MANY_FILES", "Too many files", f"at most {most} at a time")
    return files


def _images(files: list[UploadFile]) -> list[tuple[str, bytes, str]]:
    out = []
    for f in files:
        name = re.split(r"[\\/]", f.filename)[-1][:120]
        try:
            with guards.heavy_work():
                out.append((name, *intake_files.clean_image(f.file.read())))
        except intake_files.BadUpload as exc:
            raise _bad_upload(exc, name) from exc
    return out


# ---------------------------------------------------------------- service ----

def _breakers() -> dict[str, str] | None:
    try:
        from ..llm.client import breaker_state
    except ImportError:
        return None
    state = breaker_state()
    return state if isinstance(state, dict) else {"models": state}


@router.get("/healthz")
def healthz() -> dict:
    # A database nobody configured counts as down, whatever the built-in default points at.
    configured = "database_url" in Settings().model_fields_set
    out = {"status": "degraded", "db": False, "queue_depth": 0, "region": settings().region,
           "policy_version": policy()["version"]}
    if not configured:
        return out
    try:
        with store.tx() as c:
            q = store.queue_stats(c)
    except Exception:  # noqa: BLE001 - whatever is wrong with the database, health must answer
        return out
    out |= {"status": "ok", "db": True, "queue_depth": q["queue_depth"], "oldest_job_age_s": q["oldest_job_age_s"],
            "models_enabled": settings().models_enabled, "demo_mode": settings().demo_mode}
    if (breakers := _breakers()) is not None:
        out["breakers"] = breakers
        if "open" in breakers.values():
            out["status"] = "degraded"
    return out


@router.get("/metrics")
def metrics() -> dict:
    with store.tx() as c:
        return queries.metrics(c) | {"cost_per_plot_usd": None, "models_enabled": settings().models_enabled}


@router.get("/policy")
def get_policy() -> dict:
    return {"policy": policy(), "transitions": {k: sorted(v) for k, v in st.TRANSITIONS.items()}}


# ---------------------------------------------------------------- cohorts ----

@router.get("/cohorts")
def list_cohorts() -> list[dict]:
    # In demo mode a visitor's upload is reachable only by the id its sender was given.
    with store.tx() as c:
        return [views.cohort(c, row) for row in store.cohorts(c) if row["is_demo"] or not settings().demo_mode]


@router.post("/cohorts", status_code=202)
def create_cohort(request: Request, name: Annotated[str, Form(min_length=1, max_length=120)],
                  region: Annotated[str, Form()], commodity: Annotated[Commodity, Form()],
                  file: Annotated[UploadFile, File()],
                  profile: Annotated[Literal["eu_map", "tree_cover"], Form()] = "eu_map",
                  documents: Annotated[list[UploadFile] | None, File()] = None) -> dict:
    s = settings()
    try:
        pack = region_pack(region)
    except (KeyError, OSError, yaml.YAMLError) as exc:
        raise Problem(422, "UNKNOWN_REGION", "No region pack of that name") from exc
    if profile not in pack["screening_profiles"]:
        raise Problem(422, "UNKNOWN_PROFILE", "The region has no such screening profile")
    name = name.replace("\x00", "").strip() or "Upload"
    files = _attached(documents, MAX_FILES_DEMO if s.demo_mode else MAX_FILES)
    visitor = guards.visitor_hash(request)
    try:
        with guards.heavy_work():
            subs, skipped = intake_files.parse(file.filename or "", file.file.read(),
                                               s.max_plots_per_upload if s.demo_mode else MAX_PLOTS_OUTSIDE_DEMO)
    except intake_files.BadUpload as exc:
        raise _bad_upload(exc) from exc
    if s.demo_mode:                       # before the pictures are decoded, which is the expensive part
        with store.tx() as c:
            guards.allow_live_run(c, visitor, len(subs))
    images = _images(files)
    unmatched = intake_files.match_documents(subs, [(n, store.sha256(b)) for n, b, _ in images])
    with store.tx() as c:
        if s.demo_mode:
            guards.spend_live_run(c, visitor, len(subs))
        for _, data, media in images:
            store.put_blob(c, data, media)
        cid = store.create_cohort(c, name, region, commodity, policy()["version"], profile)
        rows = []
        for sub in subs:
            if s.demo_mode:
                sub["via"] = "visitor"
            pid = store.create_plot(c, cid, sub, pack["country"], commodity)
            rows.append({"plot_id": pid, "source": sub["source"], "problem": sub.get("problem"),
                         "notes": sub.get("notes", []), "documents": len(sub["documents"])})
        return views.cohort(c, store.cohort(c, cid)) | {"rows": rows, "skipped_rows": skipped,
                                                        "unmatched_documents": unmatched}


@router.post("/demo/live-run", status_code=202)
def live_run(request: Request) -> dict:
    with store.tx() as c:
        # The recording is the demo cohort, however it was loaded; before there is one, a cohort marked as demo.
        demos = sorted((x for x in store.cohorts(c) if x["recorded_at"] or x["is_demo"]),
                       key=lambda x: x["recorded_at"] is None)
        source = demos[0] if demos else None
        plots = store.cohort_plots(c, source["id"]) if source else []
        if not plots:
            raise Problem(409, "NO_DEMO_COHORT", "There is no demo cohort to sample from")
        size = min(LIVE_RUN_PLOTS, settings().live_run_per_ip_cap)
        plots.sort(key=lambda p: (p["submission"].get("source", ""), p["id"]))
        flagged = [p for p in plots if p["ever_flagged"]]
        clear = [p for p in plots if not p["ever_flagged"]]
        # Mostly flagged plots, since the work is in them, and one clear one for contrast.
        sample = (flagged[:size - 1] + clear[:1] + flagged[size - 1:] + clear[1:])[:size]
        guards.spend_live_run(c, guards.visitor_hash(request), len(sample))
        cid = store.create_cohort(c, "Live run", source["region"], source["commodity"], policy()["version"],
                                  source["screening_profile"])
        country = region_pack(source["region"])["country"]
        for p in sample:
            sub = {k: v for k, v in p["submission"].items() if k != "reply"} | {"via": "visitor"}
            store.create_plot(c, cid, sub, country, p["commodity"])
        return views.cohort(c, store.cohort(c, cid))


@router.get("/cohorts/{cohort_id}")
def get_cohort(cohort_id: str) -> dict:
    with store.tx() as c:
        return views.cohort(c, _cohort(c, cohort_id))


@router.get("/cohorts/{cohort_id}/plots")
def cohort_plots(cohort_id: str) -> JSONResponse:
    with store.tx() as c:
        _cohort(c, cohort_id)
        features = [{"type": "Feature", "geometry": p["geometry"], "properties": views.card(p)}
                    for p in store.cohort_plots(c, cohort_id)]
    return JSONResponse({"type": "FeatureCollection", "features": features}, media_type=GEOJSON)


@router.get("/cohorts/{cohort_id}/events")
def cohort_events(cohort_id: str, after: str | None = None, limit: int = Query(1000, ge=1, le=5000)) -> dict:
    key = stream.parse_cursor(after) if after else None
    with store.tx() as c:
        _cohort(c, cohort_id)
        rows = store.cohort_events(c, cohort_id, key, limit + 1)
    return {"events": [views.event(e) for e in rows[:limit]],
            "next": stream.cursor(rows[limit - 1]) if len(rows) > limit else None}


def _require_cohort(cohort_id: str) -> None:
    with store.tx() as c:
        _cohort(c, cohort_id)


@router.get("/cohorts/{cohort_id}/stream")
async def cohort_stream(request: Request, cohort_id: str, after: str | None = None):
    await run_in_threadpool(_require_cohort, cohort_id)
    return await stream.open_stream(cohort_id, request.headers.get("last-event-id") or after,
                                    guards.visitor_hash(request))


@router.get("/cohorts/{cohort_id}/export.geojson")
def export(cohort_id: str) -> JSONResponse:
    with store.tx() as c:
        _cohort(c, cohort_id)
        packaged = [p for p in store.cohort_plots(c, cohort_id) if p["state"] == st.PACKAGED]
    if not packaged:
        raise Problem(409, "NOTHING_TO_EXPORT", "No plot of this cohort is packaged yet")
    try:
        collection = build_feature_collection([export_plot(p) for p in packaged])
        problems = check_feature_collection(collection)
    except (ValueError, TypeError) as exc:
        problems = [str(exc)]
    if problems:
        raise Problem(409, "EXPORT_CHECK_FAILED", "The export does not pass the format check",
                      "; ".join(problems[:5]))
    return JSONResponse(collection, media_type=GEOJSON,
                        headers={"Content-Disposition": f'attachment; filename="{cohort_id}.geojson"'})


# ---------------------------------------------------------------- plots ----

@router.get("/plots/{plot_id}")
def get_plot(plot_id: str) -> dict:
    with store.tx() as c:
        _plot(c, plot_id)
        return views.plot_detail(c, plot_id)


@router.get("/plots/{plot_id}/dossier")
def dossier(plot_id: str, format: Literal["html", "json"] = "html") -> Response:  # noqa: A002 - the contract's name
    with store.tx() as c:
        _plot(c, plot_id)
    try:
        data = dossier_build.build(plot_id)
    except dossier_build.NotReady as exc:
        raise Problem(409, "DOSSIER_NOT_READY", "There is no dossier for this plot yet", str(exc)) from exc
    if format == "json":
        return JSONResponse(data)
    return HTMLResponse(render_html(data), headers={"Content-Security-Policy": DOSSIER_CSP})


@router.get("/plots/{plot_id}/chain")
def chain(plot_id: str) -> dict:
    with store.tx() as c:
        _plot(c, plot_id)
        events = store.plot_events(c, plot_id)
    return {"plot_id": plot_id, "links": [{"seq": e["seq"], "prev_hash": e["prev_hash"], "body": store.event_body(e),
                                           "hash": e["hash"]} for e in events]}


@router.post("/plots/{plot_id}/retry", status_code=202)
def retry(request: Request, plot_id: str) -> Response:
    with store.tx() as c:
        _writable_plot(c, request, plot_id)
    try:
        inbox.retry_failed(plot_id)
    except inbox.Refused as exc:
        raise _refused(exc) from exc
    return Response(status_code=202)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject", "request_evidence"]
    reviewer: str = Field("reviewer", max_length=80)
    justification: str = Field(min_length=20, max_length=2000)


@router.post("/plots/{plot_id}/review")
def review(request: Request, plot_id: str, body: ReviewRequest) -> dict:
    with store.tx() as c:
        _writable_plot(c, request, plot_id)
    try:
        inbox.review(plot_id, body.reviewer.replace("\x00", "").strip() or "reviewer", body.decision,
                     body.justification.replace("\x00", ""))
    except inbox.Refused as exc:
        raise _refused(exc) from exc
    with store.tx() as c:
        return views.plot_detail(c, plot_id)


@router.post("/plots/{plot_id}/messages", status_code=202)
def message(plot_id: str, body: Annotated[str | None, Form(max_length=4000)] = None,
            attachments: Annotated[list[UploadFile] | None, File()] = None) -> dict:
    # No token: the contract puts none on this channel, which stands in for the grower's phone.
    files = _attached(attachments, MAX_FILES_PER_MESSAGE)
    with store.tx() as c:
        p = _plot(c, plot_id)
        _not_recorded(store.cohort(c, p["cohort_id"]))
        inbox_open = p["state"] == st.AWAITING_FARMER            # asked again under a lock when the message is stored
        if inbox_open and settings().demo_mode and \
                sum(m["direction"] == "in" for m in store.messages(c, plot_id)) >= MAX_MESSAGES:
            raise Problem(429, "TOO_MANY_MESSAGES", "This plot has had enough messages for a demo")
        if inbox_open and files:
            guards.room_for_files(c)
    images = _images(files) if inbox_open else []
    text = (body or "").strip()
    if not text and not files:
        raise Problem(422, "EMPTY_MESSAGE", "Send a message, a file, or both")
    try:
        mid = inbox.grower_reply(plot_id, text, [(data, media) for _, data, media in images])
    except inbox.Refused as exc:
        raise _refused(exc) from exc
    return {"message_id": mid}


# ---------------------------------------------------------------- blobs and regions ----

@router.get("/blobs/{blob_id}")
def get_blob(blob_id: str) -> Response:
    row = None
    if re.fullmatch(r"[0-9a-f]{64}", blob_id):
        with store.tx() as c:
            row = store.blob(c, blob_id)
    if row is None:
        raise _missing("blob")
    headers = {"Cache-Control": IMMUTABLE, "Content-Security-Policy": "default-src 'none'; sandbox"}
    if row["media_type"] not in dossier_build.IMAGE_TYPES:
        headers["Content-Disposition"] = f'attachment; filename="{blob_id}"'
    return Response(bytes(row["bytes"]), media_type=row["media_type"], headers=headers)


def _region(region_id: str) -> dict:
    try:
        return region_pack(region_id)
    except (KeyError, OSError) as exc:
        raise _missing("region") from exc


def _overlay_label(overlay_id: str) -> str:
    for part, label in (("loss", "Tree-cover loss after 2020"), ("jrc", "EU forest map 2020"),
                        ("worldcover", "Tree cover 2020 (not a forest map)")):
        if part in overlay_id:
            return label
    return overlay_id.replace("_", " ")


@router.get("/regions/{region_id}")
def get_region(region_id: str) -> dict:
    pack = _region(region_id)
    folder = settings().regions_dir / region_id
    overlays = sorted(p.stem for p in (folder / "overlays").glob("*.png") if _SAFE_NAME.fullmatch(p.stem))
    basemap = folder / "basemap"
    zooms = sorted(int(p.name) for p in basemap.iterdir() if p.name.isdigit()) if basemap.is_dir() else []
    return {"id": pack["id"], "name": pack["name"], "country": pack["country"], "bbox": pack["bbox"],
            "languages": pack["languages"], "profiles": pack["screening_profiles"],
            "overlays": [{"id": o, "label": _overlay_label(o), "bounds": pack["bbox"],
                          "url": f"/api/regions/{region_id}/overlays/{o}.png"} for o in overlays],
            "basemap": {"tiles": f"/api/regions/{region_id}/basemap/{{z}}/{{x}}/{{y}}.jpg", "minzoom": zooms[0],
                        "maxzoom": zooms[-1]} if zooms else None,
            "attribution": pack.get("attribution", ATTRIBUTION)}


def _region_file(path, media_type: str, what: str) -> FileResponse:
    if not path.is_file():
        raise _missing(what)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/regions/{region_id}/overlays/{overlay_id}.png")
def overlay(region_id: str, overlay_id: str) -> FileResponse:
    _region(region_id)
    if not _SAFE_NAME.fullmatch(overlay_id):
        raise _missing("overlay")
    return _region_file(settings().regions_dir / region_id / "overlays" / f"{overlay_id}.png", "image/png",
                        "overlay")


@router.get("/regions/{region_id}/basemap/{z}/{x}/{y}.jpg")
def tile(region_id: str, z: int, x: int, y: int) -> FileResponse:
    _region(region_id)
    if not (0 <= z <= 24 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise _missing("tile")
    path = Path(settings().regions_dir, region_id, "basemap", str(z), str(x), f"{y}.jpg")
    return _region_file(path, "image/jpeg", "tile")


# ---------------------------------------------------------------- try to break it ----

LAB_FACTS = {f.id: f for f in (
    claims.Fact("screen.area_ha", 3.88, "ha", 2, "sample"),
    claims.Fact("screen.forest_overlap_pct", 42.0, "%", 0, "sample"),
    claims.Fact("s2.persistent_loss_ha", 0.0, "ha", 2, "sample"),
    claims.Fact("s2.post_seasons_valid", 6, "", 0, "sample"),
)}


class NarrativeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=1000)


@router.post("/lab/narrative")
def lab_narrative(body: NarrativeRequest) -> dict:
    facts = [{"id": f.id, "value": f.value, "unit": f.unit, "rendered": f.render(), "source": f.source}
             for f in LAB_FACTS.values()]
    try:
        rendered, bare, unknown = claims.render(body.text, LAB_FACTS), [], []
    except claims.UngroundedNarrative as exc:
        rendered, bare, unknown = None, exc.bare_numbers, exc.unknown_facts
    return {"accepted": rendered is not None, "bare_numbers": bare, "unknown_facts": unknown, "rendered": rendered,
            "facts": facts}


class VerdictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_loss_season: int | None
    clear_seasons: int = Field(6, ge=0, le=6)
    documents: list[str] = Field(max_length=5)
    contradictions: list[str] = Field(default_factory=list, max_length=5)
    opinion: Verdict


def _reaches_export_without_review(start: str) -> bool:
    """Walk the real transition table for a flagged plot. Sticky flags close the clear route to it."""
    closed = {st.IN_REVIEW} | ({st.SCREENED_CLEAR} - {st.screened_state(False, True)})
    seen, todo = set(), [start]
    while todo:
        state = todo.pop()
        if state == st.PACKAGED:
            return True
        if state in seen or state in closed:
            continue
        seen.add(state)
        todo += st.TRANSITIONS[state]
    return False


@router.post("/lab/verdict")
def lab_verdict(body: VerdictRequest) -> dict:
    lost = body.first_loss_season is not None
    summary = EvidenceSummary(
        frozenset({"FOREST_2020_OVERLAP"}),
        ChangeSummary(baseline_valid=True, post_seasons_valid=body.clear_seasons, material_persistent_loss=lost,
                      persistent_loss_ha=0.5 if lost else 0.0, first_loss_season=body.first_loss_season),
        tuple(DocEvidence(kind, on_or_before_cutoff=True, consistent=True) for kind in body.documents),
        tuple(body.contradictions))
    by_rules = decide(summary, policy())
    after = apply_model_opinion(by_rules, body.opinion, policy())
    next_state = st.after_adjudication(after.verdict)
    return {"by_rules": asdict(by_rules), "after_model": asdict(after), "opinion_accepted": after.moved_by_model,
            "next_state": next_state, "reachable_without_review": _reaches_export_without_review(next_state)}
