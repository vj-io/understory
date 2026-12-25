# Scripts to build

None of these exist yet. Each has a contract here and a task in `docs/tasks.csv`.

| Script | Task | Contract |
|---|---|---|
| `build_region_pack.py --region <id>` | T12 | Reads `regions/<id>/region.yaml`. Downloads each source tile once, clips to `bbox`, writes compressed GeoTIFFs to `regions/<id>/rasters/` (git-ignored) and `MANIFEST.json` (committed) with source URL, version, date, size and sha256. Idempotent. Refuses to continue if a checksum changes without `--refresh` |
| `make_synthetic_docs.py --n <N> --out <dir>` | T31 | Renders land-record images from generated values in four layouts (Kannada, Malayalam, Tamil, English) with optional skew, blur and low light. **Every image carries the watermark "SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD" drawn into the pixels.** No emblem, seal, signature or real office name. Writes `<id>.png` and `<id>.truth.json` |
| `make_demo_cohort.py --region <id> --plots <geojson> --out <dir>` | T36 | Takes candidate plot polygons with no personal data. Assigns synthetic grower names and member numbers; renders a planted subset as messy rows using the operators in `eval/mutations.py` plus text-format variations; attaches synthetic records to a subset; marks control plots. Writes `cohort.csv`, `truth.json` and `COMPOSITION.md` stating what is real and what is synthetic. `--benchmark` writes the E1b test rows instead |
| `label_sites.py` | T38 | Small local web page showing before and after chips for each E2 site, with four buttons (persistent loss, transient, stable, cannot tell). One labeller at a time; saves to `evaluation/labels/`. Never shows the detector's output |
| `record_replay.py --cohort <id>` | T37 | Marks a finished cohort as the demo recording and stores its recording date for the banner |
| `chaos.sh` | T40 | Runs the four chaos tests in the evaluation plan against a local stack and writes outcomes to `evaluation/results/e6_chaos.json` |
| `adaption_dataset.py` | T46 (optional) | See the planning package's sponsor-integration document. Always calls with `estimate=True` first and prints the estimate before any run |

## Synthetic names

Use a generator that combines common given names and initials at random and appends "(synthetic)" in the interface. Do not copy names from any register, directory or dataset of real people.
