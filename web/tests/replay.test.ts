import { expect, test } from "vitest";
import { boardAt, countAt, LONGEST_WAIT_MS, merge, openingSpeed, timeline } from "../src/lib/replay";
import type { PlotEvent } from "../src/lib/types";

let clock = 0;
function ev(plot: string, seq: number, to: string | null, payload = {}, gap = 1000): PlotEvent {
  clock += gap;
  return {
    plot_id: plot, seq, type: to ? "STATE_CHANGED" : "TOOL_CALL", actor: "x", hash: "h", to_state: to, payload,
    created_at: new Date(Date.UTC(2026, 11, 25) + clock).toISOString(),
  };
}
const run = [
  ev("a", 1, "RECEIVED"), ev("b", 1, "RECEIVED"), ev("a", 2, "NORMALIZED"), ev("a", 3, "GEO_VALID"),
  ev("a", 4, null), ev("a", 5, "SCREENED_FLAGGED", { flags: ["FOREST_2020_OVERLAP"] }),
  ev("a", 6, "EVIDENCE_READY"), ev("a", 7, "ADJUDICATED"),
  ev("a", 8, "IN_REVIEW", { verdict: "REBUTTAL_READY", rule: "R-REBUT" }),
];

test("plots move only when an event says so", () => {
  expect(boardAt(run, 0)).toEqual({});
  expect(boardAt(run, 5).a).toMatchObject({ state: "GEO_VALID", flags: [], verdict: null });
  expect(boardAt(run, 9)).toMatchObject({
    a: { state: "IN_REVIEW", flags: ["FOREST_2020_OVERLAP"], everFlagged: true, verdict: "REBUTTAL_READY", rule: "R-REBUT" },
    b: { state: "RECEIVED", everFlagged: false },
  });
});

test("seeking backwards forgets what had not happened yet", () => {
  const end = { n: 9, board: boardAt(run, 9) };
  expect(boardAt(run, 4, end)).toEqual(boardAt(run, 4));
  expect(boardAt(run, 4, end).a?.verdict).toBeNull();
  const mid = { n: 4, board: boardAt(run, 4) };
  expect(boardAt(run, 9, mid)).toEqual(end.board);
});

test("a flag stays on record when a new boundary screens clear", () => {
  const more = [...run, ev("a", 9, "RECEIVED"), ev("a", 10, "SCREENED_FLAGGED", { flags: ["GEOMETRY_CHANGED_AFTER_FLAG"] })];
  expect(boardAt(more, more.length).a).toMatchObject({ everFlagged: true, flags: ["GEOMETRY_CHANGED_AFTER_FLAG"] });
});

test("an event delivered twice, late or out of order changes nothing", () => {
  const all = merge([], run);
  expect(merge(all, [run[3] as PlotEvent, run[8] as PlotEvent])).toBe(all);
  expect(merge([], [run[3], run[3]] as PlotEvent[])).toHaveLength(1);
  const shuffled = merge(merge([], run.slice(4)), run.slice(0, 6));
  expect(shuffled.map((e) => `${e.plot_id}${e.seq}`)).toEqual(run.map((e) => `${e.plot_id}${e.seq}`));
  // The same seq on another plot is another event.
  expect(merge([run[0] as PlotEvent], [run[1] as PlotEvent])).toHaveLength(2);
  // Two events of one plot whose clock went backwards: the higher seq still wins.
  const late = { ...(run[2] as PlotEvent), created_at: "2027-01-01T00:00:00Z" };
  const odd = merge([], [...run.slice(0, 2), ...run.slice(3), late]);
  expect(boardAt(odd, odd.length).a?.state).toBe("IN_REVIEW");
});

test("long waits are shortened, short ones keep their length", () => {
  clock = 0;
  const e = [ev("a", 1, "RECEIVED"), ev("a", 2, "NORMALIZED", {}, 400), ev("a", 3, "GEO_VALID", {}, 3_600_000)];
  const line = timeline(e);
  expect(line.at).toEqual([0, 400, 400 + LONGEST_WAIT_MS]);
  expect(line.shortened).toBe(true);
  expect(line.real).toBe(3_600_400);
  expect([-1, 0, 399, 400, 3399, 3400, 1e9].map((t) => countAt(line, t))).toEqual([0, 1, 1, 2, 2, 3, 3]);
  expect(timeline([])).toMatchObject({ total: 0, shortened: false });
  expect(openingSpeed({ at: [], total: 600_000, real: 0, shortened: false })).toBe(10);
});
