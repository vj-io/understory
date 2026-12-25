"""Uploaded bytes to submissions. Files are built here the way the real programs write them."""
import io
import json
import zipfile

import pytest
from PIL import Image, PngImagePlugin

from understory import intake_files as f
from understory.workflow import supervisor

SQUARE = [("12.421000", "75.731000"), ("12.421000", "75.732800"), ("12.422800", "75.732800"),
          ("12.422800", "75.731000")]


def parse(name, data, limit=50):
    return f.parse(name, data, limit)


def fields(subs):
    return [s["fields"] for s in subs]


@pytest.mark.parametrize(("encoding", "delimiter"), [
    ("utf-8-sig", ","), ("utf-16", "\t"), ("utf-16-le", ","), ("utf-8", ";"), ("utf-8", "|")])
def test_csv_in_any_script_and_dialect(encoding, delimiter):
    rows = [["ಹೆಸರು", "ಸದಸ್ಯ ಸಂಖ್ಯೆ", "ವಿಸ್ತೀರ್ಣ"], ["ಬೋಪಣ್ಣ", "M-1", "2-15"], ["ಕಾವೇರಿ", "M-2", "1-00"]]
    text = "".join(delimiter.join(r) + "\r\n" for r in rows)
    subs, _ = parse("g.csv", text.encode(encoding))
    assert fields(subs)[0] == {"ಹೆಸರು": "ಬೋಪಣ್ಣ", "ಸದಸ್ಯ ಸಂಖ್ಯೆ": "M-1", "ವಿಸ್ತೀರ್ಣ": "2-15"}
    assert len(subs) == 2


def test_cp1252_and_quoted_multiline_cells():
    data = 'Grower name,Member No,Boundary\r\nRen\xe9,M-1,"12.421000, 75.731000\n12.421000, 75.732800"\r\n'
    subs, _ = parse("g.csv", data.encode("cp1252"))
    assert subs[0]["fields"]["Grower name"] == "René"
    assert subs[0]["fields"]["Boundary"] == "12.421000, 75.731000\n12.421000, 75.732800"


def test_stray_notes_and_blank_rows_are_skipped_without_shifting_and_are_listed():
    data = (b"Kodagu growers, March\n\nGrower name,Member No,Village,Area\nA,M-1,,2 acres\n\nchecked by the office,,,\n"
            b"B,M-2,Napoklu,\n")
    subs, skipped = parse("g.csv", data)
    assert fields(subs) == [{"Grower name": "A", "Member No": "M-1", "Area": "2 acres"},
                            {"Grower name": "B", "Member No": "M-2", "Village": "Napoklu"}]
    assert [s["source"] for s in subs] == ["g.csv row 4", "g.csv row 7"]
    assert any("row 1" in s for s in skipped) and any("row 6" in s for s in skipped)


def test_row_with_too_many_cells_says_why():
    subs, _ = parse("g.csv", b"Grower name,Member No\nA,M-1,spill\nB,M-2\nC,M-3\n")
    assert "columns may have shifted" in subs[0]["problem"] and "problem" not in subs[1]


def test_vertex_rows_are_joined_by_member_and_point_number():
    lines = ["Grower name,Member No,Point,Latitude,Longitude"]
    lines += [f"A,M-1,{n},{a},{b}" for n, (a, b) in enumerate(SQUARE, 1)]
    lines += [f"B,M-2,{n},{a},{b}" for n, (a, b) in enumerate(SQUARE[:3], 1)]
    subs, _ = parse("g.csv", "\n".join(lines).encode())
    assert [len(s["fields"]["coordinates"].split(" | ")) for s in subs] == [4, 3]
    assert subs[0]["source"] == "g.csv rows 2-5" and "Latitude" not in subs[0]["fields"]


def test_vertex_rows_with_a_missing_corner_are_not_joined():
    data = b"Grower name,Member No,Point,Latitude,Longitude\nA,M-1,1,12.421000,75.731000\nA,M-1,2,,\n"
    subs, _ = parse("g.csv", data)
    assert len(subs) == 2 and all("missing" in s["problem"] for s in subs)


