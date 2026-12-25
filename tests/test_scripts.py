"""The data scripts: what truth.json claims must follow from the files by the service's own code."""
from __future__ import annotations

import csv
import io
import json
import math
import random
import subprocess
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

@pytest.mark.parametrize("lang", ["kn", "ml", "ta"])
@pytest.mark.parametrize("table", [docs.PEOPLE, docs.PLACES])
def test_every_native_spelling_matches_its_latin_name(table, lang):
    """A miss here would void a grower's record."""
    assert not [name for name in table if checks.similar(docs.native(table, name, lang), name) != "match"]


@pytest.mark.parametrize("lang", ["kn", "ml", "ta"])
@pytest.mark.parametrize("table", [docs.PEOPLE, docs.PLACES])
def test_no_native_spelling_matches_another_name(table, lang):
    """A wrong match would let a stranger's record count: Appaiah is not Aiyappa."""
    assert not [(a, b) for a in table for b in table
                if a != b and checks.similar(docs.native(table, b, lang), a) == "match"]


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
    assert (np.abs(marked - plain).max(axis=2) > 10).mean() > 0.008            # about 1.3% measured


@needs_browser
def test_a_record_is_the_same_bytes_for_the_same_seed():
    spec = docs.random_spec(12, random.Random(3))
    first = docs.render_record(spec, 5)
    docs._screenshot.cache_clear()                            # or the second render would not start a browser
    assert docs.render_record(spec, 5) == first
    assert docs.render_record(spec, 6)[0] != first[0]


@needs_browser
def test_a_record_rendered_in_a_batch_equals_the_same_record_rendered_alone(monkeypatch):
    monkeypatch.setattr(docs, "BATCH", 3)                                      # two launches for four records
    rng = random.Random(4)
    specs = [docs.random_spec(i, rng) for i in range(4)]                       # kn, ml, ta, en
    together = docs.render_all(specs, list(range(4)))
    assert docs.render_record(specs[2], 2) == together[2]                      # third on its sheet, or alone


def test_a_failing_browser_is_retried_once_then_reported_by_document_and_nothing_is_written(monkeypatch, tmp_path):
    launches = []

    def hang(command, **kw):
        launches.append(command)
        raise subprocess.TimeoutExpired(command, kw["timeout"])

    monkeypatch.setattr(docs.subprocess, "run", hang)
    monkeypatch.setattr(docs, "find_browser", lambda: "/nowhere/chrome")
    monkeypatch.setattr(docs, "LAUNCHES", 1)
    docs._screenshot.cache_clear()
    with pytest.raises(RuntimeError, match=r"timed out.*documents/onhand/KG-001") as failed:
        cohort.main(["--out", str(tmp_path / "demo")])
    assert "chrome" not in str(failed.value) and failed.value.__suppress_context__
    assert len(launches) >= 2 and not (tmp_path / "demo").exists()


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
        if case in ("match", "other_survey"):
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
    assert set(seen) == {"match", "larger_area", "other_holder", "post_2020_only", "receipt_only", "other_survey"}
    assert seen["other_survey"] == 1
    parcels: dict[str, set] = {}
    for path, entry in truth["documents"].items():
        member = Path(path).name.split("_")[0]
        parcels.setdefault(member, set()).add((entry["record"]["survey_number"], entry["record"]["extent_text"]))
    held_twice = {m for m, v in truth["members"].items() if v["document_on_hand"] and v["replies"] != []}
    assert len(held_twice) == 5
    assert {m for m in held_twice if len(parcels[m]) > 1} == \
        {m for m, v in truth["members"].items() if "other_survey" in v["replies"]}
    assert set(truth["documents"]) == set(documents)
    assert {p for r in replies.values() for m in r for p in m.get("attachments", [])} <= set(documents)


def test_text_replies_read_as_intended(built):
    _, _, truth, replies = built
    kinds = {m: v["replies"] for m, v in truth["members"].items()}
    assert [] in kinds.values()
    for member, messages in replies.items():
        for kind, message in zip(kinds[member], messages, strict=True):
            assert member in message["body"] and member in message.get("body_kn", member)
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

