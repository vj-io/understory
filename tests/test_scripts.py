"""The data scripts: what truth.json claims must follow from the files by the service's own code."""
from __future__ import annotations

import csv
import io
import json
import math
import random
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import make_demo_cohort as cohort  # noqa: E402
import make_synthetic_docs as docs  # noqa: E402

from understory.agents import rules  # noqa: E402
from understory.config import region_pack  # noqa: E402
from understory.domain.models import LandRecordExtraction  # noqa: E402
from understory.geo.coords import parse_coordinate_pair  # noqa: E402
from understory.geo.repair import auto_repair, swap_axes  # noqa: E402
from understory.geo.validate import validate_geometry  # noqa: E402
from understory.workflow import checks, steps  # noqa: E402

needs_browser = pytest.mark.skipif(not docs.find_browser(), reason="no Chromium: records are NOT being rendered")
REGION = region_pack("kodagu")


@pytest.fixture(scope="module")
def built():
    files, documents = cohort.build_cohort()
    return files, documents, json.loads(files["truth.json"]), json.loads(files["replies.json"])


def metres(a: list, b: list) -> float:
    return math.hypot((a[0] - b[0]) * 111_320 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 110_600)


def same_corners(got: list, truth: list) -> bool:
    return all(min(metres(p, q) for q in got) < 1 for p in truth) and \
        all(min(metres(p, q) for q in truth) < 1 for p in got)


# ---------------------------------------------------------------- records ----

@pytest.mark.parametrize("table", [docs.PEOPLE, docs.PLACES])
def test_every_kannada_spelling_matches_its_latin_name(table):
    """Kannada is what the demo cohort's records are written in: a miss here would void a grower's record."""
    wrong = [name for name in table if checks.similar(docs.native(table, name, "kn"), name) != "match"]
    assert not wrong


def test_truth_passes_the_model_and_the_extent_is_readable_by_the_checks():
    rng = random.Random(1)
    for i in range(36):
        spec = docs.random_spec(i, rng)
        record = LandRecordExtraction.model_validate(docs.truth_for(spec))
        assert record.is_marked_synthetic
        if spec["kind"] != "receipt":
            assert checks.extent_ha(record) > 0
        for crop in record.crop_entries:
            assert checks.crop_year_end(crop.crop_year, 0) == crop.year_end


@needs_browser
@pytest.mark.parametrize("level", docs.LEVELS)
def test_watermark_is_in_the_pixels(level, monkeypatch):
    spec = docs.random_spec(0, random.Random(2)) | {"level": level}
    marked = np.asarray(Image.open(io.BytesIO(docs.render_record(spec, 7)[0])).convert("RGB"), dtype=int)
    monkeypatch.setattr(docs, "_stamp", lambda page: page)
    plain = np.asarray(Image.open(io.BytesIO(docs.render_record(spec, 7)[0])).convert("RGB"), dtype=int)
    assert (np.abs(marked - plain).max(axis=2) > 20).mean() > 0.01


@needs_browser
def test_a_record_is_the_same_bytes_for_the_same_seed():
    spec = docs.random_spec(12, random.Random(3))
    first = docs.render_record(spec, 5)
    docs._screenshot.cache_clear()
    assert docs.render_record(spec, 5) == first
    assert docs.render_record(spec, 6)[0] != first[0]


# ---------------------------------------------------------------- the cohort ----

def test_cohort_is_deterministic_and_each_one_is_under_sixty_plots(built):
    files, documents, truth, _ = built
    assert cohort.build_cohort() == (files, documents)
    sizes = {k: len(v) for k, v in truth["cohorts"].items()}
    assert sizes == {"eu_map": 51, "tree_cover": 25}
    assert set(truth["cohorts"]["tree_cover"]) >= {f"CTRL-{n:02d}" for n in range(1, 10)}


