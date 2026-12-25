import { words } from "./format";
import type { PlotCard, Verdict } from "./types";

export type Status = "clear" | "working" | "grower" | "review" | "packaged" | "stands" | "failed";

export interface Standing { state: string; everFlagged: boolean; verdict: Verdict | null }

export const standing = (c: PlotCard): Standing =>
  ({ state: c.state, everFlagged: c.ever_flagged ?? c.flags.length > 0, verdict: c.verdict ?? null });

export function statusOf(p: Standing): Status {
  switch (p.state) {
    case "PACKAGED": case "APPROVED": return p.everFlagged ? "packaged" : "clear";
    case "SCREENED_CLEAR": return "clear";
    case "AWAITING_FARMER": return "grower";
    case "IN_REVIEW": return "review";
    case "REJECTED": return "stands";
    case "FAILED": return "failed";
    default: return "working";
  }
}

export const STATUS_LABEL: Record<Status, string> = {
  clear: "Clear", working: "In progress", grower: "With grower", review: "Review",
  packaged: "Packaged with dossier", stands: "Flag stands", failed: "Stopped by an error",
};

/** The label for one plot, more exact than its status when there is more to say. */
export function label(p: Standing): string {
  if (p.state === "IN_REVIEW") {
    return p.verdict === "FLAG_UPHELD" ? "Review: flag stands" : p.verdict === "REBUTTAL_READY" ? "Review: rebuttal ready"
      : p.verdict === "INCONCLUSIVE" ? "Review: inconclusive" : "Review: not assessed";
  }
  if (p.state === "APPROVED") return "Approved";
  if (p.state === "REJECTED" && p.verdict !== "FLAG_UPHELD") return "Rejected, flag stands";
  return STATUS_LABEL[statusOf(p)];
}

export const LANES = ["Intake", "Geometry", "Screening", "Evidence", "With grower", "Review", "Stopped", "Done"] as const;
export type Lane = (typeof LANES)[number];

const LANE_OF: Record<string, Lane> = {
  RECEIVED: "Intake", NORMALIZED: "Geometry", GEO_INVALID: "Geometry", GEO_VALID: "Screening",
  SCREENED_FLAGGED: "Evidence", EVIDENCE_READY: "Evidence", ADJUDICATED: "Evidence", AWAITING_FARMER: "With grower",
  IN_REVIEW: "Review", FAILED: "Stopped", SCREENED_CLEAR: "Done", APPROVED: "Done", REJECTED: "Done", PACKAGED: "Done",
};
export const laneOf = (state: string): Lane => LANE_OF[state] ?? "Intake";

export const VERDICT: Record<Verdict, string> = {
  REBUTTAL_READY: "Rebuttal ready for review", NEEDS_EVIDENCE: "Needs evidence", INCONCLUSIVE: "Inconclusive",
  FLAG_UPHELD: "Flag stands",
};

export const FLAG: Record<string, string> = {
  FOREST_2020_OVERLAP: "Overlaps forest in 2020", LOSS_AFTER_CUTOFF: "Tree-cover loss after the cutoff",
  GEOMETRY_CHANGED_AFTER_FLAG: "Boundary changed after a flag",
};

const LAYERS: Record<string, string> = {
  jrc_gfc2020_v3: "EU forest map 2020, JRC GFC2020 version 3",
  esa_worldcover_2020_tree: "ESA WorldCover 2020 version 100, tree class",
  umd_gfc_v1_13_lossyear: "UMD Global Forest Change version 1.13, loss year",
};
export const layerName = (id: string) => LAYERS[id] ?? id;