def test_limits_and_refusals():
    with pytest.raises(f.BadUpload, match="limit is 2") as too_many:
        parse("g.csv", b"name,ref\na,1\nb,2\nc,3\n", 2)
    assert too_many.value.code == "TOO_MANY_PLOTS"
    for data in (b"\x89PNG\r\n", b"%PDF-1.7", b"one\ntwo\n", b"a,b\n\x00\x00binary"):
        with pytest.raises(f.BadUpload):
            parse("g.csv", data)


def test_formula_cells_stay_text():
    subs, _ = parse("g.csv", b'name,ref,area\n"=HYPERLINK(""http://x"")",M-1,=1+1\nb,M-2,2 ha\n')
    assert subs[0]["fields"]["area"] == "=1+1"


# ---------------------------------------------------------------- XLSX ----

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def xlsx(sheets: list[str], shared: list[str] = (), extra: dict | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f"<workbook {NS} {REL}><sheets>" + "".join(
            f'<sheet name="s{n}" sheetId="{n}" r:id="rId{n}"/>' for n in range(1, len(sheets) + 1))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1))
            + "</Relationships>")
        for n, body in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{n}.xml", f"<worksheet {NS}>{body}</worksheet>")
        if shared:
            z.writestr("xl/sharedStrings.xml", f"<sst {NS}>" + "".join(shared) + "</sst>")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def test_xlsx_numbers_as_written_merged_cells_and_first_sheet_with_data():
    shared = ["<si><t>Grower name</t></si>", "<si><r><t>K. </t></r><r><t>Bopanna</t></r><rPh><t>no</t></rPh></si>"]
    sheet = ('<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Member No</t></is></c>'
             '<c r="C1" t="str"><v>Point</v></c><c r="D1" t="inlineStr"><is><t>Latitude</t></is></c>'
             '<c r="E1" t="inlineStr"><is><t>Longitude</t></is></c></row>'
             + "".join(f'<row r="{n + 1}">' + (f'<c r="A{n + 1}" t="s"><v>1</v></c><c r="B{n + 1}" t="inlineStr"><is>'
                                               '<t>M-1</t></is></c>' if n == 1 else "")
                       + f'<c r="C{n + 1}"><v>{n}</v></c><c r="D{n + 1}"><v>{a}</v></c><c r="E{n + 1}"><v>{b}</v></c>'
                       "</row>" for n, (a, b) in enumerate(SQUARE, 1))
             + '</sheetData><mergeCells><mergeCell ref="A2:A5"/><mergeCell ref="B2:B5"/></mergeCells>')
    subs, _ = parse("g.xlsx", xlsx(["<sheetData/>", sheet], shared))
    assert len(subs) == 1
    assert subs[0]["fields"]["Grower name"] == "K. Bopanna"
    assert subs[0]["fields"]["coordinates"].startswith("12.421000, 75.731000 | 12.421000, 75.732800")


def test_xlsx_formulas_are_never_evaluated():
    sheet = ('<sheetData><row r="1"><c r="A1" t="str"><v>name</v></c><c r="B1" t="str"><v>area</v></c></row>'
             '<row r="2"><c r="A2" t="str"><v>x</v></c><c r="B2"><f>1+1</f></c></row></sheetData>')
    subs, skipped = parse("g.xlsx", xlsx([sheet]))
    assert subs[0]["fields"] == {"name": "x"} and "formula" in skipped[0]


def test_zip_bomb_and_other_archives_are_refused(monkeypatch):
    bomb = xlsx(["<sheetData>" + " " * (f.MAX_UNZIPPED + 1) + "</sheetData>"])
    assert len(bomb) < 100_000
    with pytest.raises(f.BadUpload) as big:
        parse("g.xlsx", bomb)
    assert big.value.code == "FILE_TOO_LARGE"
    plain = io.BytesIO()
    with zipfile.ZipFile(plain, "w") as z:
        z.writestr("a.csv", "a,b\n1,2\n")
    with pytest.raises(f.BadUpload, match="zip archive"):
        parse("g.xlsx", plain.getvalue())


