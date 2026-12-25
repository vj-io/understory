"""Uploaded files to submissions, and document images made safe to store.

Everything here reads untrusted bytes. Text is kept exactly as written (intake refuses numbers that are not in
the submission), nothing is evaluated, and a row that cannot be read becomes a submission that says why.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import zipfile
import zlib
from collections import Counter
from decimal import Decimal
from itertools import islice
from xml.etree import ElementTree
from xml.parsers import expat

from PIL import Image

from .agents.rules import _match

MAX_GRID_ROWS = 20_000
MAX_COLUMNS = 200
MAX_UNZIPPED = 16 * 1024 * 1024
MAX_TEXT = 12 * 1024 * 1024              # characters in all cells: one long shared string can fill every cell
MAX_PIXELS = 17_000_000                  # what is decoded into memory; a larger photograph is read at a smaller scale
MAX_PIXELS_STATED = 120_000_000
PHOTO_EDGE = 3000                        # pixels: more than a model or a dossier shows
MAX_VERTICES = 2_000                     # a four-kilometre boundary walked with a point every two metres
_POINT_HEADER = re.compile(r"(point|vertex|corner|pt|seq|sequence)( ?(no|number|id|#))?\.?|ಬಿಂದು|പോയിന്റ്|புள்ளி")


class BadUpload(ValueError):
    """The file as a whole cannot be used. `code` is stable, for the API."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code, self.detail = code, detail


