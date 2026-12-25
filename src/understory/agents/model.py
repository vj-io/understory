"""The seven agents as model calls. Same functions and signatures as `rules.py`; `desk.py` picks one of the two.

Each function builds a compact context, names the rule its answer is held to, and hands both to `llm.client.submit`.
Everything given to a model goes through `_tag`, so text that came from a grower cannot end the block it sits in.

When a plot has used its token budget, or its text is too long to be read whole, the rules-only stand-in answers
instead and the event log says so. The Adjudicator then stays silent and the Challenger adds doubt.
"""
from __future__ import annotations

import base64
import io
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image

from ..db import store
from ..domain.models import (
    AdjudicationNarrative,
    ChallengeFinding,
    ChallengeReport,
    EvidencePlan,
    FarmerReplyParse,
    IntakeOutput,
    LandRecordExtraction,
    OutreachMessage,
    PhotoAssessment,
    RepairPlan,
)
from ..dossier import claims
from ..llm.client import BudgetExhausted, ModelOutputError, submit
from ..workflow.steps import NARRATIVE_FIELDS, not_in_submission
from . import rules
from .desk import budget_left, model_name

PROMPTS = Path(__file__).parent / "prompts"
READ_MAX = 20_000               # characters of a submission or message a model may be given. Longer: rules read it
# What the API accepts as one image: these types, 8000 px a side, and 10 MB once base64 has made it a third larger.
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
IMAGE_MAX_PX, IMAGE_MAX_BYTES = 8000, 7_400_000
IMAGE_LONG_EDGE = 2576          # the API scales larger images down to this itself

# ---------------------------------------------------------------- what every call shares ----

_BRACKETS = str.maketrans("<＜﹤‹〈⟨《«>＞﹥›〉⟩》»", "((((((((" "))))))))")


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [cut]"


def _tag(name: str, value, limit: int = 6000) -> str:
    """One block of context. No angle bracket or look-alike survives in it, so nothing inside can close the tag."""
    text = value if isinstance(value, str) else store.canonical(value)
    return f"<{name}>\n{_cut(text, limit).translate(_BRACKETS)}\n</{name}>"


@lru_cache
def _prompt(name: str) -> str:
    return "\n\n".join((PROMPTS / f"{n}.md").read_text(encoding="utf-8").strip() for n in ("_shared", name))


def _ask(ctx, agent: str, prompt: str, content: list[str | dict], schema, check=None, model: str = "fast"):
    return submit(plot_id=ctx.id, agent=agent, model=model_name(model), system=_prompt(prompt), schema=schema,
                  content=[{"type": "text", "text": c} if isinstance(c, str) else c for c in content], check=check)


def _by_rules(ctx, agent: str, why: str, answer):
    ctx.emit("AGENT_STEP", agent, {"step": ctx.job["step"], "status": "rules used instead of the model", "why": why,
                                   "model": "none"})
    return answer


def _invented(texts: list[str], *sources) -> list[str]:
    found = not_in_submission(texts, {"fields": sources})
    return [f"these numbers are not in the text you were given, copy or leave out: {', '.join(found[:10])}"] \
        if found else []


# "close variants" of the three words. Asking for proof ("to verify") is not a claim and stays allowed.
_CLAIM = re.compile(r"\w*compliant\b|\bcompl(?:y|ies|ied)\b|\bin compliance\b|\bdeforestation\W{0,3}free\b|"
                    r"\bfree (?:of|from) deforestation\b|\bverif(?:ied|ies)\b", re.I)


def _claims(text: str) -> list[str]:
    return [f"never write {m[0]!r}: say what the evidence is consistent with" for m in _CLAIM.finditer(text)]


def _loose(name: str, text: str) -> list[str]:
    """Text that people read and that cites no facts: no figures and no claims."""
    bare = claims.bare_numbers(text)
    figures = [f"say it without figures: {', '.join(bare[:5])}"] if bare else []
    return [f"{name}: {p}" for p in figures + _claims(text)]


# ---------------------------------------------------------------- intake and geometry ----

def _region(ctx) -> dict:
    return {k: ctx.region.get(k) for k in ("name", "commodity", "languages", "area_units", "extent_system",
                                           "record_types")}


