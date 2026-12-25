"""Service entry point: health endpoint and the built client.

This is the minimum that lets the image build, start and be deployed on day one
(spike S5). Cohort, plot, review and event-stream routes are added in tasks T17,
T25 and T26, following docs/openapi.yaml.
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="Understory", version="0.1.0")


def _db_reachable() -> bool:
    url = os.environ.get("DATABASE_URL")
    if not url:
        return False
    import psycopg

    try:
        with psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://"), connect_timeout=3) as conn:
            conn.execute("select 1")
        return True
    except (psycopg.Error, OSError):
        return False


@app.get("/api/healthz")
def healthz() -> dict:
    db = _db_reachable()
    return {
        "status": "ok" if db else "degraded",
        "db": db,
        "queue_depth": 0,  # replaced by a count of queued jobs in T10
        "region": os.environ.get("REGION", "kodagu"),
        "policy_version": 1,
    }


_static = Path(os.environ.get("STATIC_DIR", "static"))
if _static.is_dir():
    # Mounted last so /api routes take precedence.
    app.mount("/", StaticFiles(directory=_static, html=True), name="static")
