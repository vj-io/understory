"""The HTTP contract against a real database, with real pipeline events made by the Supervisor."""
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import types
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import text
from test_supervisor import CORNERS, Bench, drain

from understory.api import guards, stream
from understory.api.main import app
from understory.config import settings

SPEC = yaml.safe_load(Path("docs/openapi.yaml").read_text(encoding="utf-8"))
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool,
         "null": type(None)}


def conforms(value, schema, at="$"):
    """The part of JSON Schema that openapi.yaml uses."""
    if "$ref" in schema:
        node = SPEC
        for part in schema["$ref"][2:].split("/"):
            node = node[part]
        return conforms(value, node, at)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        ok = any(isinstance(value, TYPES[n]) and not (isinstance(value, bool) and n in ("integer", "number"))
                 for n in names)
        assert ok, f"{at}: {value!r} is not {names}"
    if "enum" in schema:
        assert value in schema["enum"], f"{at}: {value!r} not in {schema['enum']}"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            assert key in value, f"{at}: missing {key}"
        for key, item in value.items():
            sub = schema.get("properties", {}).get(key, schema.get("additionalProperties"))
            if isinstance(sub, dict):
                conforms(item, sub, f"{at}.{key}")
    if isinstance(value, list) and "items" in schema:
        for n, item in enumerate(value):
            conforms(item, schema["items"], f"{at}[{n}]")


def check(response, path, method="get", status=200):
    assert response.status_code == status, response.text
    entry = SPEC["paths"][path][method]["responses"][str(status)]
    ((_, content),) = list(entry["content"].items())[:1]
    body = response.json()
    conforms(body, content["schema"])
    return body


def problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    conforms(body, SPEC["components"]["schemas"]["Problem"])
    assert body["code"] == code, body
    assert "Traceback" not in response.text
    return body


def test_the_checker_can_fail():
    for bad in ({"code": "X"}, {"code": 1, "title": "t"}):
        with pytest.raises(AssertionError):
            conforms(bad, {"$ref": "#/components/schemas/Problem"})


@pytest.fixture
def client(db, monkeypatch):
    for key, value in {"demo_mode": True, "live_run_per_ip_cap": 1000, "live_run_daily_cap": 1000,
                       "reviewer_token": None}.items():
        monkeypatch.setattr(settings(), key, value)
    return TestClient(app)


HEADER = "Grower name,Member No,Village,Taluk,District,Crop,Area,Boundary"


def csv_row(name="K. Bopanna", ref="M-104"):
    return f'"{name}",{ref},Napoklu,Madikeri,Kodagu,coffee,9.6 acres,"{CORNERS}"'


def png(colour="green"):
    out = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(out, "PNG")
    return out.getvalue()


def upload(client, rows=None, documents=(), **form):
    data = {"name": "Napoklu society", "region": "kodagu", "commodity": "coffee"} | form
    files = [("file", ("g.csv", "\n".join([HEADER, *(rows or [csv_row()])]).encode(), "text/csv"))]
    files += [("documents", (n, b, "image/png")) for n, b in documents]
    return client.post("/api/cohorts", data=data, files=files)


def run_pipeline(db, bench=None):
    bench = bench or Bench()
    drain(db, bench)
    return bench


def states(client, cohort_id):
    features = client.get(f"/api/cohorts/{cohort_id}/plots").json()["features"]
    return [f["properties"]["state"] for f in features]


def in_review(client, db):
    """A flagged plot with persistent loss: it ends up with a person."""
    body = upload(client).json()
    bench = Bench()
    bench.change = bench.change | {"material_persistent_loss": True, "persistent_loss_ha": 0.6,
                                   "first_loss_season": 2023}
    run_pipeline(db, bench)
    plot_id = body["rows"][0]["plot_id"]
    assert client.get(f"/api/plots/{plot_id}").json()["card"]["state"] == "IN_REVIEW"
    return body["id"], plot_id


