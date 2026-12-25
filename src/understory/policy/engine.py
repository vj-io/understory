"""The adjudication policy as code.

`decide` turns computed evidence into a verdict using only the versioned policy
file. `apply_model_opinion` is the single place a language model can influence a
verdict, and it can only add doubt: it can never produce REBUTTAL_READY or
FLAG_UPHELD, the two outcomes that assert something about the land.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REBUTTAL_READY = "REBUTTAL_READY"
NEEDS_EVIDENCE = "NEEDS_EVIDENCE"
INCONCLUSIVE = "INCONCLUSIVE"
FLAG_UPHELD = "FLAG_UPHELD"
VERDICTS = (REBUTTAL_READY, NEEDS_EVIDENCE, INCONCLUSIVE, FLAG_UPHELD)


@dataclass(frozen=True)
class ChangeSummary:
    baseline_valid: bool
    post_seasons_valid: int
    material_persistent_loss: bool
    persistent_loss_ha: float = 0.0
    first_loss_season: int | None = None
    change_date: str | None = None  # "post_cutoff" | "pre_cutoff" | "unresolved" | None


@dataclass(frozen=True)
class DocEvidence:
    kind: str
    on_or_before_cutoff: bool
    consistent: bool  # holder, village, survey number and extent agree with the plot


@dataclass(frozen=True)
class EvidenceSummary:
    flags: frozenset[str]
    change: ChangeSummary
    docs: tuple[DocEvidence, ...] = ()
    contradictions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    verdict: str
    rule: str
    reasons: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    evidence_score: float = 0.0
    policy_version: int = 0
    moved_by_model: bool = False


def load_policy(path: str | Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        policy = yaml.safe_load(fh)
    for key in ("version", "seasons", "change", "evidence", "model_may_move"):
        if key not in policy:
            raise ValueError(f"policy file is missing '{key}'")
    return policy


def evidence_score(docs: tuple[DocEvidence, ...], policy: dict) -> tuple[float, int]:
    """Documentary score and the number of supporting items.

    Only strong and moderate items that are consistent with the plot and dated on
    or before the cutoff add to the score. Supporting items (photos, neighbours,
    land-use layers) are counted for display and never add to it.
    """
    ev = policy["evidence"]
    weights, kinds = ev["weights"], ev["kinds"]
    score, supporting = 0.0, 0
    for d in docs:
        strength = kinds.get(d.kind)
        if strength is None or not d.consistent:
            continue
        if strength == "supporting":
            supporting += 1
        elif d.on_or_before_cutoff:
            score += weights[strength]
    return score, supporting


def decide(summary: EvidenceSummary, policy: dict) -> Decision:
    v = policy["version"]
    ch, cp, seasons = summary.change, policy["change"], policy["seasons"]
    if not summary.flags:
        raise ValueError("decide() is only called for flagged plots")

    if not ch.baseline_valid or ch.post_seasons_valid < cp["min_post_seasons"]:
        return Decision(INCONCLUSIVE, "R-DATA", ("INSUFFICIENT_CLEAR_OBSERVATIONS",),
                        ("WIDEN_IMAGERY_WINDOW",), policy_version=v)

    reasons: list[str] = []
    if ch.material_persistent_loss:
        unambiguous = (ch.first_loss_season is not None
                       and ch.first_loss_season >= seasons["first_unambiguous_post"])
        if unambiguous or ch.change_date == "post_cutoff":
            return Decision(FLAG_UPHELD, "R-UPHOLD", ("PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF",),
                            ("HUMAN_REVIEW",), policy_version=v)
        if ch.change_date == "pre_cutoff":
            reasons.append("CANOPY_CHANGE_PREDATES_CUTOFF")
        else:
            return Decision(INCONCLUSIVE, "R-DATE", ("CHANGE_DATE_STRADDLES_CUTOFF",),
                            ("LOCALIZE_CHANGE_DATE",), policy_version=v)
    else:
        reasons.append("NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF")

    if summary.contradictions:
        return Decision(INCONCLUSIVE, "R-CONTRA", tuple(reasons) + tuple(summary.contradictions),
                        ("HUMAN_REVIEW",), policy_version=v)

    score, _supporting = evidence_score(summary.docs, policy)
    if score >= policy["evidence"]["rebuttal_min_score"]:
        return Decision(REBUTTAL_READY, "R-REBUT", tuple(reasons) + ("PLANTATION_USE_DOCUMENTED_BEFORE_CUTOFF",),
                        ("CHALLENGE", "HUMAN_REVIEW"), score, v)
    return Decision(NEEDS_EVIDENCE, "R-NEED", tuple(reasons) + ("DOCUMENTARY_EVIDENCE_BELOW_THRESHOLD",),
                    ("REQUEST_DOCUMENTS",), score, v)


def apply_model_opinion(decision: Decision, opinion: str, policy: dict, reason: str = "MODEL_DOUBT") -> Decision:
    """Accept a model's verdict only if it adds doubt along the permitted moves."""
    if opinion == decision.verdict or opinion not in policy["model_may_move"].get(decision.verdict, []):
        return decision
    actions = ("HUMAN_REVIEW",) if opinion == INCONCLUSIVE else ("REQUEST_DOCUMENTS",)
    return Decision(opinion, decision.rule, decision.reasons + (reason,), actions,
                    decision.evidence_score, decision.policy_version, moved_by_model=True)