@pytest.mark.parametrize("subset", ["merged_cells", "axes", "low_precision", "area_unit"])
def test_benchmark_factors_are_not_tied_to_one_header_language_or_format(subset):
    """A per-language or per-format breakdown must not be measuring another factor."""
    truths = [r["truth"] for r in cohort.benchmark()]
    pick = {"merged_cells": lambda t: t["merged_cells"], "axes": lambda t: t["axes"] == "lon_lat",
            "low_precision": lambda t: t["expected"] == "PRECISION_BELOW_6DP",
            "area_unit": lambda t: t["expected"] == "area_not_converted"}[subset]
    chosen = [t for t in truths if pick(t)]
    languages = {t["header_language"] for t in chosen}
    formats = {t["coordinate_format"] for t in chosen}
    if subset in ("merged_cells", "axes"):                    # large enough to cover every language
        assert languages == set(cohort.BENCH_HEADERS)
    assert len(languages) >= 3 and len(formats) >= 2
    if subset in ("axes", "low_precision"):
        assert formats <= set(cohort.BENCH_FORMATS[:2])       # hemisphere letters and DMS rule these out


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


# ---------------------------------------------------------------- growers, recording, labelling ----

import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

import httpx  # noqa: E402
import label_sites  # noqa: E402
import play_growers  # noqa: E402
import record_replay  # noqa: E402
from sqlalchemy import text  # noqa: E402
from test_supervisor import RECORD, ROW, Bench, drain, get, submit  # noqa: E402

from understory.db import store  # noqa: E402
from understory.workflow import inbox  # noqa: E402


def api_over(db, bench, coh):
    """The three routes play_growers uses, served from the real database and inbox with openapi.yaml's status
    codes. The service's own HTTP layer is built elsewhere."""
    def handle(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        with db.tx() as c:
            if parts[2] == "cohorts":
                return httpx.Response(200, json={"type": "FeatureCollection", "features": [
                    {"properties": {"id": p["id"], "state": p["state"]}} for p in db.cohort_plots(c, coh)]})
            plot = db.plot(c, parts[3])
            if request.method == "GET":
                events = [{k: e[k] for k in ("seq", "type", "to_state", "payload")}
                          for e in db.plot_events(c, parts[3])]
                messages = [{k: m[k] for k in ("direction", "language", "body")} for m in db.messages(c, parts[3])]
                return httpx.Response(200, json={"producer_ref": plot["producer_ref"], "events": events,
                                                 "messages": messages})
        assert request.headers["content-type"].startswith("multipart/form-data")
        body = request.read().decode(errors="replace")
        text_part = body.split('name="body"\r\n\r\n')[1].split("\r\n--")[0]
        try:
            files = [(b"record", "image/png")] if 'name="attachments"' in body else []
            inbox.grower_reply(parts[3], text_part, files)
        except inbox.Refused as exc:
            return httpx.Response(409, json={"code": exc.code, "title": exc.detail})
        drain(db, bench)
        return httpx.Response(202)

    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle))


def test_growers_answer_each_request_once_in_order_and_can_be_resumed(db, tmp_path):
    bench = Bench()
    bench.document = RECORD
    low = " | ".join(["12.4210, 75.7310", "12.4210, 75.7328", "12.4228, 75.7328", "12.4228, 75.7310"])
    coh, [pid] = submit(db, ROW | {"Boundary": low})          # low precision: first asks for coordinates
    drain(db, bench)
    (tmp_path / "rec.png").write_bytes(b"record")
    corners = "\n".join(ROW["Boundary"].split(" | "))
    replies = {"M-104": [{"body": "M-104. Why do you need this?"}, {"body": f"M-104. Corners:\n{corners}"},
                         {"body": "M-104. My record.", "attachments": ["rec.png"]}]}
    client = api_over(db, bench, coh)
    sent = play_growers.play(client, coh, replies, tmp_path, poll_s=0, timeout_s=20, log=lambda *_: None)
    plot, events = get(db, pid)
    inbound = [e["payload"]["body"] for e in events if e["type"] == "MESSAGE" and e["payload"]["direction"] == "in"]
    assert sent == 3 and inbound == [r["body"] for r in replies["M-104"]]
    assert plot["state"] == "IN_REVIEW" and plot["verdict"] == "REBUTTAL_READY"
    assert play_growers.play(client, coh, replies, tmp_path, poll_s=0, log=lambda *_: None) == 0


