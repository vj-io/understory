# Architecture

## 1. The shape of the system

![System context](diagrams/01-system-context.svg)

Understory is one service with two processes and one database.

- The **web process** serves the client, accepts uploads and reviews, and streams events.
- The **worker process** runs the Supervisor, which advances each plot through a state machine by calling agents (model calls with validated outputs) and deterministic code (geometry, screening, satellite analysis, policy, dossier).
- **Postgres** holds everything: plots, the job queue, the append-only event log, evidence, facts, messages and call telemetry.

![Components](diagrams/02-components.svg)

## 2. The idea the architecture serves

**Models plan and explain. Code measures and decides.**

| Question | Answered by |
|---|---|
| What does this messy row mean? | Intake agent |
| Which repair should be tried? | Surveyor agent; code verifies each attempt |
| Is the geometry valid? | Validators |
| Would a buyer flag this plot? | Lens: raster overlay |
| What evidence is worth gathering next? | Scout agent; Supervisor enforces budgets |
| How much canopy was lost, and did it recover? | Sentinel-2 change analysis |
| What does this land record say? | Archivist agent; nulls for anything illegible |
| What is the verdict? | Policy engine, from a versioned file |
| How should the evidence be explained, and is there cause for doubt? | Adjudicator agent |
| Is the rebuttal wrong? | Challenger agent |
| What goes in the dossier? | Clerk: renders facts by reference, rejects bare numbers |
| Is it approved? | A person |

A model output never becomes a fact, a geometry or a verdict directly. It becomes a plan the Supervisor executes, a transcription the policy discounts when inconsistent, or text that is checked before it is shown.

## 3. Three guarantees held by structure

These are properties of the code path, not instructions in a prompt. Each has a test.

1. **One-way valve.** `policy.engine.apply_model_opinion` is the only function that lets a model's opinion touch a verdict, and it permits only moves toward doubt: REBUTTAL_READY to NEEDS_EVIDENCE or INCONCLUSIVE, NEEDS_EVIDENCE to INCONCLUSIVE. No model output can produce REBUTTAL_READY or FLAG_UPHELD. Tested over every start and opinion pair.
2. **Numbers by reference.** `dossier.claims.render` accepts narratives in which every figure is a `[[f:fact_id]]` token resolved from the evidence store. Bare digits or unknown ids raise an error and the agent gets one repair attempt.
3. **No route around review.** In the transition table, every path from SCREENED_FLAGGED to PACKAGED passes IN_REVIEW and APPROVED, and re-intake cannot shed a flag because `screened_state` keeps any plot that was ever flagged on the flagged route. Tested by enumerating routes.

## 4. Decisions

| # | Decision | Chosen | Why | Rejected |
|---|---|---|---|---|
| 1 | Orchestration | An explicit state machine and a Postgres job queue (`FOR UPDATE SKIP LOCKED`) | A plot's life is a small fixed graph; the table is the documentation; one fewer system to deploy; durable by construction | An agent-graph framework: adds a dependency and hides the transitions we most want judges to read. A workflow server: right for production scale, too heavy for six days |
| 2 | Agent style | Single-purpose agents with one forced tool call each (`submit`) validated by Pydantic | Predictable cost and latency; a validation error is a clear retry signal; no open-ended loops inside an agent | Free-running tool loops per agent: harder to bound and to replay |
| 3 | Who runs tools | The Supervisor executes tool requests from the Scout's plan | Budgets, caching, rate limits and fallbacks live in one place; a plan is replayable | Agents calling tools directly |
| 4 | Verdicts | Rule table in a versioned YAML file | Reviewable by a domain expert; testable; changes are diffs | Model-decided verdicts, with or without a checker |
| 5 | Geometry storage | GeoJSON in jsonb; shapely in the worker | No extension to install on a managed database; plots are tiny | PostGIS |
| 6 | Screening rasters | Clipped once per region into a pack read from local disk | A judge's click never waits on a third-party server; versions are pinned | Live WMS or tile calls at run time |
| 7 | Satellite time series | Sentinel-2 L2A cloud-optimized GeoTIFFs through a public STAC API, read by range request, cached as evidence | Free, global since December 2018, no account; only a few kilobytes per plot per scene | A hosted analysis platform: needs credentials and quotas |
| 8 | Live updates | Server-sent events fed from the event table | The event log already exists; SSE reconnects with `Last-Event-ID`; replay is the same stream read from history | WebSockets |
| 9 | Deployment | One container image, two processes, managed Postgres | One build, one set of environment variables, one URL to test | Separate front-end hosting: more moving parts for no gain here |
| 10 | Model provider | One provider behind a thin client, model ids from configuration | Vision, tool use and multilingual output from one SDK; swapping is a config change | A routing library: another dependency to debug |
| 11 | Demo default | Replay of a recorded real run; live run capped | Reliable under asynchronous judging; no model spend per visitor; honest because it is labelled and reproducible | Live-only: one outage during judging week loses the demo |
| 12 | Synthetic data | Grower identities and documents synthetic and watermarked; imagery and terrain real | No personal data; no document that could pass for a government record | Scraping public land-record portals: personal data, and no consent |

