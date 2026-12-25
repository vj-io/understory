import { readFileSync } from "node:fs";
import { expect, test as base, type Page } from "@playwright/test";

export const json = (path: string) => JSON.parse(readFileSync(new URL(`../fixtures/api/${path}.json`, import.meta.url), "utf8"));

/** Every test fails on a script error or on anything the page's content policy refused. */
export const test = base.extend<{ faults: string[] }>({
  faults: [async ({ page }, use) => {
    const faults: string[] = [];
    page.on("pageerror", (e) => faults.push(`error: ${e.message}`));
    page.on("console", (m) => { if (/Content Security Policy|violates|React/i.test(m.text())) faults.push(m.text()); });
    await use(faults);
    expect(faults).toEqual([]);
  }, { auto: true }],
});
export { expect };

export const plots = json("cohorts/coh_fixture_eu/plots").features as { properties: { id: string; state: string; verdict: string | null; ever_flagged: boolean } }[];
export const plot = (state: string, verdict: string | null, i = 0) => plots.filter((p) => p.properties.state === state && p.properties.verdict === verdict)[i]?.properties.id as string;

export async function toEnd(page: Page) {
  const at = page.getByRole("slider", { name: "Position in the run" });
  await at.focus();
  await page.keyboard.press("End");
  await expect(page.getByRole("button", { name: "Play again" })).toBeVisible();
}

/** How far the page can be pushed sideways, and which boxes stick out of the window. */
export const overflow = (page: Page) => page.evaluate(() => {
  const wide = document.documentElement.clientWidth;
  const out = [...document.querySelectorAll<HTMLElement>("body *")].filter((e) => {
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.right <= wide + 1) return false;
    for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll|hidden|clip/.test(getComputedStyle(p).overflowX)) return false;
    return true;
  }).map((e) => `${e.tagName} ${e.textContent?.slice(0, 40)}`);
  return { by: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - wide, out: out.slice(0, 5) };
});

/** Text whose contrast with the flat colour behind it is below 4.5 (3 for large text), and how many were measured. */
export const contrast = (page: Page) => page.evaluate(() => {
  const c = document.createElement("canvas").getContext("2d", { willReadFrequently: true }) as CanvasRenderingContext2D;
  const rgba = (css: string) => { c.clearRect(0, 0, 1, 1); c.fillStyle = css; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return [d[0] ?? 0, d[1] ?? 0, d[2] ?? 0, (d[3] ?? 0) / 255] as const; };
  const light = (p: readonly number[]) => { const [r, g, b] = p.slice(0, 3).map((v) => { const s = v / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; }); return 0.2126 * (r ?? 0) + 0.7152 * (g ?? 0) + 0.0722 * (b ?? 0); };
  const low: string[] = []; let measured = 0, unmeasured = 0, worst = 21;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const el = n.parentElement as HTMLElement, text = n.textContent?.trim();
    if (!text || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || el.closest("script, style, option, .sr-only, [inert]")) continue;
    if (el.closest(":disabled")) continue;
    const style = getComputedStyle(el), svg = el instanceof SVGElement;
    let under: HTMLElement | null = el, bg: readonly number[] | null = null, faded = 1;
    for (; under; under = under.parentElement) {
      const s = getComputedStyle(under); faded *= Number(s.opacity);
      if (s.backgroundImage !== "none" || /^(IMG|CANVAS)$/.test(under.tagName)) break;
      const b = rgba(s.backgroundColor); if (b[3] > 0.99) { bg = b; break; }
      if (b[3] > 0) break;                     // see-through paint over something unknown
    }
    if (!under) bg = rgba("#fff");
    if (svg) {                                 // in a drawing the ground is the last solid box drawn before the text
      const t = el.getBoundingClientRect(), x = t.x + t.width / 2, y = t.y + t.height / 2;
      for (const box of el.closest("svg")?.querySelectorAll("rect") ?? []) {
        const b = box.getBoundingClientRect(), fill = rgba(getComputedStyle(box).fill);
        if (box.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING && b.left <= x && x <= b.right && b.top <= y && y <= b.bottom && fill[3] > 0.99) bg = fill;
      }
    }
    if (!bg || faded < 1) { unmeasured++; continue; }
    const fg = rgba(svg ? style.fill : style.color), a = light(fg), z = light(bg);
    const ratio = (Math.max(a, z) + 0.05) / (Math.min(a, z) + 0.05), px = parseFloat(style.fontSize), large = px >= 24 || (px >= 18.66 && Number(style.fontWeight) >= 700);
    measured++; worst = Math.min(worst, ratio);
    if (ratio < (large ? 3 : 4.5)) low.push(`${ratio.toFixed(2)} "${text.slice(0, 40)}"`);
  }
  return { low, measured, unmeasured, worst: Number(worst.toFixed(2)) };
});
