"""Checks made by code on what the Archivist read, and the summary the policy engine decides on.

A document counts only when its holder, village and extent agree with the plot. Doubt found here becomes a
contradiction, which sends the plot to a person (rule R-CONTRA). Nothing here can clear a plot.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher

from ..config import settings
from ..domain.models import FactModel, LandRecordExtraction, PhotoAssessment
from ..geo.units import ACRE_HA, parse_acre_gunta
from ..geo.validate import as_polygon, geodesic_area_ha
from ..policy.engine import ChangeSummary, DocEvidence, EvidenceSummary

# Judgment values, not calibrated. They can only add doubt.
AREA_EXCEEDS_RECORD_RATIO = 1.25    # mapped area over recorded extent
NAME_MATCH, NAME_MISMATCH = 0.86, 0.60

_INDIC = ("KANNADA", "MALAYALAM", "TAMIL")


def latin(text: str) -> str:
    """Rough Latin spelling of Kannada, Malayalam or Tamil text, from Unicode character names. Not a transliteration
    standard: good enough to compare two spellings of one name."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFC", text):
        name = unicodedata.name(ch, "")
        script = next((s for s in _INDIC if name.startswith(s)), None)
        if script is None:
            out.append(ch)
            continue
        kind, _, sound = name.removeprefix(script + " ").rpartition(" ")
        sound = sound.lower()
        if kind.startswith("LETTER"):
            sound = re.sub(r"^c(?!h)", "ch", sound)          # Unicode's CA is the sound English writes "cha"
            out.append(sound if "CHILLU" not in kind else sound.rstrip("aeiou") or sound)
        elif kind == "VOWEL SIGN":
            if out and out[-1].endswith("a"):
                out[-1] = out[-1][:-1]
            out.append(sound)
        elif sound == "virama" or kind == "SIGN" and sound == "virama":
            if out and out[-1].endswith("a"):
                out[-1] = out[-1][:-1]
        elif sound == "anusvara":
            out.append("m")
    return "".join(out)


_INITIAL = re.compile(r"(?<![a-z])([a-z]{1,3}\.|[a-z](?![a-z]))")
_TITLES = {"smt", "sri", "shri", "dr", "mr", "mrs", "ms"}


def _skeleton(text: str, tamil: bool = False) -> str:
    """Consonants only, with the letters that spellings of South Indian names swap folded together. `tamil`: one of the
    two spellings is in Tamil, where one letter writes both the s of Somaiah and the ch of Chengappa."""
    t = _INITIAL.sub(" ", unicodedata.normalize("NFKD", latin(text)).lower())    # compared apart, see _initials
    t = re.sub(r"[^a-z ]", "", t)
    t = re.sub(r"c(?=[aour])", "k", t)                       # Cariappa and Kariappa
    t = re.sub(r"a*i+a+h\b|a+i+y*a+|a+yya+", "aYa", t)       # -aiah and -ayya are one ending; Appaiah is not Aiyappa
    for a, b in (("x", "ks"), ("sh", "s"), ("zh", "l"), ("ngng", "ng"), ("ch", "c"), ("w", "v"), ("j", "c"),
                 ("d", "t"), ("b", "p"), ("g", "k"), ("np", "mp"), ("mt", "nt"), ("mc", "nc"), ("mk", "nk")):
        t = t.replace(a, b)
    if tamil:
        t = t.replace("c", "s")
    words = t.split()
    return " ".join(re.sub(r"(.)\1+", r"\1", w[0] + re.sub(r"[aeiouhy]", "", w[1:])) for w in words)


def _initials(text: str) -> set[str]:
    """Initials of a name, folded: Kannada spells K as "ke" and M as "em"."""
    words = _INITIAL.findall(latin(text).lower())
    letters = (re.sub(r"[aeiou]+", "", w.strip(".")) or "a" for w in words if w.strip(".") not in _TITLES)
    return {w[0].translate(str.maketrans("cgw", "sjv")) for w in letters}


