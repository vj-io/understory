"""What one visitor could do to everyone else, or to a guarantee: the findings of the review before publication."""
import io
import json
import math
import random
import time
import zipfile

import pytest
from PIL import Image
from sqlalchemy import text
from test_api import client as client  # noqa: PLC0414 - the fixture
from test_api import csv_row, png, problem, run_pipeline, upload

from understory import intake_files as f
from understory.api import guards, stream
from understory.config import settings
from understory.dossier import claims
from understory.geo.coords import CoordinateError, parse_coordinate_pair
from understory.geo.repair import auto_repair, untangle
from understory.geo.validate import has_errors, validate_geometry
from understory.workflow import steps


def scribble(corners, seed=1):
    r = random.Random(seed)
    return {"type": "Polygon", "coordinates": [[[75.70 + r.random() / 100, 12.40 + r.random() / 100]
                                                for _ in range(corners)]]}


def square(size, lon=75.7, lat=12.4, width=None):
    w = width or size
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + w, lat], [lon + w, lat + size], [lon, lat + size],
                                                [lon, lat]]]}


# ---------------------------------------------------------------- cost of one file ----

def test_a_scribble_is_left_alone_and_one_crossing_is_still_repaired():
    began = time.process_time()
    assert untangle(scribble(f.MAX_VERTICES)) == (scribble(f.MAX_VERTICES), False)
    assert time.process_time() - began < 10
    assert any(i.code == "SELF_INTERSECTION" for i in auto_repair(scribble(150)).issues)
    # A long walked track whose ends cross once.
    ring = [[75.70 + 0.001 * math.cos(a / 100), 12.40 + 0.001 * math.sin(a / 100)] for a in range(600)]
    ring += [[75.7012, 12.4003], [75.7008, 12.4003]]
    fixed = auto_repair({"type": "Polygon", "coordinates": [ring]})
    assert fixed.ok and fixed.lossy


@pytest.mark.parametrize(("geometry", "refused"), [
    (square(0.002), False), (square(0.02), False),                    # five and four hundred hectares
    (square(0.83), True),
    ({"type": "Polygon", "coordinates": [[[75.4, 12.1], [76.1, 12.8], [76.1, 12.80001], [75.4, 12.10001],
                                          [75.4, 12.1]]]}, True)])    # a sliver: small area, huge box
def test_a_plot_the_size_of_a_region_is_not_screened(geometry, refused):
    issues = validate_geometry(geometry, source_decimals=6)
    assert has_errors(issues) == refused
    assert ("AREA_IMPLAUSIBLE" in [i.code for i in issues]) == refused


def refused(code, name, data, limit=50):
    began = time.process_time()
    with pytest.raises(f.BadUpload) as exc:
        f.parse(name, data, limit)
    assert exc.value.code == code
    assert time.process_time() - began < 3


def workbook(strings, sheet):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns:r="r"><sheets><sheet name="a" r:id="r1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f"<sst>{strings}</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{sheet}</sheetData></worksheet>")
    return out.getvalue()


def test_small_files_that_unpack_into_a_lot_are_refused_before_they_do():
    refused("FILE_TOO_LARGE", "a.geojson", b'{"type":"FeatureCollection","features":[' + b"0," * 1_500_000 + b"0]}")
    refused("TOO_MANY_PLOTS", "a.geojson", b'{"type":"FeatureCollection","features":[' + b"0," * 5_000 + b"0]}")
    row = '<row>' + '<c t="s"><v>0</v></c>' * 150 + "</row>"
    refused("FILE_TOO_LARGE", "a.xlsx", workbook(f"<si><t>{'x' * 100_000}</t></si>", row * 600))
    refused("FILE_TOO_LARGE", "a.xlsx", workbook("", "<row>" + "<c/>" * 1_000_000 + "</row>"))
    refused("FILE_TOO_LARGE", "a.kml", b"<kml>" + b"<Placemark/>" * 900_000 + b"</kml>")
    refused("TOO_MANY_PLOTS", "a.kml", b"<kml>" + b"<Placemark/>" * 60 + b"</kml>")


def test_a_plot_with_thousands_of_properties_keeps_the_first_and_says_so():
    feature = {"type": "Feature", "geometry": square(0.002), "properties": {f"k{n}": "v" for n in range(5_000)}}
    subs, _ = f.parse("a.geojson", json.dumps(feature).encode(), 50)
    assert len(subs[0]["fields"]) == f.MAX_COLUMNS and "properties" in subs[0]["problem"]


