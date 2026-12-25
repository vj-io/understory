# Satellite evidence: methods and limits

This document specifies what the system measures from orbit, how, and what those measurements cannot show. It is written to be read by a remote-sensing sceptic.

## 1. Two different jobs

| Job | Question | Data | Component |
|---|---|---|---|
| **Screening** | Would a buyer's tool flag this plot? | The same global layers buyers use, clipped to the region | Lens |
| **Evidence** | Did canopy over this plot change after the cutoff, and did it stay changed? | A multi-year Sentinel-2 series for this plot only | `s2_timeseries`, `s2_change_date`, `s2_chips` |

Screening reproduces the flag. Evidence examines it with an independent source at finer time resolution.

## 2. Screening (Lens)

**Layers** (region pack, read from local disk):

| Role | Primary | Fallback | Notes |
|---|---|---|---|
| Forest at the cutoff | JRC Global Forest Cover 2020, Version 3 (10 m; Version 4 needs an account key to download, see `spikes.md`) | ESA WorldCover 2020, tree-cover class (10 m) | The JRC map is the Commission's reference and is explicitly not legally binding. WorldCover maps tree cover, not forest land use, so it flags more; the layer that raised a flag is always recorded |
| Tree-cover loss | UMD Global Forest Change v1.13, `lossyear` (30 m, loss through 2025) | — | Year codes 21 and above are after the cutoff |

**Rules** (thresholds in `policy/adjudication.v1.yaml`):

- FOREST_2020_OVERLAP: at least 10% of the plot's area lies in forest-2020 pixels.
- LOSS_AFTER_CUTOFF: at least 0.05 ha of loss pixels dated 2021 or later inside the plot.
- A point plot is screened as a circle with the declared area, centred on the point.

**Screening profiles.** Buyers do not all use the same layers. Lens can run more than one profile (for example "JRC V3 + UMD loss" and "WorldCover tree + UMD loss") and report flags per profile. The default profile for verdicts is the first; the others are shown as "would also be flagged under…".

**Building the pack.** `scripts/build_region_pack.py` downloads each source tile once, clips it to the region's bounding box, writes a compressed GeoTIFF, and records source URL, version, date and checksum in `regions/<id>/rasters/MANIFEST.json`. Rasters are not committed to git; the manifest is.

## 3. Evidence: the seasonal series

Reference implementation: `src/understory/eo/sources.py` (not yet run against live endpoints; spike S2) and `src/understory/eo/change.py` (tested).

**Source.** Sentinel-2 Level-2A surface reflectance as cloud-optimized GeoTIFFs, found through the Earth Search STAC API and read by HTTP range request. Global L2A coverage begins in December 2018, which gives two dry seasons before the cutoff.

**Seasons.** A season label Y is the region's dry months in calendar year Y (Kodagu: January to March). Same-season comparison removes most phenology.

| Season | Months | Role |
|---|---|---|
| 2019, 2020 | Jan–Mar of each | Baseline, both before 31 December 2020 |
| 2021 | Jan–Mar 2021 | First after the cutoff; a change first seen here happened between April 2020 and March 2021 and **straddles the cutoff** |
| 2022 to latest | Jan–Mar of each | Unambiguously after the cutoff |

**Per season.** Take up to three least-cloudy scenes from one MGRS tile. For each: read red, near-infrared and the scene classification layer for a window around the plot; remove the processing-baseline offset where it applies; compute NDVI; mask cloud, shadow, cirrus, snow and no-data to NaN. The season's value per pixel is the median over scenes.

**Per pixel** (thresholds from the policy file):

1. Baseline B = median of the baseline seasons. A pixel is canopy if B ≥ 0.60.
2. A loss event opens at the first post-cutoff season where NDVI ≤ B − 0.20.
3. **Persistent**: every later valid season stays ≤ B − 0.15.
4. **Transient**: a later season returns to ≥ B − 0.10.
5. **Unconfirmed**: the drop is in the latest season and nothing follows it.

**Per plot.** Persistent pixels are grouped into 4-connected patches. The loss is **material** if the largest patch is at least 0.10 ha (ten pixels). The first loss season is the earliest in that patch. A season counts as valid if at least 60% of the plot's pixels have a clear observation; the policy needs a valid baseline and two valid post-cutoff seasons.

