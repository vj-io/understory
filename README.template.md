<!--
README template. Replace every {{placeholder}}. Results are inserted by
`python -m understory.eval.run_all --write-readme`; never type them.
Delete this comment before publishing.
-->

# Understory

**Evidence for the farms satellites mistake for forest.**

Other tools raise the deforestation flag on a shade-grown farm. Understory answers it, and upholds it when the evidence says so.

**Live demo** {{url}} · **Video** {{url}} · Built for the Zyrelyx Global AI Hackathon, December 2026

{{screenshot: cohort view}}

## The problem

From 30 December 2026 the EU Deforestation Regulation requires that coffee, cocoa, rubber and four other commodities sold in the EU come from mapped plots that were not forest after 31 December 2020. Buyers check each plot against satellite forest maps.

Coffee in India is grown under the shade of tall trees. From orbit that looks like forest. The EU's own research centre has reported high errors for coffee and cocoa in its 2020 forest map, and the map is explicitly not legally binding; but screening software raises a flag all the same, and the grower is left to prove a negative. India has 300,000 to 400,000 coffee growers, about 99% of them small growers. Sources: [docs/problem.md](docs/problem.md).

## What Understory does

1. **Pre-flight.** Normalises messy plot submissions, validates and repairs geometry, and returns to the grower what it cannot safely fix.
2. **Screens** every plot against the forest and tree-cover-loss layers a buyer's tool uses.
3. **Gathers evidence** for each flagged plot: eight dry seasons of Sentinel-2 imagery, land records read in Kannada, Malayalam, Tamil or English, and a conversation with the grower in their language.
4. **Decides by rule.** A versioned policy gives one of four verdicts. A second agent attacks every rebuttal. A person reviews and signs.
5. **Refuses** when imagery shows persistent canopy loss after the cutoff. No document outweighs that.

## Three guarantees, held by the code path

| Guarantee | Enforced in | Tested by |
|---|---|---|
| A model can add doubt but can never produce a clearing or an upholding verdict | `policy/engine.py` `apply_model_opinion` | `test_model_can_only_add_doubt` |
| Agents cannot write a number; they cite a measured fact | `dossier/claims.py` | `test_bare_numbers_and_unknown_facts_are_rejected` |
| A flagged plot cannot be exported without human approval, even after resubmission | `workflow/states.py` | `test_every_route_from_flagged_to_packaged_passes_review_and_approval`, `test_flags_are_sticky_across_resubmission` |

## Architecture

![Components](docs/diagrams/02-components.svg)

Models plan and explain; code measures and decides. Details: [architecture](docs/architecture.md) · [system design](docs/system-design.md) · [agents](docs/agents.md) · [satellite methods](docs/eo-pipeline.md) · [adjudication policy](docs/adjudication-policy.md).

**Integrations.** Sentinel-2 L2A through the Earth Search STAC API; JRC Global Forest Cover 2020; UMD Global Forest Change; ESA WorldCover; {{model provider and model ids}}.

**Failure handling.** Backoff with jitter and `Retry-After`; a circuit breaker per dependency; tool results cached by input hash; state, events and next job committed together so a killed worker resumes; bounded evidence rounds and token budgets, each exiting to a person. Table: [system design §3](docs/system-design.md).

## Results

<!-- RESULTS:BEGIN (generated) -->
{{generated table: suite, ground truth, sample size, result, date, commit}}
<!-- RESULTS:END -->

How each number was produced and what its ground truth is: [evaluation/RESULTS.md](evaluation/RESULTS.md) and [docs/evaluation-plan.md](docs/evaluation-plan.md).

## Run it

```
cp .env.example .env        # add a model API key
docker compose up --build   # Postgres, web, worker
make region                 # once: download and clip the screening layers
make demo                   # build the demo cohort
open http://localhost:8080
```

## Test it

```
make install
make test                   # unit tests, no network, no model calls
make eval                   # evaluation suites (some call the model and the imagery source)
```

## What is synthetic

Grower identities and land records in the demo are generated and watermarked. Plot boundaries lie over real land and carry no personal data. Satellite imagery and screening layers are real. The landing view is a replay of a real run recorded on {{date}}.

## Limits

- Understory assembles evidence. It does not determine legal compliance, and nothing here is legal advice.
- Satellite canopy continuity cannot show what grows under the canopy or when it was planted; documents carry that claim.
- The change detector is a simple seasonal NDVI method, checked against labels we made from imagery, not against field visits.
- Land-record extraction was measured on synthetic layouts, which are easier than real photographs.
- Policy thresholds are starting points and have not been calibrated with practitioners.
- Existing EUDR tools and how this differs: [docs/prior-art.md](docs/prior-art.md).

## Credits and disclosures

Libraries, datasets and models: [CREDITS.md](CREDITS.md). Contains modified Copernicus Sentinel data. {{OpenStreetMap attribution if used.}} An AI coding assistant was used to plan and write this project. All code, prompts and assets were created between 1 and 31 December 2026.

## Licence

{{MIT or Apache-2.0}}
