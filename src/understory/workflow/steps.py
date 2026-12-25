"""One function per job step. Each reads the plot, calls agents and tools, and returns an Outcome.

None of them writes plot state. The state each step starts from is in STEPS; the moves it asks for are checked
against the transition table when the Supervisor commits.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

from ..agents.desk import agents, budget_left, model_name
from ..config import settings
from ..db import store
from ..domain.models import IntakeField
from ..dossier import claims
from ..eudr.geojson import ExportPlot, build_feature_collection, check_feature_collection
from ..geo.coords import CoordinateError, parse_coordinate_pair
from ..geo.repair import auto_repair, close_rings, dedupe_vertices, fix_winding, swap_axes, untangle
from ..geo.units import AmbiguousUnit, parse_acre_gunta, to_hectares
from ..geo.validate import as_polygon, find_overlaps, has_errors, validate_geometry
from ..policy.engine import NEEDS_EVIDENCE, REBUTTAL_READY, Decision, apply_model_opinion, decide
from . import states as st
from .checks import summarise
from .context import Outcome, StepContext, ToolUnavailable

MAX_ASKS = 3                                      # messages to one grower before a person takes over
OPTIONAL_WAITS = 3                                # for pictures and context; the policy needs only the canopy series
NARRATIVE_FIELDS = ("opinion_reason", "summary", "canopy_assessment", "documentary_assessment")


# ---------------------------------------------------------------- intake ----

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def not_in_submission(texts: list[str], submission: dict) -> list[str]:
    """Numbers an agent returned that the submission does not contain. Intake copies; it never computes."""
    seen = set(_NUMBER.findall(store.canonical(submission.get("fields", {}))))
    return [n for t in texts for n in _NUMBER.findall(t) if n not in seen]


def _area_ha(value, unit: str | None) -> float | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if unit and unit.strip().upper().replace(" ", "") in ("A-G", "A-G-AN", "ACRE-GUNTA", "ACRES-GUNTAS"):
        return parse_acre_gunta(text)
    if re.fullmatch(r"\d+\s*-\s*\d+(\s*-\s*\d+)?", text):
        return parse_acre_gunta(text)
    if not unit:
        raise AmbiguousUnit("no unit given")
    area = to_hectares(float(text.replace(",", ".")), unit) or None
    if area is not None and not math.isfinite(area):      # float() also reads "nan" and "1e999"
        raise ValueError("not a number")
    return area


def _ask(kind: str, why: str, text: str | None = None) -> dict:
    return {"kind": kind, "why": why, "text": text}


def _await_farmer(asks: list[dict], **kw) -> Outcome:
    fields = kw.pop("fields", {}) | {"open_requests": asks}
    return Outcome(path=[*kw.pop("path", []), st.AWAITING_FARMER], fields=fields, next=[("outreach", 0)],
                   note={"waiting_for": [a["kind"] for a in asks], "why": asks[0]["why"]}, **kw)


def intake(ctx: StepContext) -> Outcome:
    sub, reply = ctx.plot["submission"], ctx.plot["submission"].get("reply")
    fields: dict = {}
    if reply:                                     # the grower sent coordinates or an area: only that changes
        texts, geometry = reply.get("coordinate_texts") or [], None
        area_value, area_unit = reply.get("area_value"), reply.get("area_unit")
        actor = "liaison"
    else:
        out = agents().intake(ctx, sub)
        texts, geometry = out.coordinate_texts, sub.get("geometry")
        area_value, area_unit, actor = out.declared_area_value.value, out.declared_area_unit.value, "intake"
        if invented := not_in_submission([*texts, str(area_value or "")], sub):
            raise ValueError(f"intake returned numbers that are not in the submission: {invented[:5]}")

        def text(f: IntakeField) -> str | None:
            return str(f.value).strip()[:200] or None if f.value is not None else None

        fields = {"producer_name": text(out.producer_name) or "(name missing)", "producer_ref": text(out.producer_ref),
                  "village": text(out.village), "subdistrict": text(out.subdistrict), "district": text(out.district),
                  "language": out.language if out.language in ctx.region["languages"] else ctx.region["languages"][0]}
    area_text = f"{area_value} {area_unit or ''}".strip() if area_value else None
    ctx.emit("AGENT_STEP", actor, {"step": "intake", "status": "read", "model": model_name(),
                                   "coordinates_read": len(texts), "area_text": area_text})

    problems: list[str] = []
    try:
        if (area := _area_ha(area_value, area_unit)) is not None:
            fields["declared_area_ha"] = area
    except (AmbiguousUnit, ValueError) as exc:
        problems.append(f"area {area_value!r} {area_unit or ''}: {exc}")

    if geometry:
        fields |= {"geometry": geometry, "source_decimals": sub.get("source_decimals")}
    elif texts:
        points, decimals = [], []
        for t in texts:
            try:
                p = parse_coordinate_pair(t)
            except CoordinateError as exc:
                problems.append(f"{t!r}: {exc}")
                continue
            points.append([p.lon, p.lat])
            if p.decimals is not None:
                decimals.append(p.decimals)
        if len(points) == len(texts):             # one unreadable corner makes the whole boundary unreadable
            kind = "Point" if len(points) == 1 else "Polygon"
            fields["geometry"] = {"type": kind, "coordinates": points[0] if kind == "Point" else [points]}
            # The most precise corner speaks for the source: spreadsheets drop trailing zeros from the others.
            fields["source_decimals"] = max(decimals) if decimals else None
    if not fields.get("geometry") and not (reply and not texts and ctx.plot["geometry"]):
        why = "; ".join(problems)[:300] or "no coordinates in the submission"
        return _await_farmer([_ask("corner_coordinates", why)], fields=fields, actor=actor)
    if problems and "declared_area_ha" not in fields:
        ctx.emit("AGENT_STEP", actor, {"step": "intake", "status": "area not used", "why": problems[-1]})
    return Outcome(path=[st.NORMALIZED], fields=fields, next=[("geo", 0)], actor=actor,
                   revision_origin="farmer_reply" if reply else "intake", note={"problems": problems})


# ---------------------------------------------------------------- geometry ----

OPERATIONS: dict[str, Callable[[dict], dict]] = {
    "swap_axes": swap_axes, "close_rings": close_rings, "dedupe_vertices": dedupe_vertices, "fix_winding": fix_winding,
    "untangle": lambda g: untangle(g)[0]}

ASK_KIND = dict.fromkeys(("AREA_MISMATCH", "AREA_IMPLAUSIBLE", "POINT_FOR_PLOT_OVER_4HA", "TOO_FEW_VERTICES"),
                         "boundary_walk") | {"DECLARED_AREA_MISSING": "area"}


def geo(ctx: StepContext) -> Outcome:
    plot, bbox = ctx.plot, ctx.region_bbox
    kw = {"declared_area_ha": plot["declared_area_ha"], "region_bbox": bbox}

    def issues_of(g: dict) -> list:
        return validate_geometry(g, source_decimals=plot["source_decimals"], **kw)

    before = issues_of(plot["geometry"])
    # auto_repair cannot see how the source wrote its numbers, so its result is validated again with that known.
    fixed = auto_repair(plot["geometry"], **kw)
    issues = issues_of(fixed.geometry)
    codes = [i.code for i in before]
    if not has_errors(issues) and not fixed.lossy:
        return _geo_valid(ctx, fixed.geometry, fixed.ops, codes)

    as_dicts = [asdict(i) for i in issues]
    if fixed.lossy:
        as_dicts.append({"code": "REPAIR_LOSSY", "severity": "warning", "data": {},
                         "message": "boundary was reconstructed and must be confirmed with the farmer"})
    if plot["state"] == st.NORMALIZED:
        return Outcome(path=[st.GEO_INVALID], next=[("geo", 0)], note={"issues": as_dicts, "tried": fixed.ops},
                       actor="surveyor")
    plan = agents().survey(ctx, as_dicts, fixed.geometry, plot["declared_area_ha"], fixed.ops)
    ctx.emit("AGENT_STEP", "surveyor", {"step": "geo", "status": "planned", "model": model_name(),
                                        "operations": plan.operations, "rationale": plan.rationale[:400]})
    candidate = plot["geometry"]
    for op in plan.operations:
        candidate = OPERATIONS[op](candidate)
    lossy = "untangle" in plan.operations and untangle(plot["geometry"])[1]
    if plan.operations and not lossy and not has_errors(issues_of(candidate)):
        return _geo_valid(ctx, candidate, list(plan.operations), codes)
    first = next((d["code"] for d in as_dicts if d["severity"] == "error"), as_dicts[0]["code"])
    text = plan.ask_farmer[0] if plan.ask_farmer else None
    return _await_farmer([_ask(ASK_KIND.get(first, "corner_coordinates"), first, text)], actor="surveyor")


def _overlaps(ctx: StepContext, geometry: dict, states: frozenset[str] | None = None) -> list[dict]:
    """Other plots of the cohort that cover the same land."""
    if geometry["type"] == "Point":
        return []
    unsettled = {st.RECEIVED, st.NORMALIZED, st.GEO_INVALID, st.FAILED}
    with store.tx() as c:
        others = [(p["id"], as_polygon(p["geometry"])) for p in store.cohort_plots(c, ctx.plot["cohort_id"])
                  if p["id"] != ctx.id and p["geometry"] and p["geometry"]["type"] != "Point"
                  and (p["state"] in states if states else p["state"] not in unsettled)]
    return [i.data | {"code": i.code} for i in find_overlaps([(ctx.id, as_polygon(geometry)), *others])
            if ctx.id in i.data["plots"]]


def _geo_valid(ctx: StepContext, geometry: dict, ops: list[str], codes: list[str]) -> Outcome:
    out = Outcome(path=[st.GEO_VALID], next=[("screen", 0)], actor="surveyor",
                  note={"issues_found": codes, "repairs": ops, "overlaps": _overlaps(ctx, geometry)})
    if ops:
        out.fields["geometry"], out.revision_origin = geometry, "repair:" + ",".join(ops)
    return out


# ---------------------------------------------------------------- screening ----

def screen(ctx: StepContext) -> Outcome:
    ev = ctx.run_tool("screen", {"profile": ctx.cohort["screening_profile"]}, actor="lens")
    flags, was_flagged = list(ev["payload"]["flags"]), ctx.plot["ever_flagged"]
    with store.tx() as c:
        earlier = [e["payload"] for e in store.evidence(c, ctx.id) if e["kind"] == "screening"]
    if any(p["flags"] and p["geometry_key"] != ctx.geometry_key() for p in earlier):
        flags.append("GEOMETRY_CHANGED_AFTER_FLAG")   # it was flagged on another boundary
    state = st.screened_state(bool(flags), was_flagged)
    flagged = state == st.SCREENED_FLAGGED
    return Outcome(path=[state], actor="lens", next=[("evidence" if flagged else "package", 0)],
                   fields={"flags": flags, "ever_flagged": was_flagged or flagged},
                   note={"flags": flags, "layer": ev["payload"].get("forest_layer"), "evidence_id": ev["id"]})


# ---------------------------------------------------------------- evidence ----

def _scout_view(ctx: StepContext) -> dict:
    items = ctx.evidence()
    series = [e["payload"] for e in items if e["kind"] == "s2_timeseries"]
    change = series[-1]["change"] if series else None
    dated = [e for e in items if e["kind"] == "s2_change_date"]
    return {
        "flags": ctx.plot["flags"], "round": ctx.plot["evidence_rounds"] + 1,
        "rounds_left": settings().max_evidence_rounds - ctx.plot["evidence_rounds"] - 1,
        "tools_done": sorted({e["tool"].split("@")[0] for e in items}), "change": change,
        "straddling_season": ctx.policy["seasons"]["first_unambiguous_post"] - 1,
        "too_few_clear_seasons": bool(change) and (not change["baseline_valid"] or change["post_seasons_valid"]
                                                   < ctx.policy["change"]["min_post_seasons"]),
        "widened": any(p["args"].get("widen_months") for p in series),
        "change_dated": bool(dated),
        "documents": [{"kind": e["kind"], "evidence_id": e["id"]} for e in items
                      if e["kind"] in ("land_record", "photo", "unread_document")],
        "messages_sent": len([m for m in _messages(ctx) if m["direction"] == "out"]),
    }


def _messages(ctx: StepContext) -> list[dict]:
    with store.tx() as c:
        return store.messages(c, ctx.id)


def _tool_args(tool: str, args: dict) -> dict:
    """The only arguments an agent may set. Everything else a tool needs comes from the plot and the policy."""
    if tool == "s2_timeseries" and args.get("widen_months"):
        return {"widen_months": min(2, max(1, int(args["widen_months"])))}
    return {}


def evidence(ctx: StepContext) -> Outcome:
    with store.tx() as c:
        blobs = store.documents(c, ctx.id)
    for b in blobs:
        ctx.run_tool("read_document", {"blob_id": b}, actor="archivist", why="sent with the plot or by the grower")

    view, asks, failed = _scout_view(ctx), [], []
    if view["rounds_left"] >= 0 and budget_left(ctx.id) > 0:
        plan = agents().scout(ctx, view)
        requests = [(r.tool, _tool_args(r.tool, r.args), r.args, r.why) for r in plan.requests]
        shown = [{"tool": t, "args": a, "why": w[:200]} for t, a, _, w in requests]
        ctx.emit("AGENT_STEP", "scout", {"step": "evidence", "status": "planned", "model": model_name(),
                                         "round": view["round"], "done": plan.done, "requests": shown})
    else:
        requests = []
    for tool, why in (("s2_chips", "the reviewer needs to see the land"),
                      ("s2_timeseries", "the policy cannot decide without a canopy series")):
        if tool not in view["tools_done"] and not any(r[0] == tool for r in requests):
            requests.insert(0, (tool, {}, {}, why))
    for tool, args, raw, why in requests:
        if tool in ("request_documents", "request_photos"):
            kinds = raw.get("kinds") or ["land_record"]
            kind = "photos" if tool == "request_photos" else kinds[0] if kinds[0] in ("land_record", "registration") \
                else "land_record"
            asks.append(_ask(kind, why[:200]))
            continue
        try:
            ctx.run_tool(tool, args, actor="scout" if tool.startswith("s2") else "lens", why=why[:200])
        except ToolUnavailable:
            if tool == "s2_timeseries" or ctx.job["waits"] < OPTIONAL_WAITS:
                raise                              # come back later: what was measured so far is stored
            failed.append(tool)
    return Outcome(path=[] if ctx.plot["state"] == st.EVIDENCE_READY else [st.EVIDENCE_READY],
                   fields={"evidence_rounds": ctx.plot["evidence_rounds"] + 1,
                           "open_requests": asks or ctx.plot["open_requests"]},
                   next=[("adjudicate", 0)], actor="scout", note={"round": view["round"], "unavailable": failed})


# ---------------------------------------------------------------- adjudication ----

def _precedents(ctx: StepContext, decision: Decision) -> list[dict]:
    """Reviewers' decisions on the most similar plots: same flags and rule first, then nearest loss area."""
    with store.tx() as c:
        rows = store.precedents(c, ctx.region["id"], ctx.cohort["id"])
        loss = next((f["value"] for f in store.facts(c, ctx.id) if f["id"] == "s2.persistent_loss_ha"), 0)

    def distance(p: dict) -> tuple:
        f = p["features"]
        return (f.get("rule") != decision.rule, set(f.get("flags", [])) != set(ctx.plot["flags"]),
                abs((f.get("persistent_loss_ha") or 0) - loss))
    return [{k: p[k] for k in ("features", "verdict", "decision", "justification")}
            for p in sorted(rows, key=distance)[:3]]