BOMB = ('<?xml version="1.0"?><!DOCTYPE kml [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        "<kml><Placemark><name>&b;</name></Placemark></kml>")


@pytest.mark.parametrize("data", [BOMB.encode(), BOMB.replace('"1.0"', '"1.0" encoding="UTF-16"').encode("utf-16"),
                                  b'<?xml version="1.0"?><!DOCTYPE kml SYSTEM "file:///etc/passwd"><kml/>'])
def test_xml_with_a_dtd_is_refused(data):
    with pytest.raises(f.BadUpload, match="document type declaration"):
        parse("g.kml", data)


def test_dtd_inside_a_workbook_is_refused():
    with pytest.raises(f.BadUpload, match="document type declaration"):
        parse("g.xlsx", xlsx(["<sheetData/>"], extra={"xl/sharedStrings.xml": "<!DOCTYPE sst []><sst/>"}))


# ---------------------------------------------------------------- geographic ----

RING = ",".join(f"[{lon},{lat}]" for lat, lon in [*SQUARE, SQUARE[0]])


def test_geojson_keeps_the_precision_of_the_text():
    square = f'{{"type":"Polygon","coordinates":[[{RING}]]}}'
    text = ('{"type":"FeatureCollection","features":['
            f'{{"type":"Feature","properties":{{"ProducerName":"A","Area":2.50}},"geometry":{square}}},'
            f'{{"type":"Feature","properties":{{}},"geometry":{{"type":"MultiPolygon","coordinates":[[[{RING}]]]}}}},'
            f'{{"type":"Feature","properties":null,"geometry":{{"type":"MultiPolygon","coordinates":'
            f'[[[{RING}]],[[{RING}]]]}}}},'
            '{"type":"Feature","properties":{"name":"B"},"geometry":{"type":"Point","coordinates":[75.7,12.4,900]}},'
            '{"type":"Feature","properties":{"name":"C"},"geometry":{"type":"LineString","coordinates":[[1,2]]}},'
            '{"type":"Feature","properties":{"name":"D"},"geometry":{"type":"Point","coordinates":[1e999,2]}}]}')
    subs, _ = parse("g.geojson", text.encode())
    assert subs[0]["source_decimals"] == 6 and subs[0]["fields"] == {"ProducerName": "A", "Area": "2.50"}
    assert subs[1]["geometry"]["type"] == "Polygon" and "notes" not in subs[1]
    assert [s["notes"][0][:6] for s in subs[2:4]] == ["part 1", "part 2"]
    assert subs[4]["source_decimals"] == 1 and subs[4]["geometry"]["coordinates"] == [75.7, 12.4]
    assert "not a plot" in subs[5]["problem"] and "geometry" not in subs[5]
    assert "out of range" in subs[6]["problem"]


@pytest.mark.parametrize("text", ["{", '{"type":"FeatureCollection","features":[NaN]}', "[" * 100_000, "[1,2]"])
def test_bad_json_is_refused_not_crashed_on(text):
    with pytest.raises(f.BadUpload):
        parse("g.geojson", text.encode())


def test_kml_and_gpx():
    coords = " ".join(f"{lon},{lat},0" for lat, lon in [*SQUARE, SQUARE[0]])
    kml = ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>A</name><ExtendedData>'
           '<Data name="Member No"><value>M-1</value></Data></ExtendedData><Polygon><outerBoundaryIs><LinearRing>'
           f"<coordinates>{coords}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>"
           "<Placemark><name>B</name><LineString><coordinates>1,2 3,4</coordinates></LineString></Placemark>"
           "</Document></kml>")
    subs, _ = parse("g.kml", kml.encode())
    assert subs[0]["fields"] == {"name": "A", "Member No": "M-1"} and subs[0]["source_decimals"] == 6
    assert len(subs[0]["geometry"]["coordinates"][0]) == 5 and "open line" in subs[1]["problem"]
    points = "".join(f'<trkpt lat="{a}" lon="{b}"/>' for a, b in SQUARE)
    gpx = (f'<gpx><wpt lat="12.4" lon="75.7"><name>W</name></wpt><trk><name>T</name><trkseg>{points}</trkseg>'
           "</trk></gpx>")
    subs, _ = parse("g.gpx", gpx.encode())
    assert [(s["fields"]["name"], s["geometry"]["type"]) for s in subs] == [("T", "Polygon"), ("W", "Point")]
    assert subs[0]["source_decimals"] == 6


