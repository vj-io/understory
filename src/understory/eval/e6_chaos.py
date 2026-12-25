"""Suite E6, chaos part: break things on purpose while real worker processes run, and count what is lost.

    python -m understory.eval.e6_chaos

Workers are separate operating-system processes with the real queue and Supervisor. Measuring tools are slow
stand-ins, so there is always a step to interrupt.

- kill: SIGKILL both workers while they hold jobs and most plots are unfinished, then start new ones. Every job they
  held must be taken up again and finished. Nothing may be lost, repeated or left half-written.
- outage: the canopy series is down for OUTAGE_S from the first time a worker asks. Jobs must wait and finish.

The two parts run at the same time, each in its own database.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy import text

from ..config import policy
from ..db import store
from ..workflow.context import Tool, ToolUnavailable
from ..workflow.supervisor import Pool
from .bench import ROW, SQUARE, change, scratch_database, stamp, stand_in_tools

PLOTS, OUTAGE_S = 24, 20.0
SETTLED = ("AWAITING_FARMER", "IN_REVIEW", "PACKAGED")


def worker(outage_s: float) -> None:
    """Runs in its own process until it is killed."""
    asked: list[float] = []

    def slow(t: Tool) -> Tool:
        def fn(ctx, args):
            if t.name == "s2_timeseries":
                asked.append(time.monotonic())
                if asked[-1] - asked[0] < outage_s:
                    raise ToolUnavailable("the imagery search did not answer")
            time.sleep(0.4)
            return t.fn(ctx, args)
        return Tool(t.name, t.version, fn, t.uses_geometry)
    Pool({k: slow(t) for k, t in stand_in_tools(change(), {}, "unresolved").items()}, size=4).start()
    while True:
        time.sleep(1)


def start(n: int, outage_s: float = 0) -> list[subprocess.Popen]:
    cmd = [sys.executable, "-m", "understory.eval.e6_chaos", "--worker", str(outage_s)]
    env = os.environ | {"JOB_VISIBILITY_TIMEOUT_S": "4"}
    return [subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(n)]


def stop(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        p.send_signal(signal.SIGKILL)
        p.wait()


def cohort() -> str:
    with store.tx() as c:
        coh = store.create_cohort(c, "chaos", "kodagu", "coffee", policy()["version"])
        for i in range(PLOTS):                       # neighbours, not copies: each plot is its own land
            b = " | ".join(f"{lat + i * 0.003:.6f}, {lon:.6f}" for lat, lon in SQUARE)
            store.create_plot(c, coh, {"fields": ROW | {"Boundary": b, "Member No": f"M-{i}"}}, "IN", "coffee")
    return coh


def look(coh: str) -> dict:
    with store.tx() as c:
        plots = store.cohort_plots(c, coh)
        p = {"coh": coh}
        one = lambda sql: c.execute(text(sql), p).scalar()  # noqa: E731
        return {
            "plots": len(plots), "settled": sum(x["state"] in SETTLED for x in plots),
            "failed": sum(x["state"] == "FAILED" for x in plots),
            "running": one("SELECT count(*) FROM jobs j JOIN plots p ON p.id = j.plot_id WHERE p.cohort_id = :coh"
                           " AND j.status = 'running'"),
            "dead_jobs": one("SELECT count(*) FROM jobs j JOIN plots p ON p.id = j.plot_id WHERE p.cohort_id = :coh"
                             " AND j.status = 'dead'"),
            "retries": one("SELECT count(*) FROM events e JOIN plots p ON p.id = e.plot_id WHERE p.cohort_id = :coh"
                           " AND e.type = 'ERROR'"),
            "duplicate_evidence": one("SELECT count(*) FROM (SELECT 1 FROM evidence e JOIN plots p ON p.id = e.plot_id"
                                      " WHERE p.cohort_id = :coh GROUP BY e.plot_id, e.tool, e.inputs_sha256"
                                      " HAVING count(*) > 1) d"),
            "duplicate_moves": one("SELECT count(*) FROM (SELECT 1 FROM events e JOIN plots p ON p.id = e.plot_id"
                                   " WHERE p.cohort_id = :coh AND e.type = 'STATE_CHANGED'"
                                   " AND e.to_state IN ('NORMALIZED', 'GEO_VALID', 'SCREENED_FLAGGED')"
                                   " GROUP BY e.plot_id, e.to_state HAVING count(*) > 1) d"),
            "chains_verified": sum(store.verify_chain(store.plot_events(c, x["id"])) for x in plots)}


def progress(coh: str) -> tuple[int, int, int]:
    """Plots at a decision point, jobs in a worker's hands, jobs due now. Quick, so what it says is still true."""
    with store.tx() as c:
        return tuple(c.execute(text(
            "SELECT (SELECT count(*) FROM plots WHERE cohort_id = :coh AND state = ANY(:settled)),"
            " count(*) FILTER (WHERE j.status = 'running'),"
            " count(*) FILTER (WHERE j.status = 'queued' AND j.run_after <= now())"
            " FROM jobs j JOIN plots p ON p.id = j.plot_id WHERE p.cohort_id = :coh"),
            {"coh": coh, "settled": list(SETTLED)}).one())


