// The board as a function of the event log. Nothing here reads a plot's stored state: only events move a plot.
import type { PlotEvent, Verdict } from "./types";

export interface PlotRun {
  state: string; flags: string[]; everFlagged: boolean; verdict: Verdict | null; rule: string | null;
  /** seq of the event that set `state`: an older event that arrives late must not move the plot back. */
  stateSeq: number;
}
export type Board = Record<string, PlotRun>;

export const START: PlotRun = {
  state: "RECEIVED", flags: [], everFlagged: false, verdict: null, rule: null, stateSeq: 0,
};

export function apply(board: Board, e: PlotEvent): Board {
  const was = board[e.plot_id] ?? START;
  if (e.type !== "STATE_CHANGED" || !e.to_state || e.seq <= was.stateSeq) return board;
  const p = e.payload ?? {};
  const now: PlotRun = { ...was, state: e.to_state, stateSeq: e.seq };
  if (e.to_state === "SCREENED_CLEAR" || e.to_state === "SCREENED_FLAGGED") {
    now.flags = Array.isArray(p.flags) ? (p.flags as string[]) : [];
    now.everFlagged = was.everFlagged || e.to_state === "SCREENED_FLAGGED";
  }
  if (typeof p.verdict === "string") {
    now.verdict = p.verdict as Verdict;
    now.rule = typeof p.rule === "string" ? p.rule : null;
  }
  return { ...board, [e.plot_id]: now };
}

/** The board after the first `n` events. `from` is an earlier result to continue from; going backwards starts over. */
export function boardAt(events: PlotEvent[], n: number, from?: { n: number; board: Board }): Board {
  let board = from && from.n <= n ? from.board : {};
  for (let i = from && from.n <= n ? from.n : 0; i < n; i++) board = apply(board, events[i] as PlotEvent);
  return board;
}

const key = (e: PlotEvent) => `${e.plot_id}|${e.seq}`;
const order = (a: PlotEvent, b: PlotEvent) =>
  Date.parse(a.created_at) - Date.parse(b.created_at)
  || (a.plot_id < b.plot_id ? -1 : a.plot_id > b.plot_id ? 1 : a.seq - b.seq);

/** Adds events in time order and drops any whose (plot_id, seq) is already there. Same array back if nothing is new. */
export function merge(known: PlotEvent[], incoming: PlotEvent[]): PlotEvent[] {
  const seen = new Set(known.map(key));
  const fresh = incoming.filter((e) => !seen.has(key(e)) && seen.add(key(e)));
  return fresh.length ? [...known, ...fresh].sort(order) : known;
}

/** Longest wait shown between two events. Anything longer in the real run is shortened to this. */
export const LONGEST_WAIT_MS = 3000;

export interface Timeline { at: number[]; total: number; real: number; shortened: boolean }

export function timeline(events: PlotEvent[]): Timeline {
  const at: number[] = [];
  let total = 0, shortened = false, last = events[0] ? Date.parse(events[0].created_at) : 0;
  const first = last;
  for (const e of events) {
    const t = Date.parse(e.created_at), gap = Math.max(0, t - last);
    if (gap > LONGEST_WAIT_MS) shortened = true;
    total += Math.min(gap, LONGEST_WAIT_MS);
    at.push(total);
    last = Math.max(last, t);
  }
  return { at, total, real: last - first, shortened };
}

/** How many events have happened at play time `t`. */
export function countAt(line: Timeline, t: number): number {
  let lo = 0, hi = line.at.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((line.at[mid] as number) <= t) lo = mid + 1; else hi = mid;
  }
  return lo;
}

export const SPEEDS = [1, 2, 5, 10, 20, 50, 100];
/** The slowest speed that shows the whole run in about a minute. */
export const openingSpeed = (line: Timeline) => SPEEDS.find((s) => line.total / s <= 70_000) ?? 100;
