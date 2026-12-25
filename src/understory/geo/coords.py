"""Parse coordinate pairs the way field data actually arrives.

Handles decimal degrees, decimal-comma locales, degrees-minutes-seconds,
degrees-decimal-minutes, hemisphere letters before or after the value, and
labels such as "Lat:" / "Long:". Pure functions, no I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

BBox = tuple[float, float, float, float]  # (min_lon, min_lat, max_lon, max_lat)

_DEC_PAIR = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*$")
_DEC_COMMA_PAIR = re.compile(r"^\s*(-?\d+,\d+)\s*[;\s|/]\s*(-?\d+,\d+)\s*$")
_WORDS = (("NORTH", "N"), ("SOUTH", "S"), ("EAST", "E"), ("WEST", "W"))
_MULTI_LETTER = re.compile(r"[A-Z]{2,}")
_NON_HEMI_LETTER = re.compile(r"[A-DF-MO-RT-VX-Z]")
_HYPHEN_BETWEEN_DIGITS = re.compile(r"(?<=\d)-(?=\d)")
_TOKEN = re.compile(r"[NSEW]|-?\d+(?:\.\d+)?")
_SYMBOLS = str.maketrans(dict.fromkeys("°º˚′’‘'″”“\":,;|/()", " "))


class CoordinateError(ValueError):
    """The text cannot be read as one latitude/longitude pair."""


@dataclass(frozen=True)
class ParsedCoordinate:
    lat: float
    lon: float
    fmt: str  # decimal | decimal_comma | dms | dm | d
    decimals: int | None  # decimal digits in the source; None for DMS-style input
    notes: tuple[str, ...] = ()


def _ndec(s: str) -> int:
    return len(s.split(".")[1]) if "." in s else 0


def _check_range(lat: float, lon: float) -> None:
    if not -90.0 <= lat <= 90.0:
        raise CoordinateError(f"latitude {lat} out of range")
    if not -180.0 <= lon <= 180.0:
        raise CoordinateError(f"longitude {lon} out of range")


def _finish_decimal(a: float, b: float, fmt: str, decimals: int, notes: tuple[str, ...]) -> ParsedCoordinate:
    lat, lon = a, b
    if abs(lat) > 90.0 and abs(lon) <= 90.0:
        lat, lon = lon, lat
        notes = notes + ("axes swapped: first value cannot be a latitude",)
    _check_range(lat, lon)
    return ParsedCoordinate(lat, lon, fmt, decimals, notes)


def _to_degrees(parts: list[float]) -> float:
    if not 1 <= len(parts) <= 3:
        raise CoordinateError("expected 1-3 numbers per coordinate")
    deg = parts[0]
    minutes = parts[1] if len(parts) > 1 else 0.0
    seconds = parts[2] if len(parts) > 2 else 0.0
    if minutes < 0 or seconds < 0 or minutes >= 60 or seconds >= 60:
        raise CoordinateError("minutes/seconds out of range")
    if len(parts) > 1 and deg != int(deg):
        raise CoordinateError("fractional degrees combined with minutes")
    value = abs(deg) + minutes / 60.0 + seconds / 3600.0
    return -value if deg < 0 else value


def parse_coordinate_pair(text: str) -> ParsedCoordinate:
    """Return (lat, lon) in decimal degrees from one free-text coordinate pair."""
    if text is None or not str(text).strip():
        raise CoordinateError("empty coordinate")
    raw = " ".join(str(text).split())            # a long run of blanks would make the patterns crawl

    m = _DEC_PAIR.match(raw)
    if m:
        a, b = m.group(1), m.group(2)
        return _finish_decimal(float(a), float(b), "decimal", min(_ndec(a), _ndec(b)), ())
    m = _DEC_COMMA_PAIR.match(raw)
    if m:
        a, b = (g.replace(",", ".") for g in m.groups())
        return _finish_decimal(float(a), float(b), "decimal_comma", min(_ndec(a), _ndec(b)),
                               ("decimal comma normalised",))

    s = raw.upper()
    for word, letter in _WORDS:
        s = s.replace(word, letter)
    s = _MULTI_LETTER.sub(" ", s)          # LAT, LONG, DEG ...
    s = _NON_HEMI_LETTER.sub(" ", s)       # stray D / M markers
    s = s.translate(_SYMBOLS)
    s = _HYPHEN_BETWEEN_DIGITS.sub(" ", s)  # 12-25-14.9 N
    tokens = _TOKEN.findall(s)
    if not tokens:
        raise CoordinateError(f"no numbers in {raw!r}")

    groups: list[tuple[str | None, list[float]]] = []
    if any(t in ("N", "S", "E", "W") for t in tokens):
        prefix = tokens[0] in ("N", "S", "E", "W")
        hemi: str | None = None
        nums: list[float] = []
        for t in tokens:
            if t in ("N", "S", "E", "W"):
                if prefix:
                    if hemi is not None or nums:
                        groups.append((hemi, nums))
                    hemi, nums = t, []
                else:
                    groups.append((t, nums))
                    hemi, nums = None, []
            else:
                nums.append(float(t))
        if prefix:
            groups.append((hemi, nums))
        elif nums:
            groups.append((None, nums))
    else:
        vals = [float(t) for t in tokens]
        if len(vals) not in (2, 4, 6):
            raise CoordinateError(f"cannot split {raw!r} into two coordinates")
        half = len(vals) // 2
        groups = [(None, vals[:half]), (None, vals[half:])]

    if len(groups) != 2:
        raise CoordinateError(f"expected two coordinates in {raw!r}, found {len(groups)}")

    notes: list[str] = []
    values: list[tuple[str | None, float]] = []
    for hemi, nums in groups:
        v = _to_degrees(nums)
        if hemi in ("S", "W"):
            v = -abs(v)
        values.append((hemi, v))

    (h1, v1), (h2, v2) = values
    axis1 = "lat" if h1 in ("N", "S") else "lon" if h1 in ("E", "W") else None
    axis2 = "lat" if h2 in ("N", "S") else "lon" if h2 in ("E", "W") else None
    if axis1 and axis1 == axis2:
        raise CoordinateError("both values carry the same axis")
    if axis1 is None and axis2 is None:
        lat, lon = v1, v2
        notes.append("no hemisphere letters: assumed latitude first")
    elif axis1 == "lat" or axis2 == "lon":
        lat, lon = v1, v2
    else:
        lat, lon = v2, v1

    longest = max(len(g[1]) for g in groups)
    fmt = {3: "dms", 2: "dm", 1: "d"}[longest]
    _check_range(lat, lon)
    return ParsedCoordinate(lat, lon, fmt, None, tuple(notes))


def inside_bbox(lat: float, lon: float, bbox: BBox) -> bool:
    min_lon, min_lat, max_lon, max_lat = bbox
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon


def looks_swapped(lat: float, lon: float, bbox: BBox) -> bool:
    """True when the pair is outside the region as given but inside it with axes exchanged."""
    return not inside_bbox(lat, lon, bbox) and inside_bbox(lon, lat, bbox)
