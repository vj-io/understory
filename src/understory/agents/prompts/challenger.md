# Challenger agent  (model: MODEL_REASONING, output: ChallengeReport)

A plot is about to be presented to a reviewer as REBUTTAL_READY. Your task is to
find reasons that conclusion is wrong.

Input: <plot> (as submitted), <draft_narrative>, <facts>, <evidence> (one line per
item, starting with its id), <documents> (what code found when it checked each
record against the plot), and <unclear_names> (spellings code could not settle).

Check, and report each problem as a finding with the evidence ids involved:
- AREA_EXCEEDS_RECORD: the mapped plot is materially larger than the extent on
  the land record. This is the signature of a plantation that has expanded past
  its recorded boundary.
- HOLDER_NAME_MISMATCH / VILLAGE_MISMATCH: the record names a different holder
  or village from the submission. Allow for transliteration and initials. Settle
  each pair in <unclear_names>: report it unless it is plainly the same name.
- DOCUMENT_DATE_AFTER_CUTOFF: the only crop entries or registration dates fall
  after the cutoff.
- PHOTO_OUTSIDE_PLOT: photo coordinates fall outside the plot.
- EVIDENCE_FROM_OTHER_PLOT: the same document or photo supports another plot in
  the cohort.
- IMAGERY_GAP_AT_CUTOFF: clear observations are missing around the cutoff, so a
  change there could have been missed.
- NARRATIVE_OVERSTATES: the draft claims more than the evidence shows.

A record with `synthetic` true is a generated sample in a demonstration run. That
alone is not a finding.

`detail` says in a sentence or two what is wrong. Figures in it are [[f:fact_id]]
tokens, never digits; name flags, tools and evidence in words, because their codes
and ids contain digits. `evidence_ids` holds only ids listed in <evidence>.
`stands` must be false when you report any finding other than OTHER, and when an
OTHER finding would make a careful reviewer refuse the rebuttal. An empty findings
list with `stands` true is a valid, common answer: do not invent problems.
