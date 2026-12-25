import type { PlotGeometry } from "./types";

export type Box = [west: number, south: number, east: number, north: number];

export function rings(g: PlotGeometry | null | undefined): number[][][] {
  if (!g || g.type === "Point") return [];
  return g.type === "Polygon" ? g.coordinates : g.coordinates.flat();
}

const usable = (p: number[] | undefined): p is [number, number] =>
  p !== undefined && Number.isFinite(p[0]) && Number.isFinite(p[1]);

export function points(g: PlotGeometry | null | undefined): [number, number][] {
  if (!g) return [];
  return (g.type === "Point" ? [g.coordinates] : rings(g).flat()).filter(usable);
}

export function boxOf(ps: [number, number][]): Box | null {
  if (!ps.length) return null;
  const lon = ps.map((p) => p[0]), lat = ps.map((p) => p[1]);
  return [Math.min(...lon), Math.min(...lat), Math.max(...lon), Math.max(...lat)];
}

export function centre(g: PlotGeometry | null | undefined): [number, number] | null {
  const b = boxOf(points(g));
  return b && [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
}

/** The plot's outline as an SVG path that fills a square of `size`, north up, with true proportions. */
export function outlinePath(g: PlotGeometry | null | undefined, size: number, pad = 2): string | null {
  const b = boxOf(rings(g).flat().filter(usable));
  if (!b) return null;
  const squeeze = Math.cos((((b[1] + b[3]) / 2) * Math.PI) / 180);
  const w = (b[2] - b[0]) * squeeze, h = b[3] - b[1];
  const k = (size - 2 * pad) / Math.max(w, h, 1e-9);
  const x0 = (size - w * k) / 2, y0 = (size - h * k) / 2;
  return rings(g).map((r) => r.filter(usable).map(([lon, lat], i) =>
    `${i ? "L" : "M"}${(x0 + (lon - b[0]) * squeeze * k).toFixed(1)} ${(y0 + (b[3] - lat) * k).toFixed(1)}`).join("") + "Z").join("");
}

/**
 * The tightest box that holds three plots in ten. Farms sit in a few groups kilometres apart: on a map fitted to most of
 * them each farm would be a dot, and here its outline can be seen.
 */
export function focusBox(all: [number, number][], share = 0.3): { box: Box; inside: number } | null {
  if (!all.length) return null;
  const k = Math.max(1, Math.ceil(all.length * share));
  let best: { near: [number, number][]; reach: number } | null = null;
  for (const c of all) {
    const d = all.map((p) => ({ p, d: Math.hypot(p[0] - c[0], p[1] - c[1]) })).sort((a, b) => a.d - b.d).slice(0, k);
    const reach = d[k - 1]?.d ?? 0;
    if (!best || reach < best.reach) best = { near: d.map((x) => x.p), reach };
  }
  const box = boxOf((best as { near: [number, number][] }).near) as Box;
  const inside = all.filter((p) => p[0] >= box[0] && p[0] <= box[2] && p[1] >= box[1] && p[1] <= box[3]).length;
  return { box, inside };
}
