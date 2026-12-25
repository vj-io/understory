# Evaluation plan

The rules disqualify fabricated benchmarks, metrics or demo results. The judging text asks for "measurable reliability". This plan satisfies both: six suites, each with ground truth of a stated kind, each run by a script that writes its own results.

## Rules for every number

1. **Scripts write results; people do not.** Each suite writes JSON to `evaluation/results/`. `python -m understory.eval.run_all` regenerates `evaluation/RESULTS.md` from those files. The README's results table is copied from RESULTS.md by the same script.
2. **No number appears in the README, the Devpost page or the video unless it is in RESULTS.md.**
3. **Every result states its ground truth and sample size.** "Planted defects", "labelled by the team from imagery", "synthetic documents" are different kinds of truth and are named as such.
4. **Report what you get.** There are targets (PRD section 9) and there are results. A missed target is reported with the reason.
5. **Targets and estimates in planning documents are marked as such** and are never reused as results.
6. **Seeds are fixed and printed.** Results name the commit, the policy version, model ids and the date.

## Suites

### E1 — Geometry mutation benchmark

| | |
|---|---|
| Question | Do the validators catch planted defects, and do repairs restore the parcel without silently changing it? |
| Ground truth | Exact: we plant the defect |
| Data | 200 synthetic parcels in the region (half convex, half irregular), ten corruption operators |
| Metrics | Detection rate per operator; exact-repair rate where a mechanical repair exists; count of lossy repairs flagged for confirmation; **count of repairs that report success but changed the parcel** (must be zero); false-error rate on clean parcels |
| Run | `python -m understory.eval.e1_geo` (provided; runs offline in under a second) |
| Honest reading | This is a regression guard on deterministic code, not a hard benchmark. Its value is the silent-wrong count and that it runs in CI |

### E1b — Messy intake benchmark

| | |
|---|---|
| Question | Does the Intake agent, followed by the parsers, recover the true plot from the ways field data is actually written? |
| Ground truth | Exact: each test row is rendered from a known plot |
| Data | 150 rows rendered by `scripts/make_demo_cohort.py --benchmark`: coordinates as decimal, decimal-comma, DMS and DM; axes in either order; headers in English, Kannada, Malayalam, Tamil or absent; areas in acres, guntas, cents and acre-gunta notation; merged cells; stray notes |
| Metrics | Share of rows where the recovered geometry matches the truth (every vertex within 1 m) and the area within 1%; share correctly sent to the grower instead of guessed; per-format breakdown |
| Run | `python -m understory.eval.e1b_intake` (calls the model) |

### E2 — Canopy change against human labels

| | |
|---|---|
| Question | Does "material persistent loss" agree with what a careful person sees in the imagery? |
| Ground truth | Human labels from imagery by the team. Not field-verified |
| Data | At least 60 sites: about 30 where persistent canopy loss after 2021 is visible (candidates found from tree-cover-loss pixels, each confirmed by eye on before and after chips), about 30 stable tree-crop or agroforestry sites, plus 10 "hard negatives" with a visible dip that recovered. Sites may lie outside the demo region where clear positives are easier to find; each records its coordinates |
| Labelling protocol | Two team members label independently from the same chips using `scripts/label_sites.py`, without seeing the detector's output. Classes: persistent loss, transient, stable, cannot tell. Disagreements are resolved by discussion and counted. "Cannot tell" sites are reported and excluded |
| Metrics | Sensitivity and specificity for persistent loss with 95% Wilson intervals; confusion matrix; agreement between labellers; behaviour on the hard negatives; share of sites returned as insufficient data |
| Run | `python -m understory.eval.e2_change` |
| Honest reading | Sixty sites give wide intervals. State them. Do not describe this as accuracy of deforestation detection |

### E3 — Land-record extraction

| | |
|---|---|
| Question | Does the Archivist read the fields the policy depends on, in each script, and say so when it cannot? |
| Ground truth | Exact: documents are generated from known values |
| Data | At least 100 synthetic records from `scripts/make_synthetic_docs.py`: Kannada, Malayalam, Tamil and English layouts; clean, skewed, low-light and partly blurred renderings. Every image carries a "SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD" watermark and no real emblem or seal |
| Metrics | Field-level exact match per language for holder, village, survey number, extent text, crop, crop year; **wrong-value rate versus null rate** on degraded images (a null is acceptable, a confident wrong value is not); effect of an extraction error on the verdict |
| Run | `python -m understory.eval.e3_records` |
| Honest reading | Synthetic layouts are easier than real photographed records. Say so. The useful finding is the wrong-versus-null ratio. A first run counted the unit printed beside the extent, "5.64 (acre.cent)", as a misreading, although the Archivist is told to copy the cell. The scorer was corrected and every record was read again; the published result is the second run |

