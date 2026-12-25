"""The per-plot state machine. One table, checked on every transition.

The Supervisor is the only writer of plot state. It calls `assert_transition`
inside the same database transaction that appends the event row, so an illegal
move can never be persisted.
"""
from __future__ import annotations

RECEIVED = "RECEIVED"
NORMALIZED = "NORMALIZED"
GEO_INVALID = "GEO_INVALID"
GEO_VALID = "GEO_VALID"
AWAITING_FARMER = "AWAITING_FARMER"
SCREENED_CLEAR = "SCREENED_CLEAR"
SCREENED_FLAGGED = "SCREENED_FLAGGED"
EVIDENCE_READY = "EVIDENCE_READY"
ADJUDICATED = "ADJUDICATED"
IN_REVIEW = "IN_REVIEW"
APPROVED = "APPROVED"
REJECTED = "REJECTED"
PACKAGED = "PACKAGED"
FAILED = "FAILED"

TRANSITIONS: dict[str, frozenset[str]] = {
    RECEIVED: frozenset({NORMALIZED, AWAITING_FARMER, FAILED}),
    NORMALIZED: frozenset({GEO_VALID, GEO_INVALID, FAILED}),
    GEO_INVALID: frozenset({GEO_VALID, AWAITING_FARMER, FAILED}),
    GEO_VALID: frozenset({SCREENED_CLEAR, SCREENED_FLAGGED, FAILED}),
    # A reply with new coordinates re-enters at intake (and is re-screened); documents go to evidence;
    # silence past the deadline goes to a person.
    AWAITING_FARMER: frozenset({RECEIVED, EVIDENCE_READY, IN_REVIEW, FAILED}),
    SCREENED_CLEAR: frozenset({PACKAGED}),
    SCREENED_FLAGGED: frozenset({EVIDENCE_READY, FAILED}),
    EVIDENCE_READY: frozenset({ADJUDICATED, FAILED}),
    # NEEDS_EVIDENCE parks the plot with the farmer; every other verdict goes to a person.
    ADJUDICATED: frozenset({AWAITING_FARMER, IN_REVIEW, EVIDENCE_READY}),
    IN_REVIEW: frozenset({APPROVED, REJECTED, EVIDENCE_READY}),
    APPROVED: frozenset({PACKAGED}),
    REJECTED: frozenset(),
    PACKAGED: frozenset(),
    FAILED: frozenset({RECEIVED}),  # manual retry from the dead-letter view
}
TERMINAL = frozenset({PACKAGED, REJECTED})
PARKED = frozenset({AWAITING_FARMER, IN_REVIEW, FAILED})
STATES = tuple(TRANSITIONS)


class IllegalTransition(RuntimeError):
    pass


def assert_transition(current: str, new: str) -> None:
    if current not in TRANSITIONS:
        raise IllegalTransition(f"unknown state {current!r}")
    if new not in TRANSITIONS[current]:
        raise IllegalTransition(f"{current} -> {new} is not allowed")


def screened_state(flagged_now: bool, ever_flagged: bool) -> str:
    """Flags are sticky. A plot that was ever flagged keeps the flagged route even
    if a later, corrected geometry screens clear; the Supervisor then records the
    flag GEOMETRY_CHANGED_AFTER_FLAG so a person sees why. This closes the
    "resubmit a shifted polygon until it passes" loophole.
    """
    return SCREENED_FLAGGED if (flagged_now or ever_flagged) else SCREENED_CLEAR


def after_adjudication(verdict: str) -> str:
    """Where a flagged plot goes once it has a verdict."""
    return AWAITING_FARMER if verdict == "NEEDS_EVIDENCE" else IN_REVIEW
