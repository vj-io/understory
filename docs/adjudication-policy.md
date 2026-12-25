# Adjudication policy

The verdict on a flagged plot is computed by `policy/engine.py` from `policy/adjudication.v1.yaml`. This document explains the rules in words. Where the two differ, the code and YAML are right and this document needs fixing.

![Policy decision flow](diagrams/05-policy-decision.svg)

## The four verdicts

| Verdict | Meaning | What happens |
|---|---|---|
| **REBUTTAL_READY** | No persistent canopy loss after the cutoff was observed, and documents dated on or before the cutoff show the land in agricultural use, with nothing contradicting them | Challenger, then a reviewer. If approved, the plot is packaged with its dossier |
| **NEEDS_EVIDENCE** | No persistent loss observed, but the documentary evidence is below the threshold | The grower is asked for records |
| **INCONCLUSIVE** | The evidence cannot support either conclusion: too little clear imagery, a change dated across the cutoff, or a contradiction | More evidence if an automated step remains; otherwise a reviewer |
| **FLAG_UPHELD** | Material persistent canopy loss after the cutoff was observed | A reviewer. The system will not package the plot without a written override |

None of these is a statement about legal compliance.

## The rules, in order

| Rule | Condition | Verdict | Next action |
|---|---|---|---|
| R-DATA | Baseline not valid, or fewer than two valid post-cutoff seasons | INCONCLUSIVE | Widen the imagery window |
| R-UPHOLD | Material persistent loss, first seen in season 2022 or later, or dated after the cutoff by scene-level analysis | FLAG_UPHELD | Human review |
| R-DATE | Material persistent loss first seen in season 2021 and not yet dated | INCONCLUSIVE | Localize the change date |
| *(continue)* | Material persistent loss dated on or before the cutoff | Treated as no post-cutoff loss; the reason is recorded | — |
| R-CONTRA | Any contradiction recorded | INCONCLUSIVE | Human review |
| R-REBUT | Documentary score ≥ 2.0 (one strong item or two moderate) | REBUTTAL_READY | Challenge, then human review |
| R-NEED | Otherwise | NEEDS_EVIDENCE | Request documents |

Order matters. **R-UPHOLD is evaluated before documents are looked at.** No quantity of paperwork changes the outcome when the imagery shows persistent loss after the cutoff. A reviewer can still override with a justification, for example where records and a map show the loss lies inside a plantation registered decades ago; the system does not make that call.

## Documentary evidence

Only items that are **consistent** with the plot are counted: the holder must match, and the village and the extent must not contradict the plot where the record states them. A record that leaves out the village or the extent is common and still counts. Strong and moderate items count only if **dated on or before the cutoff**.

| Kind | Strength | Weight | Example |
|---|---|---|---|
| `land_record_crop_entry` | Strong | 2.0 | A government land record listing coffee for a crop year ending in 2020 or earlier |
| `commodity_board_registration` | Strong | 2.0 | A registration certificate dated on or before 31 December 2020 |
| `certification_audit` | Moderate | 1.0 | A dated sustainability-certification audit naming the plot or holder |
| `dated_sales_record` | Moderate | 1.0 | A curing-works receipt from 2019 |
| `field_photo_mature_crop` | Supporting | none | A geotagged photo inside the plot showing mature bushes under shade |
| `neighbour_consistency` | Supporting | none | Adjoining plots rebutted on documents |
| `landuse_map_agreement` | Supporting | none | An independent layer maps the area as plantation or cropland |

Threshold: 2.0. **One strong item, or two moderate items.** Supporting items are shown to the reviewer and never count toward the threshold: photos and context can colour a documented case, and cannot make one.

## Contradictions

Raised by code checks or by the Challenger. Any one sends the plot to INCONCLUSIVE.