def intake(ctx, submission: dict) -> IntakeOutput:
    fields = submission.get("fields", {})
    if len(store.canonical(fields)) > READ_MAX:          # a boundary cut short would be a wrong boundary
        return _by_rules(ctx, "intake", "submission too long", rules.intake(ctx, submission))

    def check(out: IntakeOutput) -> list[str]:
        return _invented([*out.coordinate_texts, str(out.declared_area_value.value or "")], fields)

    content = [_tag("submission", fields, READ_MAX),
               _tag("region", _region(ctx) | {"boundary_supplied_as_file": bool(submission.get("geometry"))})]
    try:
        return _ask(ctx, "intake", "intake", content, IntakeOutput, check)
    except BudgetExhausted as exc:
        return _by_rules(ctx, "intake", str(exc), rules.intake(ctx, submission))


def survey(ctx, issues: list[dict], geometry: dict, declared_area_ha: float | None, tried: list[str]) -> RepairPlan:
    content = [_tag("issues", issues), _tag("geometry", geometry), _tag("declared_area_ha", declared_area_ha),
               _tag("repairs_tried", tried), _tag("region", _region(ctx) | {"bbox": ctx.region["bbox"]})]
    try:
        return _ask(ctx, "surveyor", "surveyor", content, RepairPlan,
                    lambda out: [p for text in out.ask_farmer for p in _loose("ask_farmer", text)])
    except (BudgetExhausted, ModelOutputError) as exc:
        return _by_rules(ctx, "surveyor", str(exc), rules.survey(ctx, issues, geometry, declared_area_ha, tried))


# ---------------------------------------------------------------- evidence ----

def scout(ctx, view: dict) -> EvidencePlan:
    def check(plan: EvidencePlan) -> list[str]:
        out = []
        for r in plan.requests:
            widen = r.args.get("widen_months") if r.tool == "s2_timeseries" else None
            if widen not in (None, 1, 2):
                out.append("widen_months must be 1 or 2")
            elif r.tool in view["tools_done"] and (not widen or view["widened"]):
                out.append(f"{r.tool} was already run with these arguments: its result is in <evidence_so_far>")
            kinds = r.args.get("kinds", ["land_record"])
            if r.tool == "request_documents" and kinds not in (["land_record"], ["registration"]):
                out.append('kinds must be ["land_record"] or ["registration"]: one request to the grower at a time')
            out += _loose("why", r.why)
        return out

    content = [_tag("flags", view["flags"]), _tag("evidence_so_far", {k: v for k, v in view.items() if k != "flags"}),
               _tag("policy_excerpt", {k: ctx.policy[k] for k in ("cutoff_date", "seasons", "change", "evidence")}),
               _tag("budget", {"rounds_left": view["rounds_left"], "tokens_left": budget_left(ctx.id)})]
    try:
        return _ask(ctx, "scout", "scout", content, EvidencePlan, check)
    except (BudgetExhausted, ModelOutputError) as exc:
        return _by_rules(ctx, "scout", str(exc), rules.scout(ctx, view))


def _image(data: bytes) -> dict:
    """The file as stored, unless the API would refuse it."""
    with Image.open(io.BytesIO(data)) as img:
        media_type = Image.MIME[img.format]
        if media_type not in IMAGE_TYPES or max(img.size) > IMAGE_MAX_PX or len(data) > IMAGE_MAX_BYTES:
            small = img.convert("RGB")
            small.thumbnail((IMAGE_LONG_EDGE, IMAGE_LONG_EDGE))
            out = io.BytesIO()
            small.save(out, "JPEG", quality=90)
            data, media_type = out.getvalue(), "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.standard_b64encode(data).decode()}}


def _look(ctx, prompt: str, image: bytes, about: str, schema, check=None):
    """None when the model cannot give a usable answer: the document then goes to a person."""
    content = ["<document>", _image(image), f"</document>\n{about}"]
    try:
        return _ask(ctx, "archivist", prompt, content, schema, check, model="reasoning")
    except (BudgetExhausted, ModelOutputError):
        return None


def read_record(ctx, image: bytes, media_type: str) -> LandRecordExtraction | None:
    return _look(ctx, "archivist_land_record", image, _tag("region", _region(ctx)), LandRecordExtraction)


def look_at_photo(ctx, image: bytes, media_type: str) -> PhotoAssessment | None:
    return _look(ctx, "archivist_photo", image, _tag("commodity", ctx.plot["commodity"]), PhotoAssessment,
                 lambda out: _loose("notes", out.notes))


# ---------------------------------------------------------------- adjudication ----