def test_a_grower_does_not_speak_before_being_asked():
    state = {"seq": 1, "type": "STATE_CHANGED", "to_state": "AWAITING_FARMER", "payload": {}}
    ask = {"seq": 2, "type": "MESSAGE", "payload": {"direction": "out"}}
    sent = {"seq": 3, "type": "MESSAGE", "payload": {"direction": "in"}}
    read = {"seq": 4, "type": "AGENT_STEP", "payload": {"step": "reply", "status": "finished"}}
    assert play_growers.due([state]) is None
    assert play_growers.due([state, ask]) == 0
    assert play_growers.due([state, ask, sent]) is None       # unread
    assert play_growers.due([state, ask, sent, read]) == 1
    assert play_growers.due([state, ask, sent, read, state | {"seq": 5}]) is None      # asked again, not yet written


def test_recording_is_refused_until_the_run_is_over_and_the_chain_holds(db):
    bench = Bench()
    coh, [pid] = submit(db)
    with pytest.raises(record_replay.Refused, match="still in RECEIVED"):
        record_replay.record(coh)
    drain(db, bench)                                          # waits for the grower, with a 72 h timeout queued
    with db.tx() as c:
        db.enqueue(c, pid, "reply")
    with pytest.raises(record_replay.Refused, match="live reply job"):
        record_replay.record(coh)
    with db.tx() as c:
        c.execute(text("DELETE FROM jobs WHERE step = 'reply'"))
    when = record_replay.record(coh)
    with db.tx() as c:
        assert db.cohort(c, coh)["recorded_at"] == when
        live = c.execute(text("SELECT count(*) FROM jobs WHERE status IN ('queued', 'running')")).scalar_one()
    assert live == 0                                          # the 72 h deadline no longer fires on a recording
    assert record_replay.record(coh) == when                  # a second run keeps the first date


def test_recording_is_refused_for_a_broken_chain_an_empty_or_an_unknown_cohort(db):
    bench = Bench()
    bench.flags = []
    coh, [pid] = submit(db)
    drain(db, bench)
    with db.tx() as c:                                        # events cannot be rewritten: append a forged one
        c.execute(text("""INSERT INTO events (plot_id, seq, type, actor, prev_hash, hash)
                          SELECT :p, max(seq) + 1, 'ERROR', 'x', :z, :z FROM events WHERE plot_id = :p"""),
                  {"p": pid, "z": store.GENESIS})
        empty = db.create_cohort(c, "Empty", "kodagu", "coffee", 1)
    with pytest.raises(record_replay.Refused, match="chain does not verify"):
        record_replay.record(coh)
    with pytest.raises(record_replay.Refused, match="no plots"):
        record_replay.record(empty)
    with pytest.raises(record_replay.Refused, match="no such cohort"):
        record_replay.record("coh_missing")


