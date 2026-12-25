// Serves web/fixtures as if it were the service, and the built client under the policy headers the service sends.
//   node mock/server.mjs [port]       the client built into dist/, on 8102
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";
import { narrative, verdict } from "./rules.mjs";

const here = dirname(fileURLToPath(import.meta.url)), api = join(here, "../fixtures/api");
export const CSP = "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data: blob:; "
  + "connect-src 'self'; worker-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'";
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg", ".json": "application/json" };
const RECORDED = "coh_fixture_eu", LIVE = "coh_fixture_live";
const read = (p) => { const f = join(api, p); return existsSync(f) ? JSON.parse(readFileSync(f, "utf8")) : null; };
const sha = (s) => createHash("sha256").update(s).digest("hex");

// The live cohort's plots are copies of recorded ones, so their details are looked up under the original id.
const live = read(`cohorts/${LIVE}/plots.json`).features, everyone = read(`cohorts/${RECORDED}/plots.json`).features;
const original = (id) => {
  const f = live.find((x) => x.properties.id === id);
  return f ? everyone.find((x) => x.properties.producer_name === f.properties.producer_name && JSON.stringify(x.geometry) === JSON.stringify(f.geometry)).properties.id : id;
};

export function serve(port, { tick = 350 } = {}) {
  const events = read(`cohorts/${LIVE}/events.json`).events, streams = new Set(), decided = new Map();
  let out = 5;                                        // events the live cohort has produced so far
  let connections = 0;
  const cursor = (n) => `${events[n - 1].created_at}|${events[n - 1].plot_id}|${events[n - 1].seq}`;
  const push = (res, n) => res.write(`event: plot_event\nid: ${cursor(n)}\ndata: ${JSON.stringify(events[n - 1])}\n\n`);
  const timer = setInterval(() => {
    if (!streams.size || out >= events.length) return;
    out++;
    for (const s of streams) push(s, out);
  }, tick);

  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://x"), path = decodeURIComponent(url.pathname);
    const send = (status, body, type = "application/json", headers = {}) => {
      let bytes = Buffer.isBuffer(body) ? body : Buffer.from(typeof body === "string" ? body : JSON.stringify(body));
      const zip = /json|text|javascript|svg/.test(type) && /gzip/.test(req.headers["accept-encoding"] ?? "");
      if (zip) bytes = gzipSync(bytes);
      res.writeHead(status, { "Content-Type": type, "X-Content-Type-Options": "nosniff", ...(zip ? { "Content-Encoding": "gzip" } : {}), ...headers });
      res.end(bytes);
    };
    const problem = (status, code, title, detail = "") => send(status, { code, title, detail }, "application/problem+json");

    if (!path.startsWith("/api/")) {
      const dist = join(here, "../dist"), wanted = normalize(join(dist, path));
      const file = wanted.startsWith(dist) && extname(wanted) && existsSync(wanted) ? wanted : join(dist, "index.html");
      return send(200, readFileSync(file), TYPES[extname(file)], { "Content-Security-Policy": CSP, "Cache-Control": file.endsWith("index.html") ? "no-cache" : "public, max-age=31536000" });
    }
    const p = path.slice(5);
    const parts = p.split("/");

    if (req.method === "POST") {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const text = Buffer.concat(chunks).toString("utf8");
        const body = () => JSON.parse(text);
        if (p === "lab/verdict") return send(200, verdict(body(), read("policy.json").policy));
        if (p === "lab/narrative") return send(200, narrative(body().text, read("lab/narrative.json").facts));
        if (p === "demo/live-run" || p === "cohorts") { out = 5; decided.clear(); return send(202, read(`cohorts/${LIVE}.json`)); }
        const plot = parts[0] === "plots" && read(`plots/${original(parts[1])}.json`);
        if (!plot) return problem(404, "PLOT_NOT_FOUND", "No such plot");
        if (original(parts[1]) === parts[1]) return problem(409, "COHORT_READ_ONLY", "This cohort is the recorded run and cannot be changed");
        if (parts[2] === "messages" || parts[2] === "retry") return send(202, "");
        const state = { approve: "APPROVED", reject: "REJECTED", request_evidence: "EVIDENCE_READY" }[body().decision];
        decided.set(parts[1], state);
        const card = { ...plot.card, id: parts[1], state };
        return send(200, { ...plot, card, cohort_id: LIVE });
      });
      return;
    }

    if (p === `cohorts/${LIVE}/stream`) {
      connections++;
      const last = req.headers["last-event-id"] ?? url.searchParams.get("after");
      const from = last ? events.findIndex((_, i) => cursor(i + 1) === last) + 1 : out;
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      res.write("retry: 300\n: open\n\n");
      // The real service re-reads a few seconds on every connection, so the newest events arrive twice.
      for (let n = Math.max(1, from - 2); n <= out; n++) push(res, n);
      streams.add(res);
      req.on("close", () => streams.delete(res));
      if (connections % 2) setTimeout(() => { streams.delete(res); res.end(); }, tick * 12);   // and every other one drops
      return;
    }
    if (p === `cohorts/${LIVE}/events`) return send(200, { events: events.slice(0, out), next: null });
    if (/basemap/.test(p)) return send(200, readFileSync(join(api, `regions/kodagu/basemap/tile-${(Number(parts[4]) + parseInt(parts[5])) % 4}.jpg`)), "image/jpeg");
    if (parts[0] === "blobs") {
      if (!existsSync(join(api, p))) return problem(404, "BLOB_NOT_FOUND", "No such blob");
      const bytes = readFileSync(join(api, p));
      return send(200, bytes, bytes[0] === 0x89 ? "image/png" : "image/jpeg");
    }
    if (p.endsWith(".png") && existsSync(join(api, p))) return send(200, readFileSync(join(api, p)), "image/png");
    if (parts[0] === "plots") {
      const id = parts[1], from = original(id);
      if (parts[2] === "dossier") {
        const f = join(api, `plots/${from}/dossier.html`);
        return existsSync(f) ? send(200, readFileSync(f), "text/html; charset=utf-8") : problem(409, "DOSSIER_NOT_READY", "There is no dossier for this plot yet", "the plot has not been screened on its current boundary");
      }
      const raw = read(`plots/${from}${parts[2] === "chain" ? "/chain" : ""}.json`);
      if (!raw) return problem(404, "PLOT_NOT_FOUND", "No such plot");
      if (id === from) return send(200, raw);
      const copy = JSON.parse(JSON.stringify(raw).replaceAll(from, id));
      if (parts[2] === "chain") { let prev = "0".repeat(64); for (const l of copy.links) { l.prev_hash = prev; prev = l.hash = sha(prev + l.body); } return send(200, copy); }
      return send(200, { ...copy, cohort_id: LIVE, card: { ...copy.card, state: decided.get(id) ?? copy.card.state } });
    }
    const json = read(`${p}.json`);
    if (!json && parts[0] === "cohorts") return problem(404, "COHORT_NOT_FOUND", "No such cohort");
    return json ? send(200, json) : problem(404, "NOT_FOUND", "There is nothing at this address");
  });
  server.on("close", () => clearInterval(timer));
  return new Promise((done) => server.listen(port, "127.0.0.1", () => done(server)));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const port = Number(process.argv[2] ?? 8102);
  await serve(port);
  console.log(`fixtures on http://localhost:${port}`);
}