def parse(filename: str, data: bytes, max_rows: int) -> tuple[list[dict], list[str]]:
    """Submissions, and what was skipped. The kind of file is read from its content, not its name."""
    name = re.split(r"[\\/]", filename or "")[-1].replace("\x00", "")[:120] or "upload"
    skipped: list[str] = []
    # Small values cost far more memory once read than they take in the file, so they are counted before.
    pieces = 200_000 + 200 * max_rows
    if data.startswith(b"PK\x03\x04"):
        subs = _rows(name, _xlsx(data, skipped, pieces), skipped)
    elif data.startswith((b"\x89PNG", b"\xff\xd8\xff", b"%PDF", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf")):
        raise BadUpload("UNSUPPORTED_FILE", "send a CSV, XLSX, GeoJSON, KML or GPX file")
    else:
        text = _decode(data)
        head = text.lstrip()[:1]
        if "\x00" in text:
            raise BadUpload("UNSUPPORTED_FILE", "the file is binary, not a table or a map file")
        if head in ("{", "["):
            if text.count(",") > pieces:
                raise BadUpload("FILE_TOO_LARGE", "the file holds too many values")
            subs = _geojson(name, text, max_rows)
        elif head == "<":
            subs = _xml_file(name, data, pieces, max_rows)
        else:
            subs = _rows(name, _csv(text), skipped)
    if not subs:
        raise BadUpload("NO_ROWS", "no rows or plots were found in the file")
    _within(len(subs), max_rows)
    return subs, skipped


def _within(plots: int, max_rows: int) -> None:
    if plots > max_rows:
        raise BadUpload("TOO_MANY_PLOTS", f"the file holds too many plots; the limit is {max_rows}")


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    head = data[:2000]
    if head.count(0) > len(head) // 5:             # UTF-16 without a byte order mark
        return data.decode("utf-16-le" if head[1::2].count(0) > head[::2].count(0) else "utf-16-be", errors="replace")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


# ---------------------------------------------------------------- tables ----

def _csv(text: str) -> list[tuple[int, list[str]]]:
    def read(delimiter: str, limit: int | None = None) -> list[list[str]]:
        return list(islice(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), limit))

    def fit(delimiter: str) -> tuple[int, int]:
        widths = Counter(len(r) for r in read(delimiter, 100) if len(r) > 1)
        if not widths:
            return 0, 0
        width, n = widths.most_common(1)[0]
        return n, width

    try:
        delimiter = max(",;\t|", key=fit)
        rows = read(delimiter, MAX_GRID_ROWS + 1)
    except csv.Error as exc:
        raise BadUpload("BAD_CSV", f"the file could not be read as CSV: {exc}") from exc
    if len(rows) > MAX_GRID_ROWS:
        raise BadUpload("TOO_MANY_PLOTS", "the file has too many rows")
    return list(enumerate(rows, 1))


def _filled(row: list[str]) -> int:
    return sum(1 for c in row if c.strip())


def _number_like(cell: str) -> bool:
    return bool(re.fullmatch(r"\s*-?\d+([.,]\d+)?\s*", cell))


def _rows(name: str, grid: list[tuple[int, list[str]]], skipped: list[str]) -> list[dict]:
    if sum(len(c) for _, r in grid for c in r) > MAX_TEXT:
        raise BadUpload("FILE_TOO_LARGE", "the cells hold too much text")
    widths = Counter(_filled(r) for _, r in grid if _filled(r) > 1)
    if not widths:
        raise BadUpload("UNSUPPORTED_FILE", "no table with a header row and at least two columns was found")
    # The header names every column, so it is as wide as the widest of the usual rows (not of a stray wide one).
    width = min(max(_filled(r) for _, r in grid[:50]), widths.most_common(1)[0][0] + 1)
    need = max(2, math.ceil(width * 0.6))
    start = next((i for i, (_, r) in enumerate(grid)
                  if _filled(r) >= need and sum(map(_number_like, r)) < _filled(r) / 2), None)
    if start is None:
        raise BadUpload("NO_HEADER", "no header row was found")
    header: list[str] = []
    for n, cell in enumerate(grid[start][1][:MAX_COLUMNS], 1):
        title = " ".join(cell.split())[:100] or f"column {n}"
        while title in header:
            title += " (2)"
        header.append(title)
    for number, row in grid[:start]:
        if _filled(row):
            skipped.append(f"row {number}: above the header")

    out: list[tuple[int, dict, str | None]] = []
    for number, row in grid[start + 1:]:
        filled = _filled(row)
        if not filled:
            continue
        if filled == 1 and len(header) >= 3:
            skipped.append(f"row {number}: a note, one cell only: {next(c for c in row if c.strip()).strip()[:80]}")
            continue
        if [" ".join(c.split()) for c in row[:len(header)]] == [" ".join(c.split()) for c in grid[start][1]]:
            skipped.append(f"row {number}: the header repeated")
            continue
        problem = None
        if any(c.strip() for c in row[len(header):]):
            problem = "the row has more cells than the header, so columns may have shifted"
        if any(c.count("\n") > 30 or len(c) > 10_000 for c in row):
            problem = "a cell is far too long, probably an unclosed quotation mark"
        titles = header + [f"column {n}" for n in range(len(header) + 1, len(row) + 1)]
        fields = {h: c.strip()[:10_000] for h, c in zip(titles, row[:MAX_COLUMNS], strict=False) if c.strip()}
        out.append((number, fields, problem))
    return _join_vertices(name, header, out)


def _join_vertices(name: str, header: list[str], rows: list[tuple[int, dict, str | None]]) -> list[dict]:
    """One row per corner becomes one plot: same member number (or name), point numbers counting up by one."""
    cols = _match(dict.fromkeys(header, ""))
    point = next((h for h in header if _POINT_HEADER.fullmatch(h.lower())), None)
    key_col = cols.get("producer_ref") or cols.get("producer_name")
    has_coords = ("lat" in cols and "lon" in cols) or "coordinates" in cols
    groups: list[list[tuple[int, dict, str | None]]] = []
    previous: tuple[str, int] | None = None
    for row in rows:
        fields = row[1]
        step = int(fields[point]) if point and fields.get(point, "").isdigit() and len(fields[point]) < 6 else None
        key = fields.get(key_col, "") if key_col else ""
        if previous and has_coords and step == previous[1] + 1 and key in ("", previous[0]):
            groups[-1].append(row)
            previous = (previous[0], step)
        else:
            groups.append([row])
            previous = (key, step) if step is not None and key else None

    subs = []
    for group in groups:
        first, fields = group[0][0], dict(group[0][1])
        source, notes = f"{name} row {first}", []
        if len(group) > 1:
            corners = [_corner(r, cols) for _, r, _ in group]
            if all(corners):
                for h in (cols.get("lat"), cols.get("lon"), cols.get("coordinates"), point):
                    fields.pop(h, None)
                fields["coordinates"] = " | ".join(corners)
                source = f"{name} rows {first}-{group[-1][0]}"
                notes.append(f"{len(group)} rows, one per corner, joined into one boundary")
            else:                                   # a corner is missing: better separate than wrong
                subs += [_sub(f"{name} row {n}", f, p or "one corner per row, and a corner of this plot is missing")
                         for n, f, p in group]
                continue
        sub = _sub(source, fields, next((p for _, _, p in group if p), None))
        if notes:
            sub["notes"] = notes
        subs.append(sub)
    return subs


def _corner(fields: dict, cols: dict) -> str:
    """One corner as text the coordinate parser reads, built from the cells as written; empty if incomplete."""
    if "lat" not in cols or "lon" not in cols:
        return fields.get(cols["coordinates"], "")
    lat, lon = fields.get(cols["lat"]), fields.get(cols["lon"])
    if not (lat and lon):
        return ""
    # With decimal commas a comma between the two cannot be told from a decimal point.
    return f"{lat} {lon}" if "," in lat + lon else f"{lat}, {lon}"


def _sub(source: str, fields: dict, problem: str | None = None) -> dict:
    if len(fields) > MAX_COLUMNS:
        fields = dict(islice(fields.items(), MAX_COLUMNS))
        problem = problem or f"the plot has more than {MAX_COLUMNS} properties"
    sub = {"source": source, "fields": fields, "documents": []}
    if problem:
        sub["problem"] = problem
    return sub


# ---------------------------------------------------------------- XML ----

def _xml(data: bytes, pieces: int) -> ElementTree.Element:
    """An element tree with namespaces dropped. A DTD or an entity declaration refuses the whole file."""
    if data.count(b"<") + data.count(b"=") > 4 * pieces:       # tags and attributes
        raise BadUpload("FILE_TOO_LARGE", "the file holds too many elements")
    builder, depth = ElementTree.TreeBuilder(), 0

    def refuse(*_):
        raise BadUpload("UNSAFE_XML", "XML with a document type declaration or entities is not accepted")

    def start(tag, attrs):
        nonlocal depth
        depth += 1
        if depth > 100:
            raise BadUpload("UNSAFE_XML", "the XML is nested too deeply")
        builder.start(tag.rsplit("}", 1)[-1], {k.rsplit("}", 1)[-1]: v for k, v in attrs.items()})

    def end(tag):
        nonlocal depth
        depth -= 1
        builder.end(tag.rsplit("}", 1)[-1])

    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = parser.UnparsedEntityDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(data, True)
        return builder.close()
    except (expat.ExpatError, LookupError, ElementTree.ParseError) as exc:
        raise BadUpload("BAD_XML", f"the XML could not be read: {exc}") from exc


# ---------------------------------------------------------------- XLSX ----

def _xlsx(data: bytes, skipped: list[str], pieces: int) -> list[tuple[int, list[str]]]:
    budget = MAX_UNZIPPED
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = set(archive.namelist())
        if "xl/workbook.xml" not in names:
            raise BadUpload("UNSUPPORTED_FILE", "a zip archive that is not an XLSX workbook is not accepted")

        def part(path: str) -> ElementTree.Element | None:
            nonlocal budget
            if path not in names:
                return None
            with archive.open(path) as fh:         # read by count: the sizes in the zip header can lie
                raw = fh.read(budget + 1)
            budget -= len(raw)
            if budget < 0:
                raise BadUpload("FILE_TOO_LARGE", "the workbook unpacks to more than the limit")
            return _xml(raw, pieces)

        rels = part("xl/_rels/workbook.xml.rels")
        targets = {} if rels is None else {r.get("Id"): r.get("Target", "") for r in rels.iter("Relationship")}
        strings = part("xl/sharedStrings.xml")
        shared = [] if strings is None else [_text(si) for si in strings.findall("si")]
        for sheet in part("xl/workbook.xml").iter("sheet"):
            target = targets.get(sheet.get("id"), "")
            root = part(target.lstrip("/") if target.startswith("/") else f"xl/{target}")
            if root is not None and (grid := _sheet(root, shared, skipped)):
                return grid
    except BadUpload:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, ValueError, NotImplementedError, RuntimeError) as exc:
        raise BadUpload("BAD_XLSX", "the workbook could not be read") from exc
    raise BadUpload("NO_ROWS", "no sheet with data was found")


