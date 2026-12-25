import { expect, test } from "vitest";
import { locate } from "../src/lib/api";
import { day, duration, person, words } from "../src/lib/format";
import { focusBox, outlinePath } from "../src/lib/geo";

test("a recording is read from files named after the API path", () => {
  const at = (p: string) => locate(p, "/snapshot/");
  expect(at("/api/cohorts")).toBe("/snapshot/cohorts.json");
  expect(at("/api/cohorts/c1/events?limit=5000")).toBe("/snapshot/cohorts/c1/events.json");
  expect(at("/api/cohorts/c1/export.geojson")).toBe("/snapshot/cohorts/c1/export.geojson.json");
  expect(at("/api/regions/kodagu/overlays/jrc.png")).toBe("/snapshot/regions/kodagu/overlays/jrc.png");
  expect(at("/api/regions/kodagu/basemap/{z}/{x}/{y}.jpg")).toBe("/snapshot/regions/kodagu/basemap/{z}/{x}/{y}.jpg");
  expect(at("/api/blobs/abc")).toBe("/snapshot/blobs/abc");
  expect(at("/api/plots/p1/dossier?format=html")).toBe("/snapshot/plots/p1/dossier.html");
  expect(locate("/api/cohorts?x=1", null)).toBe("/api/cohorts?x=1");
});

test("dates, durations, codes and synthetic names", () => {
  expect(day("2026-12-29T23:59:59.999999+00:00")).toBe("29 Dec 2026");
  expect(day("not a date")).toBe("not a date");
  expect([850, 4200, 61_000, 7_260_000].map(duration)).toEqual(["850 ms", "4.2 s", "1 min 1 s", "2 h 1 min"]);
  expect(words("VILLAGE_MISMATCH")).toBe("Village mismatch");
  expect(person("Kaveri P. (synthetic)")).toEqual({ name: "Kaveri P.", synthetic: true });
  expect(person("Kaveri P.")).toEqual({ name: "Kaveri P.", synthetic: false });
});

test("the first map view holds the dense group and leaves far plots out", () => {
  const near = Array.from({ length: 8 }, (_, i) => [76 + i / 1000, 12.6] as [number, number]);
  const f = focusBox([...near, [75.3, 12.0], [76.2, 12.9]]);
  expect(f?.inside).toBeLessThanOrEqual(8);
  expect(f?.box[0]).toBeGreaterThanOrEqual(76);
  expect(focusBox([])).toBeNull();
});

test("an outline keeps its proportions and survives a broken corner", () => {
  const g = { type: "Polygon" as const, coordinates: [[[75, 0], [75.02, 0], [75.02, 0.01], [75, 0.01], [75, 0]]] };
  expect(outlinePath(g, 24, 2)).toBe("M2.0 17.0L22.0 17.0L22.0 7.0L2.0 7.0L2.0 17.0Z");
  expect(outlinePath({ type: "Point", coordinates: [75, 12] }, 24)).toBeNull();
  expect(outlinePath(null, 24)).toBeNull();
});

test("a duration never shows sixty of anything", () => {
  expect(duration(959_700)).toBe("16 min 0 s");
  expect(duration(59_600)).toBe("1 min 0 s");
  expect(duration(3_599_700)).toBe("1 h 0 min");
  expect(duration(86_399_000)).toBe("1 d 0 h");
  expect(duration(9_400)).toBe("9.4 s");
  expect(duration(181_000)).toBe("3 min 1 s");
});