| Code | Raised when |
|---|---|
| AREA_EXCEEDS_RECORD | The mapped area is materially larger than the extent on the record: the signature of expansion past a recorded boundary |
| HOLDER_NAME_MISMATCH, VILLAGE_MISMATCH | The record names a different holder or village |
| DOCUMENT_DATE_AFTER_CUTOFF | The only qualifying dates fall after the cutoff |
| PHOTO_OUTSIDE_PLOT | Photo coordinates lie outside the plot |
| EVIDENCE_FROM_OTHER_PLOT | The same document or photo is used for another plot in the cohort |
| RECORD_IS_A_SAMPLE | The record carries the mark of a generated sample, and this is not a demonstration (`DEMO_MODE=false`) |
| IMAGERY_GAP_AT_CUTOFF | Clear observations are missing around the cutoff |
| NARRATIVE_OVERSTATES | The draft narrative claims more than the evidence shows |
| GEOMETRY_CHANGED_AFTER_FLAG | The plot was flagged and its geometry later changed |

## The one-way valve

A model can change a verdict only as follows:

| From | A model may move it to |
|---|---|
| REBUTTAL_READY | NEEDS_EVIDENCE, INCONCLUSIVE |
| NEEDS_EVIDENCE | INCONCLUSIVE |
| INCONCLUSIVE | nothing |
| FLAG_UPHELD | nothing |

A model can therefore never produce REBUTTAL_READY or FLAG_UPHELD. Both assert something about the land, and both come only from measured evidence passing through the rules above.

## Scenario table

Each row is a test in `tests/test_policy_and_workflow.py`. Suite E4 re-runs them end to end through the agents.

| Evidence | Verdict | Rule |
|---|---|---|
| Stable canopy; land record on or before cutoff | REBUTTAL_READY | R-REBUT |
| Stable canopy; two moderate items | REBUTTAL_READY | R-REBUT |
| Stable canopy; one receipt and a photo | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; photos only | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; one receipt and many photos | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; no documents | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; land record dated after cutoff | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; land record inconsistent with plot | NEEDS_EVIDENCE | R-NEED |
| Stable canopy; land record; contradiction raised | INCONCLUSIVE | R-CONTRA |
| One clear post-cutoff season | INCONCLUSIVE | R-DATA |
| Baseline clouded | INCONCLUSIVE | R-DATA |
| Persistent loss from 2023; land record present | FLAG_UPHELD | R-UPHOLD |
| Persistent loss from 2024; many strong documents | FLAG_UPHELD | R-UPHOLD |
| Loss first seen 2021; date unresolved | INCONCLUSIVE | R-DATE |
| Loss first seen 2021; dated after cutoff | FLAG_UPHELD | R-UPHOLD |
| Loss first seen 2021; dated before cutoff; land record | REBUTTAL_READY | R-REBUT |

Note the receipt-and-photos rows: one moderate item scores 1.0 however many photos accompany it.

The row "land record inconsistent with plot" describes the policy alone, given an item marked inconsistent. End to end the document check also records the mismatch as a contradiction, so the service answers INCONCLUSIVE under R-CONTRA and a person looks at it. That is more doubt than the table asks for, never less; suite E4 reports the difference.

## What this policy is not

- **Not calibrated.** Thresholds are reasoned starting points. Suite E2 reports how the change thresholds behave on labelled sites; the weights have no empirical basis yet and say so.
- **Not legal doctrine.** What evidence an EU competent authority will accept is for operators and authorities. The policy encodes one cautious reading: documents establish prior agricultural use; imagery can contradict but not replace them.
- **Not fixed.** Any change is a new file, `adjudication.v2.yaml`, with the reason recorded. Plots record the policy version that decided them.

## Questions for a practitioner

Put these to someone at an exporter, the Coffee Board or an EU importer before a pilot:

1. Which documents do buyers accept as proof of agricultural use before the cutoff?
2. Is a land record's crop column trusted, and how current is it kept?
3. What tolerance between mapped and recorded area is normal?
4. How do buyers treat shade-tree harvest inside an old estate?
5. Which screening layers do the main buyers of Indian coffee use?
