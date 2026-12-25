"""The dossier of plots that went through the real Supervisor, with stand-in tools shaped as contracts.md says."""
import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_supervisor import ROW, Bench, drain, submit

from understory.api.main import app
from understory.domain.models import AdjudicationNarrative
from understory.dossier.build import NotReady, build
from understory.dossier.html import FOOTER, render_html
from understory.workflow import steps
from understory.workflow.context import Tool, ToolResult

HOSTILE = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
SEASONS = list(range(2019, 2027))


def png(colour, size=(480, 480)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def imagery_bench():
    bench = Bench()
    ndvi = {str(s): None if s == 2022 else 0.8 for s in SEASONS}

    def series(ctx, args):
        return ToolResult("s2_timeseries", {
            "change": bench.change, "seasons": SEASONS, "mean_ndvi": ndvi, "contradictions": [], "tile": "43PEP",
            "low_pixel_warning": True, "scene_ids": {"2019": ["S2A_SERIES_SCENE"]}, "size_px": [48, 52],
            "bounds": [75.7, 12.4, 75.8, 12.5], "outline_px": [[[10, 12], [40, 12], [40, 40]]]},
            [("s2.persistent_loss_ha", 0.0, "ha"), ("s2.post_seasons_valid", 6, "", 0)],
            blobs=[(png("red", (48, 52)), "image/png")])

    def chips(ctx, args):
        return ToolResult("s2_chips", {
            "chips": [{"season": s, "scene_id": f"S2B_CHIP_{s}", "date": f"{s}-02-13", "cloud_pct": 0.0}
                      for s in (2019, 2026)],
            "outline_px": [[[120, 130], [260, 130], [260, 300]]], "size_px": [480, 480],
            "bounds": [75.7, 12.4, 75.8, 12.5]}, blobs=[(png("green"), "image/png"), (png("olive"), "image/png")])

    tools = bench.tools() | {"s2_timeseries": Tool("s2_timeseries", "test", series),
                             "s2_chips": Tool("s2_chips", "test", chips)}
    bench.tools = lambda: tools
    return bench


def test_the_flags_section_from_a_contract_screening(db):
    bench = imagery_bench()
    tools = bench.tools()
    tools["screen"] = Tool("screen", "1", lambda ctx, args: ToolResult("screening", {
        "flags": ["FOREST_2020_OVERLAP"], "profile": "tree_cover", "forest_layer": "esa_worldcover_2020_tree",
        "shape": "polygon", "area_ha": 3.88,
        "forest_frac": {"jrc_gfc2020_v3": 0.42, "esa_worldcover_2020_tree": 0.97},
        "flagged_under": {"tree_cover": ["FOREST_2020_OVERLAP"]}, "loss_after_cutoff_ha": 0.0,
        "loss_ha_by_year": {"2023": 0.0}, "loss_layer": "umd_gfc_v1_13_lossyear"}))
    page = render_html(build(assessed(db, bench)))
    assert "It shows tree cover, not forest." in page
    assert "<td>EU forest map 2020 (JRC GFC2020, version 3)</td><td>42%</td>" in page and "<td>97%</td>" in page
    assert "loss dated after the cutoff: 0.00 ha" in page and "umd_gfc_v1_13_lossyear" in page


def assessed(db, bench=None, fields=ROW, **extra):
    _, [plot_id] = submit(db, fields, **extra)
    drain(db, bench or imagery_bench())
    return plot_id


def headings(page):
    return re.findall(r"<h2>(.*?)</h2>", page)


def test_sections_images_chart_and_method(db):
    d = build(assessed(db))
    page = render_html(d)
    assert headings(page) == ["Plot and map", "Flags", "Canopy evidence", "Documentary evidence", "Narrative",
                              "Limitations", "Challenge report", "Reviewer decision", "Method", "Event chain"]
    assert page.index('class="summary') < page.index("<h2>Plot and map")
    assert page.count('<image href="data:image/png;base64,') == 2 and '<polygon points="120.0,130.0' in page
    assert 'class="pixels"' in page and "data:image/png;base64," in page
    for wanted in ("S2B_CHIP_2019", "S2A_SERIES_SCENE", "screen@test", d["chain_head"], "Policy version 1",
                   "cutoff 31 December 2020", "Synthetic sample data", "very few satellite pixels",
                   "No narrative is written while", FOOTER, "s2.persistent_loss_ha"):
        assert wanted in page, wanted
    assert "<td>2022</td><td>—</td>" in page                  # a season with no clear view
    assert page.count("<polyline") == 2                      # and the line breaks there
    assert d["chain_intact"] and "Every hash in the event log re-computes" in page


def test_document_figures_are_rounded_and_the_image_is_the_stored_one(db):
    d = build(assessed(db))
    d["documents"] = [{"n": 1, "kind": "land_record_crop_entry", "counted": True, "extent_ha": 3.8849821655039998,
                       "image": "data:image/png;base64,AAAA"}]
    d["screening"] = d["screening"] | {"note": "Part of the plot lies outside the mapped region."}
    page = render_html(d)
    assert "outside the mapped region" in page
    assert "<td>3.88</td>" in page and "3.8849" not in page and 'src="data:image/png;base64,AAAA"' in page


def test_nothing_is_loaded_from_outside_and_no_claim_is_made(db):
    page = render_html(build(assessed(db)))
    assert "<script" not in page and "<link" not in page and "@import" not in page
    assert not re.findall(r'(?:src|href)="(?!data:)', page) and "url(" not in page
    for word in ("compliant", "deforestation-free", "verified"):
        assert word not in page.lower(), word


def test_every_value_is_escaped(db):
    plot_id = assessed(db, fields=ROW | {"Grower name": HOSTILE, "Village": HOSTILE, "Member No": HOSTILE})
    page = render_html(build(plot_id))
    assert "<script" not in page and "<img src=x" not in page and "&lt;script&gt;" in page


def test_a_clear_plot_says_why_there_is_no_narrative(db):
    bench = imagery_bench()
    bench.flags = []
    page = render_html(build(assessed(db, bench)))
    assert "the plot was not flagged" in page and "No satellite canopy series" in page
    assert "Not flagged at screening" in page


def test_a_narrative_replaces_the_fact_table(db, monkeypatch):
    class Writer:
        def __getattr__(self, name):
            from understory.agents import rules
            return getattr(rules, name)

        def narrate(self, ctx, decision, facts, *_):
            return AdjudicationNarrative(
                opinion=decision.verdict, opinion_reason="as the rules said", canopy_assessment="Canopy held.",
                summary="Loss measured: [[f:s2.persistent_loss_ha]].", documentary_assessment="None on file.",
                limitations=["Shade crops cannot be told apart."], cited_evidence=[])
    monkeypatch.setattr(steps, "agents", Writer)
    bench = imagery_bench()
    bench.change = bench.change | {"material_persistent_loss": True, "persistent_loss_ha": 0.6,
                                   "first_loss_season": 2023}
    page = render_html(build(assessed(db, bench)))
    assert "Loss measured: 0.00 ha." in page and "Shade crops cannot be told apart." in page
    assert "Flag stands" in page and "No narrative was written" not in page


def test_no_dossier_before_screening_and_the_route_says_so(db):
    client = TestClient(app)
    _, [plot_id] = submit(db)
    with pytest.raises(NotReady):
        build(plot_id)
    response = client.get(f"/api/plots/{plot_id}/dossier")
    assert (response.status_code, response.json()["code"]) == (409, "DOSSIER_NOT_READY")
    assert client.get("/api/plots/plt_nope/dossier").json()["code"] == "PLOT_NOT_FOUND"
    drain(db, imagery_bench())
    response = client.get(f"/api/plots/{plot_id}/dossier")
    assert response.headers["content-type"].startswith("text/html")
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'self'" in policy and "img-src data:" in policy
    assert client.get(f"/api/plots/{plot_id}/dossier?format=json").json()["plot"]["id"] == plot_id