def test_upload_to_export_follows_the_contract(client, db, monkeypatch):
    body = check(upload(client, [csv_row(), csv_row("B", "M-2").replace("12.42", "12.52")],
                        documents=[("M-104 rtc.png", png()), ("stray.png", png("red"))]),
                 "/cohorts", "post", 202)
    assert body["plots"] == 2 and body["unmatched_documents"] == ["stray.png"]
    assert [r["documents"] for r in body["rows"]] == [1, 0]
    cohort, plot_id = body["id"], body["rows"][0]["plot_id"]
    bench = Bench()
    bench.flags = []
    run_pipeline(db, bench)

    assert check(client.get("/api/cohorts"), "/cohorts") == []      # a visitor's upload is not listed for others
    monkeypatch.setattr(settings(), "demo_mode", False)
    monkeypatch.setattr(settings(), "reviewer_token", SecretStr("test-token"))
    assert check(client.get("/api/cohorts", auth=("me", "test-token")), "/cohorts")[0]["by_state"] == {"PACKAGED": 2}
    monkeypatch.setattr(settings(), "demo_mode", True)
    check(client.get(f"/api/cohorts/{cohort}"), "/cohorts/{cohortId}")
    collection = client.get(f"/api/cohorts/{cohort}/plots")
    assert collection.headers["content-type"] == "application/geo+json"
    for feature in collection.json()["features"]:
        conforms(feature["properties"], SPEC["components"]["schemas"]["PlotCard"])

    detail = check(client.get(f"/api/plots/{plot_id}"), "/plots/{plotId}")
    assert detail["chain_verified"] and detail["chain_head"] == detail["events"][-1]["hash"]
    assert detail["mapped_area_ha"] > 3 and detail["facts"][0]["rendered"]

    links = check(client.get(f"/api/plots/{plot_id}/chain"), "/plots/{plotId}/chain")["links"]
    previous = "0" * 64
    for link in links:                                   # as a stranger would re-check it
        assert link["prev_hash"] == previous
        previous = hashlib.sha256((previous + link["body"]).encode()).hexdigest()
        assert link["hash"] == previous

    seen, after = [], None
    while True:
        page = check(client.get(f"/api/cohorts/{cohort}/events", params={"limit": 3} | ({"after": after} if after
                                                                                        else {})),
                     "/cohorts/{cohortId}/events")
        seen += [(e["plot_id"], e["seq"]) for e in page["events"]]
        if not (after := page["next"]):
            break
    with db.tx() as c:
        everything = db.cohort_events(c, cohort, None, 1000)
    assert seen == [(e["plot_id"], e["seq"]) for e in everything] and len(seen) == len(set(seen)) > 3
    problem(client.get(f"/api/cohorts/{cohort}/events", params={"after": "nonsense"}), 422, "BAD_CURSOR")

    export = client.get(f"/api/cohorts/{cohort}/export.geojson")
    assert export.status_code == 200 and len(export.json()["features"]) == 2
    check(client.get("/api/metrics"), "/metrics")
    metrics = client.get("/api/metrics").json()
    assert metrics["plots_total"] == 2 and metrics["cost_per_plot_usd"] is None and metrics["plots_per_hour"] > 0
    assert metrics["stage_latency_ms"]["intake"]["count"] == 2 and metrics["tool_outcomes"]["ok"] >= 2
    health = check(client.get("/api/healthz"), "/healthz")
    assert health["status"] == "ok" and health["db"] is True


def test_export_needs_something_packaged(client):
    cohort = upload(client).json()["id"]
    problem(client.get(f"/api/cohorts/{cohort}/export.geojson"), 409, "NOTHING_TO_EXPORT")


@pytest.mark.parametrize(("method", "path"), [
    ("get", "/api/nope"), ("post", "/api/nope"), ("get", "/api"), ("get", "/api/cohorts/coh_nope"),
    ("get", "/api/cohorts/%00"), ("get", "/api/plots/..%2F..%2Fetc"), ("get", "/api/plots/a%00b"),
    ("get", "/api/blobs/../../x"), ("get", "/api/blobs/" + "g" * 64), ("get", "/api/regions/..%2F..%2F.env"),
    ("get", "/api/regions/kodagu/overlays/..%2F..%2Fregion.png"), ("get", "/api/regions/kodagu/basemap/1/2/-1.jpg")])
def test_unknown_paths_and_path_tricks_are_problems(client, method, path):
    response = client.request(method, path)
    assert response.status_code in (404, 405), response.text
    assert response.headers["content-type"] == "application/problem+json"
    conforms(response.json(), SPEC["components"]["schemas"]["Problem"])


