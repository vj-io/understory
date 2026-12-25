// The fixtures stand in for the server, so they are held to the server's own contract, docs/openapi.yaml.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { expect, test } from "vitest";
import YAML from "yaml";
import { checkChain } from "../src/lib/chain";
import { boardAt } from "../src/lib/replay";
import { pieces } from "../src/lib/spans";
import type { ChainLink, Cohort, PlotCollection, PlotDetail, PlotEvent } from "../src/lib/types";

const root = join(import.meta.dirname, "../fixtures/api");
const read = <T>(p: string) => JSON.parse(readFileSync(join(root, p), "utf8")) as T;
const spec = YAML.parse(readFileSync(join(import.meta.dirname, "../../docs/openapi.yaml"), "utf8"));
const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats.default(ajv);
ajv.addSchema(spec, "api");

function check(pointer: string, data: unknown): string[] {
  const validate = ajv.getSchema(`api#${pointer}`);
  if (!validate) throw new Error(`no schema at ${pointer}`);
  return validate(data) ? [] : (validate.errors ?? []).map((e) => `${e.instancePath} ${e.message}`);
}
const part = (name: string) => `/components/schemas/${name}`;
const answer = (path: string, method = "get") =>
  `/paths/${path.replace(/\//g, "~1").replace(/\{/g, "%7B").replace(/\}/g, "%7D")}/${method}/responses/200/content/application~1json/schema`;

const cohorts = read<Cohort[]>("cohorts.json");
const plotIds = readdirSync(join(root, "plots")).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));

test("every fixture satisfies the schema of the route it stands for", () => {
  expect(plotIds.length).toBeGreaterThan(50);
  expect(check(part("Health"), read("healthz.json"))).toEqual([]);
  expect(check(answer("/cohorts"), cohorts)).toEqual([]);
  expect(check(part("Region"), read("regions/kodagu.json"))).toEqual([]);
  expect(check(part("Metrics"), read("metrics.json"))).toEqual([]);
  expect(check(answer("/policy"), read("policy.json"))).toEqual([]);
  expect(check(answer("/lab/verdict", "post"), read("lab/verdict.json"))).toEqual([]);
  expect(check(answer("/lab/narrative", "post"), read("lab/narrative.json"))).toEqual([]);
  for (const f of readdirSync(join(root, "problems"))) expect(check(part("Problem"), read(`problems/${f}`))).toEqual([]);
  for (const c of cohorts) {
    expect(check(part("CohortSummary"), read(`cohorts/${c.id}.json`))).toEqual([]);
    expect(check(answer("/cohorts/{cohortId}/events"), read(`cohorts/${c.id}/events.json`))).toEqual([]);
    for (const f of read<PlotCollection>(`cohorts/${c.id}/plots.json`).features) expect(check(part("PlotCard"), f.properties)).toEqual([]);
  }
  for (const id of plotIds) {
    expect(check(part("PlotDetail"), read(`plots/${id}.json`))).toEqual([]);
    expect(check(answer("/plots/{plotId}/chain"), read(`plots/${id}/chain.json`))).toEqual([]);
  }
});

test("the schema check can fail", () => {
  const p = read<PlotDetail>(`plots/${plotIds[0]}.json`);
  expect(check(part("PlotDetail"), { ...p, card: { ...p.card, verdict: "APPROVED" } })).not.toEqual([]);
  expect(check(part("PlotDetail"), { ...p, facts: [{ id: "x" }] })).not.toEqual([]);
  expect(check(answer("/cohorts/{cohortId}/events"), { events: [] })).not.toEqual([]);
});

test("played to the end, the recorded events give the state the server reports for every plot", () => {
  const { events } = read<{ events: PlotEvent[] }>("cohorts/coh_fixture_eu/events.json");
  const board = boardAt(events, events.length);
  const { features } = read<PlotCollection>("cohorts/coh_fixture_eu/plots.json");
  expect(features.length).toBe(55);
  for (const { properties: c } of features) {
    expect(board[c.id]).toMatchObject({ state: c.state, flags: c.flags, everFlagged: c.ever_flagged, verdict: c.verdict, rule: c.rule });
  }
});

test("every chain holds, every image exists and every underlined figure is the fact it names", async () => {
  let figures = 0, images = 0;
  for (const id of plotIds) {
    const p = read<PlotDetail>(`plots/${id}.json`), { links } = read<{ links: ChainLink[] }>(`plots/${id}/chain.json`);
    expect((await checkChain(links, id)).head).toBe(p.chain_head);
    for (const u of [...p.evidence, ...p.messages].flatMap((x) => x.blob_urls ?? [])) {
      const at = join(root, u.replace("/api/", ""));
      expect(existsSync(`${at}.jpg`) || existsSync(`${at}.png`)).toBe(true);
      images++;
    }
    for (const [k, spans] of Object.entries(p.narrative?.spans ?? {})) {
      for (const x of pieces((p.narrative as unknown as Record<string, string>)[k] ?? "", spans).filter((y) => y.factId)) {
        expect(x.text).toBe(p.facts.find((f) => f.id === x.factId)?.rendered);
        figures++;
      }
    }
  }
  expect(figures).toBeGreaterThan(20);
  expect(images).toBeGreaterThan(50);
});
