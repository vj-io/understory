"""What the steps do with agents that misbehave, run out of budget, or are not needed."""
from types import SimpleNamespace

import pytest
from test_supervisor import RECORD, Bench, drain, get, submit

from understory.agents import rules
from understory.config import settings
from understory.domain.models import AdjudicationNarrative, ChallengeFinding, ChallengeReport
from understory.workflow import inbox, steps


@pytest.fixture
def bench():
    return Bench()


@pytest.fixture
def agents(monkeypatch):
    """The rules-only agents, any of which a test may replace; `asked` counts the narrator's and challenger's calls."""
    asked = []

    def narrate(*_):
        asked.append("narrate")
        return AdjudicationNarrative(opinion="REBUTTAL_READY", opinion_reason="r", summary="No persistent loss seen.",
                                     canopy_assessment="c", documentary_assessment="d", limitations=[],
                                     cited_evidence=[])

    def challenge(*_):
        asked.append("challenge")
        return ChallengeReport(findings=[], stands=True)
    stand_in = SimpleNamespace(**vars(rules) | {"narrate": narrate, "challenge": challenge, "asked": asked})
    monkeypatch.setattr(steps, "agents", lambda: stand_in)
    return stand_in


def with_record(db, bench):
    _, [pid] = submit(db)
    drain(db, bench)
    bench.document = RECORD
    inbox.grower_reply(pid, "here it is", [(b"img", "image/png")])
    drain(db, bench)
    return get(db, pid)


def test_a_boundary_the_grower_did_not_write_is_ignored(db, bench, agents):
    _, [pid] = submit(db)
    drain(db, bench)
    before, _ = get(db, pid)
    made_up = "12.500001, 75.800001 | 12.500001, 75.801001 | 12.501001, 75.801001"
    read = rules.read_reply
    agents.read_reply = lambda *a: read(*a).model_copy(update={
        "intent": "sent_coordinates", "coordinate_texts": [made_up], "declared_area_value": "99",
        "declared_area_unit": "hectare"})
    inbox.grower_reply(pid, "I will walk the land again next week", [])
    drain(db, bench)
    after, events = get(db, pid)
    assert after["geometry"] == before["geometry"] and after["declared_area_ha"] == before["declared_area_ha"]
    assert after["state"] == "AWAITING_FARMER" and "reply" not in after["submission"]
    [step] = [e["payload"] for e in events if e["payload"].get("step") == "reply" and "ignored_numbers" in e["payload"]]
    assert "99" in step["ignored_numbers"] and len(step["ignored_numbers"]) > 1


def test_nobody_writes_a_narrative_while_evidence_is_missing(db, bench, agents):
    _, [pid] = submit(db)
    drain(db, bench)
    p, _ = get(db, pid)
    assert p["verdict"] == "NEEDS_EVIDENCE" and p["narrative"] is None and agents.asked == []


def test_a_rebuttal_is_explained_and_challenged_once(db, bench, agents):
    p, _ = with_record(db, bench)
    assert p["verdict"] == "REBUTTAL_READY" and agents.asked == ["narrate", "challenge"]
    assert p["narrative"] and p["challenge"]["stands"] and "narrative_unavailable" not in p["decision"]


def test_an_upheld_flag_is_explained_and_not_challenged(db, bench, agents):
    bench.change |= {"material_persistent_loss": True, "persistent_loss_ha": 1.2, "first_loss_season": 2023}
    _, [pid] = submit(db)
    drain(db, bench)
    p, _ = get(db, pid)
    assert p["verdict"] == "FLAG_UPHELD" and agents.asked == ["narrate"] and p["challenge"] is None


@pytest.mark.parametrize("findings", [[], [ChallengeFinding(code="OTHER", detail="d", evidence_ids=[])]])
def test_an_objection_stops_the_rebuttal(db, bench, agents, findings):
    agents.challenge = lambda *_: ChallengeReport(findings=findings, stands=False)
    p, _ = with_record(db, bench)
    assert (p["state"], p["verdict"], p["decision"]["rule"]) == ("IN_REVIEW", "INCONCLUSIVE", "R-CONTRA")


def test_without_budget_the_policy_still_decides_and_says_there_is_no_narrative(db, bench, agents, monkeypatch):
    monkeypatch.setattr(settings(), "plot_token_budget", 0)
    p, _ = with_record(db, bench)
    assert p["verdict"] == "REBUTTAL_READY" and p["state"] == "IN_REVIEW"
    assert agents.asked == [] and p["narrative"] is None
    assert p["decision"]["narrative_unavailable"] == "token budget exhausted"
