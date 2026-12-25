"""Name matching across scripts, and the document checks that rest on it."""
import itertools
from datetime import UTC, date, datetime

import pytest

from understory.config import policy, settings
from understory.domain.models import LandRecordExtraction
from understory.workflow.checks import check_record, crop_year_end, extent_ha, similar, summarise

PLACES = {"Madikeri": "ಮಡಿಕೇರಿ", "Napoklu": "ನಾಪೋಕ್ಲು", "Virajpet": "ವಿರಾಜಪೇಟೆ", "Kushalnagar": "ಕುಶಾಲನಗರ",
          "Somwarpet": "ಸೋಮವಾರಪೇಟೆ", "Ponnampet": "ಪೊನ್ನಂಪೇಟೆ", "Gonikoppal": "ಗೋಣಿಕೊಪ್ಪಲು", "Siddapura": "ಸಿದ್ದಾಪುರ",
          "Suntikoppa": "ಸುಂಟಿಕೊಪ್ಪ", "Shanivarasanthe": "ಶನಿವಾರಸಂತೆ", "Bhagamandala": "ಭಾಗಮಂಡಲ", "Ammathi": "ಅಮ್ಮತ್ತಿ",
          "Pollibetta": "ಪಾಲಿಬೆಟ್ಟ", "Kakkabbe": "ಕಕ್ಕಬ್ಬೆ", "Murnad": "ಮೂರ್ನಾಡು", "Chettalli": "ಚೆಟ್ಟಳ್ಳಿ",
          "Madapura": "ಮಾದಾಪುರ", "Srimangala": "ಶ್ರೀಮಂಗಲ", "Balele": "ಬಾಳೆಲೆ"}
PEOPLE = {"Kaveriappa": "ಕಾವೇರಪ್ಪ", "Muthanna": "ಮುತ್ತಣ್ಣ", "Bopanna": "ಬೋಪಣ್ಣ", "Ponnappa": "ಪೊನ್ನಪ್ಪ",
          "Subramani": "ಸುಬ್ರಮಣಿ", "Lakshmi": "ಲಕ್ಷ್ಮಿ", "Devaiah": "ದೇವಯ್ಯ", "Cariappa": "ಕಾರ್ಯಪ್ಪ", "Nanjamma": "ನಂಜಮ್ಮ",
          "Somaiah": "ಸೋಮಯ್ಯ", "Uthappa": "ಉತ್ತಪ್ಪ", "Ganapathy": "ಗಣಪತಿ", "Medappa": "ಮೇದಪ್ಪ", "Chinnappa": "ಚಿನ್ನಪ್ಪ",
          "Rukmini": "ರುಕ್ಮಿಣಿ", "Seetha": "ಸೀತಾ"}


@pytest.mark.parametrize("latin, kannada", [*PLACES.items(), *PEOPLE.items()])
def test_the_same_name_in_two_scripts_matches(latin, kannada):
    assert similar(kannada, latin) == "match"


@pytest.mark.parametrize("a, b", [("K. Bopanna", "Bopanna K"), ("Laxmi", "Lakshmi"), ("Muttanna", "Muthanna"),
                                  ("രാജൻ", "Rajan"), ("குமார்", "Kumar"), ("Smt. Nanjamma", "Nanjamma B.")])
def test_spelling_variants_match(a, b):
    assert similar(a, b) == "match"


@pytest.mark.parametrize("names", [PLACES, PEOPLE])
def test_different_names_almost_never_match(names):
    wrong = [(a, k) for (a, _), (_, k) in itertools.permutations(names.items(), 2) if similar(k, a) == "match"]
    assert len(wrong) <= 0.03 * len(names) * (len(names) - 1), wrong


def test_missing_names_are_unclear_not_matching():
    assert similar(None, "Bopanna") == similar("B. K.", "Bopanna") == similar("", "") == "unclear"


