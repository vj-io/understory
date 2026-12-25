// Writes fixtures/api. Invented data for tests and for `npm run dev:mock`; see README.md.
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
import YAML from "yaml";

const here = dirname(fileURLToPath(import.meta.url)), repo = join(here, "../.."), out = join(here, "api");
const read = (p) => readFileSync(join(repo, p), "utf8");
const write = (p, data) => {
  mkdirSync(dirname(join(out, p)), { recursive: true });
  writeFileSync(join(out, p), typeof data === "string" || Buffer.isBuffer(data) ? data : JSON.stringify(data));
};
rmSync(out, { recursive: true, force: true });

let seed = 20261225;
const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 2 ** 32; };
const sha = (x) => createHash("sha256").update(x).digest("hex");
const id = (prefix, n) => `${prefix}_${sha(prefix + n).slice(0, 12)}`;
const canonical = (x) => Array.isArray(x) ? `[${x.map(canonical).join(",")}]`
  : x && typeof x === "object" ? `{${Object.keys(x).sort().map((k) => `${JSON.stringify(k)}:${canonical(x[k])}`).join(",")}}`
    : JSON.stringify(x);

const policy = YAML.parse(read("policy/adjudication.v1.yaml"));
const SEASONS = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026];
const T0 = Date.UTC(2026, 11, 25, 6, 30);
const stamp = (ms) => new Date(T0 + ms).toISOString().replace("Z", "000+00:00");

// ---------------------------------------------------------------- land ----

function area(ring) {
  const k = Math.cos((ring[0][1] * Math.PI) / 180) * 111320 * 110574;
  return Math.abs(ring.reduce((s, [x, y], i) => { const [u, v] = ring[(i + 1) % ring.length]; return s + x * v - u * y; }, 0) / 2) * k / 1e4;
}
const NAMES = ["Kaveramma", "Ponnappa", "Muthamma", "Chengappa", "Bollamma", "Devaiah", "Seethamma", "Ganapathy", "Akkamma",
  "Somaiah", "Neelamma", "Uthaiah", "Gowramma", "Kariappa", "Parvathi", "Nanjappa"];
const VILLAGES = ["Kushalnagar", "Somwarpet", "Shanivarasanthe", "Suntikoppa", "Madapura", "Hebbale", "Napoklu"];
const orchards = JSON.parse(read("data/candidates/osm_orchards_kodagu.geojson")).features
  .map((f) => ({ geometry: f.geometry, osm: f.properties.osm_way, ha: area(f.geometry.coordinates[0]) }))
  .filter((f) => f.ha >= 0.4 && f.ha <= 40);
const controls = JSON.parse(read("data/candidates/loss_controls_kodagu.geojson")).features
  .map((f) => ({ geometry: f.geometry, ha: area(f.geometry.coordinates[0]), ndvi: f.properties.mean_ndvi_2019_2026, control: f.properties }));

// What happens to each plot. Anything not named here screens clear.
const STORY = { 1201001189: "rebuttal", 406749896: "packaged", 93502721: "grower", 93250570: "contra" };
const CONTROL_STORY = ["upheld", "rejected", "failed", "straddle"];
const land = [
  ...orchards.map((o) => ({ ...o, story: STORY[o.osm] ?? "clear" })),
  ...CONTROL_STORY.map((story, i) => ({ ...controls[[0, 1, 4, 7][i]], story })),
];
land.filter((p) => p.story === "clear").slice(3, 5).forEach((p) => { p.story = "imprecise"; });
land.filter((p) => p.story === "clear").forEach((p, i) => { p.repair = i % 7 === 2 ? ["swap_axes"] : i % 11 === 3 ? ["close_rings"] : []; });

// ---------------------------------------------------------------- pictures ----

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 900, height: 1200 } });
await page.setContent("<canvas></canvas>");
const font = readFileSync(join(here, "../node_modules/@fontsource/hind-mysuru/files/hind-mysuru-kannada-400-normal.woff2")).toString("base64");
const blob = (bytes) => { const h = sha(bytes); write(`blobs/${h}`, bytes); return h; };

/** Draws ground that looks roughly like shade coffee from above. `bare` is a list of polygons without canopy. */
const picture = async (o) => Buffer.from((await page.evaluate((a) => {
  const c = document.querySelector("canvas"), g = c.getContext("2d");
  let s = a.seed; const r = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 2 ** 32; };
  c.width = c.height = a.size;
  g.fillStyle = a.ground; g.fillRect(0, 0, a.size, a.size);
  const wrap = (x, y, rad) => { for (const dx of a.tile ? [-a.size, 0, a.size] : [0]) for (const dy of a.tile ? [-a.size, 0, a.size] : [0]) { g.beginPath(); g.arc(x + dx, y + dy, rad, 0, 7); g.fill(); } };
  for (let i = 0; i < a.size * a.size / 26; i++) {
    const l = 20 + r() * 17 + a.dry * 8;
    g.fillStyle = `hsl(${92 + r() * 34 - a.dry * 26} ${24 + r() * 16}% ${l}%)`;
    wrap(r() * a.size, r() * a.size, 1.5 + r() * 4.6 * a.grain);
  }
  for (const poly of a.bare) {
    g.save(); g.beginPath(); poly.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); g.clip();
    g.fillStyle = "#8f7350"; g.globalAlpha = a.bareness; g.fillRect(0, 0, a.size, a.size);
    for (let i = 0; i < 700; i++) { g.fillStyle = `hsl(${28 + r() * 16} ${28 + r() * 14}% ${38 + r() * 22}%)`; g.fillRect(r() * a.size, r() * a.size, 3 + r() * 6, 2 + r() * 3); }
    g.restore();
  }
  for (const line of a.lines) { g.strokeStyle = "#a08a68"; g.lineWidth = 2.2; g.beginPath(); line.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.stroke(); }
  g.font = "600 11px monospace"; g.fillStyle = "rgba(255,255,255,.75)"; g.fillText("FIXTURE", 6, a.size - 7);
  return c.toDataURL("image/jpeg", 0.62).split(",")[1];
}, { ground: "#2f4527", dry: 0, grain: 1, bare: [], bareness: 1, lines: [], tile: false, ...o })), "base64");

