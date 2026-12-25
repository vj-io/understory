"""The suites that need a model: their scoring, on answers we choose. A suite that cannot see a fault proves nothing."""
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_agents import answers, by_agent, model_bench, png
from test_llm import api, message  # noqa: F401
from test_supervisor import drain, submit

from understory.agents import model
from understory.config import region_pack
from understory.domain.models import LandRecordExtraction
from understory.eval import e3_records as e3
from understory.eval import e5_grounding as e5
from understory.eval import run_all
from understory.workflow import inbox

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import make_synthetic_docs as docs  # noqa: E402


def spec(**edits) -> dict:
    return docs.random_spec(0, random.Random(3)) | {"crops": [("coffee", 2018)], "holder": "Bopanna"} | edits


def read(edits: dict, **change) -> tuple[LandRecordExtraction, LandRecordExtraction]:
    truth = docs.truth_for(spec(**change))
    return LandRecordExtraction.model_validate(truth), LandRecordExtraction.model_validate(truth | edits)


@pytest.mark.parametrize("edits, field, outcome", [
    ({}, "holder", "right"),
    ({"holder_names": ["Bopanna"]}, "holder", "right, other spelling"),
    ({"holder_names": ["Chengappa"]}, "holder", "wrong"),
    ({"holder_names": []}, "holder", "left empty"),
    ({"survey_number": "999/9"}, "survey_number", "wrong"),
    ({"survey_number": None}, "survey_number", "left empty"),
    ({"extent_system": "hectare"}, "extent", "wrong"),
    ({"extent_text": None}, "extent", "left empty"),
    ({"crop_entries": []}, "crop_years", "left empty"),
    ({"issue_date": "1999-01-01"}, "issue_date", "wrong")])
def test_e3_tells_a_wrong_value_from_an_empty_one(edits, field, outcome):
    result = e3.compare(*read(edits))
    assert result.pop(field) == outcome
    assert set(result.values()) == {"right"} and len(result) == 5             # and nothing else moved


def test_e3_a_value_the_document_does_not_show_is_wrong():
    truth, got = read({"survey_number": "12/3"}, kind="receipt", language="en")
    assert e3.values(truth)["survey_number"] == "" and e3.compare(truth, got)["survey_number"] == "wrong"
    assert "survey_number" not in e3.compare(truth, truth)


def test_e3_an_unusable_answer_is_empty_and_never_counts():
    truth, _ = read({})
    assert set(e3.compare(truth, None).values()) == {"left empty"}
    assert e3.counts(truth, truth) and not e3.counts(None, truth)


def test_e3_sees_a_year_misread_into_evidence(db, api):  # noqa: F811
    """A record for 2022 read as 2018 would let paper from after the cutoff count. Through the real model client."""
    truth, wrong = read({"crop_entries": docs.truth_for(spec())["crop_entries"]}, crops=[("coffee", 2022)])
    api.script = [message(wrong.model_dump(mode="json"))]
    got = model.read_record(SimpleNamespace(id=None, region=region_pack("kodagu")), png(), "image/png")
    assert not e3.counts(truth, truth) and e3.counts(got, truth)
    row = {"language": "kn", "level": "hard", "fields": e3.compare(truth, got), "unusable": False,
           "should_count": e3.counts(truth, truth), "counted": e3.counts(got, truth)}
    result = e3.score([row]) | {"ground_truth": "exact"}
    assert (result["wrongly_counted"], result["lost"], result["outcomes"]) == (1, 0, {"right": 5, "wrong": 1})
    line, detail = run_all.e3(result)
    assert "1 wrong; 1 records counted" in line and "| crop years | 0 | 0 | 0 | 1 |" in detail


def test_e5_checks_the_stored_narrative_and_sees_a_planted_figure(db, api):  # noqa: F811
    api.otherwise = by_agent(answers())
    bench = model_bench()
    coh, [pid] = submit(db)
    drain(db, bench)
    inbox.grower_reply(pid, "here", [(png(), "image/png")])
    drain(db, bench)
    result = e5.measure([coh])
    assert (result["narratives"], result["ungrounded_figures_shipped"]) == (1, []) and result["figures_shown"] > 0
    assert (result["first_drafts"], result["first_drafts_accepted"], result["given_up"]) == (1, 1, 0)

    with db.tx() as c:
        narrative = db.plot(c, pid)["narrative"]
        narrative["documentary_assessment"] = narrative["documentary_assessment"].replace("2019", "2018")
        db.update_plot(c, pid, {"narrative": narrative})
    shipped = e5.measure([coh])["ungrounded_figures_shipped"]
    assert len(shipped) == 1 and shipped[0].endswith("2018")
    assert "1 without a measured fact" in run_all.e5(result | {
        "ungrounded_figures_shipped": shipped, "ground_truth": "mechanical"})[0]
