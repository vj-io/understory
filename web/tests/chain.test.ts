import { expect, test } from "vitest";
import { checkChain } from "../src/lib/chain";
import type { ChainLink } from "../src/lib/types";
import captured from "./captured/chain.json";

const links = () => structuredClone(captured.links) as ChainLink[];
const at = (l: ChainLink[], i: number) => l[i] as ChainLink;

test("accepts a chain written by the server's own code, Kannada and emoji included", async () => {
  const seen: number[] = [];
  const r = await checkChain(links(), captured.plot_id, (n) => { seen.push(n); });
  expect(r).toEqual({ checked: 6, brokenAt: null, why: null, head: at(links(), 5).hash });
  expect(seen).toEqual([1, 2, 3, 4, 5, 6]);
});

test("one changed character breaks the chain at that link", async () => {
  const l = links();
  at(l, 2).body = at(l, 2).body.replace("NORMALIZED", "NORMALISED");
  expect(at(l, 2).body).not.toBe(at(links(), 2).body);
  expect(await checkChain(l, captured.plot_id)).toMatchObject({ checked: 2, brokenAt: 2, head: null });
});

test("a link rewritten together with its own hash breaks the next one", async () => {
  const { sha256 } = await import("../src/lib/chain");
  const l = links();
  at(l, 1).body = at(l, 1).body.replace("intake", "intakf");
  at(l, 1).hash = await sha256(at(l, 1).prev_hash + at(l, 1).body);
  expect(await checkChain(l, captured.plot_id)).toMatchObject({ checked: 2, brokenAt: 2 });
});

test("refuses a removed event, a removed first event, another plot's chain and an empty one", async () => {
  expect((await checkChain(links().filter((_, i) => i !== 3), captured.plot_id)).brokenAt).toBe(3);
  expect((await checkChain(links().slice(1), captured.plot_id)).brokenAt).toBe(0);
  expect((await checkChain(links(), "plt_other")).brokenAt).toBe(0);
  expect((await checkChain([], captured.plot_id)).head).toBeNull();
});
