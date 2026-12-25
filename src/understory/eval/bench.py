"""Shared by the end-to-end suites: a throwaway database, and measuring tools whose answers a scenario sets.

The stand-ins replace satellite reads and document reading only. Queue, Supervisor, checks, policy engine, state
machine and audit trail are the real ones.
"""
from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from sqlalchemy import text

from ..config import settings
from ..db import store
from ..workflow import supervisor
from ..workflow.context import Tool, ToolResult

SCHEMA = Path(store.__file__).with_name("schema.sql")
SQUARE = [(12.421000, 75.731000), (12.421000, 75.732800), (12.422800, 75.732800), (12.422800, 75.731000)]
ROW = {"Grower name": "K. Bopanna", "Member No": "M-104", "Village": "Napoklu", "Taluk": "Madikeri",
       "District": "Kodagu", "Crop": "coffee", "Area": "9.6 acres",
       "Boundary": " | ".join(f"{a:.6f}, {b:.6f}" for a, b in SQUARE)}


@contextmanager
def scratch_database() -> Iterator[None]:
    """A new database for this run, dropped afterwards. The configured database is never written to."""
    home = settings().database_url.replace("postgresql+psycopg://", "postgresql://")
    name = f"understory_eval_{os.getpid()}"
    admin = psycopg.connect(home, autocommit=True, connect_timeout=5)
    admin.execute(f"CREATE DATABASE {name}")
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = settings().database_url.rsplit("/", 1)[0] + "/" + name
    settings.cache_clear()
    store.engine.cache_clear()
    try:
        with psycopg.connect(home.rsplit("/", 1)[0] + "/" + name) as c:
            c.execute(SCHEMA.read_text(encoding="utf-8"))
        yield
    finally:
        store.engine().dispose()
        store.engine.cache_clear()
        if previous is None:
            os.environ.pop("DATABASE_URL")
        else:
            os.environ["DATABASE_URL"] = previous
        settings.cache_clear()
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        admin.close()


def change(**kw) -> dict:
    return {"baseline_valid": True, "post_seasons_valid": 6, "material_persistent_loss": False,
            "persistent_loss_ha": 0.0, "first_loss_season": None,
            "valid_frac_by_season": {str(y): 1.0 for y in range(2019, 2027)}} | kw


def stand_in_tools(change_summary: dict, documents: dict[str, ToolResult], change_date: str) -> dict[str, Tool]:
    def t(name: str, result) -> Tool:
        return Tool(name, "stand-in", lambda ctx, args: result(args), uses_geometry=name != "read_document")
    return {x.name: x for x in (
        t("screen", lambda a: ToolResult("screening", {"flags": ["FOREST_2020_OVERLAP"], "forest_layer": "stand-in"},
                                         [("screen.forest_overlap_pct", 42.0, "%")])),
        t("s2_timeseries", lambda a: ToolResult("s2_timeseries", {"change": change_summary}, [
            ("s2.persistent_loss_ha", change_summary["persistent_loss_ha"], "ha")])),
        t("s2_chips", lambda a: ToolResult("s2_chips", {"chips": []})),
        t("landcover_context", lambda a: ToolResult("landcover", {})),
        t("neighbour_consistency", lambda a: ToolResult("neighbours", {})),
        t("s2_change_date", lambda a: ToolResult("s2_change_date", {"change_date_class": change_date})),
        t("read_document", lambda a: documents[a["blob_id"]]))}


def drain(tools: dict[str, Tool], limit: int = 80) -> None:
    """Run every job that is due now. The grower's 72-hour timeout stays in the queue."""
    for _ in range(limit):
        if not supervisor.run_once("eval", tools):
            with store.tx() as c:                   # a retry waits for real: bring it forward
                n = c.execute(text("UPDATE jobs SET run_after = now() WHERE status = 'queued' AND step <> 'timeout'"
                                   " AND run_after > now()")).rowcount
            if not n:
                return
    raise RuntimeError("the queue did not empty")


def stamp(suite: str) -> dict:
    """What every result file says about the run that produced it."""
    def git(*a: str) -> str:
        return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout.strip()
    s = settings()
    from ..config import policy
    return {"suite": suite, "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": git("rev-parse", "--short", "HEAD"),
            "uncommitted_code_changes": bool(git("status", "--porcelain", "--", "src", "policy")),
            "policy_version": policy()["version"],
            "models": {"fast": s.model_fast, "reasoning": s.model_reasoning} if s.models_enabled else None}
