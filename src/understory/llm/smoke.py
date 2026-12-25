"""First contact with the real API: `python -m understory.llm.smoke`

One small call to each configured model and one that reads a made-up land record from an image, through the same code
the agents use. Prints tokens and latency. Needs ANTHROPIC_API_KEY in the environment or `.env`, and the database.
"""
from __future__ import annotations

import io
import logging
import sys

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ConfigDict

from ..agents import model as agents
from ..config import settings
from ..domain.models import LandRecordExtraction
from .client import ApiError, ModelOutputError, submit

RECORD = ["SYNTHETIC SAMPLE", "RTC / Pahani", "Holder: K. Example", "Village: Exampleur", "Survey number: 41/2",
          "Extent (acre-gunta-anna): 2-15-00", "Crop: Coffee  2018-19", "Date of issue: 11 February 2020"]


class Sum(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total: int


def record_image() -> bytes:
    img = Image.new("RGB", (900, 620), "white")
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=36)
    for n, line in enumerate(RECORD):
        draw.text((40, 40 + 68 * n), line, "black", font)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")      # the client logs each call's tokens and latency
    s = settings()
    if not s.models_enabled:
        print("ANTHROPIC_API_KEY is not set: nothing was called")
        return 2
    calls = [(m, "Answer only by calling the `submit` tool.", [{"type": "text", "text": "Add 19 and 23."}], Sum,
              lambda a: a.total == 42)
             for m in dict.fromkeys((s.model_fast, s.model_reasoning, s.model_challenger or s.model_reasoning))]
    calls.append((s.model_reasoning, agents._prompt("archivist_land_record"), [agents._image(record_image())],
                  LandRecordExtraction, lambda a: (a.survey_number, a.extent_text, a.is_marked_synthetic) ==
                  ("41/2", "2-15-00", True)))
    failed = 0
    for model, system, content, schema, right in calls:
        try:
            answer = submit(plot_id=None, agent="smoke", model=model, system=system, content=content, schema=schema)
            ok = right(answer)
            print(f"{'PASS' if ok else 'WRONG ANSWER'} {model} {schema.__name__}: {answer.model_dump_json()}")
        except (ApiError, ModelOutputError) as exc:
            ok = False
            print(f"FAIL {model} {schema.__name__}: {exc} {getattr(exc, 'detail', '')}")
        failed += not ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