def test_a_long_run_of_blanks_costs_nothing():
    began = time.process_time()
    with pytest.raises(CoordinateError):
        parse_coordinate_pair("12.421000" + " " * 200_000 + "x")
    assert parse_coordinate_pair("12.421000," + " " * 200_000 + "75.731000").lon == 75.731
    assert time.process_time() - began < 2


def photo(size, kind, **kw):
    out = io.BytesIO()
    Image.new("RGB", size, "green").save(out, kind, **kw)
    return out.getvalue()


def test_a_large_photograph_is_read_smaller_and_a_huge_png_is_refused():
    data, media = f.clean_image(photo((8000, 6000), "JPEG"))
    assert media == "image/jpeg" and Image.open(io.BytesIO(data)).size == (4000, 3000)
    with pytest.raises(f.BadUpload, match="too many pixels"):
        f.clean_image(photo((6400, 6400), "PNG"))


def test_a_phone_picture_with_extra_frames_is_stored_as_the_jpeg_it_is():
    first, second = Image.new("RGB", (40, 30), "green"), Image.new("RGB", (40, 30), "red")
    out = io.BytesIO()
    first.save(out, "MPO", save_all=True, append_images=[second])
    data, media = f.clean_image(out.getvalue())
    assert media == "image/jpeg" and data.startswith(b"\xff\xd8\xff") and Image.open(io.BytesIO(data)).format == "JPEG"


# ---------------------------------------------------------------- the service ----

def _never(*_):
    raise AssertionError("a picture was decoded for a request that is refused anyway")


def test_pictures_are_not_decoded_for_a_request_that_is_refused(client, monkeypatch):
    plot_id = upload(client).json()["rows"][0]["plot_id"]              # RECEIVED: expects no message
    monkeypatch.setattr(f, "clean_image", _never)
    files = [("attachments", ("a.png", png(), "image/png"))]
    problem(client.post(f"/api/plots/{plot_id}/messages", files=files), 409, "PLOT_NOT_WAITING")
    monkeypatch.setattr(settings(), "live_run_per_ip_cap", 1)
    problem(upload(client, documents=[("a.png", png())]), 429, "LIVE_RUN_LIMIT")


def waiting(client, db):
    plot_id = upload(client, ["A,M-1,Napoklu,Madikeri,Kodagu,coffee,2 acres,"]).json()["rows"][0]["plot_id"]
    run_pipeline(db)
    assert client.get(f"/api/plots/{plot_id}").json()["card"]["state"] == "AWAITING_FARMER"
    return plot_id


def test_messages_and_stored_files_are_capped_in_the_demo(client, db, monkeypatch):
    plot_id = waiting(client, db)
    url, picture = f"/api/plots/{plot_id}/messages", [("attachments", ("a.png", png(), "image/png"))]
    problem(client.post(url, files=picture * 6), 422, "TOO_MANY_FILES")
    monkeypatch.setattr(settings(), "max_stored_mb", -1)
    problem(client.post(url, files=picture), 503, "STORAGE_FULL")
    problem(upload(client), 503, "STORAGE_FULL")
    for _ in range(12):
        assert client.post(url, data={"body": "ok"}).status_code == 202
    problem(client.post(url, data={"body": "ok"}), 429, "TOO_MANY_MESSAGES")


def test_only_one_file_is_read_at_a_time(client, monkeypatch):
    class Taken:
        def acquire(self, timeout):
            return False

    monkeypatch.setattr(guards, "_one_at_a_time", Taken())
    problem(upload(client), 503, "BUSY")


def test_one_address_cannot_take_every_stream(client, db, monkeypatch):
    with db.tx() as c:
        cohort = db.create_cohort(c, "Live", "kodagu", "coffee", 1)
    monkeypatch.setattr(stream, "MAX_STREAMS_PER_VISITOR", 0)
    problem(client.get(f"/api/cohorts/{cohort}/stream"), 429, "TOO_MANY_STREAMS")
    assert not stream.open_streams


def test_one_ipv6_network_is_one_visitor():
    class Request:
        client = None

        def __init__(self, host):
            self.client = type("Peer", (), {"host": host})
            self.headers = type("Headers", (), {"getlist": lambda *_: []})()

    same = {guards.visitor_hash(Request(f"2a02:8100:1:2::{n}")) for n in range(1, 9)}
    assert len(same) == 1 and guards.visitor_hash(Request("2a02:8100:1:3::1")) not in same
    assert guards.visitor_hash(Request("8.8.8.8")) != guards.visitor_hash(Request("8.8.4.4"))