def _text(element: ElementTree.Element) -> str:
    """The text of a shared or inline string: plain or in runs, without the phonetic guide."""
    return "".join(t.text or "" for child in element if child.tag != "rPh" for t in child.iter("t"))


def _cell_ref(ref: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"([A-Z]{1,3})(\d{1,7})", ref or "")
    if not m:
        return None
    column = 0
    for letter in m[1]:
        column = column * 26 + ord(letter) - 64
    return int(m[2]), column - 1


def _sheet(root: ElementTree.Element, shared: list[str], skipped: list[str]) -> list[tuple[int, list[str]]]:
    cells: dict[int, dict[int, str]] = {}
    row_no, formulas = 0, 0
    for row in root.iter("row"):
        row_no = int(row.get("r") or row_no + 1)
        column = -1
        for c in row.findall("c"):
            ref = _cell_ref(c.get("r", ""))
            column = ref[1] if ref else column + 1
            kind, v = c.get("t", "n"), c.findtext("v")
            if kind == "inlineStr":
                inline = c.find("is")
                value = "" if inline is None else _text(inline)
            elif v is None:
                value = ""
                formulas += c.find("f") is not None
            elif kind == "s":
                index = int(v)
                value = shared[index] if 0 <= index < len(shared) else ""
            elif kind == "b":
                value = "TRUE" if v == "1" else "FALSE"
            else:                                   # numbers as written, cached formula text, error text
                value = v
            if value and column < MAX_COLUMNS:
                cells.setdefault(row_no, {})[column] = value
        if len(cells) > MAX_GRID_ROWS:
            raise BadUpload("TOO_MANY_PLOTS", "the sheet has too many rows")
    # A value merged down over several rows belongs to each; merged across, it stays in its first cell.
    for merge in islice(root.iter("mergeCell"), 2000):
        a, _, b = merge.get("ref", "").partition(":")
        first, last = _cell_ref(a), _cell_ref(b)
        if first and last and (value := cells.get(first[0], {}).get(first[1])):
            for r in range(first[0] + 1, min(last[0], first[0] + 1000) + 1):
                if r in cells:
                    cells[r].setdefault(first[1], value)
    if formulas:
        skipped.append(f"{formulas} formula cells had no stored value and were left empty")
    return [(r, [cells[r].get(i, "") for i in range(max(cells[r]) + 1)]) for r in sorted(cells)]


