"""The dossier as one printable page: no scripts, no external fonts, images inline. Every value is escaped."""
from __future__ import annotations

import math
from html import escape

FOOTER = ("Prepared with Understory. Evidence summary for due diligence; "
          "not a determination of legal compliance.")

CSS = """
:root{--paper:#faf7f0;--ink:#17231b;--quiet:#56635a;--rule:#d9d3c4;--flag:#9b2420}
*{box-sizing:border-box}
html{background:var(--paper);color:var(--ink)}
body{margin:0 auto;max-width:190mm;padding:8mm 5mm;font:10.5pt/1.5 -apple-system,BlinkMacSystemFont,
"Segoe UI",Roboto,"Noto Sans","Noto Sans Kannada","Noto Sans Malayalam","Noto Sans Tamil",sans-serif;
overflow-wrap:break-word}
code,.mono{overflow-wrap:anywhere}
h1{font-size:19pt;margin:0 0 1mm}h2{font-size:12pt;margin:8mm 0 3mm;padding-bottom:1mm;
border-bottom:1.5px solid var(--ink);break-after:avoid}h3{font-size:10.5pt;margin:4mm 0 1mm;break-after:avoid}
p{margin:0 0 2mm}.quiet{color:var(--quiet);font-size:9pt}.flag{color:var(--flag);font-weight:600}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:8.5pt}
.notice{border:1px solid var(--ink);padding:2mm 3mm;margin:3mm 0;font-size:9pt}
.summary{border:1.5px solid var(--ink);padding:4mm;background:#fff}
.summary.flagged{border-left:6px solid var(--flag)}
.verdict{font-size:14pt;font-weight:600;margin:0 0 1mm}
table.data{border-collapse:collapse;width:100%;font-size:9.5pt;margin:2mm 0}
.data th,.data td{border-bottom:1px solid var(--rule);padding:1mm 2mm;text-align:left;vertical-align:top}
.data th{font-weight:600}
.grid{display:flex;flex-wrap:wrap;gap:3mm}
figure{margin:0;width:42.5mm;break-inside:avoid}figure.wide{width:88mm}
figure svg,figure img{width:100%;height:auto;display:block;border:1px solid var(--rule);background:#fff}
figure img.pixels{image-rendering:pixelated}
figcaption{font-size:8.5pt;color:var(--quiet)}
.chart{width:100%;height:auto;break-inside:avoid}
ul{margin:0 0 2mm;padding-left:5mm}
.layout{width:100%;border-collapse:collapse}.layout>tbody>tr>td,.layout>tfoot>tr>td{padding:0}
footer{border-top:1px solid var(--rule);padding-top:1.5mm;margin-top:6mm;font-size:8pt;color:var(--quiet)}
.space{display:none}
@page{size:A4;margin:12mm 12mm 10mm}
@media print{html{background:#fff}body{max-width:none;padding:0}
.summary,.data tr,.document{break-inside:avoid}
footer{position:fixed;bottom:0;left:0;right:0;margin:0;background:#fff}
.space{display:block;height:11mm}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""

VERDICTS = {"REBUTTAL_READY": "Evidence supports rebutting the flag", "NEEDS_EVIDENCE": "More evidence needed",
            "INCONCLUSIVE": "Inconclusive", "FLAG_UPHELD": "Flag stands"}


def e(value) -> str:
    return "—" if value is None or value == "" else escape(str(value), quote=True)


def words(code) -> str:
    return e(str(code).replace("_", " ").lower() if code else None)


# As in web/src/lib/status.ts. An id without a name here is shown as it is.
_LAYERS = {"jrc_gfc2020_v3": "EU forest map 2020 (JRC GFC2020, version 3)",
           "esa_worldcover_2020_tree": "Tree cover 2020 (ESA WorldCover, version 100)",
           "umd_gfc_v1_13_lossyear": "Tree-cover loss by year (UMD Global Forest Change, version 1.13)"}


def _layer(layer_id) -> str:
    return e(_LAYERS.get(layer_id, layer_id))


def _num(value, digits: int = 2) -> str:
    return f"{value:.{digits}f}" if isinstance(value, (int, float)) else "—"


def _table(head: list[str], rows: list[list[str]]) -> str:
    """Cells are HTML already: callers escape."""
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<table class="data">{f"<thead><tr>{th}</tr></thead>" if head else ""}<tbody>{body}</tbody></table>'


def _list(items: list) -> str:
    return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>" if items else ""


def _outline(geometry: dict) -> str:
    """The boundary alone, north up, with longitude shrunk for the latitude."""
    if not geometry:
        return "<p>No boundary is on file.</p>"
    if geometry["type"] == "Point":
        lon, lat = geometry["coordinates"][:2]
        return f"<p>A single point: <code>{_num(lat, 6)}, {_num(lon, 6)}</code></p>"
    rings = geometry["coordinates"]
    k = math.cos(math.radians(rings[0][0][1]))
    xs, ys = [p[0] * k for r in rings for p in r], [p[1] for r in rings for p in r]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1e-9
    paths = "".join('<polygon points="' + " ".join(
        f"{(p[0] * k - min(xs)) / span * 100 + 4:.2f},{(max(ys) - p[1]) / span * 100 + 4:.2f}" for p in r)
        + '" fill="none" stroke="#17231b" stroke-width="0.8"/>' for r in rings)
    box = f"0 0 {(max(xs) - min(xs)) / span * 100 + 8:.2f} {(max(ys) - min(ys)) / span * 100 + 8:.2f}"
    return (f'<figure><svg viewBox="{box}" role="img" aria-label="Plot boundary, north up">{paths}</svg>'
            "<figcaption>Boundary as assessed, north up</figcaption></figure>")


def _chip(chip: dict) -> str:
    caption = f"{e(chip.get('date'))} · cloud {_num(chip.get('cloud_pct'), 0)}%"
    if not chip.get("image") or not chip.get("size_px"):
        return f"<figure><figcaption>{caption}: image not available</figcaption></figure>"
    w, h = (float(v) for v in chip["size_px"])
    stroke = max(w, h) / 160
    rings = "".join(
        '<polygon points="' + " ".join(f"{float(x):.1f},{float(y):.1f}" for x, y in ring) + '" fill="none" '
        f'stroke="#fff" stroke-width="{stroke:.2f}"/>' for ring in chip.get("outline_px", []))
    return (f'<figure><svg viewBox="0 0 {w:g} {h:g}" role="img" aria-label="Satellite image with plot outline, '
            f'{e(chip.get("season"))}"><image href="{e(chip["image"])}" width="{w:g}" height="{h:g}"/>{rings}</svg>'
            f"<figcaption>{caption}</figcaption></figure>")


def _chart(series: list[dict]) -> str:
    if not series:
        return ""
    width, height, left, bottom = 680, 210, 36, 24
    step = (width - left - 10) / len(series)

    def x(i):
        return left + step * (i + 0.5)

    def y(v):
        return 8 + (1 - max(0.0, min(1.0, v))) * (height - bottom - 8)

    out = [f'<line x1="{left}" x2="{width - 10}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#d9d3c4"/>'
           f'<text x="{left - 6}" y="{y(v) + 3:.1f}" text-anchor="end">{v:.1f}</text>' for v in (0, 0.5, 1)]
    run: list[str] = []
    for i, s in enumerate([*series, {"season": None, "mean_ndvi": None}]):
        if s["mean_ndvi"] is None:                 # a season with no clear view breaks the line
            if len(run) > 1:
                out.append(f'<polyline points="{" ".join(run)}" fill="none" stroke="#17231b" stroke-width="2"/>')
            run = []
        else:
            run.append(f"{x(i):.1f},{y(s['mean_ndvi']):.1f}")
            out.append(f'<circle cx="{x(i):.1f}" cy="{y(s["mean_ndvi"]):.1f}" r="3.5" fill="#17231b"/>')
    for i, s in enumerate(series):
        out.append(f'<text x="{x(i):.1f}" y="{height - 8}" text-anchor="middle">{e(s["season"])}</text>')
    before = sum(1 for s in series if int(s["season"]) <= 2020)
    if 0 < before < len(series):
        cut = left + step * before
        out.append(f'<line x1="{cut:.1f}" x2="{cut:.1f}" y1="4" y2="{height - bottom}" stroke="#9b2420" '
                   f'stroke-dasharray="4 3"/><text x="{cut + 4:.1f}" y="{height - bottom - 6}" fill="#9b2420">'
                   "cutoff 31 December 2020</text>")
    return (f'<svg class="chart" viewBox="0 0 {width} {height}" font-size="11" fill="#17231b" role="img" '
            f'aria-label="Mean dry-season NDVI by season; the table below has the figures">{"".join(out)}</svg>')


def _canopy(d: dict) -> str:
    canopy, out = d["canopy"], []
    if d["chips"]:
        out.append('<div class="grid">' + "".join(_chip(c) for c in d["chips"]) + "</div>")
    if not canopy:
        out.append("<p>No satellite canopy series was gathered for this plot"
                   + (" because it was not flagged." if not d["plot"]["ever_flagged"] else ".") + "</p>")
        return "".join(out)
    change = canopy.get("change") or {}
    if change.get("material_persistent_loss"):
        out.append(f'<p class="flag">Persistent canopy loss of {_num(change.get("persistent_loss_ha"))} ha, first '
                   f"seen in season {e(change.get('first_loss_season'))}.</p>")
    elif not change.get("baseline_valid"):
        out.append("<p>There is no clear baseline view, so canopy change cannot be measured.</p>")
    else:
        out.append("<p>No persistent canopy loss observed in the seasons that could be seen.</p>")
    dated = canopy.get("change_date")
    if dated:
        out.append(f"<p>Date of the change: {words(dated.get('change_date_class'))}; last scene before "
                   f"{e((dated.get('last_before') or {}).get('date'))}, first scene after "
                   f"{e((dated.get('first_after') or {}).get('date'))}.</p>")
    for code in canopy.get("contradictions", []):
        out.append(f'<p class="flag">Contradiction: {words(code)}.</p>')
    out.append(_chart(canopy["series"]))
    out.append(_table(["Season", "Mean NDVI", "Share of plot seen clearly"], [
        [e(s["season"]), _num(s["mean_ndvi"]),
         f"{s['valid_frac'] * 100:.0f}%" if isinstance(s["valid_frac"], (int, float)) else "—"]
        for s in canopy["series"]]))
    if canopy.get("change_map"):
        out.append(f'<figure><img class="pixels" alt="Change map, one pixel per ten metre cell" '
                   f'src="{e(canopy["change_map"])}"><figcaption>Change map: one cell per 10 m; blank where nothing '
                   "changed</figcaption></figure>")
    return "".join(out)


def _document(doc: dict) -> str:
    out = [f'<div class="document"><h3>Document {e(doc.get("n"))}: {words(doc.get("kind"))}'
           + (" (synthetic sample)" if doc.get("synthetic") else "") + "</h3>"]
    rows = [["Counted by the policy", "yes" if doc.get("counted") else "no"]]
    for label, key in (("Holder name", "holder_match"), ("Village", "village_match"), ("Extent (ha)", "extent_ha"),
                       ("Plot area over recorded extent", "extent_vs_plot_ratio"),
                       ("Latest crop year", "latest_crop_year"), ("Dated on or before the cutoff",
                                                                  "on_or_before_cutoff"),
                       ("Issue date", "issue_date")):
        if (v := doc.get(key)) is not None:
            shown = ("yes" if v else "no") if isinstance(v, bool) else _num(v) if isinstance(v, float) else e(v)
            rows.append([label, shown])
    if doc.get("contradictions"):
        rows.append(["Contradictions", ", ".join(words(x) for x in doc["contradictions"])])
    if doc.get("assessment"):
        rows.append(["Photograph", e(doc["assessment"].get("notes"))])
    if doc.get("reason"):
        rows.append(["Not read", e(doc["reason"])])
    out.append(_table([], [[e(k), v] for k, v in rows]))
    if doc.get("image"):
        out.append(f'<figure class="wide"><img alt="Image of document {e(doc.get("n"))}" src="{e(doc["image"])}">'
                   "</figure>")
    return "".join(out) + "</div>"


def render_html(d: dict) -> str:
    p, s, m, scr = d["plot"], d["summary"], d["method"], d["screening"]
    place = ", ".join(x for x in (p["village"], p["subdistrict"], p["district"], p["country"]) if x)
    flagged = p["ever_flagged"]
    verdict = VERDICTS.get(s["verdict"]) or ("No verdict yet" if flagged else "Not flagged at screening")
    flags = ", ".join(words(f) for f in p["flags"]) or "none"
    flag_class = ' class="flag"' if p["flags"] else ""
    body = [
        f"<h1>Evidence dossier: {e(p['producer_name'])}</h1>",
        f'<p class="quiet">{e(d["cohort"]["name"])} · {e(d["cohort"]["region"])} · plot <code>{e(p["id"])}</code> · '
        f"prepared {e(d['generated_at'][:10])}</p>",
        f'<p class="notice">{e(d["synthetic_notice"])}</p>' if d["synthetic_notice"] else "",
        f'<div class="summary{" flagged" if flagged else ""}"><p class="verdict">{e(verdict)}</p>'
        + (f"<p>Policy rule <code>{e(s['rule'])}</code>: " + ", ".join(words(r) for r in s["reasons"] or []) + "</p>"
           if s["rule"] else "")
        + (f"<p>The model added doubt: the rules alone said {words(s['policy_verdict'])}.</p>"
           if s["moved_by_model"] else "")
        + (f"<p>Stopped: {e(s['stopped'])}.</p>" if s["stopped"] else "")
        + f"<p>State: {words(p['state'])}. Flags: <span{flag_class}>{flags}</span></p></div>",
        "<h2>Plot and map</h2>",
        _table([], [["Grower", e(p["producer_name"])], ["Member number", e(p["producer_ref"])], ["Place", e(place)],
                    ["Commodity", e(p["commodity"])], ["Declared area (ha)", _num(p["declared_area_ha"])],
                    ["Mapped area (ha)", _num(p["mapped_area_ha"])], ["Boundary revision", e(p["revision"])]]),
        _outline(p["geometry"]),
        "<h2>Flags</h2>",
        f"<p>Screened against this map: {_layer(scr.get('forest_layer'))}"
        + (". It shows tree cover, not forest." if "worldcover" in str(scr.get("forest_layer")) else ".")
        + "</p>",
        f"<p>{e(scr['note'])}</p>" if scr.get("note") else "",
        _table(["Forest or tree-cover layer", "Share of plot covered"], [
            [_layer(k), f"{v * 100:.0f}%" if isinstance(v, (int, float)) else "—"]
            for k, v in (scr.get("forest_frac") or {}).items()]) if scr.get("forest_frac") else "",
        f"<p>Tree-cover loss dated after the cutoff: {_num(scr['loss_after_cutoff_ha'])} ha.</p>"
        if isinstance(scr.get("loss_after_cutoff_ha"), (int, float)) else "",
        "<h2>Canopy evidence</h2>", _canopy(d),
        "<h2>Documentary evidence</h2>",
        "".join(_document(x) for x in d["documents"]) or "<p>No document is on file for this plot.</p>",
        "<h2>Narrative</h2>",
    ]
    if n := d["narrative"]:
        body += [f"<p>{e(n.get('summary'))}</p><h3>Canopy</h3><p>{e(n.get('canopy_assessment'))}</p>"
                 f"<h3>Documents</h3><p>{e(n.get('documentary_assessment'))}</p>"]
    else:
        body += [f"<p>{e(d['narrative_absent'])}</p>",
                 _table(["Measured fact", "Value"], [[f"<code>{e(f['id'])}</code>", e(f["rendered"])]
                                                     for f in d["facts"]])]
    body += ["<h2>Limitations</h2>", _list(d["limitations"]), "<h2>Challenge report</h2>"]
    if c := d["challenge"]:
        body.append(f"<p>{'The rebuttal stood' if c.get('stands') else 'The rebuttal did not stand'} "
                    f"(model: <code>{e(c.get('model'))}</code>).</p>"
                    + _list([f"{f.get('code')}: {f.get('detail')}" for f in c.get("findings", [])]))
    else:
        body.append("<p>No challenge was run: only a proposed rebuttal is challenged.</p>")
    body.append("<h2>Reviewer decision</h2>")
    body.append(_table(["Decision", "Reviewer", "When", "Verdict at review", "Justification"], [
        [words(r["decision"]), e(r["reviewer"]), e((r["created_at"] or "")[:16].replace("T", " ") + " UTC"),
         words(r["verdict_at_review"]), e(r["justification"])] for r in d["reviews"]])
        if d["reviews"] else "<p>No reviewer has decided on this plot yet.</p>")
    body += [
        "<h2>Method</h2>",
        f"<p>Policy version {e(m['policy_version'])}. The verdict comes from a fixed policy applied by code; a model "
        "can only add doubt.</p>",
        _table(["Tool and version", "Data source"], [[f"<code>{e(t)}</code>", e(src)] for t, src in m["tools"]]),
        "<p>Map layers: " + (", ".join(f"{_layer(x)} (<code>{e(x)}</code>)" for x in m["layers"]) or "—")
        + (f". Sentinel-2 tile <code>{e(m['tile'])}</code>." if m["tile"] else ".") + "</p>",
        "<h3>Satellite scene ids</h3>",
        '<p class="mono">' + (", ".join(e(x) for x in m["scene_ids"]) or "none") + "</p>",
        "<h2>Event chain</h2>",
        f'<p>Chain head <code>{e(d["chain_head"])}</code></p>',
        "<p>" + ("Every hash in the event log re-computes. That shows the log was not altered since this fingerprint; "
                 "it does not show that the evidence is true." if d["chain_intact"] else
                 '<span class="flag">The event log does not re-compute: treat this dossier as altered.</span>')
        + "</p>",
    ]
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Dossier {e(p['id'])}</title><style>{CSS}</style></head><body>"
            f'<table class="layout" role="presentation"><tbody><tr><td><main>{"".join(body)}</main></td></tr></tbody>'
            '<tfoot><tr><td><div class="space"></div></td></tr></tfoot></table>'
            f"<footer>{FOOTER}</footer></body></html>")