def ground(narrative, facts: dict[str, claims.Fact]) -> dict:
    """The narrative with every figure rendered from the evidence store. Raises on a bare or unknown number."""
    out = narrative.model_dump(mode="json") | {"spans": {}}
    for k in NARRATIVE_FIELDS:
        out[k], out["spans"][k] = claims.render_spans(out[k], facts)
    for i, t in enumerate(out["limitations"]):
        out["limitations"][i], out["spans"][f"limitations.{i}"] = claims.render_spans(t, facts)
    return out


def adjudicate(ctx: StepContext) -> Outcome:
    rounds_left = settings().max_evidence_rounds - ctx.plot["evidence_rounds"]
    items = ctx.evidence()
    with store.tx() as c:
        reused = {b for b in store.documents(c, ctx.id)
                  if store.blob_used_elsewhere(c, ctx.id, ctx.plot["cohort_id"], b)}
    duplicate = ("DUPLICATE_OF",) if any(o["code"] == "DUPLICATE_OF" for o in _overlaps(ctx, ctx.plot["geometry"])) \
        else ()
    summary, documents, doc_facts = summarise(ctx.plot, items, ctx.policy, reused, duplicate)
    with store.tx() as c:
        store.put_facts(c, ctx.id, doc_facts)
    by_rules = decision = decide(summary, ctx.policy)

    # An automated step may still settle it: widen the window once, or date the change once.
    tried = {(e["kind"], bool(e["payload"]["args"].get("widen_months"))) for e in items if e["kind"].startswith("s2_")}
    retry = ("WIDEN_IMAGERY_WINDOW" in decision.actions and ("s2_timeseries", True) not in tried) or \
            ("LOCALIZE_CHANGE_DATE" in decision.actions and ("s2_change_date", False) not in tried)
    record = _record(ctx, decision, by_rules, summary.contradictions, documents)
    if retry and rounds_left > 0:
        return Outcome(path=[st.ADJUDICATED, st.EVIDENCE_READY], fields=_verdict(record), next=[("evidence", 0)],
                       actor="adjudicator", note={"verdict": decision.verdict, "rule": decision.rule,
                                                  "next": list(decision.actions)})

    narrative = challenge = None
    unavailable: str | None = None
    if budget_left(ctx.id) <= 0:
        unavailable = "token budget exhausted"
    elif decision.verdict != NEEDS_EVIDENCE:
        facts = ctx.facts()
        draft = agents().narrate(ctx, decision, facts, items, documents, _precedents(ctx, decision))
        if draft is None:
            unavailable = "narrative unavailable" if settings().models_enabled else "no model configured"
        else:
            narrative = ground(draft, facts)
            decision = apply_model_opinion(decision, draft.opinion.value, ctx.policy)
            ctx.emit("AGENT_STEP", "adjudicator", {
                "step": "adjudicate", "status": "explained", "model": model_name("reasoning"),
                "opinion": draft.opinion.value, "policy_verdict": by_rules.verdict, "verdict_after_valve":
                decision.verdict, "opinion_accepted": decision.moved_by_model})
        if decision.verdict == REBUTTAL_READY:
            report = agents().challenge(ctx, narrative, facts, items, documents)
            challenge = report.model_dump(mode="json") | {"model": model_name("challenger")}
            ctx.emit("AGENT_STEP", "challenger", {"step": "adjudicate", "status": "challenged", **challenge})
            if not report.stands:
                codes = tuple(f.code for f in report.findings) or ("CHALLENGE_WITHOUT_FINDING",)
                summary, _, _ = summarise(ctx.plot, items, ctx.policy, reused, duplicate + codes)
                decision = decide(summary, ctx.policy)

    record = _record(ctx, decision, by_rules, summary.contradictions, documents)
    if unavailable:
        record["narrative_unavailable"] = unavailable
    fields = _verdict(record) | {"narrative": narrative, "challenge": challenge}
    note = {"verdict": decision.verdict, "rule": decision.rule, "reasons": list(decision.reasons)}
    if decision.verdict == NEEDS_EVIDENCE:
        asked = len([m for m in _messages(ctx) if m["direction"] == "out"])
        if asked < MAX_ASKS and rounds_left > 0:
            asks = ctx.plot["open_requests"] or [_ask("land_record", "no record dated on or before the cutoff")]
            out = _await_farmer(asks, path=[st.ADJUDICATED], fields=fields, actor="adjudicator")
            out.note |= note
            return out
        record["stopped"] = note["stopped"] = "evidence budget exhausted"
    return Outcome(path=[st.ADJUDICATED, st.IN_REVIEW], fields=fields, actor="adjudicator", note=note)


