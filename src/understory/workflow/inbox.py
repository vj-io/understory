"""What people do to a plot: a reviewer decides, a grower replies, an operator retries. Same rules as the Supervisor:
one transaction, checked against the transition table, with the event beside the change."""
from __future__ import annotations

from ..config import settings
from ..db import store
from . import states as st


class Refused(ValueError):
    """The request is understood and not allowed. `code` is stable, for the API."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code, self.detail = code, detail


def review(plot_id: str, reviewer: str, decision: str, justification: str) -> None:
    with store.tx() as c:
        p = store.plot(c, plot_id, lock=True)
        if p is None:
            raise Refused("PLOT_NOT_FOUND", "no such plot")
        if p["state"] != st.IN_REVIEW:
            raise Refused("PLOT_NOT_IN_REVIEW", f"the plot is in {p['state']}")
        if len(justification.strip()) < 20:
            raise Refused("JUSTIFICATION_REQUIRED", "write at least 20 characters on why")
        fields: dict = {}
        if decision == "approve":
            if p["verdict"] is None:
                raise Refused("NOT_ASSESSED", "the plot was never screened, so there is nothing to approve")
            if not store.screened_as_it_stands(c, p):
                raise Refused("BOUNDARY_NOT_SCREENED", "the boundary changed after the plot was screened")
            new, step = st.APPROVED, "package"
        elif decision == "reject":
            new, step = st.REJECTED, None
        elif decision == "request_evidence":
            if not p["ever_flagged"]:
                raise Refused("NOT_ASSESSED", "the plot was never screened: ask the grower for its boundary first")
            new, step = st.EVIDENCE_READY, "evidence"
            fields = {"evidence_rounds": min(p["evidence_rounds"], max(0, settings().max_evidence_rounds - 2)),
                      "open_requests": [{"kind": "land_record", "why": justification[:200], "text": None}]}
        else:
            raise Refused("UNKNOWN_DECISION", decision)
        override = decision == "approve" and p["verdict"] != "REBUTTAL_READY"
        st.assert_transition(p["state"], new)
        store.add_review(c, plot_id, reviewer, decision, justification, p["verdict"] or "NONE")
        store.append_event(c, plot_id, "REVIEW", f"reviewer:{reviewer}",
                           {"decision": decision, "justification": justification, "verdict_at_review": p["verdict"],
                            "override": override})
        store.append_event(c, plot_id, "STATE_CHANGED", f"reviewer:{reviewer}", {"decision": decision}, p["state"], new)
        store.update_plot(c, plot_id, {"state": new, **fields})
        if step:
            store.enqueue(c, plot_id, step)
        if decision != "request_evidence" and p["verdict"]:
            facts = {f["id"]: f["value"] for f in store.facts(c, plot_id)}
            store.add_precedent(c, store.cohort(c, p["cohort_id"])["region"], {
                "flags": p["flags"], "rule": p["decision"]["rule"], "contradictions": p["decision"]["contradictions"],
                "persistent_loss_ha": facts.get("s2.persistent_loss_ha"),
                "documents": [d["kind"] for d in p["decision"]["documents"]]}, p["verdict"], decision, justification,
                only_cohort=p["cohort_id"] if settings().demo_mode else None)


def grower_reply(plot_id: str, body: str, files: list[tuple[bytes, str]]) -> int:
    """Store one inbound message. `files` are already checked and re-encoded by the caller."""
    with store.tx() as c:
        p = store.plot(c, plot_id, lock=True)          # serialises with the Supervisor's commit on this plot
        if p is None:
            raise Refused("PLOT_NOT_FOUND", "no such plot")
        if p["state"] != st.AWAITING_FARMER:
            raise Refused("PLOT_NOT_WAITING", f"the plot is in {p['state']}, no reply is expected")
        blobs = [store.put_blob(c, data, media) for data, media in files]
        mid = store.add_message(c, plot_id, "in", p["language"], body, None, blobs)
        store.append_event(c, plot_id, "MESSAGE", "grower", {"direction": "in", "message_id": mid, "body": body,
                                                             "blob_ids": blobs})
        store.enqueue(c, plot_id, "reply")
        return mid


def retry_failed(plot_id: str) -> None:
    with store.tx() as c:
        p = store.plot(c, plot_id, lock=True)
        if p is None or p["state"] != st.FAILED:
            raise Refused("PLOT_NOT_FAILED", "only a failed plot can be retried")
        store.append_event(c, plot_id, "STATE_CHANGED", "supervisor", {"why": "manual retry"}, st.FAILED, st.RECEIVED)
        store.update_plot(c, plot_id, {"state": st.RECEIVED})
        store.enqueue(c, plot_id, "intake")