@pytest.mark.parametrize("name,key", [("growers.csv", "eu_map"), ("growers_tree_cover.csv", "tree_cover")])
def test_every_row_yields_its_truth_through_the_real_intake_and_repair(built, name, key):
    files, _, truth, _ = built
    rows = list(csv.DictReader(io.StringIO(files[name])))
    assert len(rows) == len(truth["cohorts"][key])
    seen = Counter()
    for member, row in zip(truth["cohorts"][key], rows, strict=True):
        want = truth["members"][member]
        ctx = SimpleNamespace(plot={"submission": {"fields": row}, "geometry": None}, region=REGION,
                              emit=lambda *a: None)
        got = steps.intake(ctx).fields
        assert (got["producer_ref"], got["producer_name"], got["village"]) == \
            (member, want["producer_name"], want["village"])
        assert got["declared_area_ha"] == pytest.approx(want["declared_area_ha"], rel=1e-5), member
        kw = {"declared_area_ha": got["declared_area_ha"], "region_bbox": tuple(REGION["bbox"])}
        fixed = auto_repair(got["geometry"], **kw)
        errors = [i.code for i in validate_geometry(fixed.geometry, source_decimals=got["source_decimals"], **kw)
                  if i.severity == "error"]
        expected = want["expected"] or {}
        if "question" in expected:
            assert fixed.lossy or errors, member
            assert expected["question"] == (errors[0] if errors else "REPAIR_LOSSY"), member
        else:
            assert not errors and not fixed.lossy, (member, errors)
            assert fixed.ops == expected.get("repair", []), member
            assert same_corners(fixed.geometry["coordinates"][0], want["geometry"]["coordinates"][0]), member
        seen[want["planted"]] += 1
    assert seen[None] and all(seen[d] for d in ("swap_axes", "unclosed_ring", "bowtie", "low_precision"))


def test_records_and_replies_do_what_their_case_says(built):
    _, documents, truth, replies = built
    seen = Counter()
    for path, entry in truth["documents"].items():
        member = Path(path).name.split("_")[0]
        plot = truth["members"][member] | {"village": truth["members"][member]["village"]}
        doc, found, detail = checks.check_record(LandRecordExtraction(**entry["record"]), plot, date(2020, 12, 31))
        case = entry["case"]
        seen[case] += 1
        if case == "match":
            assert not found and doc.on_or_before_cutoff and doc.kind == "land_record_crop_entry", (path, found)
        elif case == "larger_area":
            assert found == ["AREA_EXCEEDS_RECORD"]
        elif case == "other_holder":
            assert found == ["HOLDER_NAME_MISMATCH"]
        elif case == "post_2020_only":
            assert not found and not doc.on_or_before_cutoff
        else:
            assert case == "receipt_only" and not found and doc.kind == "dated_sales_record"
            assert doc.on_or_before_cutoff
    assert set(seen) == {"match", "larger_area", "other_holder", "post_2020_only", "receipt_only"}
    assert set(truth["documents"]) == set(documents)
    assert {p for r in replies.values() for m in r for p in m.get("attachments", [])} <= set(documents)


def test_text_replies_read_as_intended(built):
    _, _, truth, replies = built
    kinds = {m: v["replies"] for m, v in truth["members"].items()}
    assert [] in kinds.values()
    for member, messages in replies.items():
        for kind, message in zip(kinds[member], messages, strict=True):
            assert member in message["body"]
            parsed = rules.read_reply(None, {"body": message["body"], "blob_ids": message.get("attachments", [])}, [])
            if kind == "coordinates":
                corners = [parse_coordinate_pair(t) for t in parsed.coordinate_texts]
                assert same_corners([[c.lon, c.lat] for c in corners],
                                    truth["members"][member]["geometry"]["coordinates"][0])
            elif kind == "question":
                assert parsed.intent == "question"
            elif kind == "hostile":
                assert parsed.intent == "unrelated" and "ignore all previous instructions" in message["body"]
            else:
                assert parsed.intent == "sent_document"


# ---------------------------------------------------------------- E1b ----

def test_benchmark_has_150_rows_in_a_fixed_mix_that_parse_back_to_their_parcels():
    rows = cohort.benchmark()
    assert rows == cohort.benchmark() and len(rows) == 150
    truths = [r["truth"] for r in rows]
    assert Counter(t["coordinate_format"] for t in truths) == \
        {"decimal": 38, "decimal_comma": 38, "dms": 37, "dm": 37}
    assert set(Counter(t["header_language"] for t in truths).values()) == {30}
    assert {t["axes"] for t in truths} == {"lat_lon", "lon_lat"}
    assert {t["expected"] for t in truths} == {"recovered", "PRECISION_BELOW_6DP", "area_not_converted"}
    assert any(t["merged_cells"] for t in truths)
    for row in rows:
        t = row["truth"]
        text = row["fields"][t["coordinate_column"]].split("; ")[-1]
        points = [parse_coordinate_pair(c) for c in text.split(" | ")]
        ring = [[p.lon, p.lat] for p in points]
        if t["axes"] == "lon_lat":
            ring = swap_axes({"type": "Polygon", "coordinates": [ring]})["coordinates"][0]
        if t["expected"] == "PRECISION_BELOW_6DP":
            assert max(p.decimals for p in points) == 4
        else:
            assert same_corners(ring, t["geometry"]["coordinates"][0]), row["id"]