def _record(ctx, decision: Decision, by_rules: Decision, contradictions, documents: list[dict]) -> dict:
    return asdict(decision) | {"policy_verdict": by_rules.verdict, "contradictions": list(contradictions),
                               "documents": documents}


def _verdict(record: dict) -> dict:
    return {"verdict": record["verdict"], "decision": record}


# ---------------------------------------------------------------- the grower ----

def outreach(ctx: StepContext) -> Outcome:
    asks = ctx.plot["open_requests"]
    if not asks:
        return Outcome(path=[st.IN_REVIEW], note={"why": "nothing left to ask the grower"})
    history = [{k: m[k] for k in ("direction", "body", "english_gloss")} for m in _messages(ctx)]
    if len([m for m in history if m["direction"] == "out"]) >= MAX_ASKS:
        return Outcome(path=[st.IN_REVIEW], note={"why": f"{MAX_ASKS} messages sent without what was needed"})
    msg = agents().write_outreach(ctx, asks[0], ctx.plot["language"], history)
    return Outcome(message=(msg.language, msg.text, msg.english_gloss), actor="liaison",
                   next=[("timeout", settings().farmer_reply_timeout_h * 3600)])


def reply(ctx: StepContext) -> Outcome:
    new = [m for m in _messages(ctx) if m["direction"] == "in" and not m["processed"]]
    if not new:
        return Outcome()
    out = Outcome(actor="liaison", processed_messages=[m["id"] for m in new])
    texts, area, documents = [], (None, None), False
    for m in new:
        parse = agents().read_reply(ctx, m, ctx.plot["open_requests"])
        invented = not_in_submission([*parse.coordinate_texts, str(parse.declared_area_value or "")],
                                     {"fields": {"body": m["body"]}})
        out.events.append(("AGENT_STEP", "liaison", {"step": "reply", "message_id": m["id"], "intent": parse.intent,
                                                     "model": model_name(), "question": parse.question_for_staff,
                                                     "ignored_numbers": invented}))
        if parse.english_gloss:
            out.glosses[m["id"]] = parse.english_gloss
        if not invented:
            texts += parse.coordinate_texts
            if parse.declared_area_value:
                area = (parse.declared_area_value, parse.declared_area_unit)
        documents |= bool(m["blob_ids"])
        if parse.intent == "refusal":
            out.path, out.note = [st.IN_REVIEW], {"why": "the grower declined"}
            return out
    if texts or area[0]:
        out.path, out.next = [st.RECEIVED], [("intake", 0)]
        out.fields = {"submission": ctx.plot["submission"] | {
            "reply": {"coordinate_texts": texts, "area_value": area[0], "area_unit": area[1]}}, "open_requests": []}
        out.note = {"why": "the grower sent a new boundary or area"}
    elif documents and ctx.plot["ever_flagged"]:
        out.path, out.next, out.note = [st.EVIDENCE_READY], [("evidence", 0)], {"why": "the grower sent a file"}
    return out


