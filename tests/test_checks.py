"""Name matching across scripts, and the document checks that rest on it."""
import itertools

import pytest

from understory.workflow.checks import crop_year_end, similar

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