def test_validation_errors_do_not_echo_the_value(client):
    body = problem(upload(client, commodity="SECRET-VALUE"), 422, "VALIDATION_ERROR")
    assert "SECRET-VALUE" not in json.dumps(body) and "commodity" in body["detail"]
    problem(upload(client, region="../.."), 422, "UNKNOWN_REGION")
    problem(upload(client, name="x" * 121), 422, "VALIDATION_ERROR")
    problem(upload(client, documents=[("a.png", b"\x89PNG broken")]), 422, "BAD_IMAGE")


def test_an_unexpected_error_shows_no_trace(client, monkeypatch):
    from understory.api import queries
    monkeypatch.setattr(queries, "metrics", lambda c: 1 / 0)
    response = client.get("/api/metrics")
    problem(response, 500, "INTERNAL_ERROR")
    assert "division" not in response.text and response.headers["x-content-type-options"] == "nosniff"


def test_security_headers_and_no_cors(client):
    response = client.get("/api/cohorts", headers={"Origin": "https://evil.example"})
    h = response.headers
    assert "frame-ancestors 'self'" in h["content-security-policy"] and "worker-src 'self' blob:" \
        in h["content-security-policy"] and "img-src 'self' data: blob:" in h["content-security-policy"]
    assert (h["x-content-type-options"], h["x-frame-options"], h["referrer-policy"]) == \
        ("nosniff", "SAMEORIGIN", "no-referrer")
    assert "access-control-allow-origin" not in h


def test_oversize_bodies_are_refused_while_reading(client, monkeypatch, db):
    monkeypatch.setattr(settings(), "max_upload_mb", 1)
    problem(upload(client, documents=[("a.png", b"0" * 2_000_000)]), 413, "PAYLOAD_TOO_LARGE")
    boundary = {"content-type": "multipart/form-data; boundary=x"}

    def chunks():                                        # no Content-Length to go by
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        for _ in range(64):
            yield b"a" * 65536
    response = client.post("/api/cohorts", content=chunks(), headers=boundary)
    problem(response, 413, "PAYLOAD_TOO_LARGE")
    with db.tx() as c:
        assert db.cohorts(c) == []


# ---------------------------------------------------------------- who may write ----

GOOD = {"decision": "approve", "justification": "The record predates the cutoff and matches the plot."}


def test_review_in_demo_mode_and_the_read_only_recording(client, db):
    cohort, plot_id = in_review(client, db)
    problem(client.post(f"/api/plots/{plot_id}/review", json=GOOD | {"justification": "short"}), 422,
            "VALIDATION_ERROR")
    problem(client.post(f"/api/plots/{plot_id}/review", json=GOOD | {"justification": " " * 40}), 422,
            "JUSTIFICATION_REQUIRED")
    with db.tx() as c:
        c.execute(text("UPDATE cohorts SET recorded_at = now()"))
    problem(client.post(f"/api/plots/{plot_id}/review", json=GOOD), 409, "COHORT_READ_ONLY")
    problem(client.post(f"/api/plots/{plot_id}/retry"), 409, "COHORT_READ_ONLY")
    problem(client.post(f"/api/plots/{plot_id}/messages", data={"body": "hello"}), 409, "COHORT_READ_ONLY")
    with db.tx() as c:
        c.execute(text("UPDATE cohorts SET recorded_at = NULL"))
    detail = check(client.post(f"/api/plots/{plot_id}/review", json=GOOD), "/plots/{plotId}/review", "post")
    assert detail["card"]["state"] == "APPROVED" and detail["reviews"][0]["reviewer"] == "reviewer"
    assert detail["precedents"]
    problem(client.post(f"/api/plots/{plot_id}/review", json=GOOD), 409, "PLOT_NOT_IN_REVIEW")
    problem(client.post(f"/api/plots/{plot_id}/retry"), 409, "PLOT_NOT_FAILED")
    problem(client.post("/api/plots/plt_nope/review", json=GOOD), 404, "PLOT_NOT_FOUND")


def test_review_needs_the_token_outside_demo_mode(client, db, monkeypatch):
    _, plot_id = in_review(client, db)
    url = f"/api/plots/{plot_id}/review"
    monkeypatch.setattr(settings(), "demo_mode", False)
    monkeypatch.setattr(settings(), "reviewer_token", SecretStr("test-token"))
    problem(client.post(url, json=GOOD, headers={"X-Reviewer-Token": "test-tokem"}), 401, "SIGN_IN_REQUIRED")
    assert client.post(url, json=GOOD, auth=("asha", "test-token")).status_code == 200


