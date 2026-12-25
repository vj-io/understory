import { useEffect, useRef, useState } from "react";
import { day } from "../lib/format";
import type { Fact, Policy, Series } from "../lib/types";

const H = 290, TOP = 30, BOTTOM = 30, LEFT = 38, RIGHT = 14;

/** Mean dry-season NDVI by season. One series, so no legend: the title names it. */
export function NdviChart({ series, facts, policy, season, setSeason }: {
  series: Series; facts: Fact[]; policy: Policy | null; season: number; setSeason: (s: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(520);
  const [near, setNear] = useState<number | null>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const watch = new ResizeObserver(([e]) => setW(Math.max(260, Math.round(e?.contentRect.width ?? 520))));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const seasons = series.seasons, step = (w - LEFT - RIGHT) / Math.max(1, seasons.length);
  const x = (i: number) => LEFT + step * (i + 0.5), y = (v: number) => TOP + (1 - v) * (H - TOP - BOTTOM);
  const value = (s: number) => series.mean_ndvi[s] ?? null, clear = (s: number) => series.change.valid_frac_by_season[s] ?? 0;
  const need = policy?.change.min_valid_frac ?? 0, few = (s: number) => clear(s) < need;
  const fact = facts.find((f) => f.id === "s2.ndvi_baseline")?.value;
  const baseline = typeof fact === "number" ? fact : null, floor = baseline !== null && policy ? baseline - policy.change.drop : null;
  // Each season is measured from January to March, so 31 December falls most of the way to the next point.
  const cutYear = policy ? Number(policy.cutoff_date.slice(0, 4)) : null, cutAt = cutYear === null ? -1 : seasons.indexOf(cutYear);
  const cut = cutAt >= 0 && cutAt < seasons.length - 1 ? x(cutAt) + step * 0.87 : null;
  // A season without a value breaks the line: nothing is drawn across a gap.
  const path = seasons.map((s, i) => { const v = value(s), before = i ? value(seasons[i - 1] as number) : null; return v === null ? "" : `${before === null ? "M" : "L"}${x(i)} ${y(v)}`; }).join("");
  const shown = near ?? seasons.indexOf(season), at = seasons[shown], v = at === undefined ? null : value(at);
  const first = series.change.first_loss_season;
  const nearest = (px: number) => Math.min(seasons.length - 1, Math.max(0, Math.floor((px - LEFT) / step)));
  const readout = (s: number) => { const n = value(s); return n === null ? "no clear pixel" : `${n.toFixed(2)}, ${Math.round(clear(s) * 100)}% of the plot clear${few(s) ? ", too little to count" : ""}`; };
  const cutLeft = cut !== null && cut > w * 0.55;

  return (
    <figure>
      <h3 className="text-lg">Greenness of the canopy, season by season</h3>
      <p className="text-[.95rem] text-soft">Mean NDVI inside the plot in the dry months. Dense canopy reads high; bare ground reads low.</p>
      <div ref={box} className="mt-2">
        <svg width={w} height={H} className="block touch-pan-y" role="img" aria-label={`Line chart of mean dry-season NDVI, ${seasons[0]} to ${seasons.at(-1)}. The table below has the values.`}
          onPointerMove={(e) => setNear(nearest(e.nativeEvent.offsetX))} onPointerLeave={() => setNear(null)} onClick={(e) => { const s = seasons[nearest(e.nativeEvent.offsetX)]; if (s) setSeason(s); }}>
          {[0, 0.2, 0.4, 0.6, 0.8, 1].map((t) => <g key={t}><line x1={LEFT} x2={w - RIGHT} y1={y(t)} y2={y(t)} stroke="var(--color-line)" /><text x={LEFT - 8} y={y(t) + 5} textAnchor="end" fontSize="13" fill="var(--color-soft)" className="tabular-nums">{t.toFixed(1)}</text></g>)}
          {shown >= 0 && <line x1={x(shown)} x2={x(shown)} y1={TOP} y2={H - BOTTOM} stroke="var(--color-rule)" />}
          {baseline !== null && floor !== null && (
            <g><rect x={LEFT} width={w - LEFT - RIGHT} y={y(baseline)} height={y(floor) - y(baseline)} fill="var(--color-leaf)" opacity=".13" />
              <line x1={LEFT} x2={w - RIGHT} y1={y(floor)} y2={y(floor)} stroke="var(--color-soft)" strokeWidth="1.5" strokeDasharray="6 4" />
              <text x={w - RIGHT} y={y(floor) + 17} textAnchor="end" fontSize="13.5" fill="var(--color-soft)" stroke="var(--color-paper)" strokeWidth="5" paintOrder="stroke">Loss line, {floor.toFixed(2)}</text></g>
          )}
          {cut !== null && policy && (
            <g><line x1={cut} x2={cut} y1={TOP - 6} y2={H - BOTTOM} stroke="var(--color-ink)" strokeWidth="2.5" />
              <text x={cutLeft ? cut - 7 : cut + 7} y={TOP - 10} textAnchor={cutLeft ? "end" : "start"} fontSize="13.5" fontWeight="600" fill="var(--color-ink)">Cutoff, {day(policy.cutoff_date)}</text></g>
          )}
          <path d={path} fill="none" stroke="var(--color-ink)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          {seasons.map((s, i) => {
            const n = value(s), lost = first !== null && s >= first;
            return (
              <g key={s}>
                {n !== null ? <circle cx={x(i)} cy={y(n)} r={s === season ? 6.5 : 4.5} fill={few(s) ? "var(--color-sheet)" : lost ? "var(--color-cherry)" : "var(--color-ink)"} stroke={few(s) ? "var(--color-ink)" : "var(--color-sheet)"} strokeWidth="2" />
                  : <text x={x(i)} y={y(0) - 8} textAnchor="middle" fontSize="12.5" fill="var(--color-soft)">none</text>}
                <text x={x(i)} y={H - 9} textAnchor="middle" fontSize="13" fontWeight={s === season ? 600 : 400} fill="var(--color-ink)">{step < 38 ? `’${String(s).slice(2)}` : s}</text>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="min-h-6 text-[.95rem]" aria-live="polite">{at !== undefined && <><b className="font-semibold">{at}</b>: {v === null ? "no clear pixel in this season" : readout(at)}</>}</p>
      <p className="text-[.95rem] text-soft">
        {floor !== null && policy ? `A fall below the dashed line, ${policy.change.drop.toFixed(2)} under the average before the cutoff, opens a loss. ` : ""}
        {seasons.some((s) => value(s) !== null && few(s)) ? "Hollow points had too few clear pixels to count. " : ""}{first ? `Red points are seasons since the loss was first seen, in ${first}.` : ""}
      </p>
      <details className="mt-1"><summary className="link cursor-pointer">Show the values as a table</summary>
        <table className="table mt-2 max-w-md"><thead><tr><th scope="col">Dry season</th><th scope="col">Mean NDVI</th><th scope="col">Clear share of plot</th></tr></thead>
          <tbody>{seasons.map((s) => <tr key={s}><td>{s}</td><td>{value(s)?.toFixed(2) ?? "no clear pixel"}</td><td>{Math.round(clear(s) * 100)}%{few(s) ? ", too little to count" : ""}</td></tr>)}</tbody></table></details>
    </figure>
  );
}
