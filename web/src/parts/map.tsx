import type { FeatureCollection, Point } from "geojson";
import * as maplibregl from "maplibre-gl";
import type { LngLatBoundsLike, StyleSpecification } from "maplibre-gl";
import workerFile from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { locate } from "../lib/api";
import { hectares, person } from "../lib/format";
import { type Box, boxOf, centre, focusBox } from "../lib/geo";
import { reducedMotion } from "../lib/hooks";
import type { Board } from "../lib/replay";
import { START } from "../lib/replay";
import { go } from "../lib/route";
import { label, type Status, statusOf } from "../lib/status";
import type { PlotFeature, PlotGeometry, Region } from "../lib/types";
import { StatusLabel } from "./bits";
import { asForest, type Lens, type Under } from "./two-maps";

// The service's policy lets workers start from blob: addresses only, so the worker file is fetched and wrapped once.
const worker = fetch(workerFile).then((r) => r.blob()).then((b) =>
  maplibregl.setWorkerUrl(URL.createObjectURL(new Blob([b], { type: "text/javascript" }))));

const COLOUR: Record<Status, string> = {
  clear: "#4f9168", working: "#8b948c", grower: "#c98a1b", review: "#17211b", packaged: "#35654a", stands: "#a3142e", failed: "#17211b",
};
const PAPER = "#f6f5ef", SIZE = 44;

/** Signs for the map, drawn once per status. They match parts/glyph.tsx. */
function icon(status: Status, flagged: boolean): ImageData {
  const c = document.createElement("canvas");
  c.width = c.height = SIZE;
  const g = c.getContext("2d") as CanvasRenderingContext2D, ink = COLOUR[status];
  g.translate(SIZE / 2, SIZE / 2); g.scale(2, 2);
  const disc = (r: number, fill: string) => { g.beginPath(); g.arc(0, 0, r, 0, 7); g.fillStyle = fill; g.fill(); };
  if (status === "clear" || status === "working") {
    disc(4.6, PAPER); g.beginPath(); g.arc(0, 0, 3.2, 0, 7); g.lineWidth = 1.7; g.strokeStyle = ink; if (status === "working") g.setLineDash([2.4, 1.6]); g.stroke();
  } else if (status === "review") { disc(7, PAPER); g.beginPath(); g.arc(0, 0, 5.6, 0, 7); g.lineWidth = 1.6; g.strokeStyle = ink; g.stroke(); disc(3, flagged ? COLOUR.stands : ink); }
  else if (status === "grower") {
    g.fillStyle = PAPER; g.strokeStyle = "#7f5207"; g.lineWidth = 1.4; g.fillRect(-7.5, -5.5, 15, 11); g.strokeRect(-7, -5, 14, 10);
    g.beginPath(); g.moveTo(-7, -5); g.lineTo(0, 1); g.lineTo(7, -5); g.stroke();
  } else if (status === "packaged") {
    g.beginPath(); g.moveTo(-5.5, -7.5); g.lineTo(2, -7.5); g.lineTo(5.5, -4); g.lineTo(5.5, 7.5); g.lineTo(-5.5, 7.5); g.closePath();
    g.fillStyle = ink; g.fill(); g.lineWidth = 1.4; g.strokeStyle = PAPER; g.stroke(); g.beginPath(); g.moveTo(-2.5, 0); g.lineTo(2.5, 0); g.moveTo(-2.5, 3.2); g.lineTo(2.5, 3.2); g.stroke();
  } else if (status === "stands") {
    g.fillStyle = PAPER; g.fillRect(-7.5, -7.5, 15, 15); g.fillStyle = "#d9808c"; g.fillRect(-6, -6, 12, 12); g.save(); g.beginPath(); g.rect(-6, -6, 12, 12); g.clip();
    g.strokeStyle = ink; g.lineWidth = 2; for (let i = -12; i <= 12; i += 4) { g.beginPath(); g.moveTo(i - 7, 7); g.lineTo(i + 7, -7); g.stroke(); } g.restore();
    g.lineWidth = 1.4; g.strokeRect(-6, -6, 12, 12);
  } else { disc(7, PAPER); g.lineWidth = 2.4; g.strokeStyle = ink; g.beginPath(); g.moveTo(-3.4, -3.4); g.lineTo(3.4, 3.4); g.moveTo(3.4, -3.4); g.lineTo(-3.4, 3.4); g.stroke(); }
  return g.getImageData(0, 0, SIZE, SIZE);
}