_DISPLAY_ONLY = {"facts", "geometry_key", "bounds", "outline_px", "size_px", "scene_ids", "tile"}


def _evidence(items: list[dict]) -> str:
    return "\n".join(f"{e['id']} {e['kind']}: " + _cut(store.canonical(
        {k: v for k, v in e["payload"].items() if k not in _DISPLAY_ONLY}), 1500) for e in items)


def _facts(facts: dict[str, claims.Fact]) -> str:
    return "\n".join(store.canonical({"id": f.id, "value": f.value, "unit": f.unit}) for f in facts.values())


def _unknown_ids(ids: list[str], items: list[dict]) -> list[str]:
    unknown = set(ids) - {e["id"] for e in items}
    return [f"no evidence has these ids: {', '.join(sorted(unknown))}"] if unknown else []


def _ungrounded(name: str, text: str, facts: dict[str, claims.Fact]) -> list[str]:
    try:
        claims.check(text, facts)
    except claims.UngroundedNarrative as exc:
        return [f"{name}: {exc}. Cite the figure as [[f:fact_id]], or leave the quantity out"]
    return []


def narrate(ctx, decision, facts: dict[str, claims.Fact], evidence: list[dict], documents: list[dict],
            precedents: list[dict]) -> AdjudicationNarrative | None:
    def check(out: AdjudicationNarrative) -> list[str]:
        problems = _unknown_ids(out.cited_evidence, evidence)
        for name, text in [*((k, getattr(out, k)) for k in NARRATIVE_FIELDS),
                           *(("limitations", t) for t in out.limitations)]:
            problems += _ungrounded(name, text, facts) + [f"{name}: {p}" for p in _claims(text)]
        return problems

    content = [_tag("plot", {"commodity": ctx.plot["commodity"]}), _tag("flags", ctx.plot["flags"]),
               _tag("policy_decision", {"verdict": decision.verdict, "rule": decision.rule,
                                        "reasons": decision.reasons}),
               _tag("facts", _facts(facts), 12_000), _tag("evidence", _evidence(evidence), 16_000),
               _tag("documents", documents), _tag("precedents", precedents, 4000)]
    try:
        return _ask(ctx, "adjudicator", "adjudicator", content, AdjudicationNarrative, check, model="reasoning")
    except (BudgetExhausted, ModelOutputError):
        return None


def _unclear_names(plot: dict, evidence: list[dict], documents: list[dict]) -> list[dict]:
    """Spellings the code could neither match nor tell apart. A reader of both scripts may."""
    records = {e["id"]: e["payload"]["extraction"] for e in evidence if e["kind"] == "land_record"}
    out = []
    for d in documents:
        for match, ours, theirs in (("holder_match", "producer_name", "holder_names"),
                                    ("village_match", "village", "village")):
            record = records.get(d["evidence_id"], {}).get(theirs)
            if d.get(match) == "unclear" and plot[ours] and record:      # a name missing on one side is no comparison
                out.append({"evidence_id": d["evidence_id"], "compared": match.removesuffix("_match"),
                            "submission": plot[ours], "record": record})
    return out


def challenge(ctx, narrative: dict | None, facts: dict[str, claims.Fact], evidence: list[dict],
              documents: list[dict]) -> ChallengeReport:
    def check(out: ChallengeReport) -> list[str]:
        problems = _unknown_ids([i for f in out.findings for i in f.evidence_ids], evidence)
        if out.stands and any(f.code != "OTHER" for f in out.findings):
            problems.append("`stands` must be false when a finding other than OTHER is reported")
        for f in out.findings:
            problems += _ungrounded("detail", f.detail, facts)
        return problems

    # Not `opinion_reason`: a second look that has read the first one's reasoning is not a second look.
    draft = {k: narrative[k] for k in ("summary", "canopy_assessment", "documentary_assessment", "limitations")} \
        if narrative else "no draft was written"
    content = [_tag("plot", {k: ctx.plot[k] for k in ("commodity", "producer_name", "village", "declared_area_ha")}),
               _tag("draft_narrative", draft), _tag("facts", _facts(facts), 12_000),
               _tag("evidence", _evidence(evidence), 16_000), _tag("documents", documents),
               _tag("unclear_names", _unclear_names(ctx.plot, evidence, documents))]
    try:
        report = _ask(ctx, "challenger", "challenger", content, ChallengeReport, check, model="challenger")
        for f in report.findings:
            f.detail = claims.render(f.detail, facts)    # findings are shown as they are, with no later rendering
        return report
    except BudgetExhausted:
        return ChallengeReport(stands=False, findings=[ChallengeFinding(
            code="OTHER", detail="Not challenged: the token budget of this plot is used up.", evidence_ids=[])])