const layer = async (blobs, colour, size = 768) => Buffer.from((await page.evaluate((a) => {
  const c = document.querySelector("canvas"), g = c.getContext("2d");
  c.width = c.height = a.size; g.clearRect(0, 0, a.size, a.size); g.fillStyle = a.colour;
  g.globalCompositeOperation = "copy"; g.fillStyle = "transparent"; g.fillRect(0, 0, a.size, a.size);
  g.globalCompositeOperation = "source-over"; g.fillStyle = a.colour;
  g.beginPath(); for (const [x, y, rad] of a.blobs) { g.moveTo(x * a.size + rad * a.size, y * a.size); g.arc(x * a.size, y * a.size, rad * a.size, 0, 7); } g.fill("nonzero");
  return c.toDataURL("image/png").split(",")[1];
}, { blobs, colour, size })), "base64");

async function record(plot, name, village, extent) {
  await page.setContent(`<style>@font-face{font-family:K;src:url(data:font/woff2;base64,${font})}
    body{margin:0;background:#e9e2cf;font:17px/1.7 K,Hind,sans-serif;color:#25221b;width:640px;height:820px;position:relative;overflow:hidden}
    main{padding:44px 48px}h1{font-size:23px;margin:0 0 4px}table{border-collapse:collapse;width:100%;margin-top:18px}
    td,th{border:1px solid #6c6654;padding:5px 9px;text-align:left}b{font-weight:400;color:#57523f}
    i{position:absolute;left:-60px;width:780px;text-align:center;font:700 25px sans-serif;color:rgba(150,30,40,.34);transform:rotate(-31deg)}</style>
    <main><h1>ಮಾದರಿ ಪಹಣಿ</h1><b>Sample land record (fixture)</b>
    <table><tr><td><b>ಗ್ರಾಮ</b> Village</td><td>${village}</td></tr><tr><td><b>ಹೆಸರು</b> Holder</td><td>${name}</td></tr>
    <tr><td>Survey number</td><td>${plot % 90 + 10}/2</td></tr><tr><td><b>ವಿಸ್ತೀರ್ಣ</b> Extent</td><td>${extent}</td></tr></table>
    <table><tr><th>Year</th><th><b>ಬೆಳೆ</b> Crop</th></tr><tr><td>2017-18</td><td>ಕಾಫಿ</td></tr><tr><td>2018-19</td><td>ಕಾಫಿ</td></tr><tr><td>2019-20</td><td>ಕಾಫಿ</td></tr></table></main>
    <i style="top:250px">SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD</i><i style="top:520px">SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD</i>`);
  await page.evaluate(() => document.fonts.ready);
  const png = await page.screenshot({ clip: { x: 0, y: 0, width: 640, height: 820 }, type: "jpeg", quality: 60 });
  await page.setContent("<canvas></canvas>");
  return blob(png);
}

// ---------------------------------------------------------------- one plot ----

const flaggedLand = land.filter((p) => ["rebuttal", "packaged", "grower"].includes(p.story));
const cards = [], events = [];
const MARGIN_M = 300, SIZE = 320;

function frame(ring) {
  const lon = ring.map((p) => p[0]), lat = ring.map((p) => p[1]);
  const cx = (Math.min(...lon) + Math.max(...lon)) / 2, cy = (Math.min(...lat) + Math.max(...lat)) / 2;
  const kx = 111320 * Math.cos((cy * Math.PI) / 180), ky = 110574;
  const half = Math.max((Math.max(...lon) - cx) * kx, (Math.max(...lat) - cy) * ky) + MARGIN_M;
  const px = ([x, y]) => [SIZE / 2 + ((x - cx) * kx / half) * SIZE / 2, SIZE / 2 - ((y - cy) * ky / half) * SIZE / 2].map((v) => +v.toFixed(1));
  return { bounds: [cx - half / kx, cy - half / ky, cx + half / kx, cy + half / ky].map((v) => +v.toFixed(6)), px, half };
}