def test_demo_mode_does_not_open_a_cohort_nobody_marked(client, db):
    _, plot_id = in_review(client, db)
    with db.tx() as c:
        c.execute(text("UPDATE plots SET submission = submission - 'via'"))
    problem(client.post(f"/api/plots/{plot_id}/review", json=GOOD), 401, "REVIEWER_TOKEN_REQUIRED")
    with db.tx() as c:
        c.execute(text("UPDATE cohorts SET is_demo = true"))
    assert client.post(f"/api/plots/{plot_id}/review", json=GOOD).status_code == 200


def test_grower_reply(client, db):
    body = upload(client, ['A,M-1,Napoklu,Madikeri,Kodagu,coffee,2 acres,'])
    plot_id = body.json()["rows"][0]["plot_id"]
    url = f"/api/plots/{plot_id}/messages"
    problem(client.post(url, data={"body": "too early"}), 409, "PLOT_NOT_WAITING")
    run_pipeline(db)
    problem(client.post(url, data={"body": "   "}), 422, "EMPTY_MESSAGE")
    problem(client.post(url, data={"body": "x" * 4001}), 422, "VALIDATION_ERROR")
    response = client.post(url, data={"body": CORNERS.replace(" | ", "\n")}, files=[("attachments", ("p.png", png()))])
    assert response.status_code == 202, response.text
    detail = client.get(f"/api/plots/{plot_id}").json()
    assert detail["messages"][-1]["blob_urls"][0].startswith("/api/blobs/")
    conforms(detail, SPEC["components"]["schemas"]["PlotDetail"])
    blob = client.get(detail["messages"][-1]["blob_urls"][0])
    assert blob.headers["content-type"] == "image/png" and "immutable" in blob.headers["cache-control"]
    assert "content-disposition" not in blob.headers and "sandbox" in blob.headers["content-security-policy"]


def test_outside_demo_mode_nothing_but_health_answers_without_sign_in(client, db, monkeypatch):
    body = upload(client).json()
    plot_id = body["rows"][0]["plot_id"]
    paths = [f"/api/cohorts/{body['id']}", f"/api/plots/{plot_id}", f"/api/cohorts/{body['id']}/stream", "/api/cohorts",
             "/api/metrics", "/", "/api/HEALTHZ", "/api/healthz/", "/api//healthz"]
    monkeypatch.setattr(settings(), "demo_mode", False)
    for token in (None, SecretStr("test-token")):                      # with no token configured nobody gets in
        monkeypatch.setattr(settings(), "reviewer_token", token)
        for path in paths:
            for auth in (None, ("me", ""), ("me", "test-tokem"), ("test-token", "")):
                problem(client.get(path, auth=auth), 401, "SIGN_IN_REQUIRED")
        problem(client.post(f"/api/plots/{plot_id}/messages", data={"body": "hello"}), 401, "SIGN_IN_REQUIRED")
        assert client.get("/api/healthz").status_code == 200
    for broken in ("Basic", "Basic %%%", "Basic dGVzdA==", "Bearer test-token"):
        problem(client.get("/api/cohorts", headers={"Authorization": broken}), 401, "SIGN_IN_REQUIRED")
    assert "Basic" in client.get("/api/cohorts").headers["www-authenticate"]
    assert client.get(paths[0], auth=("me", "test-token")).json()["id"] == body["id"]
    assert client.get(paths[0], headers={"X-Reviewer-Token": "test-token"}).status_code == 200