@pytest.mark.parametrize("text, read, want", [("2018-19", 2018, 2019), ("1999-00", 1999, 2000), ("2020", 2019, 2020),
                                              ("2019-2020", 2019, 2020), ("illegible", 2018, 2018)])
def test_crop_year(text, read, want):
    assert crop_year_end(text, read) == want


def test_every_figure_in_a_narrative_points_at_its_fact():
    from understory.dossier.claims import Fact, render, render_spans
    facts = {"a.x": Fact("a.x", 1.234, "ha"), "a.y": Fact("a.y", 2023)}
    t = "Loss of [[f:a.x]] since [[f:a.y]]."
    text, spans = render_spans(t, facts)
    assert text == render(t, facts) == "Loss of 1.23 ha since 2023."
    assert [(text[s["start"]:s["end"]], s["fact_id"]) for s in spans] == [("1.23 ha", "a.x"), ("2023", "a.y")]


@pytest.mark.parametrize("a, b", [("K. Bopanna", "M. Bopanna"), ("ಎಂ. ಬೋಪಣ್ಣ", "K. Bopanna")])
def test_different_initials_leave_doubt(a, b):
    assert similar(a, b) == "unclear"


@pytest.mark.parametrize("a, b", [("ಕೆ. ಬೋಪಣ್ಣ", "K. Bopanna"), ("ಎಂ. ಬೋಪಣ್ಣ", "M. Bopanna"), ("ಎ. ಬೋಪಣ್ಣ", "A. Bopanna")])
def test_the_same_initial_in_two_scripts_agrees(a, b):
    assert similar(a, b) == "match"


# ---- records -----------------------------------------------------------------

CUTOFF = date(2020, 12, 31)
PLOT = {"producer_name": "K. Bopanna", "village": "Napoklu", "commodity": "coffee", "flags": ["FOREST_2020_OVERLAP"],
        "declared_area_ha": 3.9, "geometry": {"type": "Point", "coordinates": [75.7, 12.4]}}
COFFEE = {"crop": "ಕಾಫಿ", "crop_normalised": "coffee", "crop_year": "2018-19", "year_end": 2019}
RECORD = {"document_type": "rtc_pahani", "script": "kn", "holder_names": ["ಬೋಪಣ್ಣ"], "village": "ನಾಪೋಕ್ಲು",
          "survey_number": "41/2", "extent_text": "9-24-00", "extent_system": "acre_gunta", "crop_entries": [COFFEE],
          "issue_date": "2020-02-11", "registration_number": None, "is_marked_synthetic": True}


def rec(**edit):
    return LandRecordExtraction(**RECORD | edit)


@pytest.mark.parametrize("text, system, want", [
    ("9-24-00", "acre_gunta", 3.885), ("2.15 acres", "acre_cent", 0.870), ("1.5", "hectare", 1.5),
    ("1.5", "unknown", None), ("illegible", "acre_cent", None), (None, "hectare", None)])
def test_extent_is_read_in_the_system_the_record_names(text, system, want):
    got = extent_ha(rec(extent_text=text, extent_system=system))
    assert got is want is None or got == pytest.approx(want, abs=0.001)


