"""Suite E1b: does intake recover the true plot from the ways field data is really written?

    python scripts/make_demo_cohort.py --region kodagu --out data/e1b --benchmark
    python -m understory.eval.e1b_intake [--yes]

Each row is rendered from a known parcel, so the truth is exact. A row runs through the real intake and geometry
steps and ends in one of three ways: accepted and right, accepted and wrong, or sent to the grower. Accepted and
wrong is the one that matters: nobody would notice it.

Uses model calls when a key is configured (one per row, and it asks for --yes first), and the rules-only agents
otherwise. The result says which.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from pyproj import Geod

from ..config import policy, settings
from ..db import store
from ..workflow import states as st
from ..workflow.context import ToolResult
from .bench import change, drain, scratch_database, stamp, stand_in_tools

GEOD = Geod(ellps="WGS84")
WITHIN_M, WITHIN_AREA = 1.0, 0.01


def farthest_corner_m(a: dict, b: dict) -> float:
    """Largest distance from a corner of either ring to the nearest corner of the other. Order and start are free."""
    if a["type"] != "Polygon" or b["type"] != "Polygon":
        return float("inf")
    p, q = a["coordinates"][0], b["coordinates"][0]

    def gap(xs, ys):
        return max(min(GEOD.inv(*x[:2], *y[:2])[2] for y in ys) for x in xs)
    return max(gap(p, q), gap(q, p))


def run_row(row: dict, tools: dict) -> dict:
    with store.tx() as c:
        coh = store.create_cohort(c, row["id"], "kodagu", "coffee", policy()["version"])
        pid = store.create_plot(c, coh, {"fields": row["fields"]}, "IN", "coffee")
    drain(tools)
    with store.tx() as c:
        plot, events = store.plot(c, pid), store.plot_events(c, pid)
    truth, moved = row["truth"], {e["to_state"] for e in events}
    out = {"id": row["id"], "expected": truth["expected"], "format": truth["coordinate_format"],
           "headers": truth["header_language"], "merged": truth["merged_cells"], "state": plot["state"]}
    if plot["state"] == st.FAILED:
        return out | {"outcome": "failed"}
    if st.GEO_VALID not in moved:
        return out | {"outcome": "sent to the grower", "why": plot["open_requests"][0]["why"][:120]}
    off, area, want = farthest_corner_m(plot["geometry"], truth["geometry"]), plot["declared_area_ha"], truth["area_ha"]
    area_ok = area is None if want is None else area is not None and abs(area - want) <= WITHIN_AREA * want
    out |= {"corner_error_m": round(off, 3) if off != float("inf") else None, "area_ha": area, "true_area_ha": want}
    if off > WITHIN_M or (area is not None and not area_ok):
        return out | {"outcome": "accepted and wrong"}
    return out | {"outcome": "accepted and right" if area_ok else "accepted, area left out"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", default="data/e1b/benchmark.json")
    ap.add_argument("--yes", action="store_true", help="agree to paid model calls")
    ap.add_argument("--out", default="evaluation/results/e1b_intake.json")
    args = ap.parse_args()
    bench = json.loads(Path(args.rows).read_text(encoding="utf-8"))
    rows = bench["rows"]
    if len({json.dumps(r["fields"], sort_keys=True) for r in rows}) != len(rows):
        raise SystemExit("the benchmark holds duplicate rows: its size would be overstated")
    if settings().models_enabled and not args.yes:
        raise SystemExit(f"This makes about {len(rows)} model calls. Run again with --yes to agree.")

    tools = stand_in_tools(change(), {}, "unresolved")
    tools["screen"] = replace(tools["screen"], fn=lambda ctx, a: ToolResult("screening", {"flags": []}))
    with scratch_database():
        done = [run_row(r, tools) for r in rows]
        result = stamp("E1b-messy-intake")
    by: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for d in done:
        for key in ("expected", "format", "headers"):
            by[key][d[key]][d["outcome"]] += 1
    result |= {
        "ground_truth": "exact: each row is written from a known parcel", "seed": bench["seed"], "rows": len(done),
        "agents": "model" if settings().models_enabled else "rules only, no model",
        "tolerance": {"corner_m": WITHIN_M, "area": WITHIN_AREA},
        "outcomes": dict(Counter(d["outcome"] for d in done)),
        **{f"by_{k}": {name: dict(n) for name, n in sorted(v.items())} for k, v in by.items()}, "per_row": done}
    Path(args.out).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_row"}, indent=2, ensure_ascii=False))
    for d in done:
        if d["outcome"] in ("accepted and wrong", "failed"):
            print(d)


if __name__ == "__main__":
    main()
