"""Satellite evidence for one plot: the seasonal canopy series, a picture per season, and the date of a change.

`change.py` classifies each pixel and stays as it is. This module adds the one case its classes hide: canopy cleared
to bare ground that greened again, which it counts as a passing dip.
"""
from __future__ import annotations

import io
import math
import warnings
from calendar import monthrange
from dataclasses import asdict
from datetime import date
from itertools import islice

import numpy as np
from PIL import Image
from rasterio.errors import RasterioError
from rasterio.transform import Affine, from_bounds
from shapely.geometry import MultiPoint, mapping

from ..workflow.context import StepContext, Tool, ToolResult, ToolUnavailable
from .change import ChangeParams, _largest_component, classify_change
from .lens import footprint
from .sources import (
    CHIP_MARGIN_M,
    SCL_MASKED,
    Budget,
    SeasonStack,
    latest_season,
    parallel,
    plot_grid,
    project,
    read_visual,
    scene_classes,
    scene_ndvi,
    scenes_between,
    season_items,
    season_stack,
)

# Dry-season NDVI below this is bare or nearly bare ground; coffee under shade stays above 0.6 here, and the two
# control sites that were cleared and greened again fell to 0.45 and 0.36 (docs/spikes.md). It is not in the policy
# file because it can only add doubt: it sends a plot to a person and never clears or upholds a flag.
BARE_GROUND_NDVI = 0.45
LOW_PIXEL_HA = 0.2            # about twenty pixels: below this a series rests on very little
CHIP_MIN_PX = 480
CHIP_MAX_CLOUD = 0.10         # share of the plot itself that may be masked in a picture
CHIP_GAMMA = 0.7              # canopy is nearly black in the product; one fixed curve for all pictures, so they compare
CHIP_TRIES = 8                # scenes looked at per season before it goes without a picture
DATING_MAX_CLOUD = 90         # monsoon months have few clear scenes: look at nearly all, then check the patch itself
# Change map colours (RGBA): stayed lost, bare then green again, any other fall.
MAP_COLOURS = {"persistent": (214, 32, 32, 210), "greened": (255, 140, 0, 210), "dip": (255, 221, 87, 150)}


# ---------------------------------------------------------------- pictures and positions ----

def _rings(geom) -> list:
    if geom.geom_type == "Point":
        return []
    return [r for p in getattr(geom, "geoms", [geom]) for r in (p.exterior, *p.interiors)]


def outline_px(geom, transform: Affine) -> list[list[list[float]]]:
    """The plot's rings in image pixels. `geom` and `transform` share one coordinate system."""
    return [[[round(v, 2) for v in ~transform * xy[:2]] for xy in ring.coords] for ring in _rings(geom)]


def map_bounds(transform: Affine, size: tuple[int, int], crs: str) -> list[float]:
    """West, south, east, north of a 10 m grid. The grid is turned by up to a quarter of a degree against north here,
    so no upright box fits exactly: each side is the mean of its two corners, which halves the error."""
    w, h = size
    corners = project(MultiPoint([transform * p for p in ((0, 0), (w, 0), (0, h), (w, h))]), crs, "EPSG:4326")
    (nw, ne, sw, se) = [(p.x, p.y) for p in corners.geoms]
    return [(nw[0] + sw[0]) / 2, (sw[1] + se[1]) / 2, (ne[0] + se[0]) / 2, (nw[1] + ne[1]) / 2]


