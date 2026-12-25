"""Run evaluation suite E1 and write evaluation/results/e1_geo.json.

    python -m understory.eval.e1_geo [--plots 200] [--seed 20261225]

Results are written by this script only. Never edit the JSON or copy numbers
into documents by hand: the README table is generated from these files.
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from .mutations import run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plots", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261225)
    ap.add_argument("--out", default="evaluation/results/e1_geo.json")
    args = ap.parse_args()

    result = run(args.plots, args.seed)
    result["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"clean plots: {result['clean_plots']}  false alarms: {result['clean_false_alarms']}")
    print(f"{'operator':<24}{'mutants':>8}{'detected':>10}{'repaired':>10}{'lossy':>7}{'silent-wrong':>14}")
    for name, r in result["operators"].items():
        rep = f"{r['repaired_exactly']}/{r['repair_expected']}" if r["repair_expected"] else "-"
        print(f"{name:<24}{r['mutants']:>8}{r['detected']:>10}{rep:>10}"
              f"{r['flagged_lossy_for_confirmation']:>7}{r['silent_wrong_repairs']:>14}")
    print(f"written: {out}")


if __name__ == "__main__":
    main()