**Why patches.** Single-pixel flicker at plot edges and from mixed pixels is common. Requiring a connected patch trades sensitivity to very small clearings for far fewer false alarms. The trade is stated in every dossier's method note.

## 4. Dating a change at the cutoff

When a material persistent loss is first seen in season 2021, the policy returns INCONCLUSIVE with the action `LOCALIZE_CHANGE_DATE`. The Scout requests `s2_change_date`, which:

1. Lists every scene over the plot between 1 April 2020 and 31 March 2021 with a clear view of the loss patch.
2. Computes mean NDVI over the patch for each.
3. Finds the last scene at baseline level and the first scene at loss level.
4. Classifies: both on or before 31 December 2020 → `pre_cutoff`; both after → `post_cutoff`; otherwise `unresolved`.

Monsoon cloud (June to September in Kodagu) often leaves a gap, so `unresolved` is a normal answer. It goes to a person.

## 5. Image chips

True-colour composites (red, green, blue) for the baseline and latest seasons, covering the plot plus a 300 m margin, with the plot outlined and the scene date printed. A third chip overlays the change classes. Chips are evidence for human eyes; no model reads them in the P0 build.

## 6. Correctness traps, and how each is handled

| Trap | Effect if ignored | Handling |
|---|---|---|
| **Processing baseline 04.00** added a +1000 offset to L2A values from late January 2022 | NDVI shifts between 2021 and 2022 and reads as canopy change across every plot | `_offset()` removes it unless the catalogue says it is already applied. Spike S2 checks an unchanged target on both sides of the boundary |
| Scenes from different MGRS tiles | Sub-pixel misalignment looks like edge change | One tile per plot |
| Cloud and shadow missed by the classification layer | Dark pixels read as loss | Median of up to three scenes; persistence over later seasons required |
| Comparing different times of year | Leaf-off deciduous shade trees read as loss | Same dry months every year; month window widened only symmetrically |
| Mixed pixels at plot edges | Edge flicker | Interior pixels only (`all_touched=False`); patch rule |
| Very small plots | Too few pixels for a stable estimate | Plots under about 0.2 ha are reported with a low-pixel warning, and the policy's patch threshold cannot be met by noise alone |
| A drop in the latest season | Might be cloud, harvest or real | Reported as unconfirmed; never upholds a flag |

## 7. What this evidence cannot show

Printed in every dossier and required in every Adjudicator narrative.

1. **What grows under the canopy.** Coffee planted beneath intact forest after the cutoff looks unchanged from above. Canopy continuity is necessary for a rebuttal and never sufficient; documentary evidence carries the claim about land use.
2. **Who owns or farms the land.** That comes from records.
3. **Thinning.** Removing a share of shade trees may lower NDVI by less than the threshold.
4. **Anything smaller than about a tenth of a hectare.**
5. **Events between clear observations.** A clearing that regrows dense vegetation within a year can be missed by an annual series.
6. **Ground truth.** These are indices from a 10 m optical sensor. Suite E2 measures agreement with human labels made from imagery, not with field visits.

## 8. Data sources and fallbacks

| Need | Primary | Fallback | Verified in this session? |
|---|---|---|---|
| Sentinel-2 search | Earth Search STAC, `sentinel-2-l2a` | Copernicus Data Space STAC | Documentation read; endpoint not called |
| Sentinel-2 pixels | Public COGs on AWS | — | Documentation read; not called |
| Forest 2020 | JRC GFC2020 V3 tiles (Global Forest Watch) | ESA WorldCover 2020 | Tiles read and checked against known sites, see `spikes.md` |
| Tree-cover loss | UMD GFC v1.13 tiles | Global Forest Watch tiles or API | Catalogue page read; tile path follows the pattern of earlier versions and must be confirmed |
| Basemap | An open satellite basemap with attribution | Plain vector basemap | Not checked |

The workspace this package was written in cannot reach those hosts, so none has been exercised. **Spikes S1 and S2 do that before any dependent code is written**, and `05-delivery/day1-spikes.md` gives the fallback for each failure.

## 9. Extending the method

In order of value: Sentinel-1 radar (sees through cloud; sensitive to structure); a Landsat series back to 2000 for a longer "plantation since" history; breakpoint detection on the full scene-level series instead of annual composites; land-use layers trained specifically on tree crops; very-high-resolution imagery for reviewer inspection of disputed plots.
