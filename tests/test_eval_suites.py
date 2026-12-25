"""The suites that need a model: their scoring, on answers we choose. A suite that cannot see a fault proves nothing."""
import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping
from test_agents import answers, by_agent, model_bench, png
from test_llm import api, message  # noqa: F401
from test_supervisor import drain, submit

from understory.agents import model
from understory.config import region_pack
from understory.domain.models import LandRecordExtraction
from understory.eval import e3_records as e3
from understory.eval import e5_grounding as e5
from understory.eval import e7_canopy, run_all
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


def test_e3_the_unit_printed_beside_the_extent_is_not_a_misreading():
    """The record shows "2-15 (ಎಕರೆ-ಗುಂಟೆ)" and the Archivist is told to copy the cell. The truth holds the figure."""
    truth, _ = read({})
    for text, outcome in ((f"{truth.extent_text} (ಎಕರೆ-ಗುಂಟೆ)", "right"), ("99-39 (ಎಕರೆ-ಗುಂಟೆ)", "wrong"),
                          (f"{truth.extent_text} (3)", "wrong")):
        assert e3.compare(truth, truth.model_copy(update={"extent_text": text}))["extent"] == outcome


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
    with db.tx() as c:                                          # a figure among the limitations is a figure too
        narrative["documentary_assessment"] = narrative["documentary_assessment"].replace("2018", "2019")
        narrative["limitations"].append("The overlap of 99 % is on one map.")
        db.update_plot(c, pid, {"narrative": narrative})
    assert len(e5.measure([coh])["ungrounded_figures_shipped"]) == 2
    assert "1 without a measured fact" in run_all.e5(result | {
        "ungrounded_figures_shipped": shipped, "ground_truth": "mechanical"})[0]


# ---------------------------------------------------------------- E7 ----

def series(loss=False, greened=(), baseline=True, seasons=6) -> dict:
    return {"contradictions": list(greened), "change": {"material_persistent_loss": loss, "baseline_valid": baseline,
                                                        "post_seasons_valid": seasons}}


def test_e7_an_unusable_series_never_counts_as_no_loss():
    assert e7_canopy.outcome(series(), 2) == "no loss seen"
    assert e7_canopy.outcome(series(loss=True, greened=["CANOPY_OPENED_THEN_GREENED"]), 2) == "flag stands"
    for doubt in (series(greened=["CANOPY_OPENED_THEN_GREENED"]), series(baseline=False), series(seasons=1)):
        assert e7_canopy.outcome(doubt, 2) == "sent to a person"


def test_e7_leaves_unread_sites_out_of_the_shares_and_counts_them():
    def row(group, outcome, umd=None, first=None):
        return {"group": group, "outcome": outcome, "umd_year": umd, "first_loss_season": first}
    got = e7_canopy.summarise([row("loss", "flag stands", 2022, 2023), row("loss", "flag stands", 2022, 2025),
                               row("loss", "no loss seen", 2021), row("loss", "not read", 2021),
                               row("farm", "no loss seen")])
    assert got["loss"]["sites"] == 4 and got["loss"]["read"] == 3 and got["loss"]["flag_stands"]["sites"] == 2
    assert got["dated"] == {"sites": 2, "same_or_next_season": 1}
    assert got["farm"]["no_loss_seen"]["sites"] == 1
    assert e7_canopy.interval(8, 10) == [0.49, 0.943]          # Wilson's interval for 8 of 10, from a textbook table


def test_e7_draws_loss_patches_by_size_and_farms_without_loss(tmp_path, monkeypatch):
    code = np.zeros((100, 100), "uint8")
    code[10:14, 10:14], code[40:42, 40:42], code[60:75, 60:75], code[80:84, 10:14] = 22, 23, 24, 19
    transform = from_origin(75.0, 13.0, 0.00025, 0.00025)       # the loss layer's own 30 m cells
    with rasterio.open(tmp_path / "loss.tif", "w", driver="GTiff", height=100, width=100, count=1, dtype="uint8",
                       crs="EPSG:4326", transform=transform) as dst:
        dst.write(code, 1)

    def square(row, col, n=4):
        west, north = transform * (col, row)
        return mapping(box(west, north - n * 0.00025, west + n * 0.00025, north))
    (tmp_path / "data/candidates").mkdir(parents=True)
    (tmp_path / "data/candidates/osm_orchards_x.geojson").write_text(json.dumps({"features": [
        {"geometry": square(30, 80)}, {"geometry": square(11, 11)}, {"geometry": square(80, 10)}]}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(e7_canopy, "DRAWN", 1)
    monkeypatch.setattr(e7_canopy, "region_pack", lambda _: {
        "_dir": str(tmp_path), "screening_layers": {"tree_cover_loss": {"primary": {"file": "loss.tif"}}}})
    got = e7_canopy.draw("x")
    assert got["properties"]["loss_patches_to_draw_from"] == 1            # one is too small, one too large, one too old
    assert [(f["properties"]["group"], f["properties"]["umd_year"]) for f in got["features"]] == \
        [("loss", 2022), ("farm", None), ("farm", None)]                  # the farm over the 2022 patch is left out


def test_e7_measures_a_site_and_waits_out_a_failed_read(monkeypatch):
    change = {"material_persistent_loss": True, "baseline_valid": True, "post_seasons_valid": 6,
              "persistent_loss_ha": 1.234, "first_loss_season": 2023, "canopy_frac_baseline": 0.9}
    answers = [e7_canopy.ToolUnavailable("timed out"), SimpleNamespace(payload={
        "change": change, "contradictions": [], "opened_then_greened_ha": 0.0})]

    def series_tool(ctx, args):
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(e7_canopy, "s2_timeseries", series_tool)
    monkeypatch.setattr(e7_canopy.time, "sleep", lambda s: None)
    site = {"geometry": mapping(box(75.7, 12.4, 75.702, 12.402)),
            "properties": {"id": "loss-01", "group": "loss", "umd_year": 2022}}
    row = e7_canopy.measure(site, "kodagu")
    assert (row["outcome"], row["persistent_loss_ha"], row["first_loss_season"]) == ("flag stands", 1.23, 2023)
    answers[:] = [e7_canopy.ToolUnavailable("down")] * 6
    assert e7_canopy.measure(site, "kodagu")["outcome"] == "not read"
