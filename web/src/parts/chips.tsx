import { useState, type CSSProperties } from "react";
import { day, hectares } from "../lib/format";
import type { Chips, Evidence, Fact, Policy, Series } from "../lib/types";
import { Picture } from "./bits";

function Outline({ chips }: { chips: Chips }) {
  const [w = 1, h = 1] = chips.size_px, d = chips.outline_px.map((r) => `M${r.map((p) => p.join(" ")).join("L")}Z`).join("");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="pointer-events-none absolute inset-0 size-full" aria-hidden="true">
      <path d={d} fill="none" stroke="#10160f" strokeOpacity=".55" strokeWidth={w / 90} strokeLinejoin="round" />
      <path d={d} fill="none" stroke="#fff" strokeWidth={w / 190} strokeLinejoin="round" />
    </svg>
  );
}

/** Pictures follow the shape of the plot, so few are square. The outline is drawn on the picture's own grid. */
const shape = (chips: Chips) => ({ aspectRatio: `${chips.size_px[0] ?? 1} / ${chips.size_px[1] ?? 1}` });

export function ChipFrame({ url, chips, alt }: { url: string; chips: Chips; alt: string }) {
  return <div className="relative overflow-hidden bg-line" style={shape(chips)}><Picture url={url} alt={alt} className="size-full" /><Outline chips={chips} /></div>;
}

/** The change map has its own, smaller grid: it is placed by the ground it covers, not by its pixels. */
function place(map: number[], on: number[]): CSSProperties {
  const [w = 0, s = 0, e = 1, n = 1] = on, [mw = 0, ms = 0, me = 1, mn = 1] = map;
  const pc = (v: number) => `${(v * 100).toFixed(3)}%`;
  return { left: pc((mw - w) / (e - w)), width: pc((me - mw) / (e - w)), top: pc((n - mn) / (n - s)), height: pc((mn - ms) / (n - s)), imageRendering: "pixelated" };
}

/** Colours the satellite tool writes into the change map (eo/evidence.py, MAP_COLOURS). */
const CHANGE = [
  { colour: "rgb(214 32 32)", name: "Lost, and did not come back", fact: "s2.persistent_loss_ha" },
  { colour: "rgb(255 140 0)", name: "Bare ground, then green again", fact: "s2.opened_then_greened_ha" },
  { colour: "rgb(255 221 87)", name: "Any other fall", fact: "s2.transient_dip_ha" },
];

