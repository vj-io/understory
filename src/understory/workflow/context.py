"""What a step is given: the plot, its evidence, and the only two ways to touch the outside world while running.

`emit` appends an audit event at once, so the board shows work as it happens. `run_tool` runs a tool through the
cache and stores what it returned. Neither can change plot state: that happens once, in the Supervisor's commit.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..db import store
from ..domain.models import EvidenceItem, FactModel
from ..dossier.claims import Fact


@dataclass
class ToolResult:
    kind: str                                     # evidence kind, e.g. "s2_timeseries"
    payload: dict[str, Any]
    facts: list[tuple] = field(default_factory=list)          # (id, value[, unit[, decimals]])
    blobs: list[tuple[bytes, str]] = field(default_factory=list)   # (content, media type)
    source: str | None = None                     # data source that answered
    outcome: str = "ok"                           # ok | fallback


@dataclass(frozen=True)
class Tool:
    """`fn(ctx, args)` returns a ToolResult. Raise `ToolUnavailable` when the data cannot be had right now."""
    name: str
    version: str
    fn: Callable[[StepContext, dict], ToolResult]
    uses_geometry: bool = True                    # part of the cache key: a moved boundary is a new question

    @property
    def id(self) -> str:
        return f"{self.name}@{self.version}"


class ToolUnavailable(RuntimeError):
    """A data source did not answer. The evidence round goes on without it and the Scout is told."""


@dataclass
class StepContext:
    plot: dict
    cohort: dict
    region: dict
    policy: dict
    job: dict
    tools: dict[str, Tool]

    @property
    def id(self) -> str:
        return self.plot["id"]

    @property
    def region_bbox(self) -> tuple[float, float, float, float]:
        return tuple(self.region["bbox"])

    def geometry_key(self) -> str:
        return store.sha256(store.canonical([self.plot["geometry"], self.plot["declared_area_ha"]]))

    def emit(self, type_: str, actor: str, payload: dict) -> None:
        with store.tx() as c:
            store.append_event(c, self.id, type_, actor, payload)
            store.touch(c, self.job)

    def facts(self) -> dict[str, Fact]:
        with store.tx() as c:
            return {f["id"]: Fact(f["id"], f["value"], f["unit"], f["decimals"], f["evidence_id"])
                    for f in store.facts(c, self.id)}

    def evidence(self) -> list[dict]:
        """Evidence that applies to the plot as it stands: items measured on an earlier boundary are left out."""
        with store.tx() as c:
            items = store.evidence(c, self.id)
        key = self.geometry_key()
        return [e for e in items if e["payload"].get("geometry_key") in (None, key)]

    def run_tool(self, name: str, args: dict | None = None, actor: str = "supervisor", why: str = "") -> dict:
        """Run one tool, or return what it returned before for the same inputs. Gives the evidence row."""
        tool, args = self.tools[name], args or {}
        key = self.geometry_key() if tool.uses_geometry else None
        inputs = store.sha256(store.canonical({"plot": self.id, "tool": tool.id, "args": args, "geometry": key}))
        with store.tx() as c:
            if hit := store.find_evidence(c, self.id, tool.id, inputs):
                store.put_facts(c, self.id, [FactModel(**f) for f in hit["payload"].get("facts", [])])
                store.log_tool_call(c, self.id, name, 0, True, "ok", hit["payload"].get("source"))
                return hit
        self.emit("TOOL_CALL", actor, {"tool": name, "args": args, "why": why, "status": "started"})
        t0 = time.monotonic()
        try:
            r = tool.fn(self, args)
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            with store.tx() as c:
                store.log_tool_call(c, self.id, name, ms, False, "error")
                store.append_event(c, self.id, "TOOL_CALL", actor,
                                   {"tool": name, "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:400]})
            raise
        ms, eid = int((time.monotonic() - t0) * 1000), store.new_id("ev")
        facts = [FactModel(id=f[0], value=store.plain(f[1]), unit=f[2] if len(f) > 2 else "",
                           decimals=f[3] if len(f) > 3 else 2, source=eid) for f in r.facts]
        with store.tx() as c:
            item = EvidenceItem(
                id=eid, plot_id=self.id, kind=r.kind, tool=tool.id, inputs_sha256=inputs,
                payload=store.plain(r.payload) | {"args": store.plain(args), "geometry_key": key, "source": r.source,
                                                  "facts": [f.model_dump() for f in facts]},
                blob_ids=[store.put_blob(c, b, m) for b, m in r.blobs], facts=facts, created_at=datetime.now(UTC))
            stored = store.put_evidence(c, item)
            store.log_tool_call(c, self.id, name, ms, False, r.outcome, r.source)
            store.append_event(c, self.id, "EVIDENCE_ADDED", actor,
                               {"tool": name, "kind": r.kind, "evidence_id": stored, "latency_ms": ms,
                                "source": r.source, "payload_sha256": store.sha256(store.canonical(item.payload)),
                                "blob_ids": item.blob_ids, "facts": {f.id: f.value for f in facts}})
            store.touch(c, self.job)
            return store.find_evidence(c, self.id, tool.id, inputs)


@dataclass
class Outcome:
    """What a step wants to happen. Applied in one transaction by the Supervisor, or not at all."""
    path: list[str] = field(default_factory=list)              # states to pass through, in order
    fields: dict[str, Any] = field(default_factory=dict)       # plot columns to set
    next: list[tuple[str, float]] = field(default_factory=list)    # (step, delay in seconds)
    actor: str = "supervisor"
    note: dict[str, Any] = field(default_factory=dict)         # payload of the state-change events
    events: list[tuple[str, str, dict]] = field(default_factory=list)
    message: tuple[str, str, str] | None = None                # outbound (language, body, English gloss)
    revision_origin: str | None = None                         # set when `fields` carries a new geometry
    processed_messages: list[int] = field(default_factory=list)
    glosses: dict[int, str] = field(default_factory=dict)     # English renderings of those messages
