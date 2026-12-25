"""The only writer of plot state. Claims a job, runs its step, and commits state, events and the next job together."""
from __future__ import annotations

import logging
import random
import socket
import threading
import time
import uuid

import sqlalchemy.exc

from ..config import policy, region_pack, settings
from ..db import store
from . import states as st
from .context import Outcome, StepContext, Tool, ToolUnavailable
from .steps import STEPS

log = logging.getLogger("understory.supervisor")


class Deferred(RuntimeError):
    """A dependency is known to be down (its breaker is open). Wait without spending an attempt."""

    def __init__(self, reason: str, delay_s: float = 60):
        super().__init__(reason)
        self.delay_s = delay_s


MAX_WAITS = 30          # for a source that is down: about three hours, then the plot fails where people can see it


def backoff_s(attempt: int, exc: Exception | None = None) -> float:
    """Exponential backoff with jitter. A data source that is down gets longer waits, from 15 s to 10 minutes."""
    if isinstance(exc, ToolUnavailable):
        return random.uniform(1, 2) * min(300, 15 * 2 ** (attempt - 1))
    return random.uniform(0.5, min(60, 2 * 2 ** attempt))


def commit(job: dict, plot: dict, out: Outcome) -> bool:
    """Apply an outcome. False when this attempt no longer holds the job or the plot moved on meanwhile."""
    with store.tx() as c:
        if not store.still_owned(c, job):
            return False
        now = store.plot(c, plot["id"], lock=True)
        if now is None or (now["state"], now["revision"]) != (plot["state"], plot["revision"]):
            store.finish(c, job["id"])
            return False
        fields, state = dict(out.fields), now["state"]
        if out.revision_origin:
            store.clear_facts(c, plot["id"])
            fields["revision"] = now["revision"] + 1
            # What was decided about the earlier boundary says nothing about this one. The events keep it.
            fields = dict.fromkeys(("verdict", "decision", "narrative", "challenge")) | fields
            store.add_revision(c, plot["id"], fields["revision"], fields.get("geometry", now["geometry"]),
                               fields.get("declared_area_ha", now["declared_area_ha"]), out.revision_origin)
        for type_, actor, payload in out.events:
            store.append_event(c, plot["id"], type_, actor, payload)
        for n, new in enumerate(out.path):
            st.assert_transition(state, new)
            last = n == len(out.path) - 1
            store.append_event(c, plot["id"], "STATE_CHANGED", out.actor, out.note if last else {}, state, new)
            state = new
        if out.path:
            fields["state"] = state
        store.update_plot(c, plot["id"], fields)
        if out.message:
            language, body, gloss = out.message
            mid = store.add_message(c, plot["id"], "out", language, body, gloss)
            store.append_event(c, plot["id"], "MESSAGE", "liaison",
                               {"direction": "out", "message_id": mid, "language": language, "body": body,
                                "english_gloss": gloss})
        store.mark_processed(c, out.processed_messages, out.glosses)
        if now["state"] == st.AWAITING_FARMER and state != st.AWAITING_FARMER:
            store.cancel(c, plot["id"], "timeout")
            store.cancel(c, plot["id"], "outreach")
        store.finish(c, job["id"])          # before enqueueing: a step may ask to run itself again
        for step, delay in out.next:
            store.enqueue(c, plot["id"], step, delay)
        if state == st.AWAITING_FARMER and store.unread_messages(c, plot["id"]):
            store.enqueue(c, plot["id"], "reply")      # it arrived while this step was running
        return True


