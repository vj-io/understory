import type { Span } from "./types";

export interface Piece { text: string; factId: string | null }

/**
 * Splits a narrative at the figures that came from a fact. Offsets count Unicode code points, as Python does, so the
 * text is cut by code point too. A span that is out of range, or overlaps one before it, is left as plain text.
 */
export function pieces(text: string, spans: Span[] | undefined): Piece[] {
  const chars = Array.from(text);
  const out: Piece[] = [];
  let last = 0;
  const plain = (to: number) => { if (to > last) out.push({ text: chars.slice(last, to).join(""), factId: null }); };
  for (const s of [...(spans ?? [])].sort((a, b) => a.start - b.start || a.end - b.end)) {
    if (!Number.isInteger(s.start) || !Number.isInteger(s.end)) continue;
    if (s.start < last || s.end <= s.start || s.end > chars.length) continue;
    plain(s.start);
    out.push({ text: chars.slice(s.start, s.end).join(""), factId: s.fact_id });
    last = s.end;
  }
  plain(chars.length);
  return out;
}
