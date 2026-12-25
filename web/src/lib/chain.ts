// Re-computes a plot's event chain in the browser. The server's own `chain_verified` is never used for this.
import type { ChainLink } from "./types";

export const GENESIS = "0".repeat(64);

export async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Null when link `i` holds, otherwise what is wrong with it. `previous` is the hash we computed, not the one sent. */
export async function checkLink(link: ChainLink, i: number, previous: string, plotId: string): Promise<string | null> {
  if (link.seq !== i + 1) return `Event ${i + 1} is missing: the next one says it is number ${link.seq}.`;
  if (link.prev_hash !== previous) return "It does not follow from the event before it.";
  if (link.hash !== await sha256(link.prev_hash + link.body)) return "Its text does not match its fingerprint.";
  try {
    const body = JSON.parse(link.body) as { plot_id?: string; seq?: number };
    if (body.plot_id !== plotId || body.seq !== link.seq) return "Its text belongs to another plot or position.";
  } catch {
    return "Its text cannot be read.";
  }
  return null;
}

export interface ChainResult { checked: number; brokenAt: number | null; why: string | null; head: string | null }

export async function checkChain(
  links: ChainLink[], plotId: string, onLink?: (done: number) => void | Promise<void>,
): Promise<ChainResult> {
  let previous = GENESIS;
  for (const [i, link] of links.entries()) {
    const why = await checkLink(link, i, previous, plotId);
    if (why) return { checked: i, brokenAt: i, why, head: null };
    previous = link.hash;
    await onLink?.(i + 1);
  }
  if (!links.length) return { checked: 0, brokenAt: 0, why: "There are no events to check.", head: null };
  return { checked: links.length, brokenAt: null, why: null, head: previous };
}