async function build(p, n) {
  const pid = id("plt", n), ring = p.geometry.coordinates[0], key = sha(canonical([p.geometry, +p.ha.toFixed(2)]));
  const name = `${NAMES[n % NAMES.length]} ${"BCDKMNPT"[(n * 5) % 8]}. (synthetic)`, village = VILLAGES[n % VILLAGES.length], ha = +p.ha.toFixed(2);
  const flagged = !["clear", "imprecise", "failed"].includes(p.story);
  const log = [], facts = [], evidence = [], messages = [];
  let t = 400 + Math.floor(n / 4) * 2600 + (n % 4) * 350, prev = "0".repeat(64);
  const ev = (type, actor, payload, from = null, to = null, wait = 60 + rnd() * 500) => {
    t += wait;
    const e = { plot_id: pid, seq: log.length + 1, type, actor, from_state: from, to_state: to, payload, created_at: stamp(Math.round(t)) };
    const body = canonical(e), hash = sha(prev + body);
    log.push({ ...e, prev_hash: prev, hash, body }); prev = hash;
  };
  const step = (s, actor, ms) => { ev("AGENT_STEP", actor, { step: s, status: "started", attempt: 1 }); return () => ev("AGENT_STEP", actor, { step: s, status: "finished", latency_ms: Math.round(ms) }, null, null, ms); };
  const tool = (name, kind, actor, why, payload, factRows, blobs, ms) => {
    ev("TOOL_CALL", actor, { tool: name, args: {}, why, status: "started" });
    const eid = id("ev", `${n}${name}${evidence.length}`);
    const rows = factRows.map(([i, value, unit = "", decimals = 2]) => ({ id: i, value, unit, decimals, source: eid }));
    const full = { ...payload, args: {}, geometry_key: key, source: "fixture", facts: rows };
    ev("EVIDENCE_ADDED", actor, { tool: name, kind, evidence_id: eid, latency_ms: Math.round(ms), source: "fixture", payload_sha256: sha(canonical(full)), blob_ids: blobs, facts: Object.fromEntries(rows.map((f) => [f.id, f.value])) }, null, null, ms);
    evidence.push({ id: eid, kind, tool: `${name}@1.0`, payload: full, blob_urls: blobs.map((b) => `/api/blobs/${b}`), created_at: log.at(-1).created_at });
    for (const f of rows) {
      const text = typeof f.value === "number" && !Number.isInteger(f.value) || f.unit === "ha" ? Number(f.value).toFixed(f.decimals) : String(f.value);
      facts.push({ id: f.id, value: f.value, unit: f.unit, rendered: `${text} ${f.unit}`.trim(), source: eid });
    }
    return eid;
  };
  const fact = (i) => facts.find((f) => f.id === i)?.rendered ?? "?";
  const say = (template) => {                  // the renderer in dossier/claims.py, in code points
    let text = "", last = 0; const spans = [];
    for (const m of template.matchAll(/\[\[f:([a-z0-9_.]+)\]\]/g)) {
      text += template.slice(last, m.index); const start = [...text].length; text += fact(m[1]);
      spans.push({ start, end: [...text].length, fact_id: m[1] }); last = m.index + m[0].length;
    }
    return [text + template.slice(last), spans];
  };

  const card = { id: pid, producer_name: name, village, declared_area_ha: ha, state: "RECEIVED", flags: [], verdict: null, rule: null, ever_flagged: false };
  const detail = { decision: null, narrative: null, challenge: null, open_requests: [], reviews: [], precedents: [] };
  const move = (to, payload = {}, actor = "supervisor") => { ev("STATE_CHANGED", actor, payload, log.length ? card.state : null, to); card.state = to; };

  move("RECEIVED", { note: "submission received" });
  let done = step("intake", "intake", 700 + rnd() * 1800);
  ev("AGENT_STEP", "intake", { step: "intake", status: "read", model: "claude-haiku-5-5", coordinates_read: ring.length, area_text: `${ha} ha` });
  done(); move("NORMALIZED", { problems: [] }, "intake");

  const awaitGrower = (kind, why, kannada, gloss) => {
    detail.open_requests = [{ kind, why, text: null }];
    ev("MESSAGE", "liaison", { direction: "out", message_id: n, language: "kn", body: kannada, english_gloss: gloss });
    messages.push({ direction: "out", language: "kn", body: kannada, english_gloss: gloss, blob_urls: [], created_at: log.at(-1).created_at });
  };

  if (p.story === "failed") {
    for (let a = 1; a <= 4; a++) ev("ERROR", "supervisor", { step: "geo", attempt: a, error: "OperationalError: the database closed the connection", outcome: a < 4 ? "retrying in 8 s" : "dead-lettered" }, null, null, 4000);
    move("FAILED", { step: "geo" });
  } else if (p.story === "imprecise") {
    move("GEO_INVALID", { issues: [{ code: "PRECISION_BELOW_6DP", severity: "error", message: "coordinates have 4 decimals", data: {} }], tried: [] }, "surveyor");
    move("AWAITING_FARMER", { waiting_for: ["corner_coordinates"], why: "PRECISION_BELOW_6DP" }, "surveyor");
    awaitGrower("corner_coordinates", "PRECISION_BELOW_6DP", "ನಮಸ್ಕಾರ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ತೋಟದ ಪ್ರತಿ ಮೂಲೆಯ ಸ್ಥಳ ಕಳುಹಿಸಿ.", "Hello. Please send the location of each corner of your plot.");
  } else {
    done = step("geo", "surveyor", 300 + rnd() * 500); done();
    move("GEO_VALID", { issues_found: p.repair?.length ? ["AXES_SWAPPED"] : [], repairs: p.repair ?? [], overlaps: [] }, "surveyor");
    const forest = { rebuttal: 0.78, packaged: 0.52, grower: 0.62 }[p.story] ?? 0, tree = p.control ? 0.91 : +(0.93 + rnd() * 0.07).toFixed(2);
    const loss = p.control ? p.control.persistent_loss_ha : p.story === "contra" ? 0.53 : 0;
    const common = loss >= 0.05 ? ["LOSS_AFTER_CUTOFF"] : [];
    const under = { eu_map: [...(forest >= 0.1 ? ["FOREST_2020_OVERLAP"] : []), ...common], tree_cover: [...(tree >= 0.1 ? ["FOREST_2020_OVERLAP"] : []), ...common] };
    const screened = tool("screen", "screening", "lens", "", { flags: under.eu_map, profile: "eu_map", forest_layer: "jrc_gfc2020_v3", shape: "polygon", area_ha: ha, forest_frac: { jrc_gfc2020_v3: forest, esa_worldcover_2020_tree: tree }, flagged_under: under, loss_after_cutoff_ha: loss, loss_ha_by_year: { 2023: loss }, loss_layer: "umd_gfc_v1_13_lossyear" },
      [["screen.forest_overlap_pct", +(forest * 100).toFixed(1), "%", 1], ["screen.loss_after_cutoff_ha", loss, "ha"], ["screen.forest_layer", "jrc_gfc2020_v3"], ["screen.area_ha", ha, "ha"]], [], 200 + rnd() * 700);
    Object.assign(card, { flags: under.eu_map, ever_flagged: under.eu_map.length > 0 });
    move(flagged ? "SCREENED_FLAGGED" : "SCREENED_CLEAR", { flags: under.eu_map, layer: "jrc_gfc2020_v3", evidence_id: screened }, "lens");
  }

  if (flagged) {
    const first = { upheld: 2024, rejected: 2024, straddle: 2021 }[p.story] ?? null;
    const ndvi = p.story === "straddle" ? [0.78, 0.8, 0.42, 0.4, 0.44, 0.41, 0.46, 0.45] : p.ndvi ?? (p.story === "contra" ? [0.78, 0.83, 0.82, 0.8, 0.41, 0.66, 0.74, 0.77] : [0.79, 0.84, 0.83, 0.83, 0.79, 0.84, 0.86, 0.83]);
    const valid = SEASONS.map((s) => (s === 2022 && p.story === "rebuttal" ? 0.41 : +(0.9 + rnd() * 0.1).toFixed(2)));
    const series = SEASONS.map((s, i) => (s === 2023 && p.story === "packaged" ? null : ndvi[i]));
    const f = frame(ring), px = ring.map(f.px), mid = px.reduce((a, q) => [a[0] + q[0] / px.length, a[1] + q[1] / px.length], [0, 0]);
    const patch = px.map(([x, y]) => [mid[0] + (x - mid[0]) * 0.82 + 6, mid[1] + (y - mid[1]) * 0.7]);
    const loss = p.control?.persistent_loss_ha ?? 0, dip = p.control?.transient_ha ?? (p.story === "contra" ? 0.61 : 0.02);

    done = step("evidence", "scout", 900);
    ev("AGENT_STEP", "scout", { step: "evidence", status: "planned", model: "claude-haiku-5-5", round: 1, done: false, requests: [{ tool: "s2_timeseries", args: {}, why: "canopy series before and after the cutoff" }, { tool: "s2_chips", args: {}, why: "images for the reviewer" }] });
    const cells = 26;
    await page.evaluate((a) => { const c = document.querySelector("canvas"); c.width = c.height = a.cells; }, { cells });
    const change = Buffer.from((await page.evaluate((a) => {
      const c = document.querySelector("canvas"), g = c.getContext("2d"); g.clearRect(0, 0, a.cells, a.cells);
      const inside = (x, y, q) => q.reduce((r, [u, v], i) => { const [w, z] = q[(i + 1) % q.length]; return (v > y) !== (z > y) && x < ((w - u) * (y - v)) / (z - v) + u ? !r : r; }, false);
      for (let i = 0; i < a.cells; i++) for (let j = 0; j < a.cells; j++) {
        const x = (i + .5) / a.cells * a.size, y = (j + .5) / a.cells * a.size;
        if (!inside(x, y, a.px)) continue;
        if (a.loss && inside(x, y, a.patch)) g.fillStyle = "rgba(214,32,32,.82)"; else if (a.dip && inside(x, y, a.patch)) g.fillStyle = "rgba(255,140,0,.82)"; else if ((i * 7 + j * 13) % 41 === 0) g.fillStyle = "rgba(255,221,87,.6)"; else continue;
        g.fillRect(i, j, 1, 1);
      }
      return c.toDataURL("image/png").split(",")[1];
    }, { cells, size: SIZE, px, patch, loss: !!first, dip: p.story === "contra" })), "base64");
    const facts2 = [["s2.persistent_loss_ha", loss, "ha"], ["s2.largest_patch_ha", p.control?.largest_patch_ha ?? 0, "ha"], ...(first ? [["s2.first_loss_season", first]] : []), ["s2.transient_dip_ha", dip, "ha"], ["s2.unconfirmed_loss_ha", 0.03, "ha"], ["s2.opened_then_greened_ha", p.story === "contra" ? 0.47 : 0, "ha"], ["s2.post_seasons_valid", valid.slice(2).filter((v) => v >= 0.6).length], ["s2.canopy_baseline_pct", 98.6, "%", 1], ["s2.first_season", 2019], ["s2.latest_season", 2026], ["s2.ndvi_baseline", +((ndvi[0] + ndvi[1]) / 2).toFixed(3), "", 2], ["s2.ndvi_latest", ndvi[7], "", 2]];
    const seriesId = tool("s2_timeseries", "s2_timeseries", "scout", "canopy series before and after the cutoff", {
      change: { baseline_valid: true, post_seasons_valid: 6, valid_frac_by_season: Object.fromEntries(SEASONS.map((s, i) => [s, valid[i]])), canopy_frac_baseline: 0.99, persistent_loss_ha: loss, largest_persistent_patch_ha: loss, material_persistent_loss: !!first, first_loss_season: first, transient_dip_ha: dip, unconfirmed_loss_ha: 0.03, plot_area_ha: ha },
      seasons: SEASONS, mean_ndvi: Object.fromEntries(SEASONS.map((s, i) => [s, series[i]])), opened_then_greened_ha: p.story === "contra" ? 0.47 : 0, contradictions: p.story === "contra" ? ["CANOPY_OPENED_THEN_GREENED"] : [], low_pixel_warning: false,
      scene_ids: Object.fromEntries(SEASONS.map((s) => [s, [`S2A_43PEP_${s}0118_0_L2A`, `S2B_43PEP_${s}0212_0_L2A`]])), scenes_failed: [], tile: "43PEP", bounds: f.bounds, outline_px: [px.map(([x, y]) => [+(x / SIZE * cells).toFixed(2), +(y / SIZE * cells).toFixed(2)])], size_px: [cells, cells],
    }, facts2, [blob(change)], 9000 + rnd() * 26000);
    const shown = SEASONS.filter((s) => !(s === 2023 && p.story === "packaged") && !(s === 2022 && p.story === "straddle")), chips = [], ids = [];
    for (const s of shown) {
      const i = SEASONS.indexOf(s), opened = first ? s >= first : p.story === "contra" && s >= 2023 && s <= 2024;
      ids.push(blob(await picture({ size: SIZE, seed: 1000 + n, dry: (0.88 - (first || p.story === "contra" ? 0.83 : ndvi[i])) * 3, bare: opened ? [patch] : [], bareness: p.story === "contra" && s === 2024 ? 0.35 : 0.9, lines: [[[0, 60 + n % 40], [120, 90], [SIZE, 40]], [[210, 0], [230, 120], [200, SIZE]]] })));
      chips.push({ season: s, scene_id: `S2B_43PEP_${s}0212_0_L2A`, date: `${s}-0${1 + i % 3}-1${i}`, cloud_pct: +(rnd() * 3).toFixed(1) });
    }
    tool("s2_chips", "s2_chips", "scout", "images for the reviewer", { chips, bounds: f.bounds, outline_px: [px], size_px: [SIZE, SIZE], seasons_unread: p.story === "straddle" ? [2022] : [] }, chips.map((c) => [`s2.chip.${c.season}.scene_date`, c.date]), ids, 3000 + rnd() * 5000);
    tool("landcover_context", "landcover", "lens", "what other maps say about this plot", { worldcover: { "tree cover": 0.97, cropland: 0.03 }, mapped_landuse_nearby: "orchard" }, [["ctx.worldcover_tree_pct", 97, "%", 1]], [], 200);
    tool("neighbour_consistency", "neighbours", "lens", "how adjoining plots were assessed", { neighbours: [{ plot_id: id("plt", 9), distance_m: 140, flagged: false, verdict: null }] }, [["ctx.neighbours_flagged", 0], ["ctx.neighbours_rebutted", 0]], [], 90);
    done(); move("EVIDENCE_READY", { round: 1, unavailable: [] }, "scout");

    const documents = [];
    if (["rebuttal", "packaged", "rejected", "grower"].includes(p.story)) {
      move("ADJUDICATED", {}, "adjudicator");
      move("AWAITING_FARMER", { waiting_for: ["land_record"], why: "no record dated on or before the cutoff", verdict: "NEEDS_EVIDENCE", rule: "R-NEED", reasons: ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "DOCUMENTARY_EVIDENCE_BELOW_THRESHOLD"] }, "adjudicator");
      Object.assign(card, { verdict: "NEEDS_EVIDENCE", rule: "R-NEED" });
      detail.decision = { verdict: "NEEDS_EVIDENCE", rule: "R-NEED", reasons: ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "DOCUMENTARY_EVIDENCE_BELOW_THRESHOLD"], actions: ["REQUEST_DOCUMENTS"], evidence_score: 0, policy_version: 1, moved_by_model: false, policy_verdict: "NEEDS_EVIDENCE", contradictions: [], documents: [] };
      awaitGrower("land_record", "no record dated on or before the cutoff", "ನಮಸ್ಕಾರ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪಹಣಿಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ಕಳುಹಿಸಿ.", "Hello. Please send a clear photo of your land record (Pahani).");
    }
    if (["rebuttal", "packaged", "rejected"].includes(p.story)) {
      const bare = name.replace(" (synthetic)", ""), acres = Math.floor(ha / 0.40468564), guntas = Math.round((ha / 0.40468564 - acres) * 40);
      const doc = await record(n, bare, village, `${acres}-${String(guntas).padStart(2, "0")}-00`);
      ev("MESSAGE", "grower", { direction: "in", message_id: 100 + n, body: "ಪಹಣಿ ಕಳುಹಿಸಿದ್ದೇನೆ.", blob_ids: [doc] }, null, null, 1_500_000 + rnd() * 900_000);
      messages.push({ direction: "in", language: "kn", body: "ಪಹಣಿ ಕಳುಹಿಸಿದ್ದೇನೆ.", english_gloss: "I have sent the Pahani.", blob_urls: [`/api/blobs/${doc}`], created_at: log.at(-1).created_at });
      move("EVIDENCE_READY", { why: "the grower sent a file" }, "liaison");
      done = step("evidence", "scout", 400);
      const docId = tool("read_document", "land_record", "archivist", "sent with the plot or by the grower", { extraction: { document_type: "rtc_pahani", script: "kn", holder_names: [bare], village, survey_number: `${n % 90 + 10}/2`, extent_text: `${acres}-${guntas}-00`, extent_system: "acre_gunta", crop_entries: [2018, 2019, 2020].map((y) => ({ crop: "ಕಾಫಿ", crop_normalised: "coffee", crop_year: `${y - 1}-${String(y).slice(2)}`, year_end: y })), issue_date: null, registration_number: null, illegible: ["issue_date"], is_marked_synthetic: true } }, [], [doc], 5200);
      documents.push({ n: 1, evidence_id: docId, blob_id: doc, kind: "land_record_crop_entry", counted: true, contradictions: [], holder_match: "match", village_match: "match", extent_ha: ha, extent_vs_plot_ratio: 1, latest_crop_year: 2020, on_or_before_cutoff: true, issue_date: null, synthetic: true });
      for (const [k, value, unit] of [["kind", "land_record_crop_entry", ""], ["extent_ha", ha, "ha"], ["extent_vs_plot_ratio", 1.0, ""], ["latest_crop_year_on_or_before_cutoff", 2020, ""]]) facts.push({ id: `doc.1.${k}`, value, unit, rendered: `${unit === "ha" || k.endsWith("ratio") ? Number(value).toFixed(2) : value} ${unit}`.trim(), source: docId });
      done();
    }
    const V = { rebuttal: ["REBUTTAL_READY", "R-REBUT", ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "PLANTATION_USE_DOCUMENTED_BEFORE_CUTOFF"]], contra: ["INCONCLUSIVE", "R-CONTRA", ["NO_PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF", "CANOPY_OPENED_THEN_GREENED"]], upheld: ["FLAG_UPHELD", "R-UPHOLD", ["PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF"]], straddle: ["INCONCLUSIVE", "R-DATE", ["CHANGE_DATE_STRADDLES_CUTOFF"]] };
    V.packaged = V.rebuttal; V.rejected = V.upheld;
    if (V[p.story]) {
      const [verdict, rule, reasons] = V[p.story], unavailable = p.story === "straddle";
      detail.decision = { verdict, rule, reasons, actions: ["HUMAN_REVIEW"], evidence_score: documents.length ? 2 : 0, policy_version: 1, moved_by_model: false, policy_verdict: verdict, contradictions: p.story === "contra" ? ["CANOPY_OPENED_THEN_GREENED"] : [], documents, ...(unavailable ? { narrative_unavailable: "narrative unavailable" } : {}) };
      if (!unavailable) {
        const steady = !first;
        const parts = {
          opinion_reason: "The measured series and the record point the same way.",
          summary: steady ? "Canopy over this plot stayed closed from [[f:s2.first_season]] to [[f:s2.latest_season]]. Persistent loss measured after the cutoff is [[f:s2.persistent_loss_ha]]." : "Canopy was lost inside the plot and did not come back. The loss covers [[f:s2.persistent_loss_ha]] and is first seen in season [[f:s2.first_loss_season]], so the flag stands.",
          canopy_assessment: steady ? "Mean dry-season NDVI was [[f:s2.ndvi_baseline]] before the cutoff and [[f:s2.ndvi_latest]] in the latest season. [[f:s2.post_seasons_valid]] seasons after the cutoff had enough clear pixels. A dip over [[f:s2.transient_dip_ha]] recovered." : "Mean dry-season NDVI fell from [[f:s2.ndvi_baseline]] to [[f:s2.ndvi_latest]]. The largest connected patch is [[f:s2.largest_patch_ha]].",
          documentary_assessment: documents.length ? "The land record lists coffee up to crop year [[f:doc.1.latest_crop_year_on_or_before_cutoff]]. Its recorded extent of [[f:doc.1.extent_ha]] is consistent with the mapped boundary." : "No document has been received for this plot.",
        };
        const spans = {}; for (const k of Object.keys(parts)) [parts[k], spans[k]] = say(parts[k]);
        detail.narrative = { opinion: verdict, ...parts, limitations: ["A satellite sees the canopy, not what grows beneath it.", "Pixels are ten metres wide, so clearing smaller than a few pixels can be missed.", "The land record was read from a photo and has not been checked with the issuing office."], cited_evidence: [seriesId, ...documents.map((d) => d.evidence_id)], spans };
        ev("AGENT_STEP", "adjudicator", { step: "adjudicate", status: "explained", model: "claude-sonnet-5-6", opinion: verdict, policy_verdict: verdict, verdict_after_valve: verdict, opinion_accepted: false }, null, null, 6400);
      }
      if (verdict === "REBUTTAL_READY") {
        detail.challenge = { findings: p.story === "rebuttal" ? [] : [{ code: "OTHER", detail: "The record's issue date could not be read. It does not change the crop years.", evidence_ids: [documents[0].evidence_id] }], stands: true, model: "claude-sonnet-5-6" };
        ev("AGENT_STEP", "challenger", { step: "adjudicate", status: "challenged", ...detail.challenge }, null, null, 5100);
      }
      Object.assign(card, { verdict, rule }); detail.open_requests = [];
      move("ADJUDICATED", {}, "adjudicator"); move("IN_REVIEW", { verdict, rule, reasons }, "adjudicator");
      detail.precedents = p.story === "upheld" ? [{ features: { flags: ["LOSS_AFTER_CUTOFF"], rule: "R-UPHOLD", persistent_loss_ha: 1.58 }, verdict: "FLAG_UPHELD", decision: "reject", justification: "Loss is inside the boundary and no replanting permit was offered." }] : [];
    }
    if (p.story === "packaged" || p.story === "rejected") {
      const ok = p.story === "packaged", why = ok ? "Canopy is continuous and the land record lists coffee before the cutoff." : "Clearing is visible inside the boundary after the cutoff and the record does not explain it.";
      ev("REVIEW", "reviewer:demo", { decision: ok ? "approve" : "reject", justification: why, verdict_at_review: card.verdict, override: false }, null, null, 240_000);
      detail.reviews = [{ reviewer: "demo", decision: ok ? "approve" : "reject", justification: why, verdict_at_review: card.verdict, created_at: log.at(-1).created_at }];
      move(ok ? "APPROVED" : "REJECTED", { decision: ok ? "approve" : "reject" }, "reviewer:demo");
      if (ok) move("PACKAGED", { export_check: "passed" }, "clerk");
    }
  } else if (p.story === "clear") { move("PACKAGED", { export_check: "passed" }, "clerk"); }

  card.updated_at = log.at(-1).created_at;
  cards.push({ type: "Feature", geometry: p.geometry, properties: card, story: p.story });
  const shown = log.map(({ body: _, ...e }) => e);
  events.push(...shown);
  write(`plots/${pid}/chain.json`, { plot_id: pid, links: log.map(({ seq, prev_hash, body, hash }) => ({ seq, prev_hash, body, hash })) });
  write(`plots/${pid}.json`, { card, cohort_id: COHORT, region: "kodagu", producer_ref: `M-${1000 + n}`, subdistrict: "Somwarpet", district: "Kodagu", mapped_area_ha: ha, geometry: p.geometry, submission: { source: `growers.csv row ${n + 2}`, fields: { "Grower name": name, Village: village, Area: `${ha} ha` }, source_decimals: 6, documents: [] }, ...detail, revisions: [{ revision: 1, origin: "intake", geometry: p.geometry, declared_area_ha: ha, created_at: log[0].created_at }, ...(p.repair?.length ? [{ revision: 2, origin: `repair:${p.repair}`, geometry: p.geometry, declared_area_ha: ha, created_at: log[4].created_at }] : [])], facts, evidence, events: shown, messages, chain_verified: true, chain_head: prev });
  if (detail.decision) write(`plots/${pid}/dossier.html`, `<!doctype html><html lang="en"><title>Dossier (fixture)</title><body style="font:16px system-ui;max-width:44rem;margin:3rem auto;color:#17211b;background:#fbfaf5"><h1>Evidence dossier (fixture)</h1><p>${name}, ${village}. Rule ${card.rule}.</p><p>Event-chain fingerprint: <code>${prev}</code></p><footer>Prepared with Understory. Evidence summary for due diligence; not a determination of legal compliance.</footer></body></html>`);
}

