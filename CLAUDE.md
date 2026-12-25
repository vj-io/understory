# Understory: working agreement for the coding agent

Understory is an evidence desk for the EU Deforestation Regulation. It screens smallholder plots the way a buyer's tool will, gathers evidence for each flagged plot, applies a fixed adjudication policy, and produces a dossier for a human reviewer, or upholds the flag. Full specifications are in `docs/` (architecture, system design, agents, satellite methods, adjudication policy) and the planning package beside this repository.

## Non-negotiables

These are the product. A change that weakens one is wrong even if a test passes.

1. **Models plan and explain; code measures and decides.** No model output becomes a fact, a geometry or a verdict directly.
2. **The one-way valve.** `policy.engine.apply_model_opinion` is the only place a model touches a verdict. Never add another path. Never let a model produce `REBUTTAL_READY` or `FLAG_UPHELD`.
3. **Numbers by reference.** Text shown to a reviewer passes `dossier.claims.check`. Do not relax it; do not add digits to `ALLOWED_LITERALS` to make a test pass.
4. **Only the Supervisor writes plot state**, through `workflow.states.assert_transition`, in the same transaction as the event append.
5. **Flags are sticky.** Use `screened_state(flagged_now, ever_flagged)`.
6. **Never pad coordinate precision.** Fewer than six decimals goes back to the grower.
7. **No fabricated results.** Numbers in the README come from `evaluation/results/*.json` via `run_all`. Never type a metric by hand, never write an example number that could be mistaken for a result, never edit a results file.
8. **Synthetic means labelled.** Generated land records carry the watermark `SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD` in the image and never include a real emblem, seal or signature. Grower names come from the generator, never from a real register.
9. **No compliance claims.** Interface and documents say "evidence is consistent with", "no persistent canopy loss observed", "flag stands". Never "compliant", "deforestation-free" or "verified".

## What already exists and is tested

Do not rewrite these; extend them. Run `pytest -q` before and after every change.

| Module | Status |
|---|---|
| `geo/coords.py`, `geo/units.py`, `geo/validate.py`, `geo/repair.py` | Tested |
| `eudr/geojson.py` | Tested |
| `eo/change.py` | Tested |
| `policy/engine.py` + `policy/adjudication.v1.yaml` | Tested |
| `workflow/states.py` | Tested |
| `dossier/claims.py` | Tested |
| `eval/mutations.py`, `eval/e1_geo.py` | Runs |
| `workflow/`, `agents/`, `llm/`, `dossier/`, `api/`, `worker.py`, `web/` | Tested; keep the health endpoint's response shape |
| `domain/models.py`, `db/schema.sql`, `docs/openapi.yaml`, `agents/prompts/*.md` | Contracts: change them deliberately and update dependants |
| `eo/sources.py` | Tested, and run against the live endpoints (`docs/spikes.md`) |

## How to work

- **One task at a time** from `docs/tasks.csv` (copy of the planning package's task list), in dependency order. State the task id in the commit message.
- **Test first for anything with a rule in it.** Agents are tested with a stubbed model client that returns fixed structures; never call a real model in unit tests.
- **Small commits.** The history is evidence the work was done during the event.
- **When a specification and the code disagree, stop and say so.** Do not silently pick one.
- **When an external fact is needed** (an endpoint, an asset name, a model id), check it against the live source and record what you found in `docs/spikes.md`. Do not guess.
- **Prefer boring code.** Explicit state, typed records, short functions. No new framework without asking.
- **Errors are data.** Tool failures return a typed outcome the Supervisor can route on; do not swallow exceptions and do not let one bad scene or row fail a cohort.

## Conventions

- Python 3.11+, type hints everywhere, `ruff` clean, line length 120.
- Pydantic models are `extra="forbid"`.
- Coordinates are `[lon, lat]` in GeoJSON and `(lat, lon)` only inside `coords.py` return values. Name variables `lon` and `lat`, never `x` and `y`, outside raster code.
- Areas in hectares. Dates ISO 8601. Times UTC in storage.
- Fact ids are lowercase dotted strings (`s2.persistent_loss_ha`).
- Every tool returns an evidence item; every evidence item records tool name, version and input hash.
- Tests live in `tests/` mirroring the module path.

## Commands

```
make install        # editable install with dev tools
make test           # pytest
make lint           # ruff
make up             # docker compose: Postgres, web, worker
make region         # build the region pack (needs network)
make demo           # build the demo cohort
make eval           # run evaluation suites and regenerate evaluation/RESULTS.md
```

## Secrets and money

- Without a key, `scripts/claude_cli_gateway.py` answers model calls through a signed-in Claude Code. Say so wherever a result depends on it.
- A generated sample record counts as evidence only with `DEMO_MODE=true`.
- The model API key lives in `.env`, loaded by the application. Do not print it, log it, or put it in a prompt.
- Do not `export ANTHROPIC_API_KEY` in the shell: the coding agent would then bill that key.
- Before any step that calls a model or downloads data in bulk (cohort runs, evaluation suites), say what it will cost in calls and wait for a yes.

## Ask before

- Deleting or rewriting a tested module.
- Changing the policy file, the transition table, or an agent's output schema.
- Adding a dependency.
- Anything that sends data to a third party other than the configured model API and imagery hosts.