# ---------------------------------------------------------------- geographic files ----

class _Unreadable(ValueError):
    pass


class _Num(float):
    """A JSON number that remembers how it was written."""

    __slots__ = ("text",)

    def __new__(cls, text: str):
        number = super().__new__(cls, text)
        number.text = text
        return number


def _decimals(text: str) -> int:
    return min(15, max(0, -Decimal(text).as_tuple().exponent))        # a float carries no more


def _position(text_lon: str, text_lat: str, decimals: list[int]) -> list[float]:
    try:
        lon, lat = float(text_lon), float(text_lat)
        if not (abs(lon) <= 360 and abs(lat) <= 360):   # also refuses NaN and infinity
            raise _Unreadable(f"a coordinate is out of range: {text_lon[:30]}, {text_lat[:30]}")
        decimals += (_decimals(text_lon.strip()), _decimals(text_lat.strip()))
    except (ValueError, ArithmeticError) as exc:
        raise _Unreadable(str(exc) if isinstance(exc, _Unreadable) else "a coordinate is not a number") from exc
    return [lon, lat]


def _geo_sub(source: str, fields: dict, geometry: dict | None, decimals: list[int], notes: list[str],
             problem: str | None = None) -> dict:
    sub = _sub(source, fields, problem)
    if geometry:
        sub |= {"geometry": geometry, "source_decimals": max(decimals)}
    if notes:
        sub["notes"] = notes
    return sub