def similar(a: str | None, b: str | None) -> str:
    """match | mismatch | unclear, for two spellings of one name, in any of the supported scripts.

    Unclear is treated as doubt by the caller. A wrong "match" would let a stranger's record count, so K. Bopanna and
    M. Bopanna are unclear: they may be two people."""
    tamil = any(unicodedata.name(ch, "").startswith("TAMIL") for ch in (a or "") + (b or ""))
    x, y = _skeleton(a or "", tamil), _skeleton(b or "", tamil)
    if not x or not y:
        return "unclear"
    best = SequenceMatcher(None, x.replace(" ", ""), y.replace(" ", ""), autojunk=False).ratio()
    for w in x.split():                                      # one shared given name out of several is a match
        best = max(best, *(SequenceMatcher(None, w, v, autojunk=False).ratio() for v in y.split()
                           if min(len(w), len(v)) >= 3), 0.0)
    if best < NAME_MISMATCH:
        return "mismatch"
    first, second = _initials(a or ""), _initials(b or "")
    return "match" if best >= NAME_MATCH and not (first and second and not first & second) else "unclear"


def extent_ha(rec: LandRecordExtraction) -> float | None:
    # The unit is often printed beside the figure, "18-38 (acre-gunta)". Brackets that hold a figure stay: not a unit.
    text = re.sub(r"\([^()\d]*\)", "", rec.extent_text or "").strip()
    try:
        if rec.extent_system == "acre_gunta":
            return parse_acre_gunta(text)
        number = float(re.match(r"[\d.]+", text)[0])
        if rec.extent_system == "acre_cent":                 # "2.15" is 2 acres 15 cents
            return number * ACRE_HA
        if rec.extent_system == "hectare":
            return number
    except (ValueError, TypeError):
        pass
    return None


def crop_year_end(text: str, read: int) -> int:
    """Calendar year a crop year ends in, from the printed text. '2018-19' ends in 2019."""
    m = re.search(r"((?:19|20)\d{2})\s*[-/–]\s*(\d{4}|\d{2})\b", text)
    if not m:
        m1 = re.search(r"\b((?:19|20)\d{2})\b", text)
        return int(m1[1]) if m1 else read
    start, end = int(m[1]), m[2]
    year = int(end) if len(end) == 4 else start // 100 * 100 + int(end)
    return year + 100 if year < start else year


def mapped_area_ha(plot: dict) -> float | None:
    g = plot["geometry"]
    if g and g["type"] in ("Polygon", "MultiPolygon"):
        return geodesic_area_ha(as_polygon(g))
    return plot["declared_area_ha"]


def check_record(rec: LandRecordExtraction, plot: dict, cutoff: date) -> tuple[DocEvidence | None, list[str], dict]:
    """(what the policy may count, contradictions, details) for one record."""
    found: list[str] = []
    holders = [similar(h, plot["producer_name"]) for h in rec.holder_names]
    holder = "match" if "match" in holders else "unclear" if "unclear" in holders or not holders else "mismatch"
    village = similar(rec.village, plot["village"]) if rec.village and plot["village"] else "unclear"
    extent, area = extent_ha(rec), mapped_area_ha(plot)
    ratio = area / extent if extent and area else None
    if holder != "match":
        found.append("HOLDER_NAME_MISMATCH" if holder == "mismatch" else "HOLDER_NAME_UNCLEAR")
    if village == "mismatch":                                # a record without a village is common; a wrong one is not
        found.append("VILLAGE_MISMATCH")
    if ratio and ratio > AREA_EXCEEDS_RECORD_RATIO:
        found.append("AREA_EXCEEDS_RECORD")

    years = [crop_year_end(e.crop_year, e.year_end) for e in rec.crop_entries
             if e.crop_normalised.strip().lower() == plot["commodity"]]
    before = [y for y in years if y <= cutoff.year]
    if rec.document_type in ("rtc_pahani", "adangal"):
        kind, dated = "land_record_crop_entry", bool(before)
    elif rec.document_type == "registration_certificate":
        kind, dated = "commodity_board_registration", bool(rec.issue_date and rec.issue_date <= cutoff)
    elif rec.document_type == "sales_record":
        kind, dated = "dated_sales_record", bool(rec.issue_date and rec.issue_date <= cutoff)
    else:
        kind, dated = None, False
    detail = {"kind": kind or rec.document_type, "holder_match": holder, "village_match": village, "extent_ha": extent,
              "extent_vs_plot_ratio": ratio, "latest_crop_year": max(before) if before else None,
              "on_or_before_cutoff": dated, "issue_date": rec.issue_date.isoformat() if rec.issue_date else None}
    return DocEvidence(kind, dated, not found) if kind else None, found, detail


