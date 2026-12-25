"""Rules-only stand-ins for the seven agents, used when no model key is configured.

They keep the desk running end to end without a model: plots are still measured, screened and decided by the same
code. They do less than the agents do. They cannot read a photographed record, write in the grower's language, or
explain evidence in prose, and they say so instead of pretending. Events produced here carry `model: none`.
"""
from __future__ import annotations

import re

from ..domain.models import (
    AdjudicationNarrative,
    ChallengeReport,
    EvidencePlan,
    EvidenceRequest,
    FarmerReplyParse,
    IntakeField,
    IntakeOutput,
    LandRecordExtraction,
    OutreachMessage,
    PhotoAssessment,
    RepairPlan,
)

# Column headers seen on cooperative spreadsheets, lower-case, most specific first.
HEADERS: dict[str, tuple[str, ...]] = {
    "producer_ref": ("member no", "member number", "member id", "membership", "grower id", "farmer id", "ref",
                     "ಸದಸ್ಯ ಸಂಖ್ಯೆ", "അംഗ നമ്പർ", "உறுப்பினர் எண்"),
    "producer_name": ("grower name", "farmer name", "producername", "producer name", "producer", "grower", "farmer",
                      "name", "ಹೆಸರು", "പേര്", "பெயர்"),
    "village": ("village", "productionplace", "place", "ಗ್ರಾಮ", "ഗ്രാമം", "கிராமம்"),
    "subdistrict": ("taluk", "taluka", "subdistrict", "ತಾಲೂಕು", "താലൂക്ക്", "வட்டம்"),
    "district": ("district", "ಜಿಲ್ಲೆ", "ജില്ല", "மாவட்டம்"),
    "commodity": ("commodity", "crop", "ಬೆಳೆ", "വിള", "பயிர்"),
    "declared_area_unit": ("area unit", "unit", "ಅಳತೆ"),
    "declared_area_value": ("area", "extent", "acres", "hectares", "ವಿಸ್ತೀರ್ಣ", "വിസ്തീർണ്ണം", "பரப்பு"),
    "lat": ("latitude", "lat", "ಅಕ್ಷಾಂಶ", "അക്ഷാംശം", "அட்சரேகை"),
    "lon": ("longitude", "long", "lon", "lng", "ರೇಖಾಂಶ", "രേഖാംശം", "தீர்க்கரேகை"),
    "coordinates": ("coordinates", "boundary", "gps", "corners", "points", "location", "ನಿರ್ದೇಶಾಂಕ", "കോർഡിനേറ്റ്",
                    "ஆயத்தொலைவு"),
}
_AREA = re.compile(r"^\s*([\d.,-]+)\s*([^\d\s].*)?$")
_PAIR_SPLIT = re.compile(r"\s*[|\n]\s*|\s*;\s*(?=-?\d+\.\d+\s*,|\d+\s*[°º])")


def _one_space(text: str) -> str:
    """Runs of blanks as one, line breaks kept: a long run would make the patterns above and in `coords` crawl."""
    return re.sub(r"[^\S\n]+", " ", text)


def _match(fields: dict[str, str]) -> dict[str, str]:
    """Which submission column holds which value. Exact header first, then a header containing the word."""
    norm = {k: re.sub(r"[\s_]+", " ", str(k)).strip().lower() for k in fields}
    out: dict[str, str] = {}
    for exact in (True, False):
        for target, words in HEADERS.items():
            for k, h in norm.items():
                if target in out or k in out.values():
                    continue
                if any(h == w if exact else re.search(rf"(?<!\w){re.escape(w)}(?!\w)", h) for w in words):
                    out[target] = k
    return out


def intake(ctx, submission: dict) -> IntakeOutput:
    fields = {str(k): str(v).strip() for k, v in submission.get("fields", {}).items() if v not in (None, "")}
    cols = _match(fields)

    def field(name: str) -> IntakeField:
        col = cols.get(name)
        return IntakeField(value=fields.get(col) if col else None, source=f"column {col!r}" if col else "not found",
                           confidence="high" if col else "low")

    area, unit = field("declared_area_value"), field("declared_area_unit")
    if area.value and unit.value is None and (m := _AREA.match(str(area.value))) and m[2]:
        area, unit = (area.model_copy(update={"value": m[1]}), area.model_copy(update={"value": m[2]}))
    elif area.value and unit.value is None:
        header = cols["declared_area_value"].lower()
        guess = next((u for u in ("acre", "hectare", "gunta", "cent") if u in header), None)
        guess = guess or ("hectare" if re.search(r"\bha\b", header) else None)
        if re.fullmatch(r"\d+\s*-\s*\d+(\s*-\s*\d+)?", str(area.value)):
            guess = "A-G"
        unit = IntakeField(value=guess, source=f"column {cols['declared_area_value']!r}",
                           confidence="medium" if guess else "low")
    if "lat" in cols and "lon" in cols:
        texts = [_one_space(f"{fields[cols['lat']]}, {fields[cols['lon']]}")]
    elif "coordinates" in cols:
        texts = [t for t in _PAIR_SPLIT.split(_one_space(fields[cols["coordinates"]])) if t.strip()]
    else:
        texts = []
    return IntakeOutput(
        **{k: field(k) for k in ("producer_name", "producer_ref", "village", "subdistrict", "district", "commodity")},
        declared_area_value=area, declared_area_unit=unit, coordinate_texts=texts,
        geometry_kind="point" if len(texts) == 1 else "polygon" if len(texts) >= 3 else "unknown",
        language=ctx.region["languages"][0], unresolved=[])