@pytest.mark.parametrize("edit, kind, dated, found", [
    ({}, "land_record_crop_entry", True, []),
    ({"document_type": "adangal"}, "land_record_crop_entry", True, []),
    ({"holder_names": ["ಕಾವೇರಪ್ಪ", "ಬೋಪಣ್ಣ"]}, "land_record_crop_entry", True, []),          # a joint holding
    ({"holder_names": ["ಕಾವೇರಪ್ಪ"]}, "land_record_crop_entry", True, ["HOLDER_NAME_MISMATCH"]),
    ({"holder_names": []}, "land_record_crop_entry", True, ["HOLDER_NAME_UNCLEAR"]),
    ({"holder_names": ["ಎಂ. ಬೋಪಣ್ಣ"]}, "land_record_crop_entry", True, ["HOLDER_NAME_UNCLEAR"]),
    ({"village": "ಸೋಮವಾರಪೇಟೆ"}, "land_record_crop_entry", True, ["VILLAGE_MISMATCH"]),
    ({"village": None}, "land_record_crop_entry", True, []),
    ({"extent_text": "3-10-00"}, "land_record_crop_entry", True, ["AREA_EXCEEDS_RECORD"]),
    ({"extent_text": "19-0-00"}, "land_record_crop_entry", True, []),               # the plot may be part of a holding
    ({"extent_text": None}, "land_record_crop_entry", True, []),
    ({"crop_entries": [COFFEE | {"crop_normalised": "paddy"}]}, "land_record_crop_entry", False, []),
    ({"crop_entries": [COFFEE | {"crop_year": "2020-21", "year_end": 2020}]}, "land_record_crop_entry", False, []),
    ({"document_type": "registration_certificate"}, "commodity_board_registration", True, []),
    ({"document_type": "registration_certificate", "issue_date": "2021-01-01"}, "commodity_board_registration", False,
     []),
    ({"document_type": "sales_record"}, "dated_sales_record", True, []),
    ({"document_type": "sales_record", "issue_date": "2020-12-31"}, "dated_sales_record", True, []),
    ({"document_type": "sales_record", "issue_date": None}, "dated_sales_record", False, []),
])
def test_what_a_record_may_count_as(edit, kind, dated, found):
    doc, contradictions, _ = check_record(rec(**edit), PLOT, CUTOFF)
    assert (doc.kind, doc.on_or_before_cutoff, doc.consistent, contradictions) == (kind, dated, not found, found)


@pytest.mark.parametrize("kind", ["tax_receipt", "other"])
def test_papers_the_policy_does_not_know_never_count(kind):
    assert check_record(rec(document_type=kind), PLOT, CUTOFF)[0] is None


# ---- the summary the policy decides on -----------------------------------------

def item(kind, payload, blob="b1", at=0):
    return {"id": f"ev_{kind}_{blob}_{at}", "kind": kind, "payload": {"args": {}} | payload, "blob_ids": [blob],
            "created_at": datetime(2026, 1, 1, 0, 0, at, tzinfo=UTC)}


def series(at=0, widen=None, clear=None, **change):
    return item("s2_timeseries", {"args": {"widen_months": widen} if widen else {}, "change": {
        "baseline_valid": True, "post_seasons_valid": 6, "material_persistent_loss": False, "persistent_loss_ha": 0.0,
        "first_loss_season": None, "valid_frac_by_season": {str(y): 1.0 for y in range(2019, 2027)} | (clear or {})}
        | change}, "map", at)


def photo(blob="p1", **edit):
    return item("photo", {"assessment": {"shows_commodity_plants": "yes", "shade_canopy_visible": "yes",
                                         "apparent_maturity": "mature", "exif_inside_plot": True, "notes": ""}
                          | edit}, blob)


def land(blob="b1", **edit):
    return item("land_record", {"extraction": RECORD | edit}, blob)


def summed(*items, reused=(), extra=(), plot=PLOT):
    return summarise(plot, list(items), policy(), set(reused), tuple(extra))


def test_nothing_measured_is_not_enough_data():
    s, _, _ = summed(land())
    assert not s.change.baseline_valid and s.change.post_seasons_valid == 0


def test_the_widened_series_wins_and_the_date_is_attached():
    dated = item("s2_change_date", {"change_date_class": "post_cutoff"})
    s, _, _ = summed(series(at=1, widen=1, post_seasons_valid=5), series(at=2, post_seasons_valid=1), dated)
    assert s.change.post_seasons_valid == 5 and s.change.change_date == "post_cutoff"