def test_export_writes_every_response_under_the_path_the_static_client_reads(tmp_path, monkeypatch):
    blob = "a" * 64
    tile = tmp_path / "packs/kodagu/basemap/8/182/118.jpg"
    tile.parent.mkdir(parents=True)
    tile.write_bytes(b"jpg")
    packs, tmp_path = tmp_path / "packs", tmp_path / "out"
    monkeypatch.setattr(record_replay, "settings", lambda: SimpleNamespace(regions_dir=packs))
    answers = {
        "cohorts/coh_1": {"id": "coh_1", "region": "kodagu", "recorded_at": "2026-12-30T00:00:00Z"},
        "cohorts/coh_1/plots": {"features": [{"properties": {"id": "plt_1"}}]},
        "regions/kodagu": {"overlays": [{"id": "forest"}]},
        "plots/plt_1": {"evidence": [{"blob_urls": [f"/api/blobs/{blob}"]}], "decision": None},
        "plots/plt_1/chain": {"links": []}, "healthz": {}, "policy": {}, "metrics": {},
        "cohorts": [{"id": "coh_0"}, {"id": "coh_visitor"}, {"id": "coh_1"}],
    }
    (tmp_path / "cohorts").mkdir(parents=True)
    (tmp_path / "cohorts/coh_0.json").write_text("{}")                          # exported by an earlier call
    pages = {None: {"events": [{"seq": 1}], "next": "c1"}, "c1": {"events": [{"seq": 2}], "next": None}}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/")
        if path.endswith("events"):
            return httpx.Response(200, json=pages[request.url.params.get("after")])
        if path == f"blobs/{blob}" or path.endswith("forest.png"):
            return httpx.Response(200, content=b"png", headers={"content-type": "image/png"})
        if path in answers:
            return httpx.Response(200, json=answers[path])
        return httpx.Response(409, json={"code": "NOTHING_PACKAGED", "title": "nothing to export"})

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle))
    record_replay.export(client, "coh_1", tmp_path)
    got = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}
    assert got == {f"{k}.json" for k in answers} | {
        "cohorts/coh_0.json", "cohorts/coh_1/events.json", f"blobs/{blob}", "regions/kodagu/overlays/forest.png",
        "regions/kodagu/basemap/8/182/118.jpg"}
    assert json.loads((tmp_path / "cohorts/coh_1/events.json").read_text())["events"] == [{"seq": 1}, {"seq": 2}]
    listed = json.loads((tmp_path / "cohorts.json").read_text())
    assert [c["id"] for c in listed] == ["coh_0", "coh_1"]                      # in the API's order, without visitors'


def test_kappa_against_a_hand_worked_table():
    # 20 both "stable", 5 (stable, transient), 10 (transient, stable), 15 both transient: po .7, pe .5, kappa .4
    pairs = [("stable", "stable")] * 20 + [("stable", "transient")] * 5 + [("transient", "stable")] * 10 \
        + [("transient", "transient")] * 15
    a, b = ({str(i): p[k] for i, p in enumerate(pairs)} for k in (0, 1))
    got = label_sites.cohen_kappa(a, b | {"extra": "stable"})
    assert (got["n"], got["agreement"], len(got["disagreements"])) == (50, 0.7, 15)
    assert got["kappa"] == pytest.approx(0.4)
    assert label_sites.cohen_kappa({"x": "stable"}, {"x": "stable"})["kappa"] is None
    assert label_sites.cohen_kappa({}, {"x": "stable"})["n"] == 0


def test_labelling_page_is_blind_saves_each_press_and_resumes(tmp_path):
    for name in ("loss24_secret_site", "stable_secret_site"):
        (tmp_path / "sites" / name).mkdir(parents=True)
        (tmp_path / "sites" / name / "2019.png").write_bytes(b"chip")
    sites = label_sites.Sites(tmp_path / "sites", tmp_path / "labels", "asha")
    httpd = label_sites.server(sites, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, data=None, headers=None):
        req = urllib.request.Request(base + path, data=data, headers=headers or {})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.read()

    try:
        first = json.loads(call("/next"))
        assert "secret" not in json.dumps(first) + call("/").decode() and first["total"] == 2
        assert call(first["chips"][0]["url"]) == b"chip"
        press = json.dumps({"id": first["id"], "label": "stable"}).encode()
        for headers in ({"Content-Type": "text/plain"}, {"Content-Type": "application/json", "Host": "evil.test"}):
            with pytest.raises(urllib.error.HTTPError, match="403"):
                call("/label", press, headers)
        call("/label", press, {"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError, match="404"):
            call("/chip/nope/2019")
        again = label_sites.Sites(tmp_path / "sites", tmp_path / "labels", "asha")
        assert again.next()["done"] == 1 and again.next()["id"] != first["id"]
        call("/undo", b"{}", {"Content-Type": "application/json"})
        assert json.loads(call("/next"))["id"] == first["id"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_grower_answers_in_the_language_of_the_question():
    reply = {"body": "Here it is.", "body_kn": "ಇಲ್ಲಿದೆ."}
    asked = [{"direction": "out", "language": "en"}, {"direction": "out", "language": "kn"},
             {"direction": "in", "language": "en"}]
    assert play_growers.in_words(reply, asked) == "ಇಲ್ಲಿದೆ."
    assert play_growers.in_words(reply, asked[:1]) == play_growers.in_words({"body": "Here it is."}, asked)