## 5. Technology

| Layer | Choice |
|---|---|
| Language | Python 3.11+ (service), TypeScript (client) |
| API | FastAPI, Pydantic v2, SSE |
| Data | PostgreSQL 15+, SQLAlchemy 2 with psycopg 3 |
| Geometry | shapely 2, pyproj |
| Raster | rasterio, numpy, pystac-client |
| Models | Provider SDK with forced tool use for structured output; ids in `MODEL_REASONING` and `MODEL_FAST` |
| Client | React, Vite, Tailwind, MapLibre GL, a small chart library |
| Tests | pytest; ruff |
| Packaging | Docker; `docker compose` for local |

## 6. Repository layout

```
understory/
  CLAUDE.md                     working agreement for the coding agent
  README.md                     the page a judge reads
  policy/adjudication.v1.yaml   the verdict rules
  regions/kodagu/region.yaml    region pack definition (+ rasters/, built by script)
  src/understory/
    domain/models.py            records and every agent's output schema        [provided]
    geo/                        coords, units, validate, repair                [provided, tested]
    eudr/geojson.py             Information System export                      [provided, tested]
    eo/change.py                per-pixel change classification                [provided, tested]
    eo/sources.py               Sentinel-2 stack reader                        [provided, untested: spike S2]
    eo/lens.py, chips.py        screening; image chips                         [to build]
    policy/engine.py            verdict rules and the one-way valve            [provided, tested]
    workflow/states.py          transition table                               [provided, tested]
    workflow/supervisor.py, jobs.py                                            [to build]
    agents/prompts/*.md         system prompts                                 [provided]
    agents/*.py                 agent runners                                  [to build]
    dossier/claims.py           numbers by reference                           [provided, tested]
    dossier/clerk.py            dossier and export assembly                    [to build]
    llm/client.py               provider client, retries, telemetry            [to build]
    api/main.py                 health endpoint + static client                [provided, tested]
    api/ (routes, SSE)                                                         [to build]
    db/schema.sql               tables                                         [provided]
    eval/mutations.py, e1_geo.py                                               [provided, runs]
    eval/e2..e6, run_all.py                                                    [to build]
    worker.py                   placeholder loop so the stack starts           [provided; Supervisor to build]
  web/                          placeholder page so the image builds           [provided; client to build]
  scripts/                      region pack, demo cohort, synthetic records, replay
  tests/                        69 tests for the provided core
  docs/openapi.yaml             API contract                                   [provided, validated]
  evaluation/RESULTS.md         generated, never hand-edited
```

## 7. Deployment

![Deployment](diagrams/07-deployment.svg)

Replay needs only the web process and the database, so the public page stays up even if the model API or the imagery source is unavailable. Details in `05-delivery/deployment.md`.

## 8. Data model

![Data model](diagrams/06-data-model.svg)

Full definitions: `src/understory/db/schema.sql` and `src/understory/domain/models.py`. Three tables carry the design:

- **events**: append-only and hash-chained per plot. It is the audit trail, the source of the live stream, and the recording that replay plays back.
- **evidence** with a unique key on (plot, tool, input hash): the same question is never computed twice, which makes every step idempotent and resumable.
- **facts**: the only place a figure in a dossier can come from.
