"""Suite E3: does the Archivist read the fields the policy depends on, and say so when it cannot?

    python scripts/make_synthetic_docs.py --n 108 --out data/e3
    python -m understory.eval.e3_records --yes

One model call per record, a second one when the first answer is unusable. The truth is exact, because the records are
generated from known values. A field left empty costs the grower a question. A field read wrong is the one that
matters, so the two are counted apart, and every record is also put through the same checks the desk uses: does the
reading make a record count that the truth would not have let count?
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from ..agents import model
from ..config import policy, region_pack, settings
from ..domain.models import LandRecordExtraction
from ..policy.engine import evidence_score
from ..workflow.checks import check_record, extent_ha, similar
from .bench import scratch_database, stamp

FIELDS = ("holder", "village", "survey_number", "extent", "crop_years", "issue_date")
OUTCOMES = ("right", "right, other spelling", "left empty", "wrong")


def plain(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFC", text or "").casefold().split())


def values(rec: LandRecordExtraction) -> dict[str, str]:
    extent = re.sub(r"\s*\([^()\d]*\)$", "", plain(rec.extent_text))         # the unit is printed beside the figure
    crops = sorted({f"{plain(e.crop_normalised)} {e.year_end}" for e in rec.crop_entries})
    return {"holder": " / ".join(sorted(map(plain, rec.holder_names))), "village": plain(rec.village),
            "survey_number": plain(rec.survey_number).replace(" ", ""),
            "extent": f"{extent} {rec.extent_system}" if extent else "",
            "crop_years": ", ".join(crops), "issue_date": str(rec.issue_date or "")}


def compare(truth: LandRecordExtraction, read: LandRecordExtraction | None) -> dict[str, str]:
    """One of OUTCOMES for each field the document has. An answer nobody could use counts as left empty."""
    want, got = values(truth), values(read) if read else dict.fromkeys(FIELDS, "")
    out = {}
    for f in FIELDS:
        if not want[f]:
            if got[f]:
                out[f] = "wrong"                              # a value the document does not show
        elif got[f] == want[f]:
            out[f] = "right"
        elif not got[f]:
            out[f] = "left empty"
        else:
            spelt = f in ("holder", "village") and similar(got[f], want[f]) == "match"
            out[f] = "right, other spelling" if spelt else "wrong"
    return out


def counts(rec: LandRecordExtraction | None, truth: LandRecordExtraction) -> bool:
    """Whether this record would add to the documentary score of the plot it really belongs to."""
    if rec is None:
        return False
    plot = {"producer_name": truth.holder_names[0], "village": truth.village, "commodity": "coffee", "geometry": None,
            "declared_area_ha": extent_ha(truth)}
    p = policy()
    doc, _, _ = check_record(rec, plot, date.fromisoformat(p["cutoff_date"]))
    return doc is not None and evidence_score((doc,), p)[0] > 0


def score(rows: list[dict]) -> dict:
    by_field, by_language, by_level = (defaultdict(Counter) for _ in range(3))
    for r in rows:
        for field, outcome in r["fields"].items():
            by_field[field][outcome] += 1
            by_language[r["language"]][outcome] += 1
            by_level[r["level"]][outcome] += 1
    total = sum(by_field.values(), Counter())
    return {"records": len(rows), "fields": sum(total.values()), "outcomes": dict(total),
            "by_field": {k: dict(v) for k, v in by_field.items()},
            "by_language": {k: dict(v) for k, v in by_language.items()},
            "by_level": {k: dict(v) for k, v in by_level.items()},
            "should_count": sum(r["should_count"] for r in rows),
            "lost": sum(r["should_count"] and not r["counted"] for r in rows),
            "wrongly_counted": sum(r["counted"] and not r["should_count"] for r in rows),
            "unusable_answers": sum(r["unusable"] for r in rows), "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", type=Path, default=Path("data/e3"))
    ap.add_argument("--limit", type=int, help="read only the first records, to see the cost first")
    ap.add_argument("--yes", action="store_true", help="spend the model calls")
    ap.add_argument("--out", type=Path, default=Path("evaluation/results/e3_records.json"))
    args = ap.parse_args()
    files = sorted(args.records.glob("*.truth.json"))[:args.limit]
    if not files:
        raise SystemExit(f"no records in {args.records}: run scripts/make_synthetic_docs.py first")
    if not settings().models_enabled:
        raise SystemExit("no model key is configured: nothing to measure")
    if not args.yes:
        raise SystemExit(f"this makes {len(files)} to {2 * len(files)} calls to {settings().model_reasoning}: "
                         "add --yes to go ahead")
    ctx = SimpleNamespace(id=None, region=region_pack("kodagu"))

    def one(path: Path) -> dict:
        name = path.name.removesuffix(".truth.json")
        truth = LandRecordExtraction.model_validate_json(path.read_text(encoding="utf-8"))
        read = model.read_record(ctx, path.with_name(f"{name}.png").read_bytes(), "image/png")
        return {"record": name, "language": truth.script, "level": name.rsplit("_", 1)[1],
                "fields": compare(truth, read), "unusable": read is None, "should_count": counts(truth, truth),
                "counted": counts(read, truth),
                "read": read and read.model_dump(mode="json")}      # kept, so a change of scoring needs no new calls

    with scratch_database(), ThreadPoolExecutor(settings().llm_max_concurrency) as pool:
        rows = list(pool.map(one, files))
    result = stamp("E3-land-records") | {"ground_truth": "exact: the records are generated from known values"} | \
        score(rows)
    if args.limit:
        print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))
        return                                                 # a sample is never the published result
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