export function Canopy({ item, series, facts, policy, season, setSeason }: {
  item: Evidence; series: Evidence | undefined; facts: Fact[]; policy: Policy | null; season: number; setSeason: (s: number) => void;
}) {
  const chips = item.payload as unknown as Chips, s = series?.payload as unknown as Series | undefined, urls = item.blob_urls ?? [];
  const [compare, setCompare] = useState(false);
  const [split, setSplit] = useState(50);
  const [changes, setChanges] = useState(false);
  const cutoff = policy ? Number(policy.cutoff_date.slice(0, 4)) : null;
  const seasons = [...new Set([...(s?.seasons ?? []), ...chips.chips.map((c) => c.season)])].sort();
  const at = (y: number) => chips.chips.findIndex((c) => c.season === y);
  const before = cutoff ? chips.chips.findLastIndex((c) => c.season <= cutoff) : 0, after = chips.chips.length - 1;
  const now = chips.chips[at(season)], a = chips.chips[Math.max(0, before)], b = chips.chips[after];
  const why = (y: number) => chips.seasons_unread?.includes(y) ? "Download failed" : "No clear image";
  const mapUrl = series?.blob_urls?.[0];
  const step = Math.max(0, seasons.indexOf(season));
  const describe = (y: number, date: string) => `Satellite image from ${day(date)}, dry season ${y}. The white line is the plot's boundary.`;
  if (!chips.chips.length) return <p className="border-l-4 border-rule pl-4">{chips.seasons_unread?.length ? "The satellite images could not be downloaded" : "No season has a clear image of this plot"}, so there is nothing to show here.</p>;

  return (
    <figure>
      <div className="relative mx-auto max-h-[80vh] max-w-full overflow-hidden bg-line" style={shape(chips)}>
        {compare && a && b ? (
          <>
            <Picture url={urls[after] ?? ""} alt={describe(b.season, b.date)} className="absolute inset-0 size-full" />
            <div className="absolute inset-0" style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}><Picture url={urls[Math.max(0, before)] ?? ""} alt={describe(a.season, a.date)} className="size-full" /></div>
          </>
        ) : chips.chips.map((c, i) => (
          <div key={c.season} className={`absolute inset-0 ${c.season === season ? "" : "invisible"}`}><Picture url={urls[i] ?? ""} alt={describe(c.season, c.date)} className="size-full" /></div>
        ))}
        {!compare && !now && <div className="absolute inset-0 grid place-items-center p-8 text-center"><p>{why(season)} in the {season} dry season.</p></div>}
        {changes && mapUrl && s && <div className="absolute" style={place(s.bounds, chips.bounds)}><Picture url={mapUrl} alt="Measured change, one square for every ten metres of ground." className="absolute inset-0 size-full [image-rendering:pixelated]" /></div>}
        <Outline chips={chips} />
        {compare && a && b && (
          <>
            <div className="pointer-events-none absolute inset-y-0 w-[3px] -translate-x-1/2 bg-sheet" style={{ left: `${split}%` }}><span className="absolute top-1/2 left-1/2 grid size-9 -translate-1/2 place-items-center rounded-full border-2 border-sheet bg-ink text-sheet"><svg width="16" height="10" viewBox="0 0 16 10" aria-hidden="true"><path d="M4 1 1 5l3 4M12 1l3 4-3 4" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg></span></div>
            <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(Number(e.target.value))} aria-label={`Wipe between ${a.season} and ${b.season}`} className="absolute inset-0 size-full cursor-ew-resize opacity-0 focus-visible:opacity-100 focus-visible:[appearance:none] focus-visible:bg-transparent" />
            <span className="absolute top-3 left-3 bg-sheet px-2 py-0.5 font-semibold">{a.season}</span><span className="absolute top-3 right-3 bg-sheet px-2 py-0.5 font-semibold">{b.season}</span>
          </>
        )}
        {!compare && <span className="absolute top-3 left-3 bg-sheet px-2.5 py-1 text-xl leading-tight font-semibold">{season}</span>}
      </div>

      {!compare && (
        <div className="mt-2">
          <div className="grid" style={{ gridTemplateColumns: `repeat(${seasons.length}, minmax(0, 1fr))` }} aria-hidden="true">
            {seasons.map((y) => {
              const i = at(y), c = y === season;
              return (
                <button key={y} type="button" tabIndex={-1} onClick={() => setSeason(y)} className="relative block px-px">
                  {cutoff !== null && y === cutoff + 1 && <span className="absolute -inset-y-1 -left-[2px] z-10 w-[4px] bg-ink outline-1 outline-paper" />}
                  <span className={`block aspect-square overflow-hidden ${c ? "outline-3 -outline-offset-1 outline-ink" : "opacity-75 hover:opacity-100"}`}>
                    {i >= 0 ? <Picture url={urls[i] ?? ""} alt="" className="size-full scale-150 object-cover" /> : <span className="grid size-full place-items-center bg-line text-[.75rem] leading-tight">{why(y).toLowerCase()}</span>}
                  </span>
                  <span className={`block pt-1 text-center text-[.88rem] leading-none ${c ? "font-semibold" : ""}`}>{y}</span>
                </button>
              );
            })}
          </div>
          <input type="range" min={0} max={seasons.length - 1} step={1} value={step} onChange={(e) => setSeason(seasons[Number(e.target.value)] ?? season)}
            aria-label="Dry season shown" aria-valuetext={`${season}${now ? "" : `, ${why(season).toLowerCase()}`}${cutoff ? (season <= cutoff ? ", before the cutoff" : ", after the cutoff") : ""}`}
            className="block h-6 accent-ink" style={{ width: `calc(100% - ${100 / seasons.length}% + 16px)`, marginLeft: `calc(${50 / seasons.length}% - 8px)` }} />
          {policy && cutoff && <p className="text-[.9rem] text-soft">The heavy line between {cutoff} and {cutoff + 1} is the cutoff, {day(policy.cutoff_date)}.</p>}
        </div>
      )}

      <figcaption className="mt-2 text-[.95rem]">
        {(compare ? [a, b] : [now]).map((c) => c && <p key={c.season}>{day(c.date)} <span className="mono ml-1 text-soft">{c.scene_id}</span></p>)}
      </figcaption>
      <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1">
        <label className="flex cursor-pointer items-center gap-2"><input type="checkbox" className="size-4 accent-ink" checked={compare} onChange={(e) => setCompare(e.target.checked)} />Compare before and after</label>
        {mapUrl && <label className="flex cursor-pointer items-center gap-2"><input type="checkbox" className="size-4 accent-ink" checked={changes} onChange={(e) => setChanges(e.target.checked)} />Show measured change</label>}
      </div>
      {changes && (
        <ul className="mt-2 text-[.95rem]">
          {CHANGE.map((k) => { const f = facts.find((x) => x.id === k.fact); return <li key={k.fact} className="flex items-center gap-2"><span className="size-3.5 outline-1 outline-ink/40" style={{ background: k.colour }} />{k.name}{f && <>, {typeof f.value === "number" ? hectares(f.value) : f.rendered}</>}</li>; })}
        </ul>
      )}
    </figure>
  );
}
