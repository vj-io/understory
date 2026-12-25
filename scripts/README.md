# Scripts

| Script | Task | What it does |
|---|---|---|
| `build_region_pack.py --region <id>` | T12 | Reads `regions/<id>/region.yaml`, downloads each source once, clips it to `bbox`, writes `regions/<id>/rasters/` and `MANIFEST.json` (source, version, date, size, sha256). Refuses to continue when a checksum changes, unless `--refresh` is given |
| `claude_cli_gateway.py --port 8099` | T20 | Answers the app's model calls through a signed-in Claude Code, for development without an API key |
| `scan_secrets.py` | T44 | Fails when a tracked file looks as if it holds a secret; run by CI |
| `make_synthetic_docs.py --n N --out <dir> [--seed S]` | T31 | Land registers in Kannada, Malayalam, Tamil and English, a registration certificate and a sales receipt, at damage levels `clean`, `phone`, `hard`. Writes `<id>.png` and `<id>.truth.json` (`LandRecordExtraction`). Every image carries the watermark in its pixels. Needs a Chromium (`UNDERSTORY_CHROME`, a Playwright headless shell or Google Chrome) to shape Indic text; fonts in `data/fonts/README.md` |
| `make_demo_cohort.py --region kodagu --out data/demo [--plots <geojson>]` | T36 | `growers.csv` (cohort `eu_map`, upload with `documents/onhand/`), `growers_tree_cover.csv` (cohort `tree_cover`, profile of the same name), `growers_boundaries.geojson`, `documents/`, `replies.json`, `truth.json`, `COMPOSITION.md`. About two minutes; `data/demo` is build output |
| `make_demo_cohort.py --benchmark --out <dir>` | T36 | `benchmark.json`: 150 E1b rows, each `{id, fields, truth}` |
| `play_growers.py --api <url> --cohort <id> --replies data/demo/replies.json` | T36 | Sends each grower's scripted replies when the plot asks, through the public API. Safe to run again |
| `label_sites.py --labeller <name>`, `label_sites.py --kappa` | T38 | Blind labelling page on 127.0.0.1:8103, keys 1 to 4, `u` undoes; labels in `evaluation/labels/<name>.json`; Cohen's kappa. Site folder layout is in the script header |
| `record_replay.py --cohort <id> [--export <dir> --api <url>]` | T37 | Sets `cohorts.recorded_at` only if every plot is parked or terminal, no job is live (a future reply deadline does not count) and every chain verifies; `--export` writes the static copy of the API |

## Synthetic names

Use a generator that combines common given names and initials at random and appends "(synthetic)" in the interface. Do not copy names from any register, directory or dataset of real people.