# ---------------------------------------------------------------- the grower ----

_SCRIPT = {"kn": "KANNADA", "ml": "MALAYALAM", "ta": "TAMIL"}
# Things no message to a grower may ask for or contain, in the gloss and in the languages of the region packs.
_NEVER_ASK = re.compile(r"aadha+r|\bpan (?:card|number)|passport|passcode|password|\botp\b|\bbank|\bifsc\b|\bupi\b|"
                        r"\baccount (?:number|details)|\b(?:identity|id) (?:card|number|proof)|https?:|www\.|"
                        r"ಆಧಾರ್|ಬ್ಯಾಂಕ್|ಪಾಸ್‌?ವರ್ಡ್|ആധാർ|ബാങ്ക്|പാസ്‌?വേഡ്|ஆதார்|வங்கி|கடவுச்சொல்", re.I)


def _written_in(text: str, language: str) -> bool:
    script = _SCRIPT.get(language)
    letters = [ch for ch in text if ch.isalpha()]
    return script is None or 2 * sum(unicodedata.name(ch, "").startswith(script) for ch in letters) > len(letters)


def write_outreach(ctx, request: dict, language: str, history: list[dict]) -> OutreachMessage:
    known = [ctx.plot["submission"].get("fields", {}), ctx.plot["producer_name"],
             [m["body"] for m in history if m["direction"] == "in"]]

    def check(out: OutreachMessage) -> list[str]:
        both = f"{out.text}\n{out.english_gloss}"
        problems = _invented([both], *known) + _claims(both)
        if out.asks_for != [request["kind"]]:
            problems.append(f"asks_for must be exactly [{request['kind']!r}]: one request per message")
        if out.language != language or not _written_in(out.text, language):
            problems.append(f"`text` must be written in {language!r}, in its own script, and `language` must say so")
        if found := _NEVER_ASK.search(both):
            problems.append(f"a message never mentions {found[0]!r}: no identity, bank or password details, no links")
        return problems

    content = [_tag("request", request, 2000), _tag("language", language), _tag("grower", ctx.plot["producer_name"]),
               _tag("history", [{k: _cut(m[k] or "", 500) for k in ("direction", "body")} for m in history[-6:]])]
    try:
        return _ask(ctx, "liaison", "liaison_outbound", content, OutreachMessage, check)
    except BudgetExhausted as exc:
        return _by_rules(ctx, "liaison", str(exc), rules.write_outreach(ctx, request, language, history))


def read_reply(ctx, message: dict, pending: list[dict]) -> FarmerReplyParse:
    body = message["body"]
    if len(body) > READ_MAX:
        return _by_rules(ctx, "liaison", "message too long", rules.read_reply(ctx, message, pending))

    written = {float(n.replace(",", ".")): n for n in re.findall(r"\d+(?:[.,]\d+)*", body)
               if n.count(".") + n.count(",") < 2}

    def check(out: FarmerReplyParse) -> list[str]:
        area = out.declared_area_value
        return _invented(out.coordinate_texts, body) + (
            [f"the area {area:g} is not in the message"] if area is not None and area not in written else [])

    content = [_tag("message", body, READ_MAX), _tag("attachments", f"{len(message['blob_ids'])} image file(s)"),
               _tag("pending_request", [{"kind": p["kind"]} for p in pending])]
    try:
        out = _ask(ctx, "liaison", "liaison_inbound", content, FarmerReplyParse, check)
    except BudgetExhausted as exc:
        return _by_rules(ctx, "liaison", str(exc), rules.read_reply(ctx, message, pending))
    # Handed on as the grower wrote it, not as a float. `steps.reply` looks for the number's text in the message, where
    # "3", "2.50" and "9,6" are not "3.0", "2.5" and "9.6", and one it cannot find makes it drop the coordinates too.
    if out.declared_area_value is not None:
        out.declared_area_value = written[out.declared_area_value]
    if out.english_gloss and _invented([out.english_gloss], body):      # a reviewer reads it as the grower's words
        out.english_gloss = None
    return out
