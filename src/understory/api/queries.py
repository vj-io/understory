"""SQL that only the HTTP layer needs. It belongs in db/store.py; kept here because that module has another owner."""
from __future__ import annotations

from sqlalchemy import Connection, text


def _all(c: Connection, sql: str, /, **p) -> list[dict]:
    return [dict(r) for r in c.execute(text(sql), p).mappings()]


def lock_live_runs(c: Connection) -> None:
    """Held to the end of the transaction, so counting and recording a run cannot interleave with another."""
    c.execute(text("SELECT pg_advisory_xact_lock(hashtext('understory.live_runs'))"))


def live_run_plots(c: Connection, visitor: str) -> tuple[int, int]:
    """Plots run live in the last 24 hours: by this visitor, and by everyone."""
    r = _all(c, """SELECT coalesce(sum(plots) FILTER (WHERE visitor = :v), 0)::int AS mine,
                   coalesce(sum(plots), 0)::int AS total FROM live_runs
                   WHERE created_at > now() - interval '24 hours'""", v=visitor)[0]
    return r["mine"], r["total"]


def add_live_run(c: Connection, visitor: str, plots: int) -> None:
    c.execute(text("INSERT INTO live_runs (visitor, plots) VALUES (:v, :n)"), {"v": visitor, "n": plots})


def stored_mb(c: Connection) -> float:
    return _all(c, "SELECT coalesce(sum(octet_length(bytes)), 0) / 1e6 AS mb FROM blobs")[0]["mb"]


def visitor_cohort(c: Connection, cohort_id: str) -> bool:
    return bool(_all(c, "SELECT 1 FROM plots WHERE cohort_id = :c AND submission->>'via' = 'visitor' LIMIT 1",
                     c=cohort_id))


def metrics(c: Connection) -> dict:
    plots = _all(c, "SELECT count(*)::int AS n FROM plots")[0]["n"]
    # A plot is "through" when it first reaches a state that waits for nobody or for a person.
    rate = _all(c, """
        WITH done AS (SELECT plot_id, min(created_at) AS at FROM events
                      WHERE to_state IN ('PACKAGED','IN_REVIEW','AWAITING_FARMER','REJECTED')
                        AND created_at > now() - interval '24 hours' GROUP BY plot_id)
        SELECT count(*)::int AS n,
               extract(epoch FROM max(done.at) - min(e.created_at))::float AS span
        FROM done JOIN events e ON e.plot_id = done.plot_id AND e.seq = 1""")[0]
    stages = _all(c, """
        SELECT payload->>'step' AS step, count(*)::int AS count,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY (payload->>'latency_ms')::float) AS p50,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY (payload->>'latency_ms')::float) AS p95
        FROM events WHERE type = 'AGENT_STEP' AND payload->>'status' = 'finished' AND payload ? 'latency_ms'
        GROUP BY 1 ORDER BY 1""")
    tokens = _all(c, """
        SELECT count(*)::int AS plots, avg(n)::float AS mean,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY n) AS p50, max(n)::int AS max
        FROM (SELECT sum(input_tokens + output_tokens) AS n FROM llm_calls WHERE plot_id IS NOT NULL
              GROUP BY plot_id) t""")[0]
    llm = _all(c, "SELECT outcome, count(*)::int AS n FROM llm_calls GROUP BY 1")
    tools = _all(c, "SELECT outcome, count(*)::int AS n FROM tool_calls GROUP BY 1")
    cache = _all(c, "SELECT coalesce(avg(cache_hit::int), 0)::float AS rate FROM tool_calls")[0]
    jobs = _all(c, """SELECT coalesce(sum(greatest(attempts - 1, 0)), 0)::int AS retries,
                      count(*) FILTER (WHERE status = 'dead')::int AS dead FROM jobs""")[0]
    llm_retries = _all(c, "SELECT coalesce(sum(retries), 0)::int AS n FROM llm_calls")[0]["n"]
    return {"plots_total": plots,
            "plots_per_hour": round(rate["n"] * 3600 / rate["span"], 1) if rate["span"] else 0,
            "stage_latency_ms": {s["step"]: {k: s[k] for k in ("count", "p50", "p95")} for s in stages},
            "tokens_per_plot": tokens if tokens["plots"] else {"plots": 0},
            "llm_outcomes": {r["outcome"]: r["n"] for r in llm},
            "tool_outcomes": {r["outcome"]: r["n"] for r in tools},
            "cache_hit_rate": cache["rate"], "retries": jobs["retries"] + llm_retries, "dead_jobs": jobs["dead"]}
