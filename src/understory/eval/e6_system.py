"""Suite E6: how a finished cohort run behaved, from the telemetry the run itself stored.

    python -m understory.eval.e6_system --cohort <id>

Reads the configured database and changes nothing. Waiting for growers and reviewers is not counted as work.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median, quantiles

from sqlalchemy import text

from ..db import store
from ..workflow import states as st
from .bench import stamp

PARKED = {st.AWAITING_FARMER, st.IN_REVIEW, st.PACKAGED, st.FAILED}


def spread(ms: list[int]) -> dict:
    p95 = quantiles(ms, n=20, method="inclusive")[18] if len(ms) > 1 else ms[0]
    return {"n": len(ms), "median_s": round(median(ms) / 1000, 2), "p95_s": round(p95 / 1000, 2)}


def measure(cohort_id: str) -> dict:
    with store.tx() as c:
        plots = store.cohort_plots(c, cohort_id)
        if not plots:
            raise SystemExit(f"no plots in cohort {cohort_id!r}")
        events = {p["id"]: store.plot_events(c, p["id"]) for p in plots}
        ids = {"ids": list(events)}
        tools = c.execute(text("SELECT tool, cache_hit, outcome, latency_ms FROM tool_calls"
                               " WHERE plot_id = ANY(:ids)"), ids).mappings().all()
        calls = c.execute(text("SELECT agent, model, outcome, count(*) n, sum(input_tokens) tin,"
                               " sum(output_tokens) tout, sum(retries) retries FROM llm_calls WHERE plot_id = ANY(:ids)"
                               " GROUP BY agent, model, outcome ORDER BY agent, model, outcome"), ids).mappings().all()

    steps, per_plot, errors, parked_at = defaultdict(list), [], Counter(), []
    for rows in events.values():
        done = [e["payload"] for e in rows if e["payload"].get("status") == "finished"]
        for p in done:
            steps[p["step"]].append(p["latency_ms"])
        per_plot.append(sum(p["latency_ms"] for p in done))
        errors.update(e["payload"].get("error", "blocked").split(":")[0] for e in rows if e["type"] == "ERROR")
        parked_at += [e["created_at"] for e in rows if e["to_state"] in PARKED][:1]
    start = min(rows[0]["created_at"] for rows in events.values())
    hours = (max(parked_at) - start).total_seconds() / 3600 if parked_at else None

    fresh = defaultdict(list)
    for t in tools:
        if not t["cache_hit"] and t["outcome"] != "error":
            fresh[t["tool"]].append(t["latency_ms"])
    return {
        "cohort": cohort_id, "plots": len(plots),
        "states": dict(Counter(p["state"] for p in plots)),
        "plots_that_reached_a_decision_point": len(parked_at),
        "plots_per_hour": round(len(parked_at) / hours, 1) if hours else None,
        "work_per_plot": spread(per_plot), "by_step": {k: spread(v) for k, v in sorted(steps.items())},
        "by_tool": {k: spread(v) for k, v in sorted(fresh.items())},
        "tool_calls": len(tools), "tool_calls_from_cache": sum(t["cache_hit"] for t in tools),
        "tool_fallbacks": sum(t["outcome"] == "fallback" for t in tools), "errors_by_cause": dict(errors),
        "model_calls": [dict(r) | {"tin": int(r["tin"]), "tout": int(r["tout"]), "retries": int(r["retries"])}
                        for r in calls],
        "chains_verified": sum(store.verify_chain(rows) for rows in events.values()),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", required=True)
    ap.add_argument("--run-commit", required=True, help="the commit the service ran when it made this cohort")
    ap.add_argument("--worker-threads", required=True, type=int, help="WORKER_CONCURRENCY of that service")
    ap.add_argument("--out", default="evaluation/results/e6_system.json")
    args = ap.parse_args()
    result = stamp("E6-system-behaviour") | {
        "ground_truth": "telemetry recorded by the run", "run_commit": args.run_commit,
        "worker_threads": args.worker_threads} | measure(args.cohort)
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