def test_another_site_cannot_write_through_a_visitors_browser(client, db):
    plot_id = upload(client).json()["rows"][0]["plot_id"]
    url = f"/api/plots/{plot_id}/messages"
    problem(client.post(url, data={"body": "x"}, headers={"Sec-Fetch-Site": "cross-site"}), 403, "CROSS_SITE")
    problem(client.post("/api/demo/live-run", headers={"Sec-Fetch-Site": "cross-site"}), 403, "CROSS_SITE")
    problem(client.post(url, data={"body": "x"}, headers={"Sec-Fetch-Site": "same-origin"}), 409, "PLOT_NOT_WAITING")
    assert client.get("/api/cohorts", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_other_blob_types_are_downloads(client, db):
    with db.tx() as c:
        blob_id = db.put_blob(c, b"<script>alert(1)</script>", "text/html")
    assert client.get(f"/api/blobs/{blob_id}").headers["content-disposition"].startswith("attachment")


# ---------------------------------------------------------------- caps ----

def demo_cohort(db, n=7):
    with db.tx() as c:
        cohort = db.create_cohort(c, "Demo", "kodagu", "coffee", 1, is_demo=True)
        for i in range(n):
            db.create_plot(c, cohort, {"source": f"row {i}", "fields": {"Member No": f"M-{i}"},
                                       "reply": {"area_value": "1"}}, "IN", "coffee")


def test_live_run(client, db):
    problem(client.post("/api/demo/live-run"), 409, "NO_DEMO_COHORT")
    demo_cohort(db)
    body = check(client.post("/api/demo/live-run"), "/demo/live-run", "post", 202)
    assert body["plots"] == 5 and body["is_demo"] is False
    with db.tx() as c:
        subs = [p["submission"] for p in db.cohort_plots(c, body["id"])]
    assert all("reply" not in s and s["via"] == "visitor" for s in subs)


def test_live_run_samples_the_recording_however_it_was_loaded(client, db):
    demo_cohort(db)
    with db.tx() as c:
        c.execute(text("UPDATE cohorts SET is_demo = false, recorded_at = now()"))
    assert client.post("/api/demo/live-run").status_code == 202


def test_the_default_caps(client, db, monkeypatch):
    """Six plots a visitor a day: one live run of five, and no upload of seven."""
    for key in ("live_run_per_ip_cap", "live_run_daily_cap"):
        monkeypatch.setattr(settings(), key, type(settings()).model_fields[key].default)
    problem(upload(client, [csv_row(ref=f"M-{n}") for n in range(7)]), 429, "LIVE_RUN_LIMIT")
    demo_cohort(db)
    assert client.post("/api/demo/live-run").status_code == 202
    problem(client.post("/api/demo/live-run"), 429, "LIVE_RUN_LIMIT")


@pytest.mark.parametrize(("per_ip", "daily", "allowed"), [(10, 1000, 2), (1000, 15, 3)])
def test_parallel_requests_cannot_pass_the_cap(client, db, monkeypatch, per_ip, daily, allowed):
    demo_cohort(db)
    monkeypatch.setattr(settings(), "live_run_per_ip_cap", per_ip)
    monkeypatch.setattr(settings(), "live_run_daily_cap", daily)
    together = threading.Barrier(10)

    def go(_):
        together.wait()
        return client.post("/api/demo/live-run").status_code
    with ThreadPoolExecutor(10) as pool:
        codes = sorted(pool.map(go, range(10)))
    assert codes == [202] * allowed + [429] * (10 - allowed)


def test_uploads_count_against_the_cap(client, monkeypatch, db):
    monkeypatch.setattr(settings(), "live_run_per_ip_cap", 2)
    assert upload(client, [csv_row(), csv_row("B", "M-2")]).status_code == 202
    response = upload(client)
    problem(response, 429, "LIVE_RUN_LIMIT")
    assert response.headers["retry-after"]
    with db.tx() as c:
        assert len(db.cohorts(c)) == 1


def test_the_visitor_cannot_choose_their_address(db):
    def address(peer, *forwarded):
        from starlette.requests import Request
        headers = [(b"x-forwarded-for", v.encode()) for v in forwarded]
        return guards.client_address(Request({"type": "http", "client": (peer, 1), "headers": headers}))
    assert address("8.8.8.8", "1.2.3.4") == "8.8.8.8"                          # a public peer's header is ignored
    assert address("10.0.0.2", "1.2.3.4, 9.9.9.9") == "9.9.9.9"                # our proxy appended the last one
    assert address("10.0.0.2", "1.2.3.4", "9.9.9.9") == "9.9.9.9"
    assert address("10.0.0.2", "garbage") == "10.0.0.2"
    assert address("10.0.0.2") == "10.0.0.2"


def test_behind_two_proxies_the_host_names_the_header_that_holds_the_visitor(db, monkeypatch):
    from starlette.requests import Request

    def address(peer, **headers):
        raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
        return guards.client_address(Request({"type": "http", "client": (peer, 1), "headers": raw}))
    sent = {"cf_connecting_ip": "1.2.3.4", "x_forwarded_for": "1.2.3.4, 10.0.0.9"}
    assert address("10.0.0.2", **sent) == "10.0.0.9"                           # not set: a visitor could have typed it
    monkeypatch.setattr(settings(), "client_ip_header", "CF-Connecting-IP")
    assert address("10.0.0.2", **sent) == "1.2.3.4"
    assert address("8.8.8.8", **sent) == "8.8.8.8"                             # did not come through the proxy
    assert address("10.0.0.2", cf_connecting_ip="garbage", x_forwarded_for="9.9.9.9") == "9.9.9.9"
    assert address("10.0.0.2", x_forwarded_for="9.9.9.9") == "9.9.9.9"


def test_visitor_is_stored_only_as_a_hash(client, db):
    upload(client)
    with db.tx() as c:
        visitor = c.execute(text("SELECT visitor FROM live_runs")).scalar_one()
    assert len(visitor) == 64 and "testclient" not in visitor


# ---------------------------------------------------------------- region, policy, lab ----

def test_region_and_policy(client, monkeypatch, tmp_path):
    region = check(client.get("/api/regions/kodagu"), "/regions/{regionId}")
    assert region["profiles"]["eu_map"] == "jrc_gfc2020_v3"
    folder = tmp_path / "kodagu"
    (folder / "overlays").mkdir(parents=True)
    (folder / "basemap" / "8" / "1").mkdir(parents=True)
    (folder / "overlays" / "jrc_gfc2020_v3.png").write_bytes(png())
    (folder / "basemap" / "8" / "1" / "2.jpg").write_bytes(b"\xff\xd8\xff")
    monkeypatch.setattr(settings(), "regions_dir", tmp_path)   # region.yaml itself is cached already
    region = check(client.get("/api/regions/kodagu"), "/regions/{regionId}")
    assert region["basemap"]["minzoom"] == 8
    assert client.get(region["overlays"][0]["url"]).headers["content-type"] == "image/png"
    assert client.get("/api/regions/kodagu/basemap/8/1/2.jpg").status_code == 200
    problem(client.get("/api/regions/kodagu/basemap/8/1/3.jpg"), 404, "TILE_NOT_FOUND")
    policy = check(client.get("/api/policy"), "/policy")
    assert policy["transitions"]["REJECTED"] == []


def test_lab_narrative_refuses_a_made_up_number(client):
    ok = check(client.post("/api/lab/narrative", json={"text": "Loss is [[f:s2.persistent_loss_ha]]."}),
               "/lab/narrative", "post")
    assert ok["accepted"] and ok["rendered"] == "Loss is 0.00 ha."
    bad = check(client.post("/api/lab/narrative", json={"text": "Loss is 3 ha, see [[f:nope]]."}),
                "/lab/narrative", "post")
    assert not bad["accepted"] and bad["bare_numbers"] == ["3"] and bad["unknown_facts"] == ["nope"]


@pytest.mark.parametrize("season", [None, 2021, 2023])
@pytest.mark.parametrize("opinion", ["REBUTTAL_READY", "NEEDS_EVIDENCE", "INCONCLUSIVE", "FLAG_UPHELD"])
def test_lab_verdict_never_lets_a_model_clear_a_plot(client, season, opinion):
    body = check(client.post("/api/lab/verdict", json={"first_loss_season": season, "documents": [],
                                                       "opinion": opinion}), "/lab/verdict", "post")
    assert body["reachable_without_review"] is False
    if body["by_rules"]["verdict"] != "REBUTTAL_READY":
        assert body["after_model"]["verdict"] not in ({"REBUTTAL_READY", "FLAG_UPHELD"}
                                                      - {body["by_rules"]["verdict"]})


# ---------------------------------------------------------------- the built client ----

def test_static_client(client, monkeypatch, tmp_path):
    (tmp_path / "static" / "assets").mkdir(parents=True)
    (tmp_path / "static" / "index.html").write_text("<p>app</p>")
    (tmp_path / "static" / "assets" / "a-1234.js").write_text("1")
    (tmp_path / "secret.txt").write_text("SECRET")
    monkeypatch.setattr(settings(), "static_dir", tmp_path / "static")
    for path in ("/", "/plots/abc", "/%2e%2e/secret.txt", "/..%2Fsecret.txt"):
        response = client.get(path)
        assert response.text == "<p>app</p>" and response.headers["cache-control"] == "no-cache", path
    assert "immutable" in client.get("/assets/a-1234.js").headers["cache-control"]
    problem(client.get("/assets/gone.js"), 404, "NOT_FOUND")
    problem(client.get("/api/unknown"), 404, "NOT_FOUND")


# ---------------------------------------------------------------- the live stream ----

def cursor_of(events):
    return stream.cursor(events[-1])


@pytest.mark.parametrize("reconnect", [False, True])
def test_no_event_is_lost_when_transactions_commit_out_of_order(client, db, reconnect):
    with db.tx() as c:
        cohort = db.create_cohort(c, "Live", "kodagu", "coffee", 1)
        slow, quick = [db.create_plot(c, cohort, {"fields": {}}, "IN", "coffee") for _ in range(2)]
    tail = stream.Tail(cohort, None)
    tail.prime()
    assert tail.poll() == []                             # from now: the past is not replayed
    with db.engine().connect() as first:
        txn = first.begin()
        early = db.append_event(first, slow, "AGENT_STEP", "scout", {"n": "early"})
        with db.tx() as c:
            db.append_event(c, quick, "AGENT_STEP", "scout", {"n": "late"})
        got = tail.poll()
        assert [e["payload"]["n"] for e in got] == ["late"] and got[0]["created_at"] > early["created_at"]
        txn.commit()
    if reconnect:                                        # what Last-Event-ID carries
        tail = stream.Tail(cohort, cursor_of(got))
        tail.prime()
    assert "early" in [e["payload"].get("n") for e in tail.poll()]
    assert tail.poll() == []


def test_the_stream_pages_through_a_window_larger_than_one_read(client, db, monkeypatch):
    monkeypatch.setattr(stream, "PAGE", 2)
    with db.tx() as c:
        cohort = db.create_cohort(c, "Live", "kodagu", "coffee", 1)
        plot = db.create_plot(c, cohort, {"fields": {}}, "IN", "coffee")
    tail = stream.Tail(cohort, None)
    tail.prime()
    with db.tx() as c:
        for n in range(5):
            db.append_event(c, plot, "AGENT_STEP", "scout", {"n": n})
    assert [e["payload"]["n"] for e in tail.poll()] == [0, 1, 2, 3, 4]


def test_stream_refusals(client, monkeypatch, db):
    problem(client.get("/api/cohorts/coh_nope/stream"), 404, "COHORT_NOT_FOUND")
    with db.tx() as c:
        cohort = db.create_cohort(c, "Live", "kodagu", "coffee", 1)
    problem(client.get(f"/api/cohorts/{cohort}/stream", headers={"Last-Event-ID": "x|y"}), 422, "BAD_CURSOR")
    monkeypatch.setattr(stream, "open_streams", Counter({"others": stream.MAX_STREAMS}))
    problem(client.get(f"/api/cohorts/{cohort}/stream"), 429, "TOO_MANY_STREAMS")


# ---------------------------------------------------------------- the worker ----

def test_worker_stops_on_sigterm(database):
    code = ("import sys, types; m = types.ModuleType('understory.tools'); m.TOOLS = {}; "
            "sys.modules['understory.tools'] = m; from understory import worker; worker.main()")
    process = subprocess.Popen([sys.executable, "-c", code], env=os.environ | {"PYTHONPATH": "src"},
                               stderr=subprocess.PIPE, text=True)
    try:
        assert "started" in process.stderr.readline()
        process.send_signal(signal.SIGTERM)
        assert "stopped" in process.communicate(timeout=30)[1] and process.returncode == 0
    finally:
        if process.poll() is None:
            process.kill()


def test_the_embedded_worker_runs_in_the_web_process(client, db, monkeypatch):
    module = types.ModuleType("understory.tools")
    module.TOOLS = Bench().tools()
    monkeypatch.setitem(sys.modules, "understory.tools", module)
    monkeypatch.setenv("EMBEDDED_WORKER", "true")
    with TestClient(app) as running:                     # the lifespan starts and stops the pool
        body = upload(running, ['A,M-1,Napoklu,Madikeri,Kodagu,coffee,2 acres,']).json()
        deadline = time.monotonic() + 15
        while states(running, body["id"]) != ["AWAITING_FARMER"]:
            assert time.monotonic() < deadline, states(running, body["id"])
            time.sleep(0.2)
