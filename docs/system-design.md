# System design

How the system behaves under load, failure and misuse. Read `architecture.md` first.

## 1. Orchestration

### The Supervisor

One loop per worker slot:

1. **Claim** the next job with `SELECT … FOR UPDATE SKIP LOCKED` (query in `schema.sql`). A job is (plot, step).
2. **Load** the plot row with `FOR UPDATE`. Check the step is valid for the plot's current state; if not, mark the job done and move on (a duplicate or stale job is harmless).
3. **Run the step.** Steps call agents and tools but never write plot state themselves; they return a result object.
4. **Commit in one transaction:** append events, upsert evidence and facts, call `assert_transition`, update the plot's state, enqueue the next job, mark this job done.
5. On failure, record the error and reschedule or dead-letter (section 3).

Because state, events and the next job are written together, a crash at any point leaves the plot either before the step (the job is reclaimed) or after it (the next job exists). There is no in-between.

### Steps

| Step | From state | Runs | To state |
|---|---|---|---|
| intake | RECEIVED | Intake agent; coordinate and unit parsers | NORMALIZED or AWAITING_FARMER |
| geo | NORMALIZED, GEO_INVALID | Validators; `auto_repair`; Surveyor if errors remain; cohort overlap check | GEO_VALID, GEO_INVALID (one retry with the Surveyor's plan) or AWAITING_FARMER |
| screen | GEO_VALID | Lens | SCREENED_CLEAR or SCREENED_FLAGGED |
| evidence | SCREENED_FLAGGED, or re-entry | Scout plan; Supervisor executes tool requests; Archivist for documents | EVIDENCE_READY |
| adjudicate | EVIDENCE_READY | Policy engine; then by verdict (below) | ADJUDICATED, then routed |
| outreach | AWAITING_FARMER (entry) | Liaison outbound; schedules the reply timeout | stays parked |
| reply | AWAITING_FARMER (message arrives) | Liaison inbound; routes content | RECEIVED, EVIDENCE_READY or stays |
| package | SCREENED_CLEAR, APPROVED | Clerk: dossier, export check | PACKAGED |

### Routing after the policy engine

| Verdict | Next |
|---|---|
| NEEDS_EVIDENCE | If the Scout has an untried automated request and rounds remain: evidence. Otherwise Liaison asks the grower: AWAITING_FARMER |
| INCONCLUSIVE with an automated action (widen window, localize date) and rounds remaining | evidence |
| INCONCLUSIVE otherwise | Adjudicator narrative, then IN_REVIEW |
| REBUTTAL_READY | Adjudicator narrative and opinion; valve applied; if still REBUTTAL_READY, Challenger; if the challenge does not stand, findings become contradictions and the policy re-runs (it will return INCONCLUSIVE); then IN_REVIEW |
| FLAG_UPHELD | Adjudicator narrative; IN_REVIEW |

### Model routing

| Agent | Model setting | Reason |
|---|---|---|
| Intake, Surveyor, Scout, Liaison | `MODEL_FAST` | High volume, short structured tasks |
| Archivist, Adjudicator, Challenger | `MODEL_REASONING` | Vision on dense documents; careful reading of evidence |

The Challenger runs with a different system prompt and without the Adjudicator's reasoning in context. If a second provider key is configured, `MODEL_CHALLENGER` can point at a different model family so the two do not share blind spots; this is optional.

### Bounds on autonomy

| Bound | Default | Effect when reached |
|---|---|---|
| Evidence rounds per plot | 3 | Plot goes to review marked "evidence budget exhausted" |
| Tool requests per plan | 8 (schema limit) | Plan rejected at validation |
| Tokens per plot | 120,000 | Plot goes to review marked "token budget exhausted" |
| Schema repair attempts per agent call | 1 | Step fails; job retries with backoff |
| Job attempts | 4 | Job dead-lettered; plot FAILED; visible in the interface with the last error |
| Waits for an outside source that is down | 30, from 15 s up to 10 min apart (about 3 hours) | As above. A wait does not count as an attempt. After three waits an evidence round goes on without pictures |
| Grower reply wait | 72 hours | Plot goes to review as unanswered |

Every loop in the system has one of these exits. Nothing waits forever and nothing spends without limit.

## 2. State and memory

| Kind | Where | Used for |
|---|---|---|
| Plot state | `plots.state`, guarded by the transition table | Routing |
| Working memory of a plot | Its events, evidence and facts | Each agent call is given a compact view built from these; agents hold no state between calls |
| Geometry history | `plot_revisions` | Sticky flags; showing what changed and why |
| Cohort memory | Aggregates over the cohort's plots (for example, "most plots in this upload had axes swapped") | Given to Intake and Surveyor as hints |
| Precedent memory | `precedents`: reviewer decisions with the features of the case | Retrieved by feature similarity (same flags, same rule, nearest change metrics) and shown to the Adjudicator and the reviewer |
| Region knowledge | `regions/<id>/region.yaml` | Dry-season months, land units, record types, layers |

Precedents influence explanation and the reviewer's view. They do not change the policy engine's output; changing the policy is a new version file.

## 3. Failure handling

### Retries

- Transient failures (timeouts, HTTP 429 and 5xx, connection resets) retry with exponential backoff and full jitter: base 2 s, factor 2, cap 60 s, within the job's attempt limit. A `Retry-After` header is honoured.
- A job that fails is rescheduled by setting `run_after`; the worker slot is released immediately so one slow dependency does not hold the pool.
- Jobs stuck in `running` longer than a visibility timeout (default 10 minutes) are reclaimed by a sweeper.

### Rate limits and concurrency

- Separate semaphores for model calls (`LLM_MAX_CONCURRENCY`) and imagery requests (`STAC_MAX_CONCURRENCY`).
- A circuit breaker per external dependency: after five consecutive failures it opens for 60 seconds; jobs needing it are rescheduled instead of failing; the health endpoint reports `degraded`.

### Failure-mode table

| Failure | Detection | Response | What the user sees |
|---|---|---|---|
| Model returns invalid structure | Pydantic validation | One repair call with the error; then step failure and retry | "Schema repair" count in metrics |
| Model writes a bare number or unknown fact | `claims.check` | One repair call listing the offending strings; then the narrative is replaced by a plain fact table and the plot goes to review marked "narrative unavailable" | Marked in the dossier |
| Model API rate limited | HTTP 429 | Backoff, honour `Retry-After`, breaker | "Retrying in N s" in the log |
| Model API down | Breaker open | Deterministic steps continue; agent steps wait; replay unaffected | Health shows degraded |
| Imagery search times out | Timeout | Retry; then mark the season missing | Hollow marker for that season |
| One scene fails to read | Exception per scene | Skip it; use remaining scenes | Scene ids listed in evidence show what was used |
| Too few clear observations | `min_valid_frac` | Scout widens the month window once; then rule R-DATA | INCONCLUSIVE with the reason |
| Screening raster missing | Startup check | Fall back to the pack's secondary layer and record which layer raised the flag; refuse to start if neither exists | Layer id shown on every flag |
| Worker killed mid-step | Sweeper | Job reclaimed; cached evidence reused | Nothing lost; visible as a retry |
| Duplicate job or double delivery | Unique index on live (plot, step); state check | Second job is a no-op | — |
| Grower never replies | Timeout job | Review as unanswered | "With grower" then "Review" |
| Upload malformed | Parser errors per row | Bad rows become plots in AWAITING_FARMER with the reason; good rows proceed | Row-level messages |
| Database unavailable | Health check | Web returns 503; workers pause and retry | Error page with status |

### Idempotency and caching

- Every tool call is keyed by `sha256(plot_id, tool, version, canonical_json(args))`. A hit returns the stored evidence without calling out.
- Agent calls are not cached (their inputs change as evidence accumulates), but their effects are idempotent because results are only applied through the transaction in section 1.
- Evidence records the tool version and the identifiers of every scene and layer used, so a result can be reproduced or invalidated when a method changes.

## 4. Audit trail and replay

- `events` rows are append-only. Each stores `prev_hash` and `hash = sha256(prev_hash + canonical_json(row))`. The API re-computes the chain when a plot is read and reports `chain_verified`.
- Each `EVIDENCE_ADDED` event carries the hash of the evidence item it stored, and `chain_verified` also requires every stored item to match its hash. Facts, the verdict and the narrative are derived from that evidence and are not hashed themselves.
- The dossier prints the final hash. Anyone holding the event export can check that the log is complete and unchanged, and that the evidence is what the log recorded. The hashes are not signed: someone with write access to the whole database could rebuild the chain, so a deployment that must rule that out publishes the final hashes elsewhere.
- **Replay** streams a cohort's stored events through the same SSE endpoint with inter-event gaps divided by a speed factor. Nothing is simulated: it is the recording of a real run, and the banner gives the recording date. `scripts/record_replay.py` marks a finished cohort as the demo recording.

## 5. Latency and throughput

- The landing page makes no model or imagery call. First paint depends on static assets and one cohort query.
- A live run streams its first event as soon as intake starts; each step emits a start and finish event so the board never looks idle.
- Per-plot work is independent. Throughput is `WORKER_CONCURRENCY` bounded by the two semaphores. The imagery step dominates wall time on a cold cache; evidence caching makes re-runs fast.
- Screening is a local raster read per plot.
- Design budgets (to be replaced by measurements from suite E6): a clear plot uses one fast-model call; a flagged plot uses roughly five to twelve model calls across agents, depending on whether documents and outreach are involved.

## 6. Security

| Threat | Control |
|---|---|
| Instructions hidden in a document, spreadsheet cell or grower message | Agents that read untrusted content (Intake, Archivist, Liaison inbound) have exactly one tool, `submit`, whose input is a fixed schema. They cannot fetch, send or change state. Content is wrapped in tags and the shared prompt states it is data. Extracted values are cross-checked by code (parsers, validators, consistency checks) before use |
| A model talked into clearing a plot | Structurally impossible: section 3 of `architecture.md` |
| Abuse of the public demo for cost or scraping | Replay by default; per-visitor (one IPv6 /64 counts as one) and daily caps on live runs, messages, stored files and live streams; upload size and row caps; no arbitrary URLs are ever fetched (imagery hosts are fixed in configuration) |
| Server-side request forgery | The service fetches only from an allowlist of imagery hosts defined in the region pack; no user-supplied URL is dereferenced |
| Malicious uploads | Size limit; type sniffing; values, elements and text counted before they are built in memory; one file read or decoded at a time; spreadsheets parsed as data only (no formula evaluation); images re-encoded before storage; archives refused; boundaries that cross themselves many times or span a region go back to the grower unscreened |
| Secret leakage | Keys only in environment variables; never placed in prompts or logs; `.env` ignored by git; a secret scan of the tracked files in continuous integration |
| Unauthorised approvals | Review endpoints require `X-Reviewer-Token` outside demo mode; every review records the reviewer and justification. Production would use proper accounts and roles |
| Tampering with history | Hash-chained events; no update or delete paths in the application for `events` |
| Polygon shopping (resubmitting a shifted boundary until it passes) | Flags are sticky; geometry history is kept; GEOMETRY_CHANGED_AFTER_FLAG forces review |

## 7. Privacy

The demo holds no personal data: grower names and documents are generated and labelled. For real use:

- **Collect the minimum.** Name, member number, village, plot geometry and the documents the grower chooses to send.
- **Consent and purpose.** Growers are told what is collected, why, and who receives it, in their language, before the first request. India's Digital Personal Data Protection Act and the EU's data-protection rules both apply to this kind of processing; take advice before a pilot.
- **Limit what leaves.** The dossier for a buyer can redact holder names on record images; the Information System export carries only what its format requires.
- **Retention.** Evidence is kept for the period the regulation requires operators to keep due-diligence records, then deleted; document images can be deleted earlier once extracted and reviewed.
- **Model provider.** Document images are sent to the model API for extraction. Use a provider configuration that does not retain or train on inputs, and say so in the consent text.

## 8. Observability

- `llm_calls` and `tool_calls` record every call: agent or tool, model, tokens, latency, retries, outcome, cache hit, data source.
- `/api/metrics` aggregates them; the Metrics view and suite E6 read the same endpoint.
- Structured JSON logs with plot id and job id on every line.
- `/api/healthz` reports database reachability, queue depth, age of the oldest queued job, breaker state, region and policy version.

## 9. What would change for production

| Now | Later |
|---|---|
| One worker process | Horizontal workers; the queue design already allows it |
| Postgres for blobs | Object storage behind the same interface |
| Shared reviewer token | Accounts, roles, single sign-on |
| Simulated message channel | WhatsApp Business API with templates approved per language |
| One region pack | A pack per landscape, built by the same script |
| Rule thresholds set by judgment | Calibrated on reviewed cases with a practitioner; versioned |
| Optical imagery only | Radar and higher-resolution imagery for ambiguous plots |