def timeout(ctx: StepContext) -> Outcome:
    return Outcome(path=[st.IN_REVIEW], note={"why": "no reply from the grower by the deadline"})


# ---------------------------------------------------------------- package ----

def export_plot(plot: dict) -> ExportPlot:
    place = ", ".join(x for x in (plot["village"], plot["subdistrict"], plot["district"]) if x)
    return ExportPlot(plot["id"], plot["geometry"], plot["producer_name"], plot["country"], place or "(not given)",
                      plot["declared_area_ha"])


def package(ctx: StepContext) -> Outcome:
    """Clerk. A plot that fails the export check stays where it is, with the reason on record."""
    try:
        problems = check_feature_collection(build_feature_collection([export_plot(ctx.plot)]))
    except (ValueError, TypeError) as exc:
        problems = [str(exc)]
    if not problems:                              # the same land must not be exported twice
        problems = [f"covers the same land as {o['plots'][1]}, which is already packaged"
                    for o in _overlaps(ctx, ctx.plot["geometry"], frozenset({st.PACKAGED}))
                    if o["code"] == "DUPLICATE_OF"]
    if problems:
        return Outcome(events=[("ERROR", "clerk", {"step": "package", "problems": problems, "outcome": "blocked"})])
    return Outcome(path=[st.PACKAGED], actor="clerk", note={"export_check": "passed"})


@dataclass(frozen=True)
class Step:
    run: Callable[[StepContext], Outcome]
    valid_from: frozenset[str]
    actor: str


STEPS: dict[str, Step] = {
    "intake": Step(intake, frozenset({st.RECEIVED}), "intake"),
    "geo": Step(geo, frozenset({st.NORMALIZED, st.GEO_INVALID}), "surveyor"),
    "screen": Step(screen, frozenset({st.GEO_VALID}), "lens"),
    "evidence": Step(evidence, frozenset({st.SCREENED_FLAGGED, st.EVIDENCE_READY}), "scout"),
    "adjudicate": Step(adjudicate, frozenset({st.EVIDENCE_READY}), "adjudicator"),
    "outreach": Step(outreach, frozenset({st.AWAITING_FARMER}), "liaison"),
    "reply": Step(reply, frozenset({st.AWAITING_FARMER}), "liaison"),
    "timeout": Step(timeout, frozenset({st.AWAITING_FARMER}), "supervisor"),
    "package": Step(package, frozenset({st.SCREENED_CLEAR, st.APPROVED}), "clerk"),
}