// ---------------------------------------------------------------- the rest ----

const COHORT = "coh_fixture_eu", LIVE = "coh_fixture_live";
for (const [n, p] of land.entries()) await build(p, n);
events.sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) || (a.plot_id < b.plot_id ? -1 : a.plot_id > b.plot_id ? 1 : a.seq - b.seq));
const count = (key) => cards.reduce((m, c) => { const v = c.properties[key]; if (v) m[v] = (m[v] ?? 0) + 1; return m; }, {});
const summary = { id: COHORT, name: "Kodagu growers (fixture)", region: "kodagu", commodity: "coffee", is_demo: true, plots: cards.length, by_state: count("state"), by_verdict: count("verdict"), flagged: cards.filter((c) => c.properties.ever_flagged).length, profile: "eu_map", policy_version: 1, recorded_at: stamp(3_600_000 * 2), created_at: stamp(0) };
const strip = ({ story: _, ...f }) => f;
write(`cohorts/${COHORT}.json`, summary);
write(`cohorts/${COHORT}/plots.json`, { type: "FeatureCollection", features: cards.map(strip) });
write(`cohorts/${COHORT}/events.json`, { events, next: null });
write(`cohorts/${COHORT}/export.geojson.json`, { type: "FeatureCollection", features: cards.filter((c) => c.properties.state === "PACKAGED").map((c) => ({ type: "Feature", geometry: c.geometry, properties: { ProducerName: c.properties.producer_name, ProducerCountry: "IN", ProductionPlace: c.properties.village, Area: c.properties.declared_area_ha } })) });