def fail(job: dict, plot: dict, exc: Exception) -> None:
    error = f"{type(exc).__name__}: {exc}"
    with store.tx() as c:
        if not store.still_owned(c, job):
            return
        if isinstance(exc, Deferred):
            store.reschedule(c, job["id"], exc.delay_s, error, refund_attempt=True)
            return
        down = isinstance(exc, ToolUnavailable)    # nothing is wrong with the job: waiting costs it no attempt
        count, most = (job["waits"] + 1, MAX_WAITS) if down else (job["attempts"], job["max_attempts"])
        dead = count >= most
        delay = getattr(exc, "retry_after", None) or backoff_s(count, exc)
        store.append_event(c, plot["id"], "ERROR", "supervisor",
                           {"step": job["step"], "wait" if down else "attempt": count, "error": error[:500],
                            "outcome": "dead-lettered" if dead else f"retrying in {delay:.0f} s"})
        if not dead:
            store.reschedule(c, job["id"], delay, error, refund_attempt=down, waited=down)
            return
        store.bury(c, job["id"], error)
        now = store.plot(c, plot["id"], lock=True)
        if st.FAILED in st.TRANSITIONS[now["state"]]:
            store.append_event(c, plot["id"], "STATE_CHANGED", "supervisor", {"step": job["step"]}, now["state"],
                               st.FAILED)
            store.update_plot(c, plot["id"], {"state": st.FAILED})


def run_once(worker: str, tools: dict[str, Tool]) -> bool:
    """Run one job if there is one. Returns whether there was."""
    with store.tx() as c:
        job = store.claim(c, worker)
        if job is None:
            return False
        plot = store.plot(c, job["plot_id"])
        cohort = store.cohort(c, plot["cohort_id"])
    if job["attempts"] > job["max_attempts"]:      # its worker died every time: stop handing it out
        fail(job, plot, RuntimeError("the worker went silent on every attempt"))
        return True
    step = STEPS[job["step"]]
    if plot["state"] not in step.valid_from:       # a duplicate or overtaken job is harmless
        with store.tx() as c:
            store.finish(c, job["id"])
        return True
    ctx = StepContext(plot, cohort, region_pack(cohort["region"]), policy(), job, tools)
    t0 = time.monotonic()
    try:
        ctx.emit("AGENT_STEP", step.actor, {"step": job["step"], "status": "started", "attempt": job["attempts"]})
        out = step.run(ctx)
        out.events.append(("AGENT_STEP", step.actor, {"step": job["step"], "status": "finished",
                                                      "latency_ms": int((time.monotonic() - t0) * 1000)}))
        commit(job, plot, out)
    except Exception as exc:                       # noqa: BLE001 - every failure is recorded and retried or buried
        log.warning("job %s (%s %s) failed: %s", job["id"], job["step"], plot["id"], exc,
                    exc_info=not isinstance(exc, Deferred))
        fail(job, plot, exc)
    return True


class Pool:
    """Worker threads plus the sweeper."""

    def __init__(self, tools: dict[str, Tool], size: int | None = None):
        self.tools, self.size = tools, size or settings().worker_concurrency
        self.stop = threading.Event()
        self.name = f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"
        self.threads = [threading.Thread(target=self._work, args=(f"{self.name}-{n}",), daemon=True)
                        for n in range(self.size)]
        self.threads.append(threading.Thread(target=self._sweep, daemon=True))

    def start(self) -> Pool:
        for t in self.threads:
            t.start()
        return self

    def _guard(self, fn, idle_s: float) -> None:
        while not self.stop.is_set():
            try:
                busy = fn()
            except sqlalchemy.exc.SQLAlchemyError as exc:      # database down: pause and try again
                log.error("database error, pausing: %s", exc.__class__.__name__)
                busy = self.stop.wait(3)
            if not busy:
                self.stop.wait(idle_s)

    def _work(self, name: str) -> None:
        self._guard(lambda: run_once(name, self.tools), 0.5)

    def _sweep(self) -> None:
        def once() -> bool:
            with store.tx() as c:
                if n := store.sweep(c, settings().job_visibility_timeout_s):
                    log.warning("returned %s silent jobs to the queue", n)
                if settings().demo_mode and (n := store.purge_visitors(c, settings().visitor_data_hours)):
                    log.info("deleted %s expired visitor cohorts", n)
            return False
        self._guard(once, 15)

    def join(self, timeout: float = 30) -> None:
        self.stop.set()
        deadline = time.monotonic() + timeout
        for t in self.threads:
            t.join(max(0, deadline - time.monotonic()))