def settle(coh: str, seconds: float) -> tuple[dict, float]:
    """Waits until every plot is at a decision point and no job is held or due."""
    t0 = time.monotonic()
    while progress(coh) != (PLOTS, 0, 0) and time.monotonic() - t0 < seconds:
        time.sleep(0.2)
    return look(coh), round(time.monotonic() - t0, 1)


def held(coh: str, ids: list[int] | None = None) -> list:
    """The jobs in a worker's hands; or, given their ids, how many tries each has had if it is done, else 0."""
    with store.tx() as c:
        if ids is None:
            return list(c.execute(text("SELECT j.id FROM jobs j JOIN plots p ON p.id = j.plot_id"
                                       " WHERE p.cohort_id = :coh AND j.status = 'running'"), {"coh": coh}).scalars())
        return list(c.execute(text("SELECT CASE WHEN status = 'done' THEN attempts ELSE 0 END FROM jobs"
                                   " WHERE id = ANY(:ids)"), {"ids": ids}).scalars())


def kill_test() -> dict:
    coh, procs = cohort(), start(2)
    try:
        while True:                                  # some plots finished, most not, and both workers busy
            settled, running, _ = progress(coh)
            if settled >= 1 and running >= 4:
                break
            time.sleep(0.02)
    finally:
        stop(procs)
    before, jobs = look(coh), held(coh)
    procs = start(2)
    try:
        after, took = settle(coh, 90)
    finally:
        stop(procs)
    return {"jobs_held_when_killed": len(jobs), "settled_when_killed": before["settled"],
            "held_jobs_taken_up_and_finished": sum(n >= 2 for n in held(coh, jobs)),
            "seconds_to_finish_after_restart": took, **after}


def outage_test() -> dict:
    coh, procs = cohort(), start(2, OUTAGE_S)
    try:
        after, took = settle(coh, 90)
    finally:
        stop(procs)
    return {"outage_s": OUTAGE_S, "seconds_to_finish": took, **after}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", type=float, default=None, help=argparse.SUPPRESS)
    ap.add_argument("--part", choices=["kill", "outage"], help=argparse.SUPPRESS)
    ap.add_argument("--out", default="evaluation/results/e6_chaos.json")
    args = ap.parse_args()
    if args.worker is not None:
        worker(args.worker)
    if args.part:
        with scratch_database():
            print(json.dumps(kill_test() if args.part == "kill" else outage_test()))
        return
    parts = {p: subprocess.Popen([sys.executable, "-m", "understory.eval.e6_chaos", "--part", p],
                                 stdout=subprocess.PIPE) for p in ("kill", "outage")}
    result = stamp("E6-chaos") | {"ground_truth": "counts read from the database after the run"} | {
        name: json.loads(p.communicate()[0]) for name, p in parts.items()}
    k = result["kill"]
    if not k["jobs_held_when_killed"] or k["settled_when_killed"] > PLOTS / 2 or not result["outage"]["retries"]:
        raise SystemExit("nothing was interrupted: the run proves nothing")
    result["passed"] = k["held_jobs_taken_up_and_finished"] == k["jobs_held_when_killed"] and all(
        t["settled"] == t["plots"] == t["chains_verified"] and not t["running"] and not t["dead_jobs"]
        and not t["duplicate_evidence"] and not t["duplicate_moves"] for t in (k, result["outage"]))
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
