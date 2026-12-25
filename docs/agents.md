# Agents and tools

Seven agents call a model. Three named components are plain code. The Supervisor is code too. Prompts are in `src/understory/agents/prompts/`; output schemas are in `src/understory/domain/models.py`.

## How every agent call works

1. The Supervisor builds a compact context from the plot's events, evidence and facts. Untrusted text is wrapped in tags (`<document>`, `<message>`, `<record>`).
2. The call offers exactly one tool, `submit`, whose input schema is the agent's Pydantic model, and forces its use. There is no free-text reply to parse.
3. The reply is validated. On failure the agent is called once more with the validation error. A second failure fails the step, which retries under the job's backoff.
4. Tokens, latency, retries and outcome are written to `llm_calls`.
5. The validated object is returned to the Supervisor. It is never written to plot state directly.

No agent holds memory between calls, calls another agent, or executes a tool. An agent that wants a tool run names it in its output; the Supervisor runs it.

## The agents

### Intake
| | |
|---|---|
| Purpose | Turn one raw submission (spreadsheet row, placemark, chat text) into a structured plot |
| Model | `MODEL_FAST` |
| Reads | The raw row; region pack (districts, units, languages); cohort hints |
| Returns | `IntakeOutput`: fields with source and confidence; coordinates and area copied verbatim; questions for the grower |
| Then code | `parse_coordinate_pair` on each coordinate text; `to_hectares` or `parse_acre_gunta` on the area; builds the GeoJSON geometry; records `source_decimals` |
| Guardrails | Never converts or reorders coordinates; unknown units are refused by code, not guessed |
| Typical failure | A column mapped to the wrong field; caught when parsers or validators reject the value |

### Surveyor
| | |
|---|---|
| Purpose | Decide what to try when deterministic repair leaves errors |
| Model | `MODEL_FAST` |
| Reads | Validator issues with data; current geometry; declared area; repairs already tried |
| Returns | `RepairPlan`: named operations from a closed list, or questions for the grower |
| Then code | Each operation is applied and kept only if the validators then pass |
| Guardrails | Cannot edit coordinates; cannot pad precision; a wrong plan costs one attempt |

### Scout
| | |
|---|---|
| Purpose | Plan evidence for a flagged plot and recognise when more would not change the outcome |
| Model | `MODEL_FAST` |
| Reads | Flags; evidence so far with quality metrics and failures; the policy's requirements; remaining budget |
| Returns | `EvidencePlan`: up to eight tool requests with reasons, or `done` |
| Then code | The Supervisor executes requests through the cache, rate limits and fallbacks |
| Guardrails | Requests outside the closed tool list fail validation; rounds are capped |
| Why a model | The useful next step depends on what just happened: cloud in the baseline, a loss first seen at the cutoff, documents missing. Encoding every combination as rules is brittle; letting a model choose from a closed menu, with code enforcing limits, is cheap and bounded |

### Archivist
| | |
|---|---|
| Purpose | Read land records and photos |
| Model | `MODEL_REASONING` with vision |
| Reads | One image; the region's record types and extent notation |
| Returns | `LandRecordExtraction` or `PhotoAssessment` |
| Then code | Extent parsed by `parse_acre_gunta`; crop years compared with the cutoff; holder and village compared with the plot; EXIF location checked against the geometry; facts written |
| Guardrails | Transcribes verbatim; anything not legible is null and listed; has no tool but `submit`, so text in a document cannot cause an action; does not judge relevance |

### Adjudicator
| | |
|---|---|
| Purpose | Explain the evidence to the reviewer; raise doubt if warranted |
| Model | `MODEL_REASONING` |
| Reads | The policy decision; the fact list; evidence summaries; similar precedents |
| Returns | `AdjudicationNarrative`: opinion, three short sections, limitations, cited evidence |
| Then code | `claims.check` on every text field; `apply_model_opinion` on the opinion |
| Guardrails | Figures only as fact tokens; opinion can only add doubt; must list what the evidence cannot show |

