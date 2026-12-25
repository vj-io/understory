"""Land-area units used on South Indian land records, converted to hectares.

Only units with one fixed definition are converted. Units whose size varies by
district (bigha, kani, ground ...) raise AmbiguousUnit so the workflow asks the
farmer instead of guessing.
"""
from __future__ import annotations

import re

ACRE_HA = 0.40468564224

_FIXED = {
    "ha": 1.0, "hectare": 1.0, "hectares": 1.0,
    "acre": ACRE_HA, "acres": ACRE_HA, "ac": ACRE_HA,
    "gunta": ACRE_HA / 40.0, "guntas": ACRE_HA / 40.0, "guntha": ACRE_HA / 40.0, "gunthas": ACRE_HA / 40.0,
    "cent": ACRE_HA / 100.0, "cents": ACRE_HA / 100.0,
    "are": 0.01, "ares": 0.01,
    "sqm": 0.0001, "m2": 0.0001, "sq m": 0.0001, "square metre": 0.0001, "square meter": 0.0001,
    # Native-script spellings seen on records and in chat replies.
    "ಎಕರೆ": ACRE_HA, "ಗುಂಟೆ": ACRE_HA / 40.0, "ಹೆಕ್ಟೇರ್": 1.0,
    "ഏക്കർ": ACRE_HA, "സെന്റ്": ACRE_HA / 100.0, "ഹെക്ടർ": 1.0,
    "ஏக்கர்": ACRE_HA, "சென்ட்": ACRE_HA / 100.0, "ஹெக்டேர்": 1.0,
}
_AMBIGUOUS = {"bigha", "biswa", "kani", "ground", "kuzhi", "ankanam", "katha", "kattha", "marla", "kanal"}


class AmbiguousUnit(ValueError):
    """The unit has no single definition; ask the source."""


def to_hectares(value: float, unit: str) -> float:
    key = unit.strip().lower().rstrip(".")
    if key in _AMBIGUOUS:
        raise AmbiguousUnit(unit)
    if key not in _FIXED:
        raise ValueError(f"unknown area unit: {unit!r}")
    if value < 0:
        raise ValueError("area cannot be negative")
    return value * _FIXED[key]


_ACRE_GUNTA = re.compile(r"^\s*(\d+)\s*[-.]\s*(\d{1,2})(?:\s*[-.]\s*(\d{1,2}))?\s*$")


def parse_acre_gunta(text: str) -> float:
    """Karnataka RTC extent 'A-G' or 'A-G-An' (acres, guntas, annas) -> hectares.

    1 acre = 40 guntas, 1 gunta = 16 annas. '2-15' is 2 acres 15 guntas.
    """
    m = _ACRE_GUNTA.match(text)
    if not m:
        raise ValueError(f"not an acre-gunta extent: {text!r}")
    acres, guntas, annas = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if guntas >= 40 or annas >= 16:
        raise ValueError(f"guntas must be < 40 and annas < 16: {text!r}")
    return (acres + (guntas + annas / 16.0) / 40.0) * ACRE_HA
