// Shapes from docs/openapi.yaml (responses) and docs/contracts.md (decision, narrative, evidence payloads).
import type { Feature, FeatureCollection, MultiPolygon, Point, Polygon } from "geojson";

export type Verdict = "REBUTTAL_READY" | "NEEDS_EVIDENCE" | "INCONCLUSIVE" | "FLAG_UPHELD";
export type Profile = "eu_map" | "tree_cover";
export type PlotGeometry = Point | Polygon | MultiPolygon;
export type Json = Record<string, unknown>;

export interface Health {
  status: "ok" | "degraded"; db: boolean; queue_depth: number; region: string; policy_version: number;
  models_enabled?: boolean; demo_mode?: boolean; oldest_job_age_s?: number; breakers?: Record<string, "closed" | "open">;
}
export interface Cohort {
  id: string; name: string; region: string; commodity: string; plots: number;
  by_state: Record<string, number>; by_verdict: Record<string, number>;
  is_demo?: boolean; flagged?: number; profile?: Profile; policy_version?: number;
  recorded_at?: string | null; created_at?: string;
}
export interface Region {
  id: string; name: string; country: string; bbox: number[]; languages: string[];
  profiles: Record<string, string>;
  overlays: { id: string; label: string; url: string; bounds: number[] }[];
  basemap: { tiles: string; minzoom: number; maxzoom: number } | null;
  attribution: string[];
}
export interface PlotCard {
  id: string; producer_name: string; state: string; flags: string[];
  village?: string | null; declared_area_ha?: number | null; verdict?: Verdict | null; rule?: string | null;
  updated_at?: string; ever_flagged?: boolean;
  /** Not in the contract yet. When the server sends it, the two-maps count needs no request per plot. */
  flagged_under?: Partial<Record<Profile, string[]>>;
}
export type PlotFeature = Feature<PlotGeometry | null, PlotCard>;
export type PlotCollection = FeatureCollection<PlotGeometry | null, PlotCard>;
export interface Fact { id: string; value: string | number | null; source: string; unit?: string; rendered?: string }
export interface Evidence {
  id: string; kind: string; tool: string; payload: Json; created_at: string; blob_urls?: string[];
}
export interface PlotEvent {
  plot_id: string; seq: number; type: string; actor: string; hash: string; created_at: string;
  prev_hash?: string; from_state?: string | null; to_state?: string | null; payload?: Json;
}
export interface Message {
  direction: "out" | "in"; language: string; body: string; created_at: string;
  english_gloss?: string | null; blob_urls?: string[];
}
export interface Span { start: number; end: number; fact_id: string }
export interface Narrative {
  opinion: Verdict; opinion_reason: string; summary: string; canopy_assessment: string;
  documentary_assessment: string; limitations: string[]; cited_evidence: string[];
  spans?: Record<string, Span[]>;
}
export interface DocumentCheck {
  n: number; evidence_id: string; blob_id: string; kind: string; counted: boolean; contradictions: string[];
  holder_match?: string; village_match?: string; extent_ha?: number | null; extent_vs_plot_ratio?: number | null;
  latest_crop_year?: number | null; on_or_before_cutoff?: boolean; issue_date?: string | null; synthetic?: boolean;
  inside_plot?: boolean | null;
}
export interface Decision {
  verdict: Verdict; rule: string; reasons: string[]; actions: string[]; evidence_score: number;
  policy_version: number; moved_by_model: boolean;
  policy_verdict?: Verdict; contradictions?: string[]; documents?: DocumentCheck[];
  narrative_unavailable?: string; stopped?: string;
}
export interface Challenge {
  findings: { code: string; detail: string; evidence_ids: string[] }[]; stands: boolean; model?: string;
}
export interface Precedent { features: Json; verdict: string; decision: string; justification: string }
export interface Review {
  reviewer: string; decision: string; justification: string; verdict_at_review: string; created_at: string;
}
export interface PlotDetail {
  card: PlotCard; cohort_id: string; region: string; geometry: PlotGeometry | null;
  facts: Fact[]; evidence: Evidence[]; events: PlotEvent[]; messages: Message[];
  chain_verified: boolean; chain_head: string | null;
  producer_ref?: string | null; subdistrict?: string | null; district?: string | null; mapped_area_ha?: number | null;
  submission?: Json; decision?: Decision | null; narrative?: Narrative | null; challenge?: Challenge | null;
  open_requests?: { kind: string; why: string; text?: string | null }[];
  revisions?: { revision: number; origin: string; declared_area_ha?: number | null; created_at?: string }[];
  reviews?: Review[]; precedents?: Precedent[];
}
export interface ChainLink { seq: number; prev_hash: string; body: string; hash: string }
export interface Policy {
  version: number; cutoff_date: string;
  seasons: { baseline: number[]; first_unambiguous_post: number };
  change: { drop: number; min_valid_frac: number; min_patch_ha: number; canopy_ndvi_min: number };
  evidence: { rebuttal_min_score: number; weights: Record<string, number>; kinds: Record<string, string> };
  model_may_move: Record<string, string[]>;
}

// Evidence payloads
export interface Screening {
  flags: string[]; profile: Profile; forest_layer: string; shape: string; area_ha: number;
  forest_frac: Record<string, number>; flagged_under: Partial<Record<Profile, string[]>>;
  loss_after_cutoff_ha: number; loss_ha_by_year: Record<string, number>; loss_layer: string;
}
export interface Series {
  change: {
    baseline_valid: boolean; post_seasons_valid: number; valid_frac_by_season: Record<string, number>;
    canopy_frac_baseline: number; persistent_loss_ha: number; largest_persistent_patch_ha: number;
    material_persistent_loss: boolean; first_loss_season: number | null; transient_dip_ha: number;
    unconfirmed_loss_ha: number; plot_area_ha: number;
  };
  seasons: number[]; mean_ndvi: Record<string, number | null>; opened_then_greened_ha: number;
  contradictions: string[]; low_pixel_warning: boolean; scene_ids: Record<string, string[]>; scenes_failed: string[];
  tile: string; bounds: number[]; outline_px: number[][][]; size_px: number[];
}
export interface Chips {
  chips: { season: number; scene_id: string; date: string; cloud_pct: number }[];
  bounds: number[]; outline_px: number[][][]; size_px: number[];
  /** Seasons without a picture because the download failed, which is not the same as cloud. */
  seasons_unread?: number[];
}
export interface LandRecord {
  document_type: string; script: string; holder_names: string[]; village: string | null; survey_number: string | null;
  extent_text: string | null; extent_system: string;
  crop_entries: { crop: string; crop_normalised: string; crop_year: string; year_end: number }[];
  issue_date: string | null; registration_number: string | null; illegible: string[]; is_marked_synthetic: boolean;
}