// A second cohort that is still running: the mock server releases its events one by one.
const liveOf = ["rebuttal", "clear", "contra", "imprecise", "upheld"].map((s) => cards.find((c) => c.story === s));
const rename = new Map(liveOf.map((c, i) => [c.properties.id, id("plt", `live${i}`)]));
const liveCards = liveOf.map((c) => ({ ...strip(c), properties: { ...c.properties, id: rename.get(c.properties.id) } }));
write(`cohorts/${LIVE}.json`, { ...summary, id: LIVE, name: "Live run on five plots (fixture)", plots: 5, by_state: { RECEIVED: 5 }, by_verdict: {}, flagged: 0, recorded_at: null });
write(`cohorts/${LIVE}/plots.json`, { type: "FeatureCollection", features: liveCards });
write(`cohorts/${LIVE}/events.json`, { events: events.filter((e) => rename.has(e.plot_id)).map((e) => ({ ...e, plot_id: rename.get(e.plot_id) })), next: null });
write("cohorts.json", [summary, JSON.parse(readFileSync(join(out, `cohorts/${LIVE}.json`), "utf8"))]);

write("healthz.json", { status: "ok", db: true, queue_depth: 0, oldest_job_age_s: 0, region: "kodagu", policy_version: 1, models_enabled: true, demo_mode: true, breakers: { anthropic: "closed" } });
write("policy.json", { policy, transitions: { IN_REVIEW: ["APPROVED", "REJECTED", "EVIDENCE_READY"], SCREENED_CLEAR: ["PACKAGED"], PACKAGED: [], REJECTED: [] } });
write("metrics.json", { plots_total: 111, plots_per_hour: 111.1, stage_latency_ms: { intake: { p50: 1111, p95: 2222, n: 55 }, geo: { p50: 333, p95: 555, n: 55 }, screen: { p50: 444, p95: 888, n: 53 }, evidence: { p50: 22222, p95: 44444, n: 14 }, adjudicate: { p50: 11111, p95: 22222, n: 9 } }, tokens_per_plot: { intake: 1111, scout: 2222, archivist: 3333, adjudicator: 4444, challenger: 3333, liaison: 1111 }, cost_per_plot_usd: null, llm_outcomes: { ok: 111, schema_repair: 2, rate_limited: 1 }, tool_outcomes: { ok: 99, fallback: 1, error: 4 }, cache_hit_rate: 0.11, retries: 4, dead_jobs: 1, models_enabled: true });
const b = [75.35, 12, 76.2, 12.85], rel = (p) => { const [x, y] = p.geometry.coordinates[0][0]; return [(x - b[0]) / 0.85, (b[3] - y) / 0.85]; };
const scatter = (n, r0, r1) => Array.from({ length: n }, () => [rnd() * 0.8, rnd(), r0 + rnd() * (r1 - r0)]);
const away = land.filter((p) => !flaggedLand.includes(p)).map(rel);
const eu = [...scatter(90, 0.01, 0.05).filter(([x, y, r]) => !away.some(([u, v]) => Math.hypot(u - x, v - y) < r + 0.012)), ...flaggedLand.map((p) => [...rel(p), 0.004])];
write("regions/kodagu/overlays/jrc_gfc2020_v3.png", await layer(eu, "rgba(38,92,60,.62)"));
write("regions/kodagu/overlays/esa_worldcover_2020_tree.png", await layer([...scatter(700, 0.02, 0.05), ...land.map((p) => [...rel(p), 0.012])], "rgba(120,168,110,.6)"));
write("regions/kodagu/overlays/umd_gfc_v1_13_lossyear.png", await layer([...land.filter((p) => p.control || p.story === "contra").map((p) => [...rel(p), 0.003]), ...scatter(60, 0.001, 0.003)], "rgba(178,24,43,.85)"));
for (let i = 0; i < 4; i++) write(`regions/kodagu/basemap/tile-${i}.jpg`, await picture({ size: 256, seed: 77 + i, tile: true, grain: 1.2 }));
const overlay = (i, label) => ({ id: i, label, url: `/api/regions/kodagu/overlays/${i}.png`, bounds: b });
write("regions/kodagu.json", { id: "kodagu", name: "Kodagu (Coorg), Karnataka, India", country: "IN", bbox: b, languages: ["kn", "en"], profiles: { eu_map: "jrc_gfc2020_v3", tree_cover: "esa_worldcover_2020_tree" }, overlays: [overlay("jrc_gfc2020_v3", "EU forest map 2020 (JRC GFC2020 V3)"), overlay("esa_worldcover_2020_tree", "Tree cover 2020 (ESA WorldCover)"), overlay("umd_gfc_v1_13_lossyear", "Tree-cover loss after 2020 (UMD)")], basemap: { tiles: "/api/regions/kodagu/basemap/{z}/{x}/{y}.jpg", minzoom: 8, maxzoom: 13 }, attribution: ["Contains modified Copernicus Sentinel data", "© OpenStreetMap contributors"] });

const verdictRule = { verdict: "FLAG_UPHELD", rule: "R-UPHOLD", reasons: ["PERSISTENT_CANOPY_LOSS_AFTER_CUTOFF"], actions: ["HUMAN_REVIEW"], evidence_score: 0, policy_version: 1, moved_by_model: false };
write("lab/verdict.json", { by_rules: verdictRule, after_model: verdictRule, opinion_accepted: false, next_state: "IN_REVIEW", reachable_without_review: false });
write("lab/narrative.json", { accepted: false, bare_numbers: ["0.02"], unknown_facts: [], rendered: null, facts: [{ id: "s2.persistent_loss_ha", value: 0, unit: "ha", rendered: "0.00 ha", source: "sample" }, { id: "s2.latest_season", value: 2026, unit: "", rendered: "2026", source: "sample" }] });
write("problems/not-in-review.json", { code: "PLOT_NOT_IN_REVIEW", title: "This plot is not waiting for a decision", detail: "the plot is in PACKAGED" });
write("problems/live-cap.json", { code: "LIVE_RUN_CAP", title: "Today's live runs are used up", detail: "The limit resets at midnight UTC." });
await browser.close();
console.log(`${cards.length} plots, ${events.length} events`);