# ---------------------------------------------------------------- documents ----

def photo(fmt="JPEG", **save):
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"
    exif[0x8825] = {1: "N", 2: (12.0, 25.0, 18.0), 3: "E", 4: (75.0, 43.0, 52.0)}
    exif[0x8769] = {0x9003: "2026:01:04 10:00:00", 0xA431: "SERIAL-123"}
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "green").save(out, fmt, exif=exif.tobytes(), **save)
    return out.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_images_keep_where_and_when_and_nothing_else(fmt):
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "PRIVATE-NOTE")
    source = photo(fmt, **({"pnginfo": info} if fmt == "PNG" else {"comment": b"PRIVATE-NOTE"}))
    assert b"PRIVATE-NOTE" in source and b"SecretCam" in source
    data, media = f.clean_image(source + b"<script>alert(1)</script>PK\x03\x04")
    assert media == f"image/{fmt.lower()}"
    for secret in (b"SecretCam", b"SERIAL-123", b"PRIVATE-NOTE", b"<script>", b"PK\x03\x04"):
        assert secret not in data
    exif = Image.open(io.BytesIO(data)).getexif()
    assert exif.get_ifd(0x8825)[1] == "N" and float(exif.get_ifd(0x8825)[2][1]) == 25.0
    assert exif.get_ifd(0x8769)[0x9003] == "2026:01:04 10:00:00"


def test_images_that_are_not_images_or_are_too_big():
    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, "GIF")
    for data in (out.getvalue(), b"\xff\xd8\xffnope", photo()[:100]):
        with pytest.raises(f.BadUpload) as bad:
            f.clean_image(data)
        assert bad.value.code == "BAD_IMAGE"
    out = io.BytesIO()
    Image.new("1", (7000, 6000)).save(out, "PNG")
    with pytest.raises(f.BadUpload) as big:
        f.clean_image(out.getvalue())
    assert big.value.code == "IMAGE_TOO_LARGE"


def test_documents_match_the_member_number_exactly():
    subs, _ = parse("g.csv", b"Grower name,Member No\nA,M-10\nB,M-104\nC,104\n")
    unmatched = f.match_documents(subs, [("M-104_rtc.png", "x"), ("m10 photo.jpg", "y"), ("other.png", "z")])
    assert [s["documents"] for s in subs] == [["y"], ["x"], []] and unmatched == ["other.png"]


# ---------------------------------------------------------------- the real intake step ----

def test_parsed_rows_pass_the_real_intake(db):
    """Text is verbatim and coordinates are in a shape intake can split, or a plot would not reach NORMALIZED."""
    lines = ["Grower name,Member No,Point,Latitude,Longitude,Area"]
    lines += [f"A,M-1,{n},{a},{b},9.6 acres" for n, (a, b) in enumerate(SQUARE, 1)]
    comma = ["Grower name;Member No;Point;Latitude;Longitude;Area"]
    comma += [f"B;M-2;{n};{a.replace('.', ',')};{b.replace('.', ',')};9,6 acres"
              for n, (a, b) in enumerate(SQUARE, 1)]
    square = ('{"type":"Feature","properties":{"name":"C"},"geometry":{"type":"Polygon","coordinates":[['
              + RING + "]]}}")
    subs = [parse("a.csv", "\n".join(lines).encode())[0][0], parse("b.csv", "\n".join(comma).encode())[0][0],
            parse("c.geojson", square.encode())[0][0]]
    with db.tx() as c:
        cohort = db.create_cohort(c, "Test", "kodagu", "coffee", 1)
        ids = [db.create_plot(c, cohort, json.loads(json.dumps(s)), "IN", "coffee") for s in subs]
    for _ in ids:
        assert supervisor.run_once("w", {})
    with db.tx() as c:
        plots = [db.plot(c, i) for i in ids]
    assert [(p["state"], p["source_decimals"]) for p in plots] == [("NORMALIZED", 6)] * 3
