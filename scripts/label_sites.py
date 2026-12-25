#!/usr/bin/env python
"""Blind labelling of before and after chips for evaluation suite E2.

    python scripts/label_sites.py --labeller asha          # then open http://127.0.0.1:8103, keys 1 to 4, u undoes
    python scripts/label_sites.py --kappa                  # agreement between the two labellers

Sites are read from evaluation/sites/, one folder per site:

    evaluation/sites/<site id>/<season year>.png|.jpg      one chip per season, same size
    evaluation/sites/<site id>/outline.json                optional: {"outline_px": [[[x, y], ...]], "size_px": [w, h]}

The folder name never reaches the page (it may give the class away), and no detector output is read. Labels are
saved after every key press to evaluation/labels/<labeller>.json as {"labels": {<site id>: <label>}}.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ("persistent_loss", "transient", "stable", "cannot_tell")
_NAME = re.compile(r"^[a-z0-9_-]{1,40}$")

PAGE = """<!doctype html><meta charset="utf-8"><title>Label sites</title>
<style>body{font:16px system-ui;margin:20px;background:#faf8f2;color:#161a14}#chips{display:flex;
flex-wrap:wrap;gap:10px}
figure{margin:0;position:relative}img,svg{width:300px;display:block}svg{position:absolute;top:0;left:0}
button{font:inherit;padding:10px 16px;margin:12px 8px 0 0}</style>
<h1 id="h">Loading</h1><div id="chips"></div><div id="buttons"></div>
<script>
const labels = __LABELS__, names = ["Persistent loss", "Transient", "Stable", "Cannot tell"];
let site = null;
async function load() {
  const s = await (await fetch("/next")).json();
  site = s.id;
  document.getElementById("h").textContent =
    s.id ? `Site ${s.done + 1} of ${s.total}` : `All ${s.total} sites labelled`;
  const box = document.getElementById("chips");
  box.replaceChildren(...(s.chips || []).map(c => {
    const f = document.createElement("figure"), img = new Image(), cap = document.createElement("figcaption");
    img.src = c.url; img.alt = `Season ${c.season}`; cap.textContent = c.season; f.append(img);
    if (s.outline) {
      const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
      svg.setAttribute("viewBox", `0 0 ${s.outline.size_px[0]} ${s.outline.size_px[1]}`);
      for (const ring of s.outline.outline_px) {
        const p = document.createElementNS(ns, "polygon");
        p.setAttribute("points", ring.join(" ")); p.setAttribute("fill", "none"); p.setAttribute("stroke", "#ffd400");
        p.setAttribute("vector-effect", "non-scaling-stroke"); svg.append(p);
      }
      f.append(svg);
    }
    f.append(cap); return f;
  }));
}
async function post(path, body) {
  await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  await load();
}
const choose = i => site && post("/label", {id: site, label: labels[i]});
names.concat("Undo last").forEach((n, i) => {
  const b = document.createElement("button");
  b.textContent = i < 4 ? `${i + 1}  ${n}` : `u  ${n}`;
  b.onclick = () => i < 4 ? choose(i) : post("/undo", {});
  document.getElementById("buttons").append(b);
});
addEventListener("keydown", e => {
  if (e.repeat || e.ctrlKey || e.metaKey) return;
  if ("1234".includes(e.key)) choose(Number(e.key) - 1);
  if (e.key === "u") post("/undo", {});
});
load();
</script>""".replace("__LABELS__", json.dumps(LABELS))


class Sites:
    def __init__(self, sites_dir: Path, labels_dir: Path, labeller: str):
        if not _NAME.match(labeller):
            raise ValueError("labeller: lower-case letters, digits, - and _ only")
        # Opaque ids, and an order that has nothing to do with the folder names.
        self.by_id = {hashlib.sha256(d.name.encode()).hexdigest()[:12]: d
                      for d in sites_dir.iterdir() if d.is_dir() and self.chips(d)}
        self.path = labels_dir / f"{labeller}.json"
        self.labeller = labeller
        self.labels: dict[str, str] = read_labels(self.path) if self.path.exists() else {}

    @staticmethod
    def chips(folder: Path) -> dict[str, Path]:
        return {p.stem: p for p in sorted(folder.iterdir()) if p.stem.isdigit() and p.suffix in (".png", ".jpg")}

    def next(self) -> dict:
        todo = [(i, d) for i, d in sorted(self.by_id.items()) if d.name not in self.labels]
        state = {"id": None, "total": len(self.by_id), "done": len(self.by_id) - len(todo)}
        if todo:
            sid, folder = todo[0]
            outline = folder / "outline.json"
            state |= {"id": sid, "chips": [{"season": s, "url": f"/chip/{sid}/{s}"} for s in self.chips(folder)],
                      "outline": json.loads(outline.read_text()) if outline.exists() else None}
        return state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"labeller": self.labeller, "labels": self.labels}, indent=1) + "\n")
        os.replace(tmp, self.path)                 # never leave half a file if stopped mid-write

    def label(self, sid: str, label: str) -> None:
        if sid not in self.by_id or label not in LABELS:
            raise ValueError("unknown site or label")
        self.labels[self.by_id[sid].name] = label
        self.save()

    def undo(self) -> None:
        if self.labels:
            self.labels.popitem()
            self.save()


def server(sites: Sites, port: int = 8103) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code: int, body: bytes = b"", media: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def local(self) -> bool:
            """Refuses another site's page reaching this server through a name that resolves to 127.0.0.1."""
            return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

        def do_GET(self) -> None:  # noqa: N802
            parts = self.path.strip("/").split("/")
            if not self.local():
                self.reply(403)
            elif self.path == "/":
                self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
            elif self.path == "/next":
                self.reply(200, json.dumps(sites.next()).encode())
            elif len(parts) == 3 and parts[0] == "chip" and parts[1] in sites.by_id \
                    and (chip := sites.chips(sites.by_id[parts[1]]).get(parts[2])):
                self.reply(200, chip.read_bytes(), "image/png" if chip.suffix == ".png" else "image/jpeg")
            else:
                self.reply(404)

        def do_POST(self) -> None:  # noqa: N802
            # Requiring JSON means a plain form on another page cannot post labels.
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                return self.reply(403)
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)) or b"{}")
                if self.path == "/label":
                    sites.label(body["id"], body["label"])
                elif self.path == "/undo":
                    sites.undo()
                else:
                    return self.reply(404)
            except (ValueError, KeyError, TypeError):
                return self.reply(400)
            self.reply(200, b"{}")

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def read_labels(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))["labels"]