def summarise(plot: dict, evidence: list[dict], policy: dict, reused_blobs: set[str],
              extra: tuple[str, ...] = ()) -> tuple[EvidenceSummary, list[dict], list[FactModel]]:
    """Everything the policy engine sees, the checked documents, and the facts those checks produced.

    `extra` holds contradictions found elsewhere: by the overlap check or by the Challenger."""
    cutoff = date.fromisoformat(policy["cutoff_date"])
    contradictions: list[str] = list(extra)
    docs: dict[tuple, DocEvidence] = {}
    details: list[dict] = []
    facts: list[FactModel] = []

    series = [e for e in evidence if e["kind"] == "s2_timeseries"]
    change = ChangeSummary(False, 0, False)                  # nothing measured reads as "not enough data"
    if series:
        s = max(series, key=lambda e: (e["payload"]["args"].get("widen_months", 0), e["created_at"]))["payload"]
        dated = next((e["payload"]["change_date_class"] for e in evidence if e["kind"] == "s2_change_date"), None)
        ch = s["change"]
        change = ChangeSummary(ch["baseline_valid"], ch["post_seasons_valid"], ch["material_persistent_loss"],
                               ch["persistent_loss_ha"], ch["first_loss_season"], dated)
        contradictions += s.get("contradictions", [])
        clear = {int(k): v for k, v in ch["valid_frac_by_season"].items()}
        need = policy["change"]["min_valid_frac"]
        if change.baseline_valid and all(clear.get(y, 0) < need for y in (cutoff.year, cutoff.year + 1)):
            contradictions.append("IMAGERY_GAP_AT_CUTOFF")

    if "GEOMETRY_CHANGED_AFTER_FLAG" in plot["flags"]:
        contradictions.append("GEOMETRY_CHANGED_AFTER_FLAG")

    for n, e in enumerate((e for e in evidence if e["kind"] in ("land_record", "photo", "unread_document")), 1):
        p, blob = e["payload"], e["blob_ids"][0]
        row = {"n": n, "evidence_id": e["id"], "blob_id": blob, "contradictions": []}
        if blob in reused_blobs:
            row["contradictions"].append("EVIDENCE_FROM_OTHER_PLOT")
        if e["kind"] == "unread_document":
            row |= {"kind": "unread", "counted": False}
            row["contradictions"].append("DOCUMENT_NOT_READ")
        elif e["kind"] == "photo":
            photo = PhotoAssessment(**p["assessment"])
            if photo.exif_inside_plot is False:
                row["contradictions"].append("PHOTO_OUTSIDE_PLOT")
            supports = bool(photo.exif_inside_plot and photo.shows_commodity_plants == "yes"
                            and photo.apparent_maturity == "mature")
            row |= {"kind": "field_photo_mature_crop", "counted": False, "inside_plot": photo.exif_inside_plot}
            if supports and not row["contradictions"]:
                docs[("photo", blob)] = DocEvidence("field_photo_mature_crop", False, True)
            facts.append(FactModel(id=f"photo.{n}.inside_plot", source=e["id"], value={
                True: "inside the plot", False: "outside the plot", None: "no location in the file"
            }[photo.exif_inside_plot]))
        else:
            rec = LandRecordExtraction(**p["extraction"])
            doc, found, detail = check_record(rec, plot, cutoff)
            row["contradictions"] += found
            if rec.is_marked_synthetic and not settings().demo_mode:
                row["contradictions"].append("RECORD_IS_A_SAMPLE")
            row |= detail | {"synthetic": rec.is_marked_synthetic}
            counted = doc is not None and doc.on_or_before_cutoff and not row["contradictions"]
            row["counted"] = counted
            if doc is not None:
                # Two photos of one receipt are one receipt.
                same = (doc.kind, detail["issue_date"], detail["latest_crop_year"], rec.registration_number)
                docs[same] = DocEvidence(doc.kind, doc.on_or_before_cutoff, not row["contradictions"])
            for key, unit in (("kind", ""), ("extent_ha", "ha"), ("extent_vs_plot_ratio", ""), ("latest_crop_year", ""),
                              ("issue_date", "")):
                if detail[key] is not None:
                    name = "latest_crop_year_on_or_before_cutoff" if key == "latest_crop_year" else key
                    facts.append(FactModel(id=f"doc.{n}.{name}", value=detail[key], unit=unit, source=e["id"]))
        contradictions += row["contradictions"]
        details.append(row)

    flags = frozenset(plot["flags"])
    summary = EvidenceSummary(flags, change, tuple(docs.values()), tuple(dict.fromkeys(contradictions)))
    return summary, details, facts
