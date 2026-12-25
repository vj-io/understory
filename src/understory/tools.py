"""Every tool the steps may run, by name."""
from __future__ import annotations

from .agents import documents
from .eo import evidence, lens
from .workflow.context import Tool

TOOLS: dict[str, Tool] = {t.name: t for t in (*lens.TOOLS, *evidence.TOOLS, *documents.TOOLS)}