def cohen_kappa(a: dict[str, str], b: dict[str, str]) -> dict:
    """Agreement on the sites both labelled. Kappa is null when chance agreement is already total."""
    common = sorted(a.keys() & b.keys())
    n = len(common)
    if not n:
        return {"n": 0, "agreement": None, "kappa": None, "disagreements": []}
    observed = sum(a[s] == b[s] for s in common) / n
    chance = sum((sum(a[s] == k for s in common) / n) * (sum(b[s] == k for s in common) / n) for k in LABELS)
    return {"n": n, "agreement": observed, "kappa": None if chance == 1 else (observed - chance) / (1 - chance),
            "disagreements": [{"site": s, "a": a[s], "b": b[s]} for s in common if a[s] != b[s]]}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labeller")
    ap.add_argument("--kappa", nargs="*", metavar="NAME", help="two labellers (default: the only two there are)")
    ap.add_argument("--port", type=int, default=8103)
    ap.add_argument("--sites", type=Path, default=ROOT / "evaluation" / "sites")
    ap.add_argument("--labels", type=Path, default=ROOT / "evaluation" / "labels")
    args = ap.parse_args(argv)
    if args.kappa is not None:
        names = args.kappa or sorted(p.stem for p in args.labels.glob("*.json"))
        if len(names) != 2:
            raise SystemExit(f"--kappa needs two labellers, found {names}")
        result = cohen_kappa(*(read_labels(args.labels / f"{n}.json") for n in names))
        print(json.dumps({"labellers": names} | result, indent=1))
        return
    if not args.labeller:
        raise SystemExit("--labeller NAME or --kappa")
    if not args.sites.is_dir():
        raise SystemExit(f"no sites folder at {args.sites}: see the layout in this script's header")
    sites = Sites(args.sites, args.labels, args.labeller)
    httpd = server(sites, args.port)
    print(f"{len(sites.by_id)} sites; open http://127.0.0.1:{args.port} (Ctrl-C stops)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.server_close()


if __name__ == "__main__":
    main()