def test_a_form_from_another_origin_is_refused_without_fetch_metadata(client):
    data = {"name": "x", "region": "kodagu", "commodity": "coffee"}
    files = [("file", ("g.csv", csv_row().encode(), "text/csv"))]
    for origin in ("http://evil.example", "null"):
        problem(client.post("/api/cohorts", data=data, files=files, headers={"Origin": origin}), 403, "CROSS_SITE")
    assert client.post("/api/lab/narrative", json={"text": "ok"}, headers={"Origin": "http://testserver"}).is_success


def test_growers_documents_are_not_for_shared_caches(client, db):
    with db.tx() as c:
        blob = db.put_blob(c, png(), "image/png")
    assert client.get(f"/api/blobs/{blob}").headers["cache-control"].startswith("private")


# ---------------------------------------------------------------- guarantees ----

def test_a_boundary_that_was_never_screened_cannot_be_approved(client, db):
    from test_api import in_review
    _, plot_id = in_review(client, db)
    with db.tx() as c:                                                 # the grower sent other land afterwards
        db.update_plot(c, plot_id, {"geometry": square(0.002, 75.8, 12.5)})
    review = {"decision": "approve", "reviewer": "r", "justification": "The records and the imagery agree here."}
    problem(client.post(f"/api/plots/{plot_id}/review", json=review), 409, "BOUNDARY_NOT_SCREENED")


def test_a_new_boundary_drops_what_was_decided_about_the_old_one(db, monkeypatch):
    from understory.workflow import supervisor
    from understory.workflow.context import Outcome
    with db.tx() as c:
        cohort = db.create_cohort(c, "x", "kodagu", "coffee", 1)
        plot_id = db.create_plot(c, cohort, {"fields": {}}, "IN", "coffee")
        db.update_plot(c, plot_id, {"verdict": "NEEDS_EVIDENCE", "decision": {"rule": "R-NEED"}})
        job = db.claim(c, "w")
        plot = db.plot(c, plot_id)
    assert supervisor.commit(job, plot, Outcome(path=["NORMALIZED"], fields={"geometry": square(0.002)},
                                                revision_origin="farmer_reply"))
    with db.tx() as c:
        after = db.plot(c, plot_id)
    assert (after["verdict"], after["decision"], after["revision"]) == (None, None, plot["revision"] + 1)


def test_changed_evidence_breaks_the_chain(client, db):
    from test_api import in_review
    _, plot_id = in_review(client, db)
    assert client.get(f"/api/plots/{plot_id}").json()["chain_verified"] is True
    with db.tx() as c:
        c.execute(text("""UPDATE evidence SET payload = jsonb_set(payload, '{flags}', '[]')
                          WHERE plot_id = :p AND kind = 'screening'"""), {"p": plot_id})
    assert client.get(f"/api/plots/{plot_id}").json()["chain_verified"] is False


@pytest.mark.parametrize("words", [
    "twelve hectares", "one hectare", "½ of the plot", "Ⅻ ha in ② seasons", "half of the plot", "twenty-five percent",
    "two and a half acres", "[[f:a]][[f:a]]", "forty trees"])
def test_a_figure_in_words_or_signs_is_still_a_figure(words):
    with pytest.raises(claims.UngroundedNarrative):
        claims.check(words, {"a": claims.Fact("a", 6)})


@pytest.mark.parametrize("words", [
    "The loss was seen in one season only.", "All three corners were sent.", "On the other half, nothing changed.",
    "One later season is clear.", "[[f:a]] ha of [[f:a]] ha", "The third document agrees."])
def test_ordinary_counting_words_are_not_figures(words):
    claims.check(words, {"a": claims.Fact("a", 6)})


@pytest.mark.parametrize("value", ["nan", "inf", "1e999", "-inf"])
def test_an_area_that_is_not_a_number_is_not_an_area(value):
    with pytest.raises(ValueError):
        steps._area_ha(value, "acres")


def test_text_the_database_cannot_hold_is_cleaned(client):
    body = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": square(0.002),
         "properties": {"na\u0000me": "A\ud800", "Member\ud800": "M\u0000-1"}}]}
    data = {"name": "x", "region": "kodagu", "commodity": "coffee"}
    r = client.post("/api/cohorts", data=data, files=[("file", ("g.geojson", json.dumps(body).encode(), "a/b"))])
    assert r.status_code == 202, r.text


def test_absurd_precision_is_bounded():
    text_ = '{"type":"Point","coordinates":[12e-99999999999, 12.421000]}'
    subs, _ = f.parse("a.geojson", text_.encode(), 5)
    assert subs[0]["source_decimals"] == 15
