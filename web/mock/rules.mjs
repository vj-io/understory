// Stand-ins for the two /lab routes, so the page can be used without the service. The product never runs this:
// the real answers come from policy/engine.py and dossier/claims.py. Compared with both over a grid, see README.
export function verdict(body, policy) {
  const { first_loss_season: first, clear_seasons: clear = 6, documents, contradictions = [], opinion } = body;
  const d = (v, rule, reasons, actions, score = 0) => ({ verdict: v, rule, reasons, actions, evidence_score: score, policy_version: policy.version, moved_by_model: false });
  const score = documents.reduce((s, k) => s + (policy.evidence.weights[policy.evidence.kinds[k]] ?? 0), 0);
  const by = clear < policy.change.min_post_seasons ? d("INCONCLUSIVE", "R-DATA", ["INSUFFICIENT_CLEAR_OBSERVATIONS"], ["WIDEN_IMAGERY_WINDOW"])
    : first >= policy.seasons.first_unambiguous_post ? d("FLAG_UPHELD", "R-UPHOLD", ["PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF"], ["HUMAN_REVIEW"])
      : first ? d("INCONCLUSIVE", "R-DATE", ["CHANGE_DATE_STRADDLES_CUTOFF"], ["LOCALIZE_CHANGE_DATE"])
        : contradictions.length ? d("INCONCLUSIVE", "R-CONTRA", ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", ...contradictions], ["HUMAN_REVIEW"])
          : score >= policy.evidence.rebuttal_min_score ? d("REBUTTAL_READY", "R-REBUT", ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "PLANTATION_USE_DOCUMENTED_BEFORE_CUTOFF"], ["CHALLENGE", "HUMAN_REVIEW"], score)
            : d("NEEDS_EVIDENCE", "R-NEED", ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "DOCUMENTARY_EVIDENCE_BELOW_THRESHOLD"], ["REQUEST_DOCUMENTS"], score);
  const ok = opinion !== by.verdict && policy.model_may_move[by.verdict].includes(opinion);
  const after = ok ? { ...by, verdict: opinion, reasons: [...by.reasons, "MODEL_DOUBT"], actions: [opinion === "INCONCLUSIVE" ? "HUMAN_REVIEW" : "REQUEST_DOCUMENTS"], moved_by_model: true } : by;
  return { by_rules: by, after_model: after, opinion_accepted: ok, next_state: after.verdict === "NEEDS_EVIDENCE" ? "AWAITING_FARMER" : "IN_REVIEW", reachable_without_review: false };
}

const TOKEN = /\[\[f:([a-z0-9_.]+)\]\]/g;
const ALLOWED = ["Sentinel-2", "GFC2020", "WGS84", "WGS 84", "RFC 7946", "ISO 3166-1", "(EU) 2023/1115"];
export function narrative(text, facts) {
  const known = new Map(facts.map((f) => [f.id, f.rendered]));
  const unknown = [...new Set([...text.matchAll(TOKEN)].map((m) => m[1]).filter((f) => !known.has(f)))].sort();
  const bare = ALLOWED.reduce((t, a) => t.replaceAll(a, " "), text.replace(TOKEN, " ")).match(/\d[\d.,/:-]*/g) ?? [];
  const accepted = !unknown.length && !bare.length;
  return { accepted, bare_numbers: bare, unknown_facts: unknown, rendered: accepted ? text.replace(TOKEN, (_, f) => known.get(f)) : null, facts };
}