def test_contradictions_come_from_every_source():
    seen = item("s2_timeseries", series()["payload"] | {"contradictions": ["CANOPY_OPENED_THEN_GREENED"]}, "map")
    s, _, _ = summed(seen, extra=["DUPLICATE_OF"], plot=PLOT | {"flags": ["GEOMETRY_CHANGED_AFTER_FLAG"]})
    assert s.contradictions == ("DUPLICATE_OF", "CANOPY_OPENED_THEN_GREENED", "GEOMETRY_CHANGED_AFTER_FLAG")


@pytest.mark.parametrize("clear, gap", [({"2020": 0.0, "2021": 0.0}, True), ({"2020": 0.0}, False),
                                        ({"2021": 0.59}, False), ({}, False)])
def test_no_clear_view_on_either_side_of_the_cutoff_is_a_gap(clear, gap):
    assert ("IMAGERY_GAP_AT_CUTOFF" in summed(series(clear=clear))[0].contradictions) is gap


def test_a_record_counts_once_however_often_it_is_photographed():
    s, rows, facts = summed(series(), land("b1"), land("b2"))
    assert len(s.docs) == 1 and [r["counted"] for r in rows] == [True, True]
    assert {"doc.1.extent_ha", "doc.1.latest_crop_year_on_or_before_cutoff", "doc.2.kind"} <= {f.id for f in facts}


@pytest.mark.parametrize("evidence, reused, code", [
    (land(), ["b1"], "EVIDENCE_FROM_OTHER_PLOT"), (land(village="ಸೋಮವಾರಪೇಟೆ"), [], "VILLAGE_MISMATCH"),
    (item("unread_document", {"reason": "blurred"}), [], "DOCUMENT_NOT_READ"),
    (photo(exif_inside_plot=False), [], "PHOTO_OUTSIDE_PLOT")])
def test_a_doubtful_document_is_not_counted_and_says_why(evidence, reused, code):
    s, [row], _ = summed(series(), evidence, reused=reused)
    assert row["counted"] is False and s.contradictions == (code,) and row["contradictions"] == [code]
    assert not any(d.consistent and d.on_or_before_cutoff for d in s.docs)


@pytest.mark.parametrize("evidence, kept", [
    (photo(), 1), (photo(shows_commodity_plants="unclear"), 0), (photo(apparent_maturity="young"), 0),
    (photo(exif_inside_plot=None), 0)])
def test_only_a_located_photo_of_mature_plants_supports(evidence, kept):
    s, [row], [fact] = summed(series(), evidence)
    assert len(s.docs) == kept and row["counted"] is False and fact.id == "photo.1.inside_plot"
    assert all(d.kind == "field_photo_mature_crop" and not d.on_or_before_cutoff for d in s.docs)


@pytest.mark.parametrize("demo, counted, why", [("true", True, []), ("false", False, ["RECORD_IS_A_SAMPLE"])])
def test_a_generated_sample_counts_only_in_a_demonstration(monkeypatch, demo, counted, why):
    monkeypatch.setenv("DEMO_MODE", demo)
    settings.cache_clear()
    s, [row], _ = summed(series(), land(is_marked_synthetic=True))
    settings.cache_clear()
    assert (row["counted"], row["contradictions"], list(s.contradictions)) == (counted, why, why)


def test_a_reused_photo_supports_nothing():
    assert summed(series(), photo(), reused=["p1"])[0].docs == ()


@pytest.mark.parametrize("text, system, ha", [
    ("18-38 (ಎಕರೆ-ಗುಂಟೆ)", "acre_gunta", 7.669),       # as Sonnet 5.6 copied it from a sample record
    ("(acre-gunta) 18-38", "acre_gunta", 7.669),
    ("2.15 (acre-cent)", "acre_cent", 0.870),
    ("(ha) 2.15", "hectare", 2.15),
    ("18-38 (0-20 kharab)", "acre_gunta", None),        # a second area in the brackets: not ours to drop
])
def test_a_unit_printed_beside_the_extent_does_not_hide_it(text, system, ha):
    got = extent_ha(rec(extent_text=text, extent_system=system))
    assert got == (None if ha is None else pytest.approx(ha, abs=0.002))