def _parts(source: str, fields: dict, shapes: list[tuple[str, list]], decimals: list[int]) -> list[dict]:
    """One submission per part; a single part is just that shape."""
    out = []
    for n, (kind, coordinates) in enumerate(shapes, 1):
        many = len(shapes) > 1
        notes = [f"part {n} of {len(shapes)} of a multi-part shape"] if many else []
        out.append(_geo_sub(source + (f" part {n}" if many else ""), fields,
                            {"type": kind, "coordinates": coordinates}, decimals, notes))
    return out


def _json_value(value) -> str:
    if isinstance(value, _Num):
        return value.text
    if isinstance(value, str):
        return value.strip()
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_position(p, decimals: list[int]) -> list[float]:
    if not (isinstance(p, list) and len(p) >= 2 and isinstance(p[0], _Num) and isinstance(p[1], _Num)):
        raise _Unreadable("a position is not a pair of numbers")
    return _position(p[0].text, p[1].text, decimals)


def _json_rings(rings, decimals: list[int]) -> list:
    if not (isinstance(rings, list) and rings and all(isinstance(r, list) and r for r in rings)):
        raise _Unreadable("the polygon has no rings")
    if sum(map(len, rings)) > MAX_VERTICES:
        raise _Unreadable("the boundary has too many points")
    return [[_json_position(p, decimals) for p in ring] for ring in rings]


def _geojson(name: str, text: str, max_rows: int) -> list[dict]:
    def constant(value):
        raise BadUpload("BAD_GEOJSON", f"{value} is not a number")

    try:
        doc = json.loads(text, parse_float=_Num, parse_int=_Num, parse_constant=constant)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise BadUpload("BAD_GEOJSON", "the file is not valid JSON") from exc
    kind = doc.get("type") if isinstance(doc, dict) else None
    if kind == "FeatureCollection" and isinstance(doc.get("features"), list):
        features = doc["features"]
    elif kind == "Feature":
        features = [doc]
    elif kind in ("Point", "Polygon", "MultiPolygon"):
        features = [{"geometry": doc}]
    else:
        raise BadUpload("BAD_GEOJSON", "expected a FeatureCollection, a Feature or a geometry")

    _within(len(features), max_rows)
    out = []
    for n, feature in enumerate(features, 1):
        source, feature = f"{name} feature {n}", feature if isinstance(feature, dict) else {}
        props = feature.get("properties")
        fields = {str(k)[:100]: v[:10_000] for k, raw in (props if isinstance(props, dict) else {}).items()
                  if raw is not None and (v := _json_value(raw))}
        g, decimals = feature.get("geometry"), []
        try:
            if not isinstance(g, dict):
                raise _Unreadable("the feature has no geometry")
            gtype, coords = g.get("type"), g.get("coordinates")
            if gtype == "Point":
                shapes = [("Point", _json_position(coords, decimals))]
            elif gtype == "Polygon":
                shapes = [("Polygon", _json_rings(coords, decimals))]
            elif gtype == "MultiPolygon" and isinstance(coords, list) and coords:
                shapes = [("Polygon", _json_rings(part, decimals)) for part in coords]
            else:
                raise _Unreadable(f"a {str(gtype)[:30]} is not a plot: send a point or a polygon")
        except _Unreadable as exc:
            out.append(_geo_sub(source, fields, None, [], [], str(exc)))
            continue
        out += _parts(source, fields, shapes, decimals)
    return out


