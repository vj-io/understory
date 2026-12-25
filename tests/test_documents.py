"""The `read_document` tool: record or photo, where a photo was taken, and what happens when nothing can be read."""
import struct

import pytest
from PIL import Image
from test_agents import ctx, png, sent, use_up_budget  # noqa: F401
from test_llm import api, error, message  # noqa: F401
from test_supervisor import RECORD, SQUARE

from understory.agents import documents
from understory.config import settings
from understory.llm import client

BOX = {"type": "Polygon", "coordinates": [[[lon, lat] for lat, lon in [*SQUARE, SQUARE[0]]]]}
CENTRE = (12.4219, 75.7319)
PHOTO = {"shows_commodity_plants": "yes", "shade_canopy_visible": "yes", "apparent_maturity": "mature",
         "exif_inside_plot": True, "notes": "Coffee under tall trees."}
NOT_A_RECORD = {"document_type": "other", "script": "en", "holder_names": [], "village": None, "survey_number": None,
                "extent_text": None, "extent_system": "unknown", "crop_entries": [], "issue_date": None,
                "registration_number": None, "illegible": [], "is_marked_synthetic": False}


def photo_at(lat, lon, kind="JPEG", taken="2026:01:04 10:11:12") -> bytes:
    """A file with EXIF as phones write it: degrees, minutes and seconds, and the hemisphere beside them."""
    def dms(x):
        x = abs(x)
        return int(x), int(x * 60 % 60), round(x * 3600 % 60, 4)
    exif = Image.Exif()
    exif[0x8825] = {1: "S" if lat < 0 else "N", 2: dms(lat), 3: "W" if lon < 0 else "E", 4: dms(lon)}
    if taken:
        exif[0x8769] = {0x9003: taken}
    return png(kind=kind, exif=exif)


@pytest.fixture
def read(ctx, db):  # noqa: F811
    ctx.plot |= {"geometry": BOX, "open_requests": [], "declared_area_ha": 3.9}

    def run(data, media_type="image/jpeg", **plot):
        ctx.plot |= plot
        with db.tx() as c:
            blob = db.put_blob(c, data, media_type)
        out = documents.TOOLS[0].fn(ctx, {"blob_id": blob})
        assert out.blobs == [(data, media_type)]             # blob 0 is the document itself, whatever it is
        return out
    return run


def test_a_record_is_read_as_a_record(read, api):  # noqa: F811
    api.script = [message(RECORD)]
    out = read(png(), "image/png")
    assert (out.kind, out.payload["extraction"], out.source) == ("land_record", RECORD, "claude-sonnet-5-6")


def test_a_picture_that_is_no_record_is_tried_as_a_photo(read, api):  # noqa: F811
    api.script = [message(NOT_A_RECORD), message(PHOTO)]
    out = read(photo_at(*CENTRE))
    assert out.kind == "photo" and out.payload["assessment"] == PHOTO
    assert out.payload["exif"] == {"lat": 12.4219, "lon": 75.7319, "taken": "2026-01-04"}


def test_an_unknown_document_with_content_stays_a_record(read, api):  # noqa: F811
    api.script = [message(NOT_A_RECORD | {"survey_number": "7"})]
    assert read(png()).kind == "land_record"


def test_a_grower_asked_for_photos_is_taken_to_have_sent_one(read, api):  # noqa: F811
    api.script = [message(PHOTO)]
    assert read(png(), open_requests=[{"kind": "photos"}, {"kind": "land_record"}]).kind == "photo"
    assert "field photos" in api.bodies[0]["system"][0]["text"] and len(api.bodies) == 1
    api.script = [message(RECORD)]                           # only the first request was put to the grower
    assert read(png(), open_requests=[{"kind": "land_record"}, {"kind": "photos"}]).kind == "land_record"


M = 1 / 110_574                                              # one metre in degrees of latitude


