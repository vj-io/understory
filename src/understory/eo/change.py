"""Per-pixel canopy change classification on a seasonal NDVI stack.

Pure numpy: no network, no rasterio. `sources.py` produces the stack; this module
decides, pixel by pixel, whether canopy present at the baseline was lost and
stayed lost (persistent), dipped and recovered (transient), or dropped only in
the latest season (unconfirmed). Thresholds come from the adjudication policy.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class ChangeParams:
    baseline_seasons: tuple[int, ...] = (2019, 2020)
    canopy_ndvi_min: float = 0.60
    drop: float = 0.20
    persist_margin: float = 0.15
    recover_margin: float = 0.10
    min_valid_frac: float = 0.60
    min_patch_ha: float = 0.10

    @classmethod
    def from_policy(cls, policy: dict) -> ChangeParams:
        c = policy["change"]
        return cls(tuple(policy["seasons"]["baseline"]), c["canopy_ndvi_min"], c["drop"], c["persist_margin"],
                   c["recover_margin"], c["min_valid_frac"], c["min_patch_ha"])


@dataclass
class ChangeResult:
    baseline_valid: bool
    post_seasons_valid: int
    valid_frac_by_season: dict[int, float]
    canopy_frac_baseline: float
    persistent_loss_ha: float
    largest_persistent_patch_ha: float
    material_persistent_loss: bool
    first_loss_season: int | None
    transient_dip_ha: float
    unconfirmed_loss_ha: float
    plot_area_ha: float
    persistent_mask: np.ndarray = field(repr=False, default=None)


def _largest_component(mask: np.ndarray) -> tuple[int, np.ndarray]:
    """Size and mask of the largest 4-connected component (plots are small, so a plain flood fill is fine)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    best_size, best = 0, np.zeros_like(mask, dtype=bool)
    for r0, c0 in zip(*np.nonzero(mask), strict=True):
        if seen[r0, c0]:
            continue
        stack, cells = [(r0, c0)], []
        seen[r0, c0] = True
        while stack:
            r, c = stack.pop()
            cells.append((r, c))
            for rr, cc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= rr < h and 0 <= cc < w and mask[rr, cc] and not seen[rr, cc]:
                    seen[rr, cc] = True
                    stack.append((rr, cc))
        if len(cells) > best_size:
            best_size = len(cells)
            best = np.zeros_like(mask, dtype=bool)
            rows, cols = zip(*cells, strict=True)
            best[list(rows), list(cols)] = True
    return best_size, best


def classify_change(
    ndvi: np.ndarray,            # [T, H, W] float, NaN where cloud/shadow/no data
    seasons: list[int],          # season label per layer, ascending
    inside: np.ndarray,          # [H, W] bool, pixels inside the plot
    pixel_area_ha: float,        # 0.01 for 10 m Sentinel-2 pixels
    params: ChangeParams = ChangeParams(),
) -> ChangeResult:
    if ndvi.ndim != 3 or ndvi.shape[0] != len(seasons) or ndvi.shape[1:] != inside.shape:
        raise ValueError("ndvi must be [T, H, W] matching seasons and the inside mask")
    if list(seasons) != sorted(seasons):
        raise ValueError("seasons must be ascending")
    n_inside = int(inside.sum())
    if n_inside == 0:
        raise ValueError("plot covers no pixels")

    valid = np.isfinite(ndvi)
    valid_frac = {s: float((valid[i] & inside).sum() / n_inside) for i, s in enumerate(seasons)}

    base_idx = [i for i, s in enumerate(seasons) if s in params.baseline_seasons]
    post_idx = [i for i, s in enumerate(seasons) if s > max(params.baseline_seasons)]
    if base_idx:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pixels are expected under cloud
            baseline = np.nanmedian(ndvi[base_idx], axis=0)
    else:
        baseline = np.full(inside.shape, np.nan)
    base_ok = np.isfinite(baseline) & inside
    baseline_valid = bool(base_idx) and base_ok.sum() / n_inside >= params.min_valid_frac
    post_valid = sum(1 for i in post_idx if valid_frac[seasons[i]] >= params.min_valid_frac)

    canopy = base_ok & (baseline >= params.canopy_ndvi_min)
    persistent = np.zeros(inside.shape, dtype=bool)
    transient = np.zeros(inside.shape, dtype=bool)
    unconfirmed = np.zeros(inside.shape, dtype=bool)
    first_season = np.zeros(inside.shape, dtype=np.int32)

    for r, c in zip(*np.nonzero(canopy), strict=True):
        b = baseline[r, c]
        series = [(seasons[i], ndvi[i, r, c]) for i in post_idx if valid[i, r, c]]
        opened = next((k for k, (_, v) in enumerate(series) if v <= b - params.drop), None)
        if opened is None:
            continue
        later = [v for _, v in series[opened + 1:]]
        if not later:
            unconfirmed[r, c] = True
        elif all(v <= b - params.persist_margin for v in later):
            persistent[r, c] = True
            first_season[r, c] = series[opened][0]
        elif any(v >= b - params.recover_margin for v in later):
            transient[r, c] = True
        # otherwise: partial recovery, counted as neither (reported through the totals below)

    patch_px, patch = _largest_component(persistent)
    patch_ha = patch_px * pixel_area_ha
    material = patch_ha >= params.min_patch_ha
    first = int(first_season[patch].min()) if patch_px else None

    return ChangeResult(
        baseline_valid=baseline_valid,
        post_seasons_valid=post_valid,
        valid_frac_by_season=valid_frac,
        canopy_frac_baseline=float(canopy.sum() / n_inside),
        persistent_loss_ha=float(persistent.sum() * pixel_area_ha),
        largest_persistent_patch_ha=float(patch_ha),
        material_persistent_loss=bool(material),
        first_loss_season=first if material else None,
        transient_dip_ha=float(transient.sum() * pixel_area_ha),
        unconfirmed_loss_ha=float(unconfirmed.sum() * pixel_area_ha),
        plot_area_ha=float(n_inside * pixel_area_ha),
        persistent_mask=persistent,
    )
