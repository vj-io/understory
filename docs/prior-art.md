# Prior art and novelty

What a search on 25 December 2026 found, including the parts that count against us. Source ids refer to [sources.md](sources.md).

## The category is occupied

"An AI agent for EUDR compliance" is not new. Tools found on 25 December 2026:

| Tool | What it does | Source |
|---|---|---|
| EUDRAgent | Open-source "autonomous compliance" engine: validates and auto-repairs polygons (coordinate reversals, self-intersections, the four-hectare rule), runs a Sentinel-2 canopy-loss check, generates due diligence statements, exposes tools over MCP | P1 |
| Cloverance "Laura" | An agent on WhatsApp that collects plot points from producers by text and voice note, runs satellite checks, assembles a legality file and drafts a due diligence statement | P2 |
| Nestack EUDR agent | Assembles a consignment's origin pack, applies polygon and six-decimal checks, keeps submission and the deforestation-free decision with a human | P3 |
| TraceX, TRST01 and similar platforms | Field capture apps, automatic cross-reference of polygons against JRC and GLAD layers, plot-level risk scores, multilingual interfaces | P4, I3 |
| Coffee Board of India | EUDR module in the India Coffee App for uploading coordinates and documents | I4 |
| Solidaridad Farm2Forest Link | A methodology in development to distinguish agroforestry farmland from forest | F4 |

So four things Understory does are table stakes, and the submission must not present them as inventions: collecting and validating coordinates, repairing geometry, checking plots against forest layers, and exporting the Information System's GeoJSON.

## The gap

Every tool above that touches satellite data uses it to **raise** a flag. The published descriptions stop there: a risk score, a "review before the DDS workflow", an alert.

The documented, current problem is what happens next. The EU's reference map has high errors for coffee and cocoa by its authors' own account [F1]; agroforestry is mapped as forest two times in three in one study [F2]; and the press in the largest affected smallholder coffee origin is reporting, this quarter, that growers are being left to prove their trees are not forest [I1, I2]. Vendors' advice is to gather land records and registrations per polygon by hand [F6].

Nothing found does that assembly as a system. Solidaridad's project is the nearest in intent, and it is a mapping methodology: it tries to make the map better. Understory takes the map as given and works on the response.

## What is new in Understory

1. **The unit of work is the flagged plot, and the output is a rebuttal file or a refusal.** The system pre-screens a cohort the way a buyer's tool will, then, for each flag, plans and gathers evidence from independent channels (multi-year imagery, land records in local scripts, registration, field photos, neighbouring plots), and produces a dossier a reviewer can sign. Where the evidence shows persistent canopy loss after the cutoff, it upholds the flag and says why.

2. **A one-way valve between model and verdict.** The verdict is computed by a versioned rule table over measured evidence. A model may move a verdict only toward doubt, never toward either conclusion about the land. This is stronger than a verifier that checks a model's output: here the model has no path to the outcome at all. The property is enforced in code and tested exhaustively (`tests/test_policy_and_workflow.py`).

3. **Numbers by reference.** Agents cannot write a figure into a dossier. They cite fact identifiers, and the renderer substitutes values from the evidence store; a narrative with a bare digit is rejected. A hallucinated measurement cannot ship, by construction.

4. **Sticky flags.** A plot that was ever flagged stays on the reviewed route even if a corrected boundary later screens clear, and the change is itself recorded as a flag. This closes the obvious abuse of any rebuttal tool: resubmitting a shifted polygon until it passes.

5. **The cutoff is treated as a date, not a year.** A change first visible in the first season after the cutoff may have happened before it. The policy sends those plots to date localization on individual scenes instead of guessing either way.

6. **Mutation-tested inputs.** Field data defects are planted deliberately (swapped axes, unclosed rings, crossed boundaries, inflated areas) so detection and repair rates are measured against known truth, including the rate of repairs that claim success but changed the parcel.

Items 2 to 4 are architectural ideas that would transfer to any agent system making consequential determinations. That is the answer to "differences from existing tools" in the judging criteria.

## What is not new, stated plainly

- Sentinel-2 NDVI change detection is standard remote sensing. Ours is deliberately simple and its limits are documented in [eo-pipeline.md](eo-pipeline.md).
- Vision models reading documents in Indic scripts is not new; our contribution is measuring field-level accuracy on a labelled synthetic set and wiring the result into a policy that discounts what it cannot verify.
- Multi-agent orchestration with a human approval step is common.

## Limits of this claim

- A commercial platform may already build rebuttal files and not say so. The claim is "we found no tool that does this", with the date of the search.
- How often a map flags Kodagu's coffee depends on the map. The counts for 51 mapped orchards are in [spikes.md](spikes.md) and name the version of each map. The desk therefore shows the result for two maps.
