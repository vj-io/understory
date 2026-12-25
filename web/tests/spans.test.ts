import { expect, test } from "vitest";
import { pieces } from "../src/lib/spans";
import captured from "./captured/spans.json";

const text = "Loss was 0.46 ha since 2023.";
const joined = (p: { text: string }[]) => p.map((x) => x.text).join("");

test("cuts text at the offsets the server's renderer gives, after characters outside the basic plane", () => {
  const p = pieces(captured.text, captured.spans);
  expect(p.filter((x) => x.factId).map((x) => x.text)).toEqual(captured.expected);
  expect(joined(p)).toBe(captured.text);
});

test("keeps the first of two overlapping spans and loses no text", () => {
  const p = pieces(text, [{ start: 11, end: 20, fact_id: "b" }, { start: 9, end: 16, fact_id: "a" }]);
  expect(p.filter((x) => x.factId)).toEqual([{ text: "0.46 ha", factId: "a" }]);
  expect(joined(p)).toBe(text);
});

test("ignores spans that are out of range, reversed, empty or not whole numbers", () => {
  const bad = [[-1, 4], [20, 999], [8, 3], [5, 5], [1.5, 4], [Number.NaN, 4]];
  const p = pieces(text, bad.map(([start, end]) => ({ start: start as number, end: end as number, fact_id: "x" })));
  expect(p).toEqual([{ text, factId: null }]);
});

test("adjacent spans, no spans and empty text", () => {
  expect(pieces("12", [{ start: 0, end: 1, fact_id: "a" }, { start: 1, end: 2, fact_id: "b" }]).map((x) => x.factId)).toEqual(["a", "b"]);
  expect(pieces(text, undefined)).toEqual([{ text, factId: null }]);
  expect(pieces("", [{ start: 0, end: 1, fact_id: "a" }])).toEqual([]);
});