function hatch(): ImageData {
  const c = document.createElement("canvas"); c.width = c.height = 16;
  const g = c.getContext("2d") as CanvasRenderingContext2D;
  g.fillStyle = "rgba(163,20,46,.38)"; g.fillRect(0, 0, 16, 16); g.strokeStyle = COLOUR.stands; g.lineWidth = 3.4;
  for (const i of [-16, 0, 16]) { g.beginPath(); g.moveTo(i, 16); g.lineTo(i + 16, 0); g.stroke(); }
  return g.getImageData(0, 0, 16, 16);
}

const NONE: FeatureCollection = { type: "FeatureCollection", features: [] };
const absolute = (url: string) => new URL(locate(url), location.href).href.replace(/%7B/g, "{").replace(/%7D/g, "}");

function style(region: Region): StyleSpecification {
  const s: StyleSpecification = {
    version: 8, sources: { plots: { type: "geojson", data: NONE }, spots: { type: "geojson", data: NONE } },
    layers: [{ id: "ground", type: "background", paint: { "background-color": "#e4e5d8" } }],
  };
  if (region.basemap) {
    s.sources.base = { type: "raster", tiles: [absolute(region.basemap.tiles)], tileSize: 256, minzoom: region.basemap.minzoom, maxzoom: region.basemap.maxzoom, bounds: region.bbox as Box };
    s.layers.push({ id: "base", type: "raster", source: "base" });
  }
  for (const o of region.overlays) {
    const [w, south, e, n] = o.bounds as Box;
    s.sources[o.id] = { type: "image", url: absolute(o.url), coordinates: [[w, n], [e, n], [e, south], [w, south]] };
    s.layers.push({ id: o.id, type: "raster", source: o.id, paint: { "raster-opacity": 0, "raster-opacity-transition": { duration: 500 }, "raster-resampling": "nearest" } });
  }
  const colour = ["get", "colour"] as unknown as string;
  s.layers.push(
    { id: "fill", type: "fill", source: "plots", filter: ["==", ["get", "status"], "packaged"], paint: { "fill-color": COLOUR.packaged, "fill-opacity": 0.6 } },
    { id: "hatched", type: "fill", source: "plots", filter: ["==", ["get", "hatched"], true], paint: { "fill-pattern": "hatch" } },
    { id: "casing", type: "line", source: "plots", layout: { "line-join": "round" }, paint: { "line-color": PAPER, "line-width": ["interpolate", ["linear"], ["zoom"], 10, 2.5, 14, 6] } },
    { id: "line", type: "line", source: "plots", filter: ["!=", ["get", "status"], "working"], layout: { "line-join": "round" }, paint: { "line-color": colour, "line-width": ["interpolate", ["linear"], ["zoom"], 10, 1.2, 14, 3] } },
    { id: "dash", type: "line", source: "plots", filter: ["==", ["get", "status"], "working"], paint: { "line-color": "#59635b", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 1.2, 14, 3], "line-dasharray": [2, 1.5] } },
    { id: "touch", type: "circle", source: "spots", paint: { "circle-radius": 14, "circle-opacity": 0 } },
    { id: "signs", type: "symbol", source: "spots", layout: { "icon-image": ["get", "icon"], "icon-allow-overlap": true, "icon-size": ["interpolate", ["linear"], ["zoom"], 9, 0.75, 13, 1], "symbol-sort-key": ["get", "weight"] } },
  );
  return s;
}

const WEIGHT: Record<Status, number> = { clear: 0, working: 1, packaged: 2, grower: 3, failed: 4, review: 5, stands: 6 };
const DASHES = [[2, 1.5], [0, 0.5, 2, 1], [0, 1, 2, 0.5], [0, 1.5, 2, 0], [0.5, 1.5, 1.5, 0], [1, 1.5, 1, 0], [1.5, 1.5, 0.5, 0]];

