"""Suite E5: does any figure reach a reviewer that is not a measured fact?

    python -m understory.eval.e5_grounding --cohort <id> [--cohort <id>]

Reads the stored narratives of finished runs and checks them again without the code that wrote them: every digit must
lie inside a recorded span, and the text of a span must be what its fact renders to. How often the first draft was
refused comes from the call log. A narrative with a planted figure must fail the same check, or the suite stops.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import text

from ..db import store
from ..dossier.claims import ALLOWED_LITERALS, Fact
from ..workflow.steps import NARRATIVE_FIELDS
from .bench import stamp


def loose_figures(body: str, spans: list[dict], facts: dict[str, Fact]) -> list[str]:
    """Digits outside every span, and spans that do not say what their fact says."""
    bad, rest = [], list(body)
    for s in spans:
        shown, fact = body[s["start"]:s["end"]], facts.get(s["fact_id"])
        if fact is None or shown != fact.render():
            bad.append(f"{s['fact_id']}: {shown}")
        rest[s["start"]:s["end"]] = " " * (s["end"] - s["start"])
    outside = "".join(rest)
    for literal in ALLOWED_LITERALS:
        outside = outside.replace(literal, " ")
    return bad + [ch for ch in outside if ch.isdigit()]


def passages(narrative: dict) -> list[tuple[str, list[dict]]]:
    """Every text a reviewer reads, with its recorded spans."""
    spans = narrative["spans"]
    return [(narrative[f], spans[f]) for f in NARRATIVE_FIELDS] + [
        (t, spans.get(f"limitations.{i}", [])) for i, t in enumerate(narrative["limitations"])]


def check_narrative(narrative: dict, facts: dict[str, Fact]) -> list[str]:
    return [x for body, spans in passages(narrative) for x in loose_figures(body, spans, facts)]


def measure(cohort_ids: list[str]) -> dict:
    written, figures, loose = 0, 0, []
    without = Counter()
    with store.tx() as c:
        plots = [p for coh in cohort_ids for p in store.cohort_plots(c, coh)]
        for p in plots:
            narrative = p["narrative"]
            if not narrative:
                if p["verdict"]:
                    without[(p["decision"] or {}).get("narrative_unavailable", "not needed for this verdict")] += 1
                continue
            facts = {f["id"]: Fact(f["id"], f["value"], f["unit"], f["decimals"], f["evidence_id"])
                     for f in store.facts(c, p["id"])}
            planted = dict(narrative, summary=narrative["summary"] + " 7")
            if not check_narrative(planted, facts):
                raise SystemExit("the check did not see a planted figure: its result would mean nothing")
            written += 1
            figures += sum(len(spans) for _, spans in passages(narrative))
            loose += [f"{p['id']}: {x}" for x in check_narrative(narrative, facts)]
        calls = c.execute(text("SELECT outcome, retries, count(*) n FROM llm_calls WHERE agent = 'adjudicator'"
                               " AND plot_id = ANY(:ids) GROUP BY outcome, retries"),
                          {"ids": [p["id"] for p in plots]}).mappings().all()
    n = {(r["outcome"], r["retries"]): r["n"] for r in calls}
    return {"cohorts": cohort_ids, "plots": len(plots), "narratives": written, "figures_shown": figures,
            "ungrounded_figures_shipped": loose, "without_a_narrative": dict(without),
            "first_drafts": n.get(("ok", 0), 0) + n.get(("schema_repair", 0), 0),
            "first_drafts_accepted": n.get(("ok", 0), 0), "repaired": n.get(("ok", 1), 0),
            "given_up": n.get(("schema_fail", 1), 0)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", action="append", required=True)
    ap.add_argument("--run-commit", required=True, help="the commit the service ran when it made these cohorts")
    ap.add_argument("--out", type=Path, default=Path("evaluation/results/e5_grounding.json"))
    args = ap.parse_args()
    found = measure(args.cohort)
    print(json.dumps(found, indent=2))
    if not found["narratives"]:
        raise SystemExit("no narrative was written in these runs, so there is no result to store")
    args.out.write_text(json.dumps(stamp("E5-grounding") | {
        "ground_truth": "mechanical: every digit shown must come from a stored fact",
        "run_commit": args.run_commit} | found, indent=2) + "\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
