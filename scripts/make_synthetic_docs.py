#!/usr/bin/env python
"""Synthetic land records for the demo and for evaluation suite E3. Nothing here copies a real form or office.

    python scripts/make_synthetic_docs.py --n 100 --out data/e3

Indic text needs a real shaper. Pillow here is built without raqm, so the clean page is drawn by headless Chromium
(a subprocess, no new dependency); the watermark and the damage are added with Pillow and numpy afterwards.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from html import escape
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from understory.domain.models import CropEntry, LandRecordExtraction

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "data" / "fonts"
WATERMARK = "SYNTHETIC SAMPLE \u2014 NOT A GOVERNMENT RECORD"
SIZE = (1000, 1400)
LEVELS = ("clean", "phone", "hard")
BATCH, LAUNCHES, LAUNCH_S = 10, 2, 180     # pages per browser launch, launches at once, seconds allowed per launch

# Given names and places, written by hand in each script. tests/test_scripts.py checks every Kannada spelling against
# workflow.checks.similar. They still need a native reader. Some Malayalam and Tamil spellings do not match there
# (its romanisation reads Tamil ச as "ch"); the demo cohort writes Kannada only.
PEOPLE = {
    "Ponnappa": ("ಪೊನ್ನಪ್ಪ", "പൊന്നപ്പ", "பொன்னப்பா"), "Cariappa": ("ಕಾರ್ಯಪ್ಪ", "കാര്യപ്പ", "காரியப்பா"),
    "Muthanna": ("ಮುತ್ತಣ್ಣ", "മുത്തണ്ണ", "முத்தண்ணா"), "Appaiah": ("ಅಪ್ಪಯ್ಯ", "അപ്പയ്യ", "அப்பய்யா"),
    "Ganapathy": ("ಗಣಪತಿ", "ഗണപതി", "கணபதி"), "Belliappa": ("ಬೆಳ್ಳಿಯಪ್ಪ", "ബെള്ളിയപ്പ", "பெள்ளியப்பா"),
    "Devaiah": ("ದೇವಯ್ಯ", "ദേവയ്യ", "தேவய்யா"), "Thimmaiah": ("ತಿಮ್ಮಯ್ಯ", "തിമ്മയ്യ", "திம்மய்யா"),
    "Subbaiah": ("ಸುಬ್ಬಯ್ಯ", "സുബ്ബയ്യ", "சுப்பய்யா"), "Uthaiah": ("ಉತ್ತಯ್ಯ", "ഉത്തയ്യ", "உத்தய்யா"),
    "Nanjappa": ("ನಂಜಪ್ಪ", "നഞ്ചപ്പ", "நஞ்சப்பா"), "Somaiah": ("ಸೋಮಯ್ಯ", "സോമയ്യ", "சோமய்யா"),
    "Aiyappa": ("ಅಯ್ಯಪ್ಪ", "അയ്യപ്പ", "அய்யப்பா"), "Poovaiah": ("ಪೂವಯ್ಯ", "പൂവയ്യ", "பூவய்யா"),
    "Bopanna": ("ಬೋಪಣ್ಣ", "ബോപ്പണ്ണ", "போபண்ணா"), "Chengappa": ("ಚೆಂಗಪ್ಪ", "ചെങ്ങപ്പ", "செங்கப்பா"),
    "Kaveramma": ("ಕಾವೇರಮ್ಮ", "കാവേരമ്മ", "காவேரம்மா"), "Ponnamma": ("ಪೊನ್ನಮ್ಮ", "പൊന്നമ്മ", "பொன்னம்மா"),
    "Muthamma": ("ಮುತ್ತಮ್ಮ", "മുത്തമ്മ", "முத்தம்மா"), "Seethamma": ("ಸೀತಮ್ಮ", "സീതമ്മ", "சீதம்மா"),
}
# name: (lon, lat, Kannada, Malayalam, Tamil). Positions are approximate: they only pick a village near a plot.
PLACES = {
    "Madikeri": (75.74, 12.42, "ಮಡಿಕೇರಿ", "മടിക്കേരി", "மடிக்கேரி"),
    "Kushalnagar": (75.96, 12.46, "ಕುಶಾಲನಗರ", "കുശാൽനഗർ", "குஷால்நகர்"),
    "Somwarpet": (75.85, 12.60, "ಸೋಮವಾರಪೇಟೆ", "സോമവാർപേട്ട", "சோமவார்பேட்டை"),
    "Virajpet": (75.80, 12.20, "ವಿರಾಜಪೇಟೆ", "വിരാജ്പേട്ട", "விராஜ்பேட்டை"),
    "Gonikoppal": (75.93, 12.18, "ಗೋಣಿಕೊಪ್ಪಲು", "ഗോണിക്കൊപ്പൽ", "கோணிகொப்பல்"),
    "Suntikoppa": (75.83, 12.46, "ಸುಂಟಿಕೊಪ್ಪ", "സുണ്ടിക്കൊപ്പ", "சுண்டிகொப்பா"),
    "Siddapura": (75.87, 12.30, "ಸಿದ್ದಾಪುರ", "സിദ്ധാപുര", "சித்தாப்பூர்"),
    "Napoklu": (75.70, 12.31, "ನಾಪೋಕ್ಲು", "നാപ്പോക്ലു", "நாபோக்லு"),
    "Ponnampet": (75.95, 12.14, "ಪೊನ್ನಂಪೇಟೆ", "പൊന്നംപേട്ട", "பொன்னம்பேட்டை"),
    "Shanivarasanthe": (75.89, 12.72, "ಶನಿವಾರಸಂತೆ", "ശനിവാരസന്തെ", "சனிவாரசந்தை"),
    "Bhagamandala": (75.53, 12.39, "ಭಾಗಮಂಡಲ", "ഭാഗമണ്ഡല", "பாகமண்டலா"),
    "Murnad": (75.73, 12.32, "ಮೂರ್ನಾಡು", "മൂർനാട്", "மூர்நாடு"),
    "Srimangala": (75.98, 12.03, "ಶ್ರೀಮಂಗಲ", "ശ്രീമംഗല", "ஸ்ரீமங்கலா"),
    "Kodlipet": (75.88, 12.80, "ಕೊಡ್ಲಿಪೇಟೆ", "കൊഡ്ലിപേട്ട", "கொட்லிப்பேட்டை"),
    "Periyapatna": (76.10, 12.34, "ಪಿರಿಯಾಪಟ್ಟಣ", "പിരിയാപട്ടണ", "பிரியாபட்டணா"),
    "Ramanathapura": (76.08, 12.61, "ರಾಮನಾಥಪುರ", "രാമനാഥപുര", "ராமநாதபுரம்"),
    "Sampaje": (75.55, 12.49, "ಸಂಪಾಜೆ", "സമ്പാജെ", "சம்பாஜே"),
}
SCRIPT = {"kn": 0, "ml": 1, "ta": 2}
CROPS = {"coffee": ("Coffee", "ಕಾಫಿ", "കാപ്പി", "காபி"), "pepper": ("Pepper", "ಕರಿಮೆಣಸು", "കുരുമുളക്", "மிளகு"),
         "arecanut": ("Arecanut", "ಅಡಿಕೆ", "അടയ്ക്ക", "பாக்கு"), "paddy": ("Paddy", "ಭತ್ತ", "നെല്ല്", "நெல்")}
LABELS = {
    "en": {"title": "Sample land record", "register": "Extent and crop register", "holder": "Holder name",
           "village": "Village", "survey": "Survey number", "extent": "Extent", "year": "Crop year", "crop": "Crop",
           "date": "Date of issue", "acre_gunta": "acre-gunta", "acre_cent": "acre.cent", "hectare": "hectare"},
    "kn": {"title": "ಮಾದರಿ ಭೂ ದಾಖಲೆ", "register": "ವಿಸ್ತೀರ್ಣ ಮತ್ತು ಬೆಳೆ ದಾಖಲೆ", "holder": "ಖಾತೆದಾರರ ಹೆಸರು",
           "village": "ಗ್ರಾಮ", "survey": "ಸರ್ವೆ ನಂಬರ್", "extent": "ವಿಸ್ತೀರ್ಣ", "year": "ವರ್ಷ", "crop": "ಬೆಳೆ",
           "date": "ದಿನಾಂಕ", "acre_gunta": "ಎಕರೆ-ಗುಂಟೆ", "acre_cent": "ಎಕರೆ", "hectare": "ಹೆಕ್ಟೇರ್"},
    "ml": {"title": "മാതൃകാ ഭൂരേഖ", "register": "വിസ്തീർണ്ണം, വിള രജിസ്റ്റർ", "holder": "കൈവശക്കാരന്റെ പേര്",
           "village": "ഗ്രാമം", "survey": "സർവേ നമ്പർ", "extent": "വിസ്തീർണ്ണം", "year": "വർഷം", "crop": "വിള",
           "date": "തീയതി", "acre_gunta": "ഏക്കർ", "acre_cent": "ഏക്കർ.സെന്റ്", "hectare": "ഹെക്ടർ"},
    "ta": {"title": "மாதிரி நில ஆவணம்", "register": "பரப்பு மற்றும் பயிர் பதிவேடு", "holder": "உரிமையாளர் பெயர்",
           "village": "கிராமம்", "survey": "புல எண்", "extent": "பரப்பு", "year": "ஆண்டு", "crop": "பயிர்",
           "date": "தேதி", "acre_gunta": "ஏக்கர்", "acre_cent": "ஏக்கர்.சென்ட்", "hectare": "ஹெக்டேர்"},
}
# data/fonts file -> the installed family used until that file is there.
FONT_FILES = {"en": ("NotoSans.ttf", "Helvetica"), "kn": ("NotoSansKannada.ttf", "Noto Sans Kannada"),
              "ml": ("NotoSansMalayalam.ttf", "Malayalam Sangam MN"), "ta": ("NotoSansTamil.ttf", "Tamil Sangam MN")}


def native(table: dict, key: str, language: str) -> str:
    """A name or place as written in `language`."""
    if language == "en":
        return key
    offset = 2 if table is PLACES else 0
    return table[key][offset + SCRIPT[language]]


def truth_for(spec: dict) -> dict:
    """What a perfect reader returns. Field names and checks are those of LandRecordExtraction.

    spec: kind (register | certificate | receipt), language, holder, initials, village (keys of PEOPLE and PLACES),
    survey_number, extent_text, extent_system, crops [(crop, first year)], issue_date, registration_number, level.
    """
    kind = spec["kind"]
    lang = spec["language"] if kind == "register" else "en"
    holder = native(PEOPLE, spec["holder"], lang)
    if lang == "en" and spec.get("initials"):
        holder = f"{spec['initials']} {holder}"
    receipt = kind == "receipt"
    register_type = "adangal" if lang in ("ml", "ta") else "rtc_pahani"
    crops = [CropEntry(crop=CROPS[c][0 if lang == "en" else 1 + SCRIPT[lang]], crop_normalised=c,
                       crop_year=f"{y}-{(y + 1) % 100:02d}", year_end=y + 1)
             for c, y in (spec.get("crops", []) if kind == "register" else [])]
    return LandRecordExtraction(
        document_type={"register": register_type, "certificate": "registration_certificate",
                       "receipt": "sales_record"}[kind],
        script=lang, holder_names=[holder], village=native(PLACES, spec["village"], lang),
        survey_number=None if receipt else spec["survey_number"],
        extent_text=None if receipt else spec["extent_text"],
        extent_system="unknown" if receipt else spec["extent_system"], crop_entries=crops,
        issue_date=spec["issue_date"], registration_number=spec.get("registration_number") if kind == "certificate"
        else None, is_marked_synthetic=True).model_dump(mode="json")


def _page_html(spec: dict) -> str:
    t = truth_for(spec)
    lang, kind = t["script"], spec["kind"]
    w = LABELS[lang]
    day = date.fromisoformat(t["issue_date"]).strftime("%d-%m-%Y")
    rows = [(w["holder"], t["holder_names"][0]), (w["village"], t["village"])]
    if kind == "receipt":
        title, sub = "Sample sales receipt", "Produce received from a member"
        rows += [("Produce", "Coffee (parchment)"), ("Quantity", f"{spec.get('quantity_kg', 250)} kg")]
    else:
        title, sub = (w["title"], w["register"]) if kind == "register" else \
            ("Sample registration certificate", "Holding registered for coffee")
        rows += [(w["survey"], t["survey_number"]), (w["extent"], f"{t['extent_text']} ({w[t['extent_system']]})")]
        if kind == "certificate":
            rows += [("Registration number", t["registration_number"]), ("Crop", "Coffee")]
    rows.append((w["date"], day))

    def table(body: list, head: tuple = ()) -> str:
        cells = "".join(f"<tr>{''.join(f'<td>{escape(str(c))}</td>' for c in r)}</tr>" for r in body)
        return "<table>" + (f"<tr>{''.join(f'<th>{escape(h)}</th>' for h in head)}</tr>" if head else "") \
            + cells + "</table>"

    crops = table([(c["crop_year"], c["crop"]) for c in t["crop_entries"]], (w["year"], w["crop"])) \
        if t["crop_entries"] else ""
    name, fallback = FONT_FILES[lang]
    face, family = "", f"'{fallback}'"
    if (FONTS / name).is_file():
        face = f"@font-face{{font-family:record;src:url('{(FONTS / name).as_uri()}')}}"
        family = "record"
    return (f"<!doctype html><meta charset='utf-8'><style>{face}"
            f"html,body{{margin:0;width:{SIZE[0]}px;height:{SIZE[1]}px;overflow:hidden;background:#fbf9f2;color:#161a14}}"
            f"body{{font-family:{family},sans-serif;font-size:30px}}main{{padding:80px 70px}}"
            "h1{font-size:52px;margin:0;text-align:center}h2{font-size:32px;font-weight:400;text-align:center;"
            "border-bottom:3px solid #333;padding-bottom:30px;margin:14px 0 50px}table{width:100%;"
            "border-collapse:collapse;margin-bottom:50px}td,th{border:2px solid #555;padding:18px 22px;text-align:left;"
            "line-height:1.6}td:first-child{width:42%}p{font-size:24px;color:#555}</style>"
            f"<main><h1>{escape(title)}</h1><h2>{escape(sub)}</h2>{table(rows)}{crops}"
            "<p>Generated for software testing. Not issued by any office.</p></main>")


def find_browser() -> str | None:
    """Chromium to draw with: $UNDERSTORY_CHROME, a Playwright headless shell, then an installed Chrome."""
    if env := os.environ.get("UNDERSTORY_CHROME"):
        return env
    for cache in (Path.home() / "Library/Caches/ms-playwright", Path.home() / ".cache/ms-playwright"):
        if found := sorted(cache.glob("chromium_headless_shell-*/*/*headless*shell")):
            return str(found[-1])
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    # Chrome's package may use a sandbox on Ubuntu 24.04; an unpacked Chromium may not, and exits at once.
    return str(mac) if mac.is_file() else shutil.which("google-chrome") or shutil.which("chromium")


@lru_cache(maxsize=8)
def _screenshot(pages: tuple[str, ...]) -> bytes:
    """One browser launch for several pages: one tall PNG with page i starting at i * SIZE[1]."""
    browser = find_browser()
    if not browser:
        raise RuntimeError("no Chromium found: set UNDERSTORY_CHROME to a Chrome or headless-shell binary")
    width, height = SIZE[0], SIZE[1] * len(pages)
    with tempfile.TemporaryDirectory() as tmp:
        frames = ""
        for i, html in enumerate(pages):
            Path(tmp, f"{i}.html").write_text(html, encoding="utf-8")
            frames += f"<iframe src='{i}.html' scrolling='no'></iframe>"
        sheet, shot = Path(tmp, "sheet.html"), Path(tmp, "sheet.png")
        style = f"html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden}}" \
                f"iframe{{display:block;border:0;width:{width}px;height:{SIZE[1]}px}}"
        sheet.write_text(f"<!doctype html><style>{style}</style>{frames}", encoding="utf-8")
        subprocess.run([browser, "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                        "--allow-file-access-from-files", f"--user-data-dir={tmp}/profile",
                        f"--window-size={width},{height}", "--force-device-scale-factor=1",
                        f"--screenshot={shot}", sheet.as_uri()], check=True, capture_output=True, timeout=LAUNCH_S)
        return shot.read_bytes()


def _pages(pages: tuple[str, ...], names: list[str]) -> list[Image.Image]:
    """The pages of one launch, cut apart. A launch that fails or hangs is tried once more."""
    for attempt in (1, 2):
        try:
            sheet = Image.open(io.BytesIO(_screenshot(pages))).convert("RGB")
            break
        except (subprocess.SubprocessError, OSError) as exc:
            if attempt == 2:
                why = f"timed out after {LAUNCH_S} s" if isinstance(exc, subprocess.TimeoutExpired) \
                    else type(exc).__name__
                # "from None": the chained error would print the whole command line.
                raise RuntimeError(f"the browser failed twice ({why}) on: {', '.join(names)}") from None
    if sheet.size != (SIZE[0], SIZE[1] * len(pages)):
        raise RuntimeError(f"the screenshot is {sheet.size}, too small for: {', '.join(names)}")
    return [sheet.crop((0, i * SIZE[1], SIZE[0], (i + 1) * SIZE[1])) for i in range(len(pages))]


def _watermark_font(size: int) -> ImageFont.FreeTypeFont:
    """A font that has the em dash: Pillow's built-in one draws a box for it."""
    for path in (FONTS / FONT_FILES["en"][0], "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            continue
    raise RuntimeError(f"no font for the watermark: put {FONT_FILES['en'][0]} in data/fonts")


def _stamp(page: Image.Image) -> Image.Image:
    """The watermark, part of the pixels: large, diagonal, and thin enough to read the fields through it."""
    font = _watermark_font(100)
    size = int(100 * page.width * 1.35 / font.getlength(WATERMARK))        # most of the diagonal
    font = _watermark_font(size)
    layer = Image.new("RGBA", (int(font.getlength(WATERMARK)) + 20, size * 2))
    ImageDraw.Draw(layer).text((10, size), WATERMARK, font=font, fill=(190, 20, 20, 130), anchor="lm")
    layer = layer.rotate(np.degrees(np.arctan2(page.height, page.width)), expand=True, resample=Image.BICUBIC)
    out = page.convert("RGBA")
    out.alpha_composite(layer, ((out.width - layer.width) // 2, (out.height - layer.height) // 2))
    return out.convert("RGB")


def _damage(page: Image.Image, level: str, seed: int) -> Image.Image:
    if level == "clean":
        return page
    hard = level == "hard"
    rng = np.random.default_rng(seed)
    if hard:                                                             # folds: a shadow beside a highlight
        draw = ImageDraw.Draw(page, "RGBA")
        for y in (rng.integers(350, 550), rng.integers(850, 1050)):
            draw.line([(0, y), (page.width, y + rng.integers(-40, 40))], fill=(0, 0, 0, 60), width=8)
            draw.line([(0, y + 8), (page.width, y + 8)], fill=(255, 255, 255, 90), width=5)
    angle = float(rng.uniform(1.0, 4.0 if hard else 2.0) * rng.choice((-1, 1)))
    page = page.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(70, 60, 50))
    page = page.filter(ImageFilter.GaussianBlur(1.2 if hard else 0.6))
    page = ImageEnhance.Brightness(page).enhance(0.55 if hard else 0.92)
    px = np.asarray(page, dtype=np.float32)
    px *= np.linspace(1.0, 0.65 if hard else 0.9, px.shape[1], dtype=np.float32)[None, :, None]   # uneven light
    px += rng.normal(0, 9 if hard else 3, px.shape[:2]).astype(np.float32)[:, :, None]
    return Image.fromarray(np.clip(px, 0, 255).astype(np.uint8))


def render_all(specs: list[dict], seeds: list[int], names: list[str] | None = None) -> list[tuple[bytes, dict]]:
    """render_record for many specs, with BATCH pages to a browser launch and LAUNCHES launches at a time."""
    names = names or [f"record {i}" for i in range(len(specs))]

    def shoot(start: int) -> list[Image.Image]:
        part = range(start, min(start + BATCH, len(specs)))
        return _pages(tuple(_page_html(specs[i]) for i in part), [names[i] for i in part])

    def finish(i: int, page: Image.Image) -> tuple[bytes, dict]:
        out = io.BytesIO()
        _damage(_stamp(page), specs[i].get("level", "clean"), seeds[i]).save(out, "PNG")
        return out.getvalue(), truth_for(specs[i])

    # The damage costs more than the drawing, so it has its own threads and starts as each launch returns.
    with ThreadPoolExecutor(LAUNCHES) as browsers, ThreadPoolExecutor(os.cpu_count()) as workers:
        pages = (page for part in browsers.map(shoot, range(0, len(specs), BATCH)) for page in part)
        return [job.result() for job in [workers.submit(finish, i, page) for i, page in enumerate(pages)]]


def render_record(spec: dict, seed: int) -> tuple[bytes, dict]:
    """(PNG bytes, truth) for one synthetic record. The same spec and seed give the same bytes on one machine."""
    return render_all([spec], [seed])[0]


def random_spec(i: int, rng: random.Random) -> dict:
    """The i-th record of a dataset: kinds, languages and damage levels in a fixed rotation, values from `rng`."""
    kind, language = (("register", "kn"), ("register", "ml"), ("register", "ta"), ("register", "en"),
                      ("certificate", "en"), ("receipt", "en"))[i % 6]
    system = {"kn": "acre_gunta", "ml": "acre_cent", "ta": "hectare", "en": "acre_cent"}[language]
    extent = {"acre_gunta": f"{rng.randint(1, 9)}-{rng.randint(0, 39):02d}",
              "acre_cent": f"{rng.randint(1, 9)}.{rng.randint(0, 99):02d}",
              "hectare": f"{rng.randint(0, 3)}.{rng.randint(10, 99)}"}[system]
    year = rng.randint(2016, 2022)
    return {"kind": kind, "language": language, "level": LEVELS[(i // 6) % 3], "holder": rng.choice(list(PEOPLE)),
            "initials": f"{rng.choice('ABCKMNPS')}. {rng.choice('ABCKMNPS')}.", "village": rng.choice(list(PLACES)),
            "survey_number": f"{rng.randint(1, 300)}/{rng.randint(1, 9)}", "extent_text": extent,
            "extent_system": system, "crops": [("coffee", year), (rng.choice(("pepper", "arecanut", "paddy")), year)],
            "issue_date": date(year + 1, rng.randint(1, 12), rng.randint(1, 28)),
            "registration_number": f"SYN-{rng.randint(1000, 9999)}", "quantity_kg": rng.randint(50, 900)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=20261225)
    args = ap.parse_args(argv)
    rng = random.Random(args.seed)
    specs = [random_spec(i, rng) for i in range(args.n)]
    names = [f"rec{i:04d}_{s['kind']}_{truth_for(s)['script']}_{s['level']}" for i, s in enumerate(specs)]
    records = render_all(specs, list(range(args.seed, args.seed + args.n)), names)
    args.out.mkdir(parents=True, exist_ok=True)                  # nothing is written unless every render worked
    for name, (png, truth) in zip(names, records, strict=True):
        (args.out / f"{name}.png").write_bytes(png)
        (args.out / f"{name}.truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1) + "\n",
                                                     encoding="utf-8")
    missing = [f for f, _ in FONT_FILES.values() if not (FONTS / f).is_file()]
    print(f"wrote {args.n} records to {args.out}; browser {find_browser()}"
          + (f"; installed fonts used for {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
