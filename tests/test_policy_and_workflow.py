import itertools
from pathlib import Path

import numpy as np
import pytest

from understory.dossier.claims import Fact, UngroundedNarrative, bare_numbers, render
from understory.eo.change import ChangeParams, classify_change
from understory.policy.engine import (
    FLAG_UPHELD,
    INCONCLUSIVE,
    NEEDS_EVIDENCE,
    REBUTTAL_READY,
    VERDICTS,
    ChangeSummary,
    DocEvidence,
    EvidenceSummary,
    apply_model_opinion,
    decide,
    load_policy,
)
from understory.workflow import states as st

POLICY = load_policy(Path(__file__).resolve().parents[1] / "policy" / "adjudication.v1.yaml")
FLAGS = frozenset({"FOREST_2020_OVERLAP"})
STABLE = ChangeSummary(baseline_valid=True, post_seasons_valid=5, material_persistent_loss=False)
RTC = DocEvidence("land_record_crop_entry", on_or_before_cutoff=True, consistent=True)
PHOTO = DocEvidence("field_photo_mature_crop", on_or_before_cutoff=False, consistent=True)
RECEIPT = DocEvidence("dated_sales_record", on_or_before_cutoff=True, consistent=True)


def summary(change=STABLE, docs=(), contradictions=()):
    return EvidenceSummary(FLAGS, change, tuple(docs), tuple(contradictions))


# ---- policy scenarios (the table in docs/adjudication-policy.md) -----------

@pytest.mark.parametrize("name,s,verdict,rule", [
    ("stable canopy, land record <= cutoff", summary(docs=[RTC]), REBUTTAL_READY, "R-REBUT"),
    ("stable canopy, receipt + photo only", summary(docs=[RECEIPT, PHOTO]), NEEDS_EVIDENCE, "R-NEED"),
    ("stable canopy, two moderate items", summary(docs=[RECEIPT, DocEvidence("certification_audit", True, True)]),
     REBUTTAL_READY, "R-REBUT"),
    ("stable canopy, photos only", summary(docs=[PHOTO, PHOTO, PHOTO]), NEEDS_EVIDENCE, "R-NEED"),
    ("stable canopy, one receipt and many photos", summary(docs=[RECEIPT, PHOTO, PHOTO, PHOTO, PHOTO]),
     NEEDS_EVIDENCE, "R-NEED"),
    ("stable canopy, no documents", summary(), NEEDS_EVIDENCE, "R-NEED"),
    ("land record dated after cutoff", summary(docs=[DocEvidence("land_record_crop_entry", False, True)]),
     NEEDS_EVIDENCE, "R-NEED"),
    ("land record inconsistent with plot", summary(docs=[DocEvidence("land_record_crop_entry", True, False)]),
     NEEDS_EVIDENCE, "R-NEED"),
    ("contradiction raised", summary(docs=[RTC], contradictions=["AREA_EXCEEDS_RECORD"]), INCONCLUSIVE, "R-CONTRA"),
    ("too few clear seasons", summary(ChangeSummary(True, 1, False), [RTC]), INCONCLUSIVE, "R-DATA"),
    ("baseline cloudy", summary(ChangeSummary(False, 5, False), [RTC]), INCONCLUSIVE, "R-DATA"),
    ("persistent loss from 2023", summary(ChangeSummary(True, 5, True, 0.4, 2023), [RTC]), FLAG_UPHELD, "R-UPHOLD"),
    ("loss first seen 2021, date unresolved", summary(ChangeSummary(True, 5, True, 0.4, 2021, "unresolved"), [RTC]),
     INCONCLUSIVE, "R-DATE"),
    ("loss first seen 2021, dated after cutoff", summary(ChangeSummary(True, 5, True, 0.4, 2021, "post_cutoff"), [RTC]),
     FLAG_UPHELD, "R-UPHOLD"),
    ("loss first seen 2021, dated before cutoff", summary(ChangeSummary(True, 5, True, 0.4, 2021, "pre_cutoff"), [RTC]),
     REBUTTAL_READY, "R-REBUT"),
])
def test_policy_scenarios(name, s, verdict, rule):
    d = decide(s, POLICY)
    assert (d.verdict, d.rule) == (verdict, rule), name
    assert d.policy_version == 1