def _png(rgba: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(rgba).save(out, "PNG", optimize=True)
    return out.getvalue()


# ---------------------------------------------------------------- series ----

def _seasons(ctx: StepContext, params: ChangeParams) -> list[int]:
    return list(range(min(params.baseline_seasons), latest_season(ctx.region, date.today()) + 1))


def canopy_baseline(stack: SeasonStack, params: ChangeParams) -> np.ndarray:
    """The baseline `classify_change` uses: per pixel, the median of the seasons before the cutoff."""
    layers = stack.ndvi[[i for i, s in enumerate(stack.seasons) if s in params.baseline_seasons]]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(layers, axis=0)


def material_patches(mask: np.ndarray, pixel_area_ha: float, min_patch_ha: float) -> np.ndarray:
    """The connected patches that are large enough to count."""
    kept = np.zeros_like(mask)
    while True:
        size, patch = _largest_component(mask & ~kept)
        if size == 0 or size * pixel_area_ha < min_patch_ha:
            return kept
        kept |= patch


def opened_then_greened(stack: SeasonStack, baseline: np.ndarray, persistent: np.ndarray,
                        params: ChangeParams) -> np.ndarray:
    """Canopy that was bare in some season after the cutoff and is not persistent loss: it came back at least in part,
    or was bare only in the last clear season, so nobody can say yet. Replanting after clearing looks like this."""
    after = stack.ndvi[[i for i, s in enumerate(stack.seasons) if s > max(params.baseline_seasons)]]
    canopy = stack.inside & (baseline >= params.canopy_ndvi_min)
    bare = (after < BARE_GROUND_NDVI).any(axis=0)
    return material_patches(canopy & bare & ~persistent, stack.pixel_area_ha, params.min_patch_ha)


def change_map(stack: SeasonStack, baseline: np.ndarray, persistent: np.ndarray, greened: np.ndarray,
               params: ChangeParams) -> np.ndarray:
    after = stack.ndvi[[i for i, s in enumerate(stack.seasons) if s > max(params.baseline_seasons)]]
    canopy = stack.inside & (baseline >= params.canopy_ndvi_min)
    out = np.zeros((*stack.inside.shape, 4), "uint8")
    out[canopy & (after <= baseline - params.drop).any(axis=0)] = MAP_COLOURS["dip"]
    out[greened] = MAP_COLOURS["greened"]
    out[persistent] = MAP_COLOURS["persistent"]
    return out


def _mean(layer: np.ndarray, inside: np.ndarray) -> float | None:
    v = layer[inside & np.isfinite(layer)]
    return float(v.mean()) if v.size else None


def s2_timeseries(ctx: StepContext, args: dict) -> ToolResult:
    params, fp = ChangeParams.from_policy(ctx.policy), footprint(ctx.plot)
    stack = season_stack(mapping(fp.geom), _seasons(ctx, params), ctx.region, args.get("widen_months", 0),
                         params.min_valid_frac)
    r = classify_change(stack.ndvi, stack.seasons, stack.inside, stack.pixel_area_ha, params)
    baseline = canopy_baseline(stack, params)
    greened = opened_then_greened(stack, baseline, r.persistent_mask, params)
    greened_ha = float(greened.sum() * stack.pixel_area_ha)

    change = asdict(r)
    del change["persistent_mask"]
    means = {s: _mean(layer, stack.inside) for s, layer in zip(stack.seasons, stack.ndvi, strict=True)}
    transform, (h, w) = Affine(*stack.transform), stack.inside.shape
    payload = {
        "change": change, "seasons": stack.seasons, "mean_ndvi": means, "opened_then_greened_ha": greened_ha,
        "contradictions": ["CANOPY_OPENED_THEN_GREENED"] if greened_ha else [],
        "low_pixel_warning": r.plot_area_ha < LOW_PIXEL_HA, "scene_ids": stack.scene_ids,
        "scenes_failed": stack.scenes_failed, "tile": stack.tile, "bounds": map_bounds(transform, (w, h), stack.crs),
        "outline_px": outline_px(project(fp.geom, "EPSG:4326", stack.crs), transform), "size_px": [w, h]}

    facts: list[tuple] = [
        ("s2.persistent_loss_ha", r.persistent_loss_ha, "ha"),
        ("s2.largest_patch_ha", r.largest_persistent_patch_ha, "ha"),
        ("s2.transient_dip_ha", r.transient_dip_ha, "ha"), ("s2.unconfirmed_loss_ha", r.unconfirmed_loss_ha, "ha"),
        ("s2.opened_then_greened_ha", greened_ha, "ha"), ("s2.post_seasons_valid", r.post_seasons_valid),
        ("s2.canopy_baseline_pct", r.canopy_frac_baseline * 100, "%", 0)]
    if r.first_loss_season is not None:
        facts.append(("s2.first_loss_season", r.first_loss_season))
    if (before := _mean(baseline, stack.inside)) is not None:
        facts.append(("s2.ndvi_baseline", before))
    if seen := [s for s in stack.seasons if means[s] is not None]:      # a season without a clear pixel has no value
        facts += [("s2.first_season", seen[0]), ("s2.latest_season", seen[-1]), ("s2.ndvi_latest", means[seen[-1]])]
    picture = _png(change_map(stack, baseline, r.persistent_mask, greened, params))
    return ToolResult("s2_timeseries", payload, facts, [(picture, "image/png")], source="earth-search sentinel-2-l2a")


# ---------------------------------------------------------------- chips ----

def chip_grid(geom) -> tuple[Affine, tuple[int, int]]:
    """An upright longitude/latitude grid around the plot, so bounds, outline and picture agree exactly."""
    west, south, east, north = geom.bounds
    m_lat, m_lon = 110_600, 111_320 * math.cos(math.radians((south + north) / 2))
    west, east = west - CHIP_MARGIN_M / m_lon, east + CHIP_MARGIN_M / m_lon
    south, north = south - CHIP_MARGIN_M / m_lat, north + CHIP_MARGIN_M / m_lat
    w, h = (east - west) * m_lon / 10, (north - south) * m_lat / 10         # size at the sensor's own 10 m
    scale = max(1.0, CHIP_MIN_PX / min(w, h))
    size = round(w * scale), round(h * scale)
    return from_bounds(west, south, east, north, *size), size


def s2_chips(ctx: StepContext, args: dict) -> ToolResult:
    params, fp = ChangeParams.from_policy(ctx.policy), footprint(ctx.plot)
    seasons, budget = _seasons(ctx, params), Budget()
    items = season_items(fp.geom, seasons, ctx.region, budget)
    grid = plot_grid(fp.geom, next(i for found in items.values() for i in found))
    transform, size = chip_grid(fp.geom)
    unread: set[int] = set()

    def clearest(season: int) -> tuple | None:
        for item in islice(items[season], CHIP_TRIES):
            budget.check()
            try:
                cloud = float(np.isin(scene_classes(item, grid)[grid.inside], SCL_MASKED).mean())
                if cloud <= CHIP_MAX_CLOUD:
                    return season, item, cloud, read_visual(item, transform, size)
            except (RasterioError, OSError) as exc:
                unread.add(season)
                budget.failure(item.id, exc)
        return None

    found = [c for c in parallel(clearest, seasons, budget) if c]
    if not found and unread:
        raise ToolUnavailable("no picture: the scenes could not be read")
    chips, blobs = [], []
    for season, item, cloud, rgb in found:
        out = io.BytesIO()
        bright = (255 * (rgb / 255.0) ** CHIP_GAMMA).round().astype("uint8")
        Image.fromarray(bright).save(out, "JPEG", quality=88)
        blobs.append((out.getvalue(), "image/jpeg"))
        chips.append({"season": season, "scene_id": item.id, "date": item.properties["datetime"][:10],
                      "cloud_pct": round(cloud * 100, 1)})
    w, h = size
    west, north = transform * (0, 0)
    east, south = transform * (w, h)
    return ToolResult("s2_chips", {"chips": chips, "bounds": [west, south, east, north],
                                   "outline_px": outline_px(fp.geom, transform), "size_px": [w, h],
                                   # Without a picture because downloads failed, which is not the same as cloud.
                                   "seasons_unread": sorted(unread - {c[0] for c in found})},
                      [(f"s2.chip.{c['season']}.scene_date", c["date"]) for c in chips], blobs,
                      source="earth-search sentinel-2-l2a")


# ---------------------------------------------------------------- date of a change ----

def date_change(scenes: list[tuple[date, float]], baseline: float, cutoff: date,
                params: ChangeParams) -> tuple[str, int | None, int | None]:
    """(class, index of the last scene with canopy, index of the first scene without it after that).

    `pre_cutoff` clears a plot of the loss, so it needs a second scene without canopy by the cutoff: one low reading
    may be haze that the cloud mask missed."""
    before = max((i for i, (_, v) in enumerate(scenes) if v >= baseline - params.recover_margin), default=None)
    low = [i for i, (_, v) in enumerate(scenes) if v <= baseline - params.drop and (before is None or i > before)]
    after = low[0] if low else None
    if before is None or after is None:
        return "unresolved", before, after
    if scenes[before][0] > cutoff:
        return "post_cutoff", before, after
    if sum(scenes[i][0] <= cutoff for i in low) >= 2:
        return "pre_cutoff", before, after
    return "unresolved", before, after


def s2_change_date(ctx: StepContext, args: dict) -> ToolResult:
    """A scene that could not be read may show canopy after the cutoff. When the answer could turn on one, there is no
    answer: `ToolUnavailable` leaves the change undated, which keeps the plot inconclusive, and is asked again."""
    params, fp = ChangeParams.from_policy(ctx.policy), footprint(ctx.plot)
    cutoff, dry_end = date.fromisoformat(ctx.policy["cutoff_date"]), ctx.region["dry_season"]["end_month"]
    straddling = cutoff.year + 1
    # The same series the policy read: the widest window tried so far.
    widen = max((e["payload"]["args"].get("widen_months", 0) for e in ctx.evidence() if e["kind"] == "s2_timeseries"),
                default=0)
    budget = Budget()
    stack = season_stack(mapping(fp.geom), _seasons(ctx, params), ctx.region, widen, params.min_valid_frac, budget)
    r = classify_change(stack.ndvi, stack.seasons, stack.inside, stack.pixel_area_ha, params)
    baseline = canopy_baseline(stack, params)
    lost_in = stack.ndvi[stack.seasons.index(straddling)] <= baseline - params.drop
    patch = _largest_component(r.persistent_mask & lost_in)[1]
    # Loss that opened in a later season is after the cutoff whatever the scenes below say about this patch.
    lost_later = material_patches(r.persistent_mask & ~lost_in, stack.pixel_area_ha, params.min_patch_ha).any()

    scenes, items, unread = [], [], []
    if patch.any():
        last = monthrange(straddling, dry_end)[1]
        found = scenes_between(fp.geom, f"{cutoff.year}-{dry_end + 1:02d}-01", f"{straddling}-{dry_end:02d}-{last}",
                               ctx.region, stack.tile, DATING_MAX_CLOUD, budget)
        if found:
            grid = plot_grid(fp.geom, found[0])
            layers = parallel(lambda i: scene_ndvi(i, grid, budget), found, budget)
            for item, layer in zip(found, layers, strict=True):
                if layer is None:
                    unread.append(item.properties["datetime"][:10])
                elif np.isfinite(layer[patch]).mean() >= params.min_valid_frac:
                    items.append(item)
                    scenes.append((date.fromisoformat(item.properties["datetime"][:10]), _mean(layer, patch)))
    verdict, before, after = date_change(scenes, _mean(baseline, patch) or 0.0, cutoff, params)
    # Scenes older than the last one with canopy cannot change the answer, and canopy after the cutoff settles it.
    open_days = [d for d in unread if before is None or d > scenes[before][0].isoformat()]
    if open_days and verdict != "post_cutoff":
        raise ToolUnavailable(f"the change cannot be dated: no scene could be read for {', '.join(open_days)}")
    note = None
    if verdict == "pre_cutoff" and lost_later:
        verdict, note = "unresolved", "Part of the loss was first seen in a later season, after the cutoff."

    def entry(i: int | None) -> dict | None:
        return None if i is None else {"scene_id": items[i].id, "date": scenes[i][0].isoformat()}
    payload = {"change_date_class": verdict, "last_before": entry(before), "first_after": entry(after),
               "scenes": [entry(i) | {"ndvi": round(v, 4)} for i, (_, v) in enumerate(scenes)]}
    if note:
        payload["note"] = note
    facts = [("s2.change_date_class", verdict)]
    facts += [(name, scenes[i][0].isoformat()) for name, i in (("s2.change_after", before), ("s2.change_before", after))
              if i is not None]
    return ToolResult("s2_change_date", payload, facts, source="earth-search sentinel-2-l2a")


TOOLS: list[Tool] = [Tool("s2_timeseries", "1", s2_timeseries), Tool("s2_chips", "1", s2_chips),
                     Tool("s2_change_date", "1", s2_change_date)]