ASKS = {
    "PRECISION_BELOW_6DP": "Please stand at each corner of the plot with location on and send the full numbers.",
    "POINT_FOR_PLOT_OVER_4HA": "This plot is larger than four hectares. Please walk its boundary and send each corner.",
    "AREA_IMPLAUSIBLE": "The mapped boundary covers far more land than one plot. Please walk the boundary again.",
    "AREA_MISMATCH": "The mapped boundary and the area on file do not agree. Please walk the boundary again.",
    "OUTSIDE_REGION": "The location we have is outside the district. Please send the location of the plot again.",
    "TOO_FEW_VERTICES": "We need at least three corners of the plot. Please walk the boundary and send each corner.",
}


def survey(ctx, issues: list[dict], geometry: dict, declared_area_ha: float | None, tried: list[str]) -> RepairPlan:
    errors = [i["code"] for i in issues if i["severity"] == "error" or i["code"] == "REPAIR_LOSSY"]
    asks = [ASKS.get(c, "Please walk the boundary of the plot and send each corner.") for c in errors]
    return RepairPlan(operations=[], ask_farmer=list(dict.fromkeys(asks))[:1],
                      rationale="Rules only: the verified repairs were already tried, so the grower is asked.")


def scout(ctx, view: dict) -> EvidencePlan:
    def req(tool: str, why: str, **args) -> EvidenceRequest:
        return EvidenceRequest(tool=tool, args=args, why=why)

    done, change = set(view["tools_done"]), view["change"]
    basics = [r for r in (req("s2_timeseries", "canopy series before and after the cutoff"),
                          req("s2_chips", "images for the reviewer"),
                          req("landcover_context", "what other maps say about this plot"),
                          req("neighbour_consistency", "how adjoining plots were assessed")) if r.tool not in done]
    # A round that a failed download cut short is finished first. A new boundary starts from nothing in any round.
    if basics and (view["round"] == 1 or change is None):
        return EvidencePlan(requests=basics)
    if change["material_persistent_loss"] and change["first_loss_season"] == view["straddling_season"] \
            and "s2_change_date" not in done:
        return EvidencePlan(requests=[req("s2_change_date", "the loss was first seen in the season across the cutoff")])
    if change["material_persistent_loss"]:
        return EvidencePlan(requests=[], done=True)
    if view["too_few_clear_seasons"] and not view["widened"]:
        return EvidencePlan(requests=[req("s2_timeseries", "too few clear seasons", widen_months=1)])
    if not view["documents"]:
        return EvidencePlan(requests=[req("request_documents", "canopy continuity alone does not show land use",
                                          kinds=["land_record"])])
    return EvidencePlan(requests=[], done=True)


def read_record(ctx, image: bytes, media_type: str) -> LandRecordExtraction | None:
    return None     # reading a photographed record needs a model; the plot goes to a person


def look_at_photo(ctx, image: bytes, media_type: str) -> PhotoAssessment | None:
    return None


def narrate(ctx, decision, facts, evidence, documents, precedents) -> AdjudicationNarrative | None:
    return None     # the dossier then shows the fact table and says no narrative was written


def challenge(ctx, narrative, facts, evidence, documents) -> ChallengeReport:
    return ChallengeReport(findings=[], stands=True)    # the coded checks in workflow/checks.py have already run


TEXT = {
    "land_record": "please send a clear photo of the whole page of your land record (RTC/Pahani) that shows the crop.",
    "registration": "please send a clear photo of your registration certificate.",
    "photos": "please take two photos inside the plot with location switched on and send them.",
    "boundary_walk": "please walk the edge of your plot with location switched on and send each corner.",
    "corner_coordinates": "please send the location of each corner of your plot.",
    "area": "please confirm the area of your plot.",
}


def write_outreach(ctx, request: dict, language: str, history: list[dict]) -> OutreachMessage:
    body = f"Hello {ctx.plot['producer_name']}, the buyer needs one more thing to accept your coffee: " \
           + (request.get("text") or TEXT[request["kind"]])
    return OutreachMessage(language="en", text=body, english_gloss=body, asks_for=[request["kind"]])


_COORD = re.compile(r"-?\d{1,3}\.\d+\s*[,;\s]\s*-?\d{1,3}\.\d+")


def read_reply(ctx, message: dict, pending: list[dict]) -> FarmerReplyParse:
    if coords := _COORD.findall(message["body"]):
        return FarmerReplyParse(intent="sent_coordinates", coordinate_texts=coords)
    if message["blob_ids"]:
        return FarmerReplyParse(intent="sent_document")
    if "?" in message["body"]:
        return FarmerReplyParse(intent="question", question_for_staff=message["body"][:500])
    return FarmerReplyParse(intent="unrelated")