def _xml_file(name: str, data: bytes, pieces: int, max_rows: int) -> list[dict]:
    root = _xml(data, pieces)
    if root.tag == "kml":
        _within(sum(1 for _ in root.iter("Placemark")), max_rows)
        return _kml(name, root)
    if root.tag == "gpx":
        _within(sum(1 for tag in ("trk", "rte", "wpt") for _ in root.iter(tag)), max_rows)
        return _gpx(name, root)
    raise BadUpload("UNSUPPORTED_FILE", "the XML is neither KML nor GPX")


def _kml_positions(element: ElementTree.Element, decimals: list[int]) -> list[list[float]]:
    tuples = (element.findtext(".//coordinates") or "").split(maxsplit=MAX_VERTICES)
    if not tuples or len(tuples) > MAX_VERTICES:
        raise _Unreadable("the shape has no coordinates" if not tuples else "the boundary has too many points")
    out = []
    for t in tuples:
        parts = t.split(",")
        if len(parts) < 2:
            raise _Unreadable(f"not a longitude,latitude pair: {t[:40]}")
        out.append(_position(parts[0], parts[1], decimals))
    return out


def _kml(name: str, root: ElementTree.Element) -> list[dict]:
    out = []
    for n, mark in enumerate(root.iter("Placemark"), 1):
        source, decimals, fields = f"{name} placemark {n}", [], {}
        for tag in ("name", "description"):
            if value := (mark.findtext(tag) or "").strip():
                fields[tag] = value[:10_000]
        for item in [*mark.iter("Data"), *mark.iter("SimpleData")]:
            value = (item.findtext("value") if item.tag == "Data" else item.text) or ""
            if item.get("name") and value.strip():
                fields[item.get("name")[:100]] = value.strip()[:10_000]
        try:
            shapes = [("Polygon", [_kml_positions(b, decimals) for tag in ("outerBoundaryIs", "innerBoundaryIs")
                                   for b in polygon.iter(tag)]) for polygon in mark.iter("Polygon")]
            if any(not rings for _, rings in shapes):
                raise _Unreadable("a polygon has no boundary")
            if not shapes:
                shapes = [("Point", _kml_positions(p, decimals)[0]) for p in mark.iter("Point")]
            if not shapes:
                for line in mark.iter("LineString"):
                    ring = _kml_positions(line, decimals)
                    if len(ring) < 4 or ring[0] != ring[-1]:
                        raise _Unreadable("an open line, not a closed boundary")
                    shapes.append(("Polygon", [ring]))
            if not shapes:
                raise _Unreadable("the placemark has no point or polygon")
        except _Unreadable as exc:
            out.append(_geo_sub(source, fields, None, [], [], str(exc)))
            continue
        out += _parts(source, fields, shapes, decimals)
    return out


def _gpx(name: str, root: ElementTree.Element) -> list[dict]:
    """A track or a route is a walked boundary; a waypoint is a single point."""
    out = []
    shapes = [(tag, el, list(el.iter(point))) for tag, point in (("trk", "trkpt"), ("rte", "rtept"))
              for el in root.iter(tag)]
    shapes += [("wpt", el, [el]) for el in root.iter("wpt")]
    for n, (tag, element, points) in enumerate(shapes, 1):
        source, decimals = f"{name} {tag} {n}", []
        label = (element.findtext("name") or "").strip()
        fields = {"name": label[:200]} if label else {}
        try:
            if len(points) > MAX_VERTICES:
                raise _Unreadable("the boundary has too many points")
            ring = [_position(p.get("lon", ""), p.get("lat", ""), decimals) for p in points]
            if tag == "wpt":
                geometry = {"type": "Point", "coordinates": ring[0]}
            elif len(ring) >= 3:
                geometry = {"type": "Polygon", "coordinates": [ring]}
            else:
                raise _Unreadable("fewer than three points, so no boundary")
        except _Unreadable as exc:
            out.append(_geo_sub(source, fields, None, [], [], str(exc)))
            continue
        out.append(_geo_sub(source, fields, geometry, decimals, []))
    return out