def test_documents_never_outweigh_persistent_loss():
    many = [RTC, RTC, RECEIPT, PHOTO, DocEvidence("commodity_board_registration", True, True)]
    assert decide(summary(ChangeSummary(True, 6, True, 1.2, 2024), many), POLICY).verdict == FLAG_UPHELD


def test_model_can_only_add_doubt():
    rebut = decide(summary(docs=[RTC]), POLICY)
    assert apply_model_opinion(rebut, INCONCLUSIVE, POLICY).verdict == INCONCLUSIVE
    assert apply_model_opinion(rebut, NEEDS_EVIDENCE, POLICY).moved_by_model
    assert apply_model_opinion(rebut, FLAG_UPHELD, POLICY).verdict == REBUTTAL_READY

    for start in (decide(summary(), POLICY),                                             # NEEDS_EVIDENCE
                  decide(summary(ChangeSummary(True, 1, False)), POLICY),                 # INCONCLUSIVE
                  decide(summary(ChangeSummary(True, 5, True, 0.4, 2023)), POLICY)):      # FLAG_UPHELD
        for opinion in VERDICTS:
            moved = apply_model_opinion(start, opinion, POLICY).verdict
            assert moved not in (REBUTTAL_READY,) or start.verdict == REBUTTAL_READY
            assert moved != FLAG_UPHELD or start.verdict == FLAG_UPHELD
    upheld = decide(summary(ChangeSummary(True, 5, True, 0.4, 2023)), POLICY)
    assert all(apply_model_opinion(upheld, o, POLICY).verdict == FLAG_UPHELD for o in VERDICTS)


def test_decide_refuses_unflagged_plots():
    with pytest.raises(ValueError):
        decide(EvidenceSummary(frozenset(), STABLE), POLICY)


# ---- state machine ----------------------------------------------------------

def test_happy_paths_are_legal():
    clear = [st.RECEIVED, st.NORMALIZED, st.GEO_VALID, st.SCREENED_CLEAR, st.PACKAGED]
    flagged = [st.RECEIVED, st.NORMALIZED, st.GEO_INVALID, st.GEO_VALID, st.SCREENED_FLAGGED, st.EVIDENCE_READY,
               st.ADJUDICATED, st.AWAITING_FARMER, st.EVIDENCE_READY, st.ADJUDICATED, st.IN_REVIEW, st.APPROVED,
               st.PACKAGED]
    for path in (clear, flagged):
        for a, b in itertools.pairwise(path):
            st.assert_transition(a, b)


@pytest.mark.parametrize("a,b", [
    (st.SCREENED_FLAGGED, st.PACKAGED),   # a flagged plot can never skip evidence and review
    (st.ADJUDICATED, st.PACKAGED),
    (st.ADJUDICATED, st.APPROVED),        # only a person approves
    (st.EVIDENCE_READY, st.APPROVED),
    (st.REJECTED, st.PACKAGED),
    (st.PACKAGED, st.RECEIVED),
])
def test_forbidden_shortcuts(a, b):
    with pytest.raises(st.IllegalTransition):
        st.assert_transition(a, b)


def test_every_route_from_flagged_to_packaged_passes_review_and_approval():
    """Within one screening (no re-intake), packaging a flagged plot requires a person."""
    def routes(node, seen):
        if node == st.PACKAGED:
            yield seen + [node]
            return
        for nxt in st.TRANSITIONS[node]:
            if nxt not in seen and nxt != st.RECEIVED:
                yield from routes(nxt, seen + [node])
    found = list(routes(st.SCREENED_FLAGGED, []))
    assert found and all(st.IN_REVIEW in r and st.APPROVED in r for r in found)


