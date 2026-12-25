"""Suite E7: does the canopy series agree with loss mapped by somebody else?

    python -m understory.eval.e7_canopy --sample                  draws the sites, once, before anything is measured
    python -m understory.eval.e7_canopy --yes                     reads Sentinel-2 for every site (about 6,000 windows)

Two groups. `loss`: a random draw from the patches of 1 to 8 ha that UMD Global Forest Change dates 2021 to 2024.
`farm`: every mapped orchard of 0.4 to 40 ha without a pixel of that loss. UMD works from Landsat at 30 m, with another
method, so the two can disagree and either can be wrong: this measures agreement, not accuracy. The larger loss patches
are left out because our own series was looked at for some of them while the detector was built.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask, shapes
from shapely.geometry import shape

from ..config import policy, region_pack
from ..eo.evidence import s2_timeseries
from ..geo.validate import geodesic_area_ha as area_ha
from ..workflow.context import StepContext, ToolUnavailable
from .bench import stamp

SITES = Path("evaluation/e7_sites.geojson")
SEED, DRAWN = 20261225, 30
YEARS, LOSS_HA, FARM_HA = range(2021, 2025), (1.0, 8.0), (0.4, 40.0)


def draw(region_id: str) -> dict:
    region = region_pack(region_id)
    with rasterio.open(Path(region["_dir"]) / region["screening_layers"]["tree_cover_loss"]["primary"]["file"]) as src:
        code, transform = src.read(1), src.transform
    lost = np.isin(code, [y - 2000 for y in range(2021, 2100)])
    patches = [{"group": "loss", "umd_year": 2000 + int(value), "geometry": geom}
               for geom, value in shapes(code, mask=np.isin(code, [y - 2000 for y in YEARS]), transform=transform)
               if LOSS_HA[0] <= area_ha(shape(geom)) <= LOSS_HA[1]]
    farms = [{"group": "farm", "umd_year": None, "geometry": f["geometry"]} for f in json.loads(
        Path(f"data/candidates/osm_orchards_{region_id}.geojson").read_text(encoding="utf-8"))["features"]
        if FARM_HA[0] <= area_ha(shape(f["geometry"])) <= FARM_HA[1]
        and not lost[geometry_mask([f["geometry"]], code.shape, transform, invert=True, all_touched=True)].any()]
    drawn = random.Random(SEED).sample(patches, DRAWN)
    return {"type": "FeatureCollection",
            "properties": {"seed": SEED, "region": region_id, "loss_patches_to_draw_from": len(patches)},
            "features": [{"type": "Feature", "geometry": s["geometry"],
                          "properties": {"id": f"{s['group']}-{n:02d}", "group": s["group"], "umd_year": s["umd_year"]}}
                         for n, s in enumerate(drawn + farms, 1)]}


def outcome(payload: dict, min_post_seasons: int) -> str:
    """What the policy would do with this series if nothing else spoke against the plot."""
    change = payload["change"]
    if change["material_persistent_loss"]:
        return "flag stands"
    if payload["contradictions"] or not change["baseline_valid"] or change["post_seasons_valid"] < min_post_seasons:
        return "sent to a person"
    return "no loss seen"


def measure(site: dict, region_id: str, tries: int = 6) -> dict:
    plot = {"id": site["properties"]["id"], "geometry": site["geometry"], "declared_area_ha": None}
    row = site["properties"] | {"area_ha": round(area_ha(shape(site["geometry"])), 2)}
    why = ""
    for n in range(tries):
        try:
            payload = s2_timeseries(StepContext(plot, {}, region_pack(region_id), policy(), {}, {}), {}).payload
        except ToolUnavailable as exc:
            why = str(exc)[:120]
            time.sleep(10 * n)
            continue
        change = payload["change"]
        return row | {"outcome": outcome(payload, policy()["canopy"]["min_post_seasons"]),
                      "persistent_loss_ha": round(change["persistent_loss_ha"], 2),
                      "opened_then_greened_ha": round(payload["opened_then_greened_ha"], 2),
                      "first_loss_season": change["first_loss_season"],
                      "canopy_before": round(change["canopy_frac_baseline"], 2)}
    return row | {"outcome": "not read", "why": why}


def interval(hits: int, n: int) -> list[float]:
    """Wilson 95% interval, as fractions."""
    z, p = 1.96, hits / n
    mid, half = p + z * z / (2 * n), z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5
    return [round((mid - half) / (1 + z * z / n), 3), round((mid + half) / (1 + z * z / n), 3)]


def summarise(rows: list[dict]) -> dict:
    out = {}
    for group in ("loss", "farm"):
        read = [r for r in rows if r["group"] == group and r["outcome"] != "not read"]
        counts = Counter(r["outcome"] for r in read)
        out[group] = {"sites": sum(r["group"] == group for r in rows), "read": len(read)} | {
            k.replace(" ", "_"): {"sites": counts[k], "interval_95": interval(counts[k], len(read)) if read else None}
            for k in ("flag stands", "sent to a person", "no loss seen")}
    dated = [r["first_loss_season"] - r["umd_year"] for r in rows
             if r["group"] == "loss" and r["outcome"] == "flag stands" and r["first_loss_season"]]
    # Season Y is January to March of year Y: loss later in the year UMD names is first seen in season Y + 1.
    out["dated"] = {"sites": len(dated), "same_or_next_season": sum(d in (0, 1) for d in dated)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--region", default="kodagu")
    ap.add_argument("--yes", action="store_true", help="the reads are free but many")
    ap.add_argument("--out", default="evaluation/results/e7_canopy.json")
    args = ap.parse_args()
    if args.sample:
        if SITES.exists():
            raise SystemExit(f"{SITES} exists: the sites are drawn once")
        SITES.write_text(json.dumps(draw(args.region)) + "\n", encoding="utf-8")
        return print(f"{len(json.loads(SITES.read_text())['features'])} sites in {SITES}: commit them before measuring")
    sites = json.loads(SITES.read_text(encoding="utf-8"))
    if not args.yes:
        raise SystemExit(f"this reads Sentinel-2 for {len(sites['features'])} sites: add --yes")
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda s: measure(s, args.region), sites["features"]))
    result = stamp("E7-canopy-agreement") | {
        "ground_truth": "UMD Global Forest Change v1.13 loss year, a satellite product: agreement, not accuracy",
        "sample": sites["properties"]} | summarise(rows) | {"rows": rows}
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("loss", "farm", "dated")}, indent=2))


if __name__ == "__main__":
    main()
