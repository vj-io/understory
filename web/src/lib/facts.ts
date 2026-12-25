import { words } from "./format";

const NAMES: Record<string, string> = {
  "screen.forest_overlap_pct": "Share of the plot that the buyer's map calls forest", "screen.loss_after_cutoff_ha": "Mapped tree-cover loss after the cutoff",
  "screen.forest_layer": "Forest map used", "screen.area_ha": "Plot area, measured from the boundary",
  "s2.persistent_loss_ha": "Canopy lost after the cutoff that did not come back", "s2.largest_patch_ha": "Largest single patch of that loss",
  "s2.transient_dip_ha": "Canopy that dipped and recovered", "s2.unconfirmed_loss_ha": "Loss seen once and not confirmed",
  "s2.opened_then_greened_ha": "Bare ground that turned green again", "s2.post_seasons_valid": "Seasons after the cutoff with enough clear pixels",
  "s2.canopy_baseline_pct": "Canopy cover before the cutoff", "s2.first_season": "First season measured", "s2.latest_season": "Latest season measured",
  "s2.ndvi_baseline": "Mean NDVI before the cutoff", "s2.ndvi_latest": "Mean NDVI, latest season", "s2.first_loss_season": "Season the loss was first seen",
  "ctx.worldcover_tree_pct": "Tree cover according to ESA WorldCover", "ctx.neighbours_flagged": "Neighbouring plots flagged",
  "ctx.neighbours_rebutted": "Neighbouring plots with an approved rebuttal", kind: "Kind of document", extent_ha: "Area on the record",
  extent_vs_plot_ratio: "Area on the record against the mapped plot", latest_crop_year_on_or_before_cutoff: "Latest crop year on or before the cutoff",
};

export function factName(id: string): string {
  const doc = /^doc\.(\d+)\.(.+)$/.exec(id), chip = /^s2\.chip\.(\d{4})\.scene_date$/.exec(id);
  if (doc) return `Document ${doc[1]}: ${(NAMES[doc[2] as string] ?? words(doc[2] as string)).toLowerCase()}`;
  if (chip) return `Date of the ${chip[1]} image`;
  return NAMES[id] ?? words(id.replace(/^\w+\./, ""));
}

const KINDS: Record<string, string> = {
  screening: "Screening against the forest maps", s2_timeseries: "Sentinel-2 season series", s2_chips: "Sentinel-2 images",
  s2_change_date: "Dating the change, scene by scene", landcover: "Other land-cover maps", neighbours: "Neighbouring plots",
  land_record: "Document, read from a photo", unread_document: "Document that could not be read", photo: "Field photo",
};
export const evidenceName = (kind: string) => KINDS[kind] ?? words(kind);
