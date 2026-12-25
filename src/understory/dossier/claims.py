"""Numbers by reference.

Agents never write a figure into a dossier. They write a token, `[[f:fact_id]]`,
and the Clerk renders it from the evidence store. A narrative containing a bare
digit, or a token for a fact that does not exist, is rejected and sent back to
the agent. This makes a hallucinated number structurally impossible to ship.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_TOKEN = re.compile(r"\[\[f:([a-z0-9_.]+)\]\]")
_DIGIT_RUN = re.compile(r"\d[\d.,/:-]*")
_TOUCHING = re.compile(r"\]\](?=\[\[)")                # two figures side by side would read as one
# A measured quantity in words. "One season" or "three corners" stays allowed: it is not a measurement.
_COUNT = (r"(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen"
          r"|(?:twen|thir|for|fif|six|seven|eigh|nine)ty|dozen|hundred|thousand|million|half|quarter|third)s?")
_UNIT = r"(?:hectares?|ha|acres?|guntas?|cents?|per\s?cent|met(?:re|er)s?|trees?|seasons?|years?|plot)"
_SPELLED = re.compile(rf"\b(?:{_COUNT}[\s-]+(?:(?:and|a|an|of|the|to|or|{_COUNT})[\s-]+)*{_UNIT}"
                      r"|one\s+(?:hectare|acre|per\s?cent))\b", re.I)
# Proper names that contain digits and are not claims.
ALLOWED_LITERALS = ("Sentinel-2", "GFC2020", "WGS84", "WGS 84", "RFC 7946", "ISO 3166-1", "(EU) 2023/1115")


@dataclass(frozen=True)
class Fact:
    id: str
    value: float | int | str
    unit: str = ""
    decimals: int = 2
    source: str = ""  # evidence item that produced the fact

    def render(self) -> str:
        if isinstance(self.value, float):
            text = f"{self.value:.{self.decimals}f}"
        else:
            text = str(self.value)
        return f"{text} {self.unit}".strip()


class UngroundedNarrative(ValueError):
    def __init__(self, unknown: list[str], bare: list[str]):
        self.unknown_facts, self.bare_numbers = unknown, bare
        super().__init__(f"unknown facts {unknown}; bare numbers {bare}")


def referenced_facts(template: str) -> list[str]:
    return _TOKEN.findall(template)


def bare_numbers(template: str) -> list[str]:
    """Figures written directly instead of through a fact token: in digits, as number signs or in words."""
    text = _TOKEN.sub(" ", template)
    for literal in ALLOWED_LITERALS:
        text = text.replace(literal, " ")
    signs = [ch for ch in text if unicodedata.category(ch) in ("Nl", "No")]           # ½, Ⅻ, ②: numbers, not digits
    return _DIGIT_RUN.findall(text) + signs + _SPELLED.findall(text) + _TOUCHING.findall(template)


def check(template: str, facts: dict[str, Fact]) -> None:
    unknown = sorted({f for f in referenced_facts(template) if f not in facts})
    bare = bare_numbers(template)
    if unknown or bare:
        raise UngroundedNarrative(unknown, bare)


def render(template: str, facts: dict[str, Fact]) -> str:
    check(template, facts)
    return _TOKEN.sub(lambda m: facts[m.group(1)].render(), template)


def render_spans(template: str, facts: dict[str, Fact]) -> tuple[str, list[dict]]:
    """Rendered text and, for each figure in it, its position and the fact it came from."""
    check(template, facts)
    out, spans, last = "", [], 0
    for m in _TOKEN.finditer(template):
        out += template[last:m.start()]
        value = facts[m.group(1)].render()
        spans.append({"start": len(out), "end": len(out) + len(value), "fact_id": m.group(1)})
        out, last = out + value, m.end()
    return out + template[last:], spans