export default function PlotMap({ region, plots, board, lens, under }: {
  region: Region; plots: PlotFeature[]; board: Board; lens: Lens; under: Under;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [broken, setBroken] = useState(false);
  const [loss, setLoss] = useState(false);
  const [near, setNear] = useState<{ id: string; x: number; y: number; most: number } | null>(null);
  const [wide, setWide] = useState(false);

  const spots = useMemo(() => plots.map((p) => centre(p.geometry as PlotGeometry | null)).filter((c) => c !== null), [plots]);
  const focus = useMemo(() => focusBox(spots), [spots]);
  const outside = focus ? spots.length - focus.inside : 0;

  useEffect(() => {
    let made: maplibregl.Map | null = null, gone = false;
    const watch = new ResizeObserver(() => made?.resize());
    worker.then(() => {
      if (gone || !box.current) return;
      try {
        made = new maplibregl.Map({
          container: box.current, style: style(region), bounds: region.bbox as LngLatBoundsLike, attributionControl: false, dragRotate: false,
          pitchWithRotate: false, cooperativeGestures: matchMedia("(pointer: coarse)").matches, fadeDuration: 0, maxZoom: 16.5,
        });
      } catch { setBroken(true); return; }
      made.touchZoomRotate.disableRotation();
      made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
      made.on("load", () => {
        if (gone || !made) return;
        for (const s of Object.keys(COLOUR) as Status[]) made.addImage(s, icon(s, false), { pixelRatio: 2 });
        made.addImage("review-flagged", icon("review", true), { pixelRatio: 2 });
        made.addImage("hatch", hatch(), { pixelRatio: 2 });
        setMap(made);
      });
      made.on("mousemove", "touch", (e) => { const f = e.features?.[0]; if (f && made) { made.getCanvas().style.cursor = "pointer"; setNear({ id: f.properties.id as string, x: e.point.x, y: e.point.y, most: made.getContainer().clientWidth - 230 }); } });
      made.on("mouseleave", "touch", () => { if (made) made.getCanvas().style.cursor = ""; setNear(null); });
      made.on("click", "touch", (e) => { const f = e.features?.[0]; if (f) go(`/plots/${f.properties.id as string}`); });
      watch.observe(box.current);
    }, () => setBroken(true));
    return () => { gone = true; watch.disconnect(); made?.remove(); setMap(null); };
  }, [region]);

  useEffect(() => {
    if (!map) return;
    const show = plots.map((p) => {
      const c = p.properties, now = board[c.id] ?? START;
      const flagged = lens !== "run" && asForest(under[c.id], lens);
      const status: Status = lens === "run" ? statusOf(now) : flagged ? "stands" : "clear";
      const upheld = status === "review" && now.verdict === "FLAG_UPHELD";
      return { p, props: { id: c.id, status, hatched: status === "stands", colour: COLOUR[status], icon: upheld ? "review-flagged" : status, weight: WEIGHT[status] } };
    });
    (map.getSource("plots") as maplibregl.GeoJSONSource).setData({ type: "FeatureCollection", features: show.filter((x) => x.p.geometry && x.p.geometry.type !== "Point").map((x) => ({ type: "Feature", geometry: x.p.geometry as PlotGeometry, properties: x.props })) });
    (map.getSource("spots") as maplibregl.GeoJSONSource).setData({ type: "FeatureCollection", features: show.flatMap((x) => { const c = centre(x.p.geometry); return c ? [{ type: "Feature" as const, geometry: { type: "Point", coordinates: c } as Point, properties: x.props }] : []; }) });
  }, [map, plots, board, lens, under]);

  useEffect(() => {
    if (!map) return;
    const forest = lens === "run" ? null : region.profiles[lens];
    for (const o of region.overlays) {
      const on = o.id === forest || (loss && !Object.values(region.profiles).includes(o.id));
      map.setPaintProperty(o.id, "raster-opacity", on ? 0.85 : 0);
    }
  }, [map, lens, loss, region]);

  useEffect(() => {
    const to = wide ? boxOf(spots) : focus?.box;
    if (map && to) map.fitBounds(to, { padding: 56, maxZoom: 15, duration: wide && !reducedMotion() ? 900 : 0 });
  }, [map, focus, wide, spots]);

  const working = lens === "run" && plots.some((p) => statusOf(board[p.properties.id] ?? START) === "working");
  useEffect(() => {
    if (!map || !working || reducedMotion()) return;
    let i = 0;
    const timer = setInterval(() => map.setPaintProperty("dash", "line-dasharray", DASHES[++i % DASHES.length]), 130);
    return () => clearInterval(timer);
  }, [map, working]);

  const hovered = near && plots.find((p) => p.properties.id === near.id);
  const lossLayer = region.overlays.find((o) => !Object.values(region.profiles).includes(o.id));
  return (
    <div className="relative h-full min-h-0 overflow-hidden bg-[#e4e5d8]" data-map={map ? "ready" : broken ? "broken" : "starting"}>
      <div ref={box} className="absolute inset-0" role="region" aria-label={`Map of ${region.name} with ${spots.length} plots. The board lists the same plots.`} />
      {broken && <p role="status" className="absolute inset-0 grid place-items-center p-8 text-center">This browser cannot draw the map. The board lists the same plots.</p>}
      <div className="absolute top-3 left-3 max-w-[calc(100%-4.5rem)] rounded-md bg-sheet px-3 pt-2 pb-1.5 text-[.88rem] outline-1 outline-rule">
        {lens === "run" ? (
          <ul className="grid gap-x-4 gap-y-0.5 max-sm:grid-cols-2">
            {(["clear", "working", "grower", "review", "packaged", "stands"] as const).map((s) => <li key={s}><StatusLabel plot={KEY[s]} /></li>)}
          </ul>
        ) : (
          <ul className="grid gap-y-0.5">
            <li className="font-medium">{region.overlays.find((o) => o.id === region.profiles[lens])?.label ?? "Forest map"}</li>
            <li><StatusLabelText status="stands">This map flags the plot as forest</StatusLabelText></li>
            <li><StatusLabelText status="clear">This map does not</StatusLabelText></li>
          </ul>
        )}
        {lossLayer && <label className="mt-1 flex cursor-pointer items-center gap-2 border-t border-line pt-1.5"><input type="checkbox" checked={loss} onChange={(e) => setLoss(e.target.checked)} className="size-4 accent-ink" />{lossLayer.label}</label>}
      </div>
      <div className="absolute inset-x-0 bottom-0 flex flex-wrap items-end justify-between gap-2 p-2 text-[.82rem]">
        {outside > 0 ? <button type="button" className="rounded-md bg-sheet px-3 pt-1.5 pb-1 text-[.9rem] font-medium outline-1 outline-rule hover:outline-ink" onClick={() => setWide(!wide)}>{wide ? "Back to the main group" : `${outside} more ${outside === 1 ? "plot" : "plots"} outside this view: show all`}</button> : <span />}
        <span className="bg-sheet/90 px-1.5 pt-0.5">{region.attribution.join(". ")}</span>
      </div>
      {hovered && near && (
        <div className="pointer-events-none absolute z-10 rounded-md bg-sheet px-3 pt-1.5 pb-1 text-[.9rem] outline-1 outline-ink" style={{ left: Math.min(near.x + 14, near.most), top: Math.max(4, near.y - 58) }}>
          <b className="font-medium">{person(hovered.properties.producer_name).name}</b>, {hectares(hovered.properties.declared_area_ha)}<br />
          {lens === "run" ? label(board[hovered.properties.id] ?? START) : asForest(under[hovered.properties.id], lens) ? "Flagged as forest by this map" : "Not flagged by this map"}
        </div>
      )}
    </div>
  );
}

const KEY = {
  clear: { state: "PACKAGED", everFlagged: false, verdict: null }, working: { state: "RECEIVED", everFlagged: false, verdict: null },
  grower: { state: "AWAITING_FARMER", everFlagged: false, verdict: null }, review: { state: "IN_REVIEW", everFlagged: true, verdict: null },
  packaged: { state: "PACKAGED", everFlagged: true, verdict: null }, stands: { state: "REJECTED", everFlagged: true, verdict: "FLAG_UPHELD" },
} as const;

const StatusLabelText = ({ status, children }: { status: "clear" | "stands"; children: string }) => (
  <span className={`inline-flex items-center gap-1.5 font-medium ${status === "clear" ? "text-leaf" : "text-cherry"}`}>
    <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true">{status === "clear" ? <circle r="4.8" fill="none" stroke="currentColor" strokeWidth="1.8" /> : <rect x="-5.5" y="-5.5" width="11" height="11" fill="url(#hatch)" stroke="currentColor" />}</svg>
    {children}
  </span>
);