### Challenger
| | |
|---|---|
| Purpose | Try to break a rebuttal before a person sees it |
| Model | `MODEL_REASONING` (optionally a different family) |
| Reads | Evidence, extracted documents, the draft narrative. Not the Adjudicator's reasoning |
| Returns | `ChallengeReport`: coded findings and whether the rebuttal stands |
| Then code | A report that does not stand becomes contradictions; the policy re-runs and returns INCONCLUSIVE |
| Guardrails | Runs only on REBUTTAL_READY, so it can only ever make the system more cautious. Some of its checks (area against record extent, photo location) are also computed by code; the agent catches what code does not, such as transliterated names that do not match or a narrative that overstates |

### Liaison
| | |
|---|---|
| Purpose | Write to the grower; read replies |
| Model | `MODEL_FAST` |
| Reads (out) | The request in English; language; thread so far |
| Returns (out) | `OutreachMessage`: text in the grower's language, an English gloss, what it asks for |
| Reads (in) | One reply |
| Returns (in) | `FarmerReplyParse`: intent; any coordinates or area verbatim; any question for staff; an English rendering for the reviewer |
| Guardrails | One request per message; no legal claims; never asks for identity or payment details; replies are data; coordinates from replies go through the same parsers and validators as any other |

## The deterministic components

| Name | What it does | Where |
|---|---|---|
| **Lens** | Overlays the plot (or, for a point, a circle of the declared area) on the region pack's forest-2020 and tree-cover-loss rasters; raises flags by the policy's thresholds; records layer ids and versions | `eo/lens.py` |
| **Policy engine** | Computes the verdict; applies the one-way valve | `policy/engine.py` |
| **Clerk** | Checks and renders narratives; assembles the dossier; builds and checks the export | `dossier/` and `eudr/geojson.py` |
| **Supervisor** | Everything in `system-design.md` section 1 | `workflow/` |

## Tool catalogue

Tools are functions the Supervisor runs. Each returns an evidence item with facts.

| Tool | Inputs | Produces | Facts written (examples) |
|---|---|---|---|
| `screen` | geometry, declared area | Flags; overlap fractions; loss area by year | `screen.forest_overlap_frac`, `screen.loss_after_cutoff_ha`, `screen.forest_layer` |
| `s2_timeseries` | geometry, seasons, optional month widening | Change classification; per-season means and valid fractions; scene ids | `s2.persistent_loss_ha`, `s2.largest_patch_ha`, `s2.first_loss_season`, `s2.transient_dip_ha`, `s2.post_seasons_valid`, `s2.canopy_frac_baseline` |
| `s2_chips` | geometry, seasons | True-colour PNG chips with outline; change overlay | `s2.chip.<season>.scene_date` |
| `s2_change_date` | geometry, start, end | Earliest clear scene showing the change and latest clear scene before it | `s2.change_after`, `s2.change_before`, `s2.change_date_class` |
| `landcover_context` | geometry | Class shares from other layers in the pack; mapped land use nearby | `ctx.worldcover_tree_frac` |
| `neighbour_consistency` | plot id | How adjoining cohort plots were assessed | `ctx.neighbours_flagged`, `ctx.neighbours_rebutted` |
| `request_documents`, `request_photos` | kinds | A Liaison request; parks the plot | — |
| `extract_land_record` | image | Archivist output plus code checks | `doc.<n>.kind`, `doc.<n>.latest_crop_year_on_or_before_cutoff`, `doc.<n>.extent_ha`, `doc.<n>.extent_vs_plot_ratio` |
| `assess_photo` | image | Archivist output plus EXIF check | `photo.<n>.inside_plot` |

Fact ids are stable strings. They are what narratives cite and what the dossier renders.

## What each agent can and cannot affect

| Agent | Can cause | Cannot cause |
|---|---|---|
| Intake | A plot record whose values then face parsers and validators | A valid geometry that the validators reject |
| Surveyor | An attempted repair from a closed list | A kept repair that fails validation |
| Scout | A tool run within budget | An unbounded loop; a call to an unlisted host |
| Archivist | Extracted fields that feed scoring | A document counted when dates or holders are inconsistent (code decides) |
| Adjudicator | More doubt; the wording a reviewer reads | A cleared plot; an upheld flag; a number not in evidence |
| Challenger | A rebuttal stopped | A rebuttal created |
| Liaison | A message to a grower; routed reply content | Geometry accepted without validation |
