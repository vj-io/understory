# Spike results

Run on 25 December 2026 against live endpoints. Each figure below was measured, not estimated.

## S1: screening layers (go, with one substitution)

| Layer | Source | Result |
|---|---|---|
| EU forest map, JRC GFC2020 | Joint Research Centre hosts | Not available: every URL redirects to a notice, "temporarily unavailable until 4 January" |
| JRC GFC2020 **V3** | Global Forest Watch tile service (`v2020.3`, zoom 14) | Works, no key. Used as the primary layer |
| JRC GFC2020 V4 | Global Forest Watch (`v2020.4`) | Tiles return HTTP 400; the download API needs an account key. Not used |
| ESA WorldCover 2020 v100 | AWS open data | Works. Tree class covers 76% of the region box |
| UMD Global Forest Change v1.13 loss year | Google Cloud Storage | Works |

Positive control for the V3 tiles: forest share in a 300 m box was 0.96 to 1.00 at four forest
sites (Pushpagiri, Brahmagiri, Nagarahole and an evergreen reference) and 0.00 at an orchard
cluster and in Kushalnagar town.

**Everything in this project that says "EU map" means V3.** The region pack records the version.

## S2: satellite reader (go, after two fixes)

- **Speed.** The serial reader took 136 to 149 s per plot. Reading scenes in parallel brings it to
  9 to 51 s, measured with three plots running at once.
- **Duplicate scenes.** The archive holds reprocessed copies of one acquisition as separate items.
  In 2020 two of the "three clearest scenes" were the same date. The reader now keeps one copy per
  acquisition, the newest processing baseline.
- **Baseline 04.00 offset.** Evergreen reference site, mean NDVI 2019 to 2026: 0.795, 0.835, 0.827,
  0.827, 0.792, 0.835, 0.861, 0.828. No step at 2022, so the offset is handled.
  Checked again on 25 December 2026 on two demo orchards, because every orchard dips by about 0.08 in 2022. The
  catalogue mixes both kinds of scene within one month: `S2A_43PFQ_20220220` holds raw values (red 1392, offset not
  applied), `S2A_43PFQ_20220312` holds corrected ones (red 440). After `_offset()` all three scenes of the season agree
  (red 329 to 440, near-infrared 2362 to 2413), so the dip is in the land or the air, not in the correction.
- **2019 reads lower** at every site by about 0.04 to 0.10. All 2019 scenes carry processing baseline
  02.11 and no reprocessed copy exists. The effect lowers the pre-cutoff baseline slightly, which makes
  the detector a little less sensitive to loss. It is a known bias, not corrected.

## S3: how often are mapped orchards flagged? (go, with careful wording)

All 72 polygons tagged as orchard or plantation in OpenStreetMap inside the region box, with no
selection by result; 51 are between 0.4 and 40 ha.

| Screening test | Flagged |
|---|---|
| EU map V3, at least 10% of the plot inside forest | 3 of 51 |
| UMD loss after the cutoff, at least 0.05 ha | 1 of 51 |
| Either of the two | 4 of 51 |
| ESA WorldCover tree cover, at least 10% | 51 of 51 |

Read this carefully. The EU map is specific here. A generic tree-cover map flags every one of the same
farms. WorldCover maps tree cover, not forest, so this is a statement about choosing the wrong layer
and not about the quality of WorldCover. We have no evidence on which layer any named buyer uses.

## Controls: sites where the flag should stand

1,236 patches of at least 1 ha in the UMD loss layer are dated 2022 to 2024. We ran the satellite
series on boxes of about 3 ha inside 18 of the largest. Selected because they were flagged, so they
say nothing about flag rates. Those kept are in `data/candidates/loss_controls_kodagu.geojson`.

- **Persistent loss confirmed** at seven sites (0.46 to 2.48 ha connected, first seen 2022 to 2024).
- **Cleared, then green again.** At several sites NDVI fell to bare-ground values and returned within
  two or three years (for example 0.87, 0.75, 0.36, 0.68, 0.76, 0.73). Policy version 1 calls this a
  "transient dip" and would let a rebuttal through. Replanting after clearing looks the same, so the
  satellite tool raises a contradiction for it and the plot goes to a person (rule R-CONTRA).

## Hosting: which address is the visitor's? (25 December 2026)

On Render the last entry of `X-Forwarded-For` was an internal proxy, not the visitor, so strangers would have shared
one allowance. `CF-Connecting-IP` held the public address of the machine that asked. A request that brings its own
`CF-Connecting-IP` is refused by Cloudflare before it reaches the service (HTTP 403, `error code: 1000`), and a typed
`X-Forwarded-For` did not change which allowance was used.

## S4 and S5

S4, reading Indic land records, became suite E3 (`evaluation/RESULTS.md`). S5, deployment, is in `docs/deployment.md`.
