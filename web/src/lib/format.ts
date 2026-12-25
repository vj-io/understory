const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "29 Dec 2026", in UTC. Returns the input when it is not a date, so nothing is ever silently blank. */
export function day(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : iso ?? "";
}

export function clock(iso: string): string {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? iso : t.toISOString().slice(11, 19);
}

export const hectares = (n: number | null | undefined) => (n == null ? "area not given" : `${n.toFixed(2)}\u00a0ha`);

export const coordinate = (n: number) => n.toFixed(6);

const pair = (n: number, per: number, big: string, small: string) => `${Math.floor(n / per)} ${big} ${n % per} ${small}`;

export function duration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 59.5) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`;
  if (s < 3599.5) return pair(Math.round(s), 60, "min", "s");
  if (s < 86_370) return pair(Math.round(s / 60), 60, "h", "min");
  return pair(Math.round(s / 3600), 24, "d", "h");
}

export const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** A code such as NO_PERSISTENT_CANOPY_LOSS as words, for codes this client has no better sentence for. */
export const words = (code: string) => {
  const t = code.replace(/_/g, " ").toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

/** Demo growers carry "(synthetic)" in their name. The interface shows it as a tag, never drops it. */
export function person(name: string): { name: string; synthetic: boolean } {
  const m = /^(.*?)\s*\(synthetic\)\s*$/i.exec(name);
  return m ? { name: m[1] || name, synthetic: true } : { name, synthetic: false };
}