# ---------------------------------------------------------------- documents ----

_FLIP = Image.Transpose
_TURNS = {2: _FLIP.FLIP_LEFT_RIGHT, 3: _FLIP.ROTATE_180, 4: _FLIP.FLIP_TOP_BOTTOM, 5: _FLIP.TRANSPOSE,
          6: _FLIP.ROTATE_270, 7: _FLIP.TRANSVERSE, 8: _FLIP.ROTATE_90}      # EXIF orientation


def clean_image(data: bytes) -> tuple[bytes, str]:
    """Re-encode a PNG or JPEG: pixels only, plus where and when the photograph was taken."""
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > MAX_PIXELS_STATED:
                raise BadUpload("IMAGE_TOO_LARGE", "the image has too many pixels")
            kind = "PNG" if image.format == "PNG" else "JPEG"          # a phone's MPO is a JPEG with extra pictures
            if image.format != "PNG":
                image.draft(None, (PHOTO_EDGE, PHOTO_EDGE))            # decodes at a half, a quarter or an eighth
            if image.width * image.height > MAX_PIXELS:
                raise BadUpload("IMAGE_TOO_LARGE", "the image has too many pixels")
            exif = image.getexif()
            gps = {k: v for k, v in exif.get_ifd(0x8825).items() if k in range(1, 8) or k == 29}
            taken, stamp = exif.get_ifd(0x8769).get(0x9003), exif.get(0x0132)
            alpha = kind == "PNG" and ("A" in image.getbands() or "transparency" in image.info)
            bare = image.convert("RGBA" if alpha else "RGB")
            if turn := _TURNS.get(exif.get(0x0112)):
                bare = bare.transpose(turn)
    except BadUpload:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise BadUpload("BAD_IMAGE", "not a PNG or JPEG image that can be read") from exc
    bare.info = {}                                           # no comments, profiles or text chunks
    keep = Image.Exif()
    if gps:
        keep[0x8825] = gps
    if taken:
        keep[0x8769] = {0x9003: taken}
    if stamp:
        keep[0x0132] = stamp
    options = {"quality": 92} if kind == "JPEG" else {}
    out = io.BytesIO()
    try:
        bare.save(out, kind, exif=keep.tobytes() if len(keep) else b"", **options)
    except (ValueError, TypeError, OSError, KeyError):       # damaged EXIF values: keep the picture
        out = io.BytesIO()
        bare.save(out, kind, **options)
    return out.getvalue(), "image/jpeg" if kind == "JPEG" else "image/png"


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+|\d+", text.lower())


def match_documents(subs: list[dict], documents: list[tuple[str, str]]) -> list[str]:
    """Attach each (file name, blob id) to the plots whose member number the name contains. Returns the rest."""
    refs = []
    for sub in subs:
        column = _match(sub["fields"]).get("producer_ref")
        refs.append(_tokens(sub["fields"][column]) if column else [])
    unmatched = []
    for name, blob_id in documents:
        stem = _tokens(name.rsplit(".", 1)[0])
        hits = [i for i, ref in enumerate(refs) if ref and any(stem[k:k + len(ref)] == ref for k in range(len(stem)))]
        longest = max((len("".join(refs[i])) for i in hits), default=0)
        best = [i for i in hits if len("".join(refs[i])) == longest]
        if not best or len({tuple(refs[i]) for i in best}) > 1:   # no member, or two it could be
            unmatched.append(name)
            continue
        for i in best:
            if blob_id not in subs[i]["documents"]:
                subs[i]["documents"].append(blob_id)
    return unmatched
