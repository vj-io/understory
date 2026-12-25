# Internal contracts

What each part produces and what the others may rely on. The HTTP side is in `openapi.yaml`.

## Tools

A tool is a `Tool(name, version, fn, uses_geometry)` from `workflow/context.py`. `fn(ctx, args)` returns a
`ToolResult(kind, payload, facts, blobs, source, outcome)`. It raises `ToolUnavailable` when a data source does
not answer after its own retries, and any other exception only for a bug. It never writes to the database.
`StepContext.run_tool` adds to every stored payload: `args`, `geometry_key`, `source`, `facts`.

`blobs` are `(bytes, media_type)`. They are stored under their SHA-256, in order, as the evidence row's
`blob_ids`. Below, "blob *n*" means `blob_ids[n]`.

Facts are `(id, value[, unit[, decimals]])`. A fact is the only way a number reaches a dossier.

| Tool | `kind` | Module |
|---|---|---|
| `screen` | `screening` | `eo/lens.py` |
| `s2_timeseries` | `s2_timeseries` | `eo/evidence.py` |
| `s2_chips` | `s2_chips` | `eo/evidence.py` |
| `s2_change_date` | `s2_change_date` | `eo/evidence.py` |
| `landcover_context` | `landcover` | `eo/lens.py` |
| `neighbour_consistency` | `neighbours` | `eo/lens.py` |
| `read_document` | `land_record`, `photo` or `unread_document` | `agents/documents.py` |

### `screen` (args: `profile`)
```json
{"flags": ["FOREST_2020_OVERLAP"], "profile": "eu_map", "forest_layer": "jrc_gfc2020_v3",
 "shape": "polygon", "area_ha": 3.88,
 "forest_frac": {"jrc_gfc2020_v3": 0.42, "esa_worldcover_2020_tree": 0.97},
 "flagged_under": {"eu_map": ["FOREST_2020_OVERLAP"], "tree_cover": ["FOREST_2020_OVERLAP"]},
 "loss_after_cutoff_ha": 0.0, "loss_ha_by_year": {"2023": 0.0}, "loss_layer": "umd_gfc_v1_13_lossyear"}
```
`shape` is `circle` for a point plot, screened as a circle of the declared area. Facts:
`screen.forest_overlap_pct` (%), `screen.loss_after_cutoff_ha`, `screen.forest_layer`, `screen.area_ha`.

### `s2_timeseries` (args: `widen_months` 1 or 2, optional)
```json
{"change": {"baseline_valid": true, "post_seasons_valid": 6, "valid_frac_by_season": {"2019": 1.0},
            "canopy_frac_baseline": 0.99, "persistent_loss_ha": 0.0, "largest_persistent_patch_ha": 0.0,
            "material_persistent_loss": false, "first_loss_season": null, "transient_dip_ha": 0.02,
            "unconfirmed_loss_ha": 0.0, "plot_area_ha": 3.9},
 "seasons": [2019, 2020], "mean_ndvi": {"2019": 0.80}, "opened_then_greened_ha": 0.0,
 "contradictions": [], "low_pixel_warning": false, "scene_ids": {"2019": ["S2A_..."]},
 "scenes_failed": [], "tile": "43PEP", "bounds": [75.7, 12.4, 75.8, 12.5], "outline_px": [[[10, 12], [40, 12]]],
 "size_px": [48, 52]}
```
`mean_ndvi` is null for a season with no clear pixel. Blob 0 is the change map: a PNG with one pixel per 10 m
cell, transparent where nothing changed. `contradictions` may hold `CANOPY_OPENED_THEN_GREENED`: at least the
policy's `min_patch_ha` of connected canopy fell to bare-ground NDVI and later recovered. Facts:
`s2.persistent_loss_ha`, `s2.largest_patch_ha`, `s2.first_loss_season` (only if there is one),
`s2.transient_dip_ha`, `s2.unconfirmed_loss_ha`, `s2.opened_then_greened_ha`, `s2.post_seasons_valid`,
`s2.canopy_baseline_pct` (%), `s2.first_season`, `s2.latest_season`, `s2.ndvi_baseline`, `s2.ndvi_latest`.

