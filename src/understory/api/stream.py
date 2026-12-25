"""Live events of a cohort as server-sent events.

An event is stamped before its transaction commits, so a later poll can turn up an earlier time. Every poll
therefore looks back `OVERLAP` behind the newest event seen and drops what this connection has already sent.
A transaction open for longer than that would be missed by a live connection; the plot page still has it.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import UTC, datetime, timedelta

import anyio
import sqlalchemy.exc
from sse_starlette import EventSourceResponse, ServerSentEvent
from starlette.concurrency import run_in_threadpool

from ..db import store
from . import views
from .problems import Problem

log = logging.getLogger("understory.api")

OVERLAP = timedelta(seconds=10)
POLL_S = 1.0
PING_S = 15
MAX_STREAMS = 100
MAX_STREAMS_PER_VISITOR = 6
PAGE = 500
open_streams: Counter[str] = Counter()            # by visitor


def cursor(e: dict) -> str:
    return f"{e['created_at'].astimezone(UTC).isoformat(timespec='microseconds')}|{e['plot_id']}|{e['seq']}"


def parse_cursor(text: str) -> tuple[datetime, str, int]:
    try:
        at, plot_id, seq = text.split("|")
        when = datetime.fromisoformat(at)
        if when.tzinfo is None or "\x00" in plot_id or not 0 <= int(seq) < 2**31:
            raise ValueError(text)
        return max(when, datetime(2000, 1, 1, tzinfo=UTC)), plot_id, int(seq)   # room to subtract the overlap
    except (ValueError, OverflowError) as exc:
        raise Problem(422, "BAD_CURSOR", "The cursor is not one this server issued") from exc


class Tail:
    """What one connection has seen. `poll` returns the rows it has not."""

    def __init__(self, cohort_id: str, after: str | None):
        self.cohort_id, self.fresh = cohort_id, after is None
        self.high = parse_cursor(after)[0] if after else datetime.now(UTC)
        self.sent: dict[tuple[str, int], datetime] = {}

    def poll(self) -> list[dict]:
        out: list[dict] = []
        key = (self.high - OVERLAP, "", 0)
        with store.tx() as c:
            while True:                            # the whole window, however many pages
                rows = store.cohort_events(c, self.cohort_id, key, PAGE)
                for e in rows:
                    if (e["plot_id"], e["seq"]) not in self.sent:
                        self.sent[e["plot_id"], e["seq"]] = e["created_at"]
                        out.append(e)
                if len(rows) < PAGE:
                    break
                key = (rows[-1]["created_at"], rows[-1]["plot_id"], rows[-1]["seq"])
        self.high = max([self.high, *(e["created_at"] for e in out)])
        self.sent = {k: at for k, at in self.sent.items() if at >= self.high - OVERLAP}
        return out

    def prime(self) -> None:
        """Starting from now: what is already there counts as sent."""
        if self.fresh:
            self.poll()


def message(e: dict) -> ServerSentEvent:
    return ServerSentEvent(data=json.dumps(views.event(e), ensure_ascii=False), event="plot_event", id=cursor(e))


async def _events(tail: Tail):
    while True:
        try:
            rows = await run_in_threadpool(tail.poll)
        except sqlalchemy.exc.SQLAlchemyError as exc:
            log.warning("stream poll failed: %s", exc.__class__.__name__)
            rows = []
        for e in rows:
            yield message(e)
        await anyio.sleep(POLL_S)


class _Stream(EventSourceResponse):
    """Gives its slot back however the response ends, including a client that went away."""

    def __init__(self, visitor: str, *args, **kw):
        super().__init__(*args, **kw)
        self.visitor = visitor

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            _close(self.visitor)


def _close(visitor: str) -> None:
    open_streams[visitor] -= 1
    if open_streams[visitor] <= 0:
        del open_streams[visitor]


async def open_stream(cohort_id: str, after: str | None, visitor: str) -> EventSourceResponse:
    # Counted in the event loop with no await between the check and the increment, so the caps hold.
    tail = Tail(cohort_id, after)
    if open_streams.total() >= MAX_STREAMS or open_streams[visitor] >= MAX_STREAMS_PER_VISITOR:
        raise Problem(429, "TOO_MANY_STREAMS", "Too many live streams are open", headers={"Retry-After": "30"})
    open_streams[visitor] += 1
    try:
        await run_in_threadpool(tail.prime)
        return _Stream(visitor, _events(tail), ping=PING_S)
    except BaseException:
        _close(visitor)
        raise