def test_flags_are_sticky_across_resubmission():
    """Re-intake is the only other way back to screening, and a past flag survives it."""
    assert st.screened_state(flagged_now=False, ever_flagged=True) == st.SCREENED_FLAGGED
    assert st.screened_state(flagged_now=True, ever_flagged=False) == st.SCREENED_FLAGGED
    assert st.screened_state(flagged_now=False, ever_flagged=False) == st.SCREENED_CLEAR
    assert st.after_adjudication(NEEDS_EVIDENCE) == st.AWAITING_FARMER
    assert st.after_adjudication(REBUTTAL_READY) == st.IN_REVIEW


# ---- canopy change ------------------------------------------------------------

SEASONS = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]
P = ChangeParams.from_policy(POLICY)


def stack(h=12, w=12, value=0.82):
    rng = np.random.default_rng(7)
    return value + rng.normal(0, 0.01, size=(len(SEASONS), h, w))


def test_stable_canopy():
    r = classify_change(stack(), SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert r.baseline_valid and r.post_seasons_valid == 6 and not r.material_persistent_loss
    assert r.persistent_loss_ha == 0 and r.plot_area_ha == pytest.approx(1.44)


def test_persistent_patch_from_2023_is_material():
    ndvi = stack()
    ndvi[4:, 2:6, 2:6] = 0.35                     # 16 px = 0.16 ha cleared in the 2023 season and never recovers
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert r.material_persistent_loss and r.first_loss_season == 2023
    assert r.largest_persistent_patch_ha == pytest.approx(0.16)


def test_transient_dip_is_not_loss():
    ndvi = stack()
    ndvi[4, 2:8, 2:8] = 0.40                      # shade lopped in 2023, canopy back by 2024
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert not r.material_persistent_loss and r.transient_dip_ha == pytest.approx(0.36)


def test_small_scattered_loss_is_not_material():
    ndvi = stack()
    for rr, cc in [(1, 1), (5, 9), (9, 3), (10, 10)]:
        ndvi[3:, rr, cc] = 0.3
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert r.persistent_loss_ha == pytest.approx(0.04) and not r.material_persistent_loss


def test_drop_in_latest_season_is_unconfirmed():
    ndvi = stack()
    ndvi[-1, :6, :6] = 0.3
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert not r.material_persistent_loss and r.unconfirmed_loss_ha == pytest.approx(0.36)


def test_cloud_gaps_reduce_valid_seasons_and_baseline():
    ndvi = stack()
    ndvi[2:7] = np.nan                            # five post seasons fully clouded
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert r.post_seasons_valid == 1
    ndvi = stack()
    ndvi[:2] = np.nan
    assert not classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P).baseline_valid


def test_non_canopy_baseline_cannot_lose_canopy():
    ndvi = stack(value=0.35)                      # open field at baseline
    ndvi[3:] = 0.1
    r = classify_change(ndvi, SEASONS, np.ones((12, 12), bool), 0.01, P)
    assert r.canopy_frac_baseline == 0 and r.persistent_loss_ha == 0


# ---- numbers by reference --------------------------------------------------------

FACTS = {
    "plot.area_ha": Fact("plot.area_ha", 1.84, "ha"),
    "s2.post_seasons": Fact("s2.post_seasons", 6, "seasons"),
    "doc.rtc.crop_year": Fact("doc.rtc.crop_year", "2018-19"),
}


def test_render_replaces_fact_tokens():
    out = render("Plot of [[f:plot.area_ha]] observed over [[f:s2.post_seasons]] by Sentinel-2; "
                 "coffee recorded for [[f:doc.rtc.crop_year]].", FACTS)
    assert out == "Plot of 1.84 ha observed over 6 seasons by Sentinel-2; coffee recorded for 2018-19."


def test_bare_numbers_and_unknown_facts_are_rejected():
    assert bare_numbers("Canopy was stable since 2020 across 1.8 ha.") == ["2020", "1.8"]
    with pytest.raises(UngroundedNarrative) as e:
        render("Loss of [[f:s2.loss_ha]] over 3 seasons.", FACTS)
    assert e.value.unknown_facts == ["s2.loss_ha"] and e.value.bare_numbers == ["3"]