### `s2_chips`
```json
{"chips": [{"season": 2019, "scene_id": "S2B_...", "date": "2019-03-13", "cloud_pct": 0.0}],
 "bounds": [75.7, 12.4, 75.8, 12.5], "outline_px": [[[120, 130], [260, 130]]], "size_px": [480, 480]}
```
Blob *n* belongs to `chips[n]`: a true-colour PNG or JPEG of the plot plus a 300 m margin, all chips the same
size and ground area, no text and no outline drawn in. `outline_px` holds the plot's rings in image pixels, for
the client and the dossier to draw. One chip per season with a clear scene. Facts: `s2.chip.<season>.scene_date`.

### `s2_change_date`
```json
{"change_date_class": "post_cutoff", "last_before": {"scene_id": "S2A_...", "date": "2021-01-16"},
 "first_after": {"scene_id": "S2B_...", "date": "2021-02-10"},
 "scenes": [{"scene_id": "S2A_...", "date": "2020-04-12", "ndvi": 0.78}]}
```
Class is `pre_cutoff`, `post_cutoff` or `unresolved`. Facts: `s2.change_after`, `s2.change_before`,
`s2.change_date_class`.

### `landcover_context`, `neighbour_consistency`
```json
{"worldcover": {"tree cover": 0.93, "cropland": 0.05}, "mapped_landuse_nearby": null}
{"neighbours": [{"plot_id": "plt_...", "distance_m": 140, "flagged": true, "verdict": "REBUTTAL_READY"}]}
```
Facts: `ctx.worldcover_tree_pct` (%), `ctx.neighbours_flagged`, `ctx.neighbours_rebutted`.

### `read_document` (args: `blob_id`; `uses_geometry=True`, because a photo is checked against the boundary)
`land_record`: `{"extraction": <LandRecordExtraction>}`. `photo`: `{"assessment": <PhotoAssessment>, "exif":
{"lat": 12.4, "lon": 75.7, "taken": "2026-01-04"} or null}`. `unread_document`: `{"reason": "..."}`. Blob 0 is
the document itself, always.

## Events

`event_body` in `db/store.py` is the exact text that is hashed. `hash = sha256(prev_hash + body)`.

| `type` | `actor` | `payload` |
|---|---|---|
| `STATE_CHANGED` | who moved it | Reason, flags, verdict or repairs, by step. `from_state`, `to_state` set |
| `AGENT_STEP` | component | `step`, `status` (`started`, `finished`, `read`, `planned`, `explained`, `challenged`), `model`, `latency_ms` |
| `TOOL_CALL` | who asked | `tool`, `args`, `why`, `status` (`started`, `failed`), `error` |
| `EVIDENCE_ADDED` | who asked | `tool`, `kind`, `evidence_id`, `latency_ms`, `source`, `payload_sha256`, `blob_ids`, `facts` |
| `MESSAGE` | `liaison`, `grower` | `direction`, `message_id`, `body`, `english_gloss` |
| `REVIEW` | `reviewer:<name>` | `decision`, `justification`, `verdict_at_review`, `override` |
| `ERROR` | `supervisor`, `clerk` | `step`, `attempt`, `error`, `outcome` |

## The decision on a plot

`plots.decision` = the policy `Decision` (`verdict`, `rule`, `reasons`, `actions`, `evidence_score`,
`policy_version`, `moved_by_model`) plus `policy_verdict` (before any model opinion), `contradictions`,
`documents` and, when they apply, `narrative_unavailable` and `stopped`. Each entry of `documents`:
```json
{"n": 1, "evidence_id": "ev_...", "blob_id": "...", "kind": "land_record_crop_entry", "counted": true,
 "contradictions": [], "holder_match": "match", "village_match": "match", "extent_ha": 3.88,
 "extent_vs_plot_ratio": 1.0, "latest_crop_year": 2019, "on_or_before_cutoff": true, "issue_date": "2020-02-11",
 "synthetic": true}
```
`narrative` is an `AdjudicationNarrative` whose texts are already rendered. `narrative.spans` lists which
characters came from a fact, so a client can underline them:
`{"summary": [{"start": 14, "end": 21, "fact_id": "s2.persistent_loss_ha"}]}`.

## Submissions

`plots.submission` = `{"source": "growers.csv row 12", "fields": {<header>: <cell>}, "geometry": <GeoJSON or
absent>, "source_decimals": 6, "documents": [<blob id>]}`. `geometry` is present only when the file itself was
geographic (GeoJSON, KML, GPX). Otherwise the coordinates are text inside `fields`.