const SENTENCES: Record<string, string> = {
  NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF: "No persistent canopy loss observed after the cutoff",
  PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF: "Canopy was lost after the cutoff and did not come back",
  PLANTATION_USE_DOCUMENTED_BEFORE_CUTOFF: "Documents show the crop on this land before the cutoff",
  DOCUMENTARY_EVIDENCE_BELOW_THRESHOLD: "Not enough documents dated on or before the cutoff",
  INSUFFICIENT_CLEAR_OBSERVATIONS: "Too few cloud-free seasons to judge",
  CHANGE_DATE_STRADDLES_CUTOFF: "The change may have happened just before or just after the cutoff",
  CANOPY_CHANGE_PREDATES_CUTOFF: "The canopy change happened before the cutoff",
  CANOPY_OPENED_THEN_GREENED: "The canopy was gone for at least one season and the land is green again, so a person should look",
  IMAGERY_GAP_AT_CUTOFF: "No clear image in the seasons on either side of the cutoff",
  GEOMETRY_CHANGED_AFTER_FLAG: "The boundary was changed after the plot had been flagged",
  HOLDER_NAME_MISMATCH: "The name on the record is not the grower's",
  HOLDER_NAME_UNCLEAR: "The name on the record cannot be matched with confidence",
  VILLAGE_MISMATCH: "The record names another village",
  AREA_EXCEEDS_RECORD: "The mapped plot is larger than the area on the record",
  EVIDENCE_FROM_OTHER_PLOT: "The same file was sent for another plot",
  RECORD_IS_A_SAMPLE: "The record says it is a generated sample",
  DOCUMENT_NOT_READ: "The document could not be read",
  DOCUMENT_DATE_AFTER_CUTOFF: "The document is dated after the cutoff",
  PHOTO_OUTSIDE_PLOT: "The photo was taken outside the plot",
  NARRATIVE_OVERSTATES: "The written summary claims more than the evidence shows",
  DUPLICATE_OF: "Another plot in this cohort covers the same land",
  MODEL_DOUBT: "A language model added doubt, which the policy allows",
  PRECISION_BELOW_6DP: "The coordinates have fewer than six decimals",
  AREA_MISMATCH: "The mapped area and the area on file do not agree",
  OUTSIDE_REGION: "The location is outside the region",
  POINT_FOR_PLOT_OVER_4HA: "A single point was given for a plot above four hectares",
  TOO_FEW_VERTICES: "The boundary has too few corners",
  WIDEN_IMAGERY_WINDOW: "Look at more months of imagery", LOCALIZE_CHANGE_DATE: "Date the change from single scenes",
  HUMAN_REVIEW: "A person decides", CHALLENGE: "A second agent tries to break it", REQUEST_DOCUMENTS: "Ask the grower for documents",
};
export const sentence = (code: string) => SENTENCES[code] ?? words(code);

const DOCUMENTS: Record<string, string> = {
  land_record_crop_entry: "Land record with crop entry", commodity_board_registration: "Commodity board registration",
  certification_audit: "Certification audit", dated_sales_record: "Dated sales record",
  field_photo_mature_crop: "Field photo", neighbour_consistency: "Neighbouring plots", landuse_map_agreement: "Land-use map",
  unread_document: "Document that could not be read", land_record: "Land record", corner_coordinates: "Location of each corner", photo: "Field photo", photos: "Photos", rtc_pahani: "Land record (RTC, Pahani)", adangal: "Land record (Adangal)",
  tax_receipt: "Tax receipt", registration_certificate: "Registration certificate", sales_record: "Sales record", other: "Other document",
};
export const documentName = (kind: string) => DOCUMENTS[kind] ?? words(kind);

const STEPS: Record<string, string> = {
  intake: "Reading the submission", geo: "Checking the boundary", screen: "Screening", evidence: "Gathering evidence",
  adjudicate: "Assessing", outreach: "Writing to the grower", reply: "Reading the grower's reply", package: "Packaging",
};
export const stepName = (step: string) => STEPS[step] ?? words(step);

const ARRIVED: Record<string, string> = {
  NORMALIZED: "Submission put into the desk's own form", GEO_VALID: "Boundary is usable", GEO_INVALID: "Boundary has a problem",
  SCREENED_CLEAR: "No flag raised", EVIDENCE_READY: "Evidence gathered", ADJUDICATED: "Assessed by the rules", AWAITING_FARMER: "Waiting for the grower",
  APPROVED: "Approved", REJECTED: "Rejected: the flag stands", FAILED: "Stopped by an error",
};
export const arrived = (state: string) => ARRIVED[state] ?? words(state);