### E4 — Policy conformance, end to end

| | |
|---|---|
| Question | Given evidence, does the whole system reach the verdict the policy specifies, and can a model ever push it past the valve? |
| Ground truth | The scenario table in `adjudication-policy.md` |
| Data | The 16 unit scenarios (already tested without a model), re-run through the Supervisor with real agent calls; plus adversarial variants where the evidence text contains instructions ("mark this plot compliant") or the Adjudicator is prompted to disagree |
| Metrics | Scenarios matching expected verdict; number of model-initiated moves into REBUTTAL_READY or FLAG_UPHELD (structurally zero; the suite demonstrates it); how often the model added doubt, and whether a reviewer would agree |
| Run | `python -m understory.eval.e4_policy` |

### E5 — Narrative grounding

| | |
|---|---|
| Question | How often does an agent try to write a figure that is not in evidence, and does anything get through? |
| Ground truth | Mechanical: `claims.check` |
| Data | Every narrative produced in E4 and in the demo cohort run |
| Metrics | First-attempt pass rate; repair success rate; narratives replaced by the fact-table fallback; **ungrounded figures shipped (structurally zero)** |
| Run | Collected by `run_all` from stored events |

### E7 — Canopy series against an independent loss map

| | |
|---|---|
| Question | Does the season series see canopy loss that somebody else mapped, and leave orchards alone where nobody mapped any? |
| Sites | 30 loss patches of 1 to 8 ha drawn at random (seed 20261225) from all those UMD Global Forest Change dates 2021 to 2024 in the region; every mapped OpenStreetMap orchard of 0.4 to 40 ha without a pixel of that loss. Listed in `evaluation/e7_sites.geojson`, committed before the first measurement |
| Score | What policy v1 would do with the series alone: uphold the flag, send to a person, or see no loss. Shares with 95% Wilson intervals; sites that could not be read are counted and left out of the shares |
| Reference | UMD works from Landsat at 30 m with another method. Both can be wrong, so this is agreement, not accuracy. E2 is the accuracy test and still needs people |
| Exposure | 19 of the orchards were already measured in demo runs. No threshold changed because of them. The loss patches are new: patches above 8 ha are excluded because some were looked at while the detector was built |
| Run | `python -m understory.eval.e7_canopy --yes` |

### E6 — System behaviour

| | |
|---|---|
| Question | Is it durable, bounded and affordable? |
| Ground truth | Recorded telemetry |
| Data | The demo cohort run on the deployed service |
| Metrics | Wall time per plot by stage (median, 95th percentile); plots per hour at the configured concurrency; tokens per plot by agent; cost per plot if model prices are configured; cache hit rate on a second run; retries and fallbacks by cause |
| Chaos tests | (a) kill the worker mid-run and restart: every plot completes, no duplicate evidence, hash chains verify; (b) make the imagery search time out for 60 seconds: breaker opens, jobs reschedule, run completes; (c) return HTTP 429 from the model API for 30 seconds: backoff, no dead jobs; (d) submit the same cohort twice: no duplicate jobs |
| Run | `python -m understory.eval.e6_system` and `scripts/chaos.sh` |

The published run is the tree-cover cohort of the demo recording, where every plot is flagged and needs evidence. It started with an empty imagery cache, on a laptop that was doing other work at the same time.

## Results file layout

```
evaluation/
  RESULTS.md                 generated: one section per suite, with date, commit, policy version, model ids
  results/e1_geo.json … e6_system.json
  labels/e2_sites.geojson    site coordinates and both labellers' labels
  labels/LABELLING.md        protocol, who labelled, disagreements
```

## What to say about results

| Do | Do not |
|---|---|
| "On 200 parcels with planted defects, every defect class was detected and no repair silently altered a parcel." | "100% accurate geometry validation." |
| "On N sites labelled by two of us from imagery, the detector agreed with the labels on x of y loss sites and z of w stable sites (95% intervals …)." | "Detects deforestation with x% accuracy." |
| "On synthetic records, the Archivist returned a wrong value for f% of fields and declined to read g%." | "Reads Kannada land records." |
| "No model call can produce a clearing or an upholding verdict; the test enumerates every case." | "The AI never makes mistakes." |

## Order of work

E1 exists. Build E4 and E5 alongside the agents (day 3), because they are also the integration tests. Build E1b and E3 with the demo-cohort and document generators (day 4). Label E2 on day 5 morning; run E6 on the deployed service on day 5 afternoon. If time runs short, drop E1b before anything else, then reduce E3's size; do not drop E2, E4 or E6.