@pytest.mark.parametrize("position, inside", [
    (CENTRE, True), ((12.421000 - 40 * M, 75.7319), True), ((12.421000 - 60 * M, 75.7319), False),
    ((12.4219, 75.731000 - 40 * M / 0.9766), True), ((12.4219, 75.731000 - 60 * M / 0.9766), False),
    ((-12.4219, 75.7319), False), ((12.4219, -75.7319), False)])
@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_code_decides_whether_a_photo_was_taken_in_the_plot(read, api, position, inside, kind):  # noqa: F811
    """The model claims the opposite every time and is overruled."""
    api.script = [message(PHOTO | {"exif_inside_plot": not inside})]
    out = read(photo_at(*position, kind=kind), open_requests=[{"kind": "photos"}])
    assert out.payload["assessment"]["exif_inside_plot"] is inside
    assert out.payload["exif"]["lat"] == pytest.approx(position[0], abs=2e-6)


@pytest.mark.parametrize("area, metres, inside", [(3.9, 155, True), (3.9, 170, False), (None, 40, True),
                                                  (None, 60, False)])
def test_a_point_plot_reaches_as_far_as_its_declared_area(read, api, area, metres, inside):  # noqa: F811
    api.script = [message(PHOTO)]                            # 3.9 ha is a circle of 111 m
    out = read(photo_at(CENTRE[0] + metres * M, CENTRE[1]), open_requests=[{"kind": "photos"}], declared_area_ha=area,
               geometry={"type": "Point", "coordinates": [CENTRE[1], CENTRE[0]]})
    assert out.payload["assessment"]["exif_inside_plot"] is inside


def latitude_as(kind: int, count: int, value: bytes) -> bytes:
    """A photo whose latitude, three fractions in EXIF tag 2, is overwritten in the file by another kind of value."""
    good = photo_at(*CENTRE)
    at = good.index(b"\0\x02\0\x05\0\0\0\x03")
    return good[:at] + struct.pack(">HHI", 2, kind, count) + value + good[at + 12:]


@pytest.mark.parametrize("data", [
    png(), photo_at(0, 0), latitude_as(2, 4, b"12 N"), latitude_as(3, 1, b"\0\x0c\0\0"),
    png(exif=b"Exif\0\0 damaged")], ids=["none", "zero", "text", "one number", "damaged"])
def test_without_a_usable_position_the_question_stays_open(read, api, data):  # noqa: F811
    api.script = [message(PHOTO)]                            # the model says it was inside
    out = read(data, open_requests=[{"kind": "photos"}])
    assert out.payload["exif"] is None and out.payload["assessment"]["exif_inside_plot"] is None


@pytest.mark.parametrize("data", [b"%PDF-1.7 not an image", png()[:60]])
def test_a_file_that_is_no_image_goes_to_a_person_without_a_call(read, api, data):  # noqa: F811
    out = read(data, "image/png")
    assert out.kind == "unread_document" and "not an image" in out.payload["reason"] and api.bodies == []


def test_a_document_nobody_can_read_goes_to_a_person(read, api, monkeypatch, ctx, db):  # noqa: F811
    api.script = [message(stop="refusal")] * 2
    assert read(png()).kind == "unread_document"
    api.script = [message(NOT_A_RECORD)] + [message(stop="refusal")] * 2
    assert read(png()).kind == "unread_document"
    use_up_budget(db, ctx)
    assert read(png()).kind == "unread_document"
    calls = len(api.bodies)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    settings.cache_clear()
    out = read(png())
    assert (out.kind, out.source, len(api.bodies)) == ("unread_document", "none", calls)
    assert "no model" in out.payload["reason"]


def test_an_outage_is_not_stored_as_an_unread_document(read, api):  # noqa: F811
    api.script = [error(529, "overloaded_error")]
    with pytest.raises(client.ModelUnavailable):
        read(png())


def test_the_position_is_not_told_to_the_model(read, api):  # noqa: F811
    api.script = [message(PHOTO)]
    read(photo_at(*CENTRE), open_requests=[{"kind": "photos"}])
    assert "12.42" not in sent(api.bodies[0]) and "75.73" not in sent(api.bodies[0])
