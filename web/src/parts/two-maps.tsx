import { useEffect, useMemo, useState } from "react";
import { get } from "../lib/api";
import type { PlotDetail, PlotFeature, Profile, Region, Screening } from "../lib/types";
import { FlagMark } from "./bits";

export type Lens = "run" | Profile;
export type Under = Record<string, Partial<Record<Profile, string[]>>>;

/**
 * What each forest map says about each plot. Every plot is measured against both maps when it is screened, so this is
 * the same set of farms twice. The plot list may carry it one day; until then it is read from each plot's record.
 */
export function useUnder(plots: PlotFeature[] | null): { under: Under; missing: number; done: boolean } {
  const [got, setGot] = useState<{ of: PlotFeature[] | null; under: Under; missing: number }>({ of: null, under: {}, missing: 0 });
  const listed = useMemo(() => Object.fromEntries((plots ?? []).flatMap((p) => p.properties.flagged_under ? [[p.properties.id, p.properties.flagged_under]] : [])) as Under, [plots]);
  useEffect(() => {
    const todo = (plots ?? []).map((p) => p.properties.id).filter((id) => !listed[id]);
    if (!todo.length) return;
    const stop = new AbortController();
    const one = async () => {
      for (let id = todo.shift(); id && !stop.signal.aborted; id = todo.shift()) {
        const plot = id;
        const found = await get<PlotDetail>(`/api/plots/${plot}`, stop.signal)
          .then((d) => (d.evidence.findLast((e) => e.kind === "screening")?.payload as Screening | undefined)?.flagged_under, () => undefined);
        if (stop.signal.aborted) return;
        setGot((was) => {
          const base = was.of === plots ? was : { of: plots, under: {}, missing: 0 };
          return found ? { ...base, under: { ...base.under, [plot]: found } } : { ...base, missing: base.missing + 1 };
        });
      }
    };
    void Promise.all(Array.from({ length: 6 }, one));
    return () => stop.abort();
  }, [plots, listed]);
  const mine = got.of === plots ? got : { under: {}, missing: 0 };
  const under = { ...listed, ...mine.under };
  return { under, missing: mine.missing, done: !!plots && Object.keys(under).length + mine.missing >= plots.length };
}

export const asForest = (u: Under[string] | undefined, m: Profile) => !!u?.[m]?.includes("FOREST_2020_OVERLAP");

const NAME: Record<Profile, string> = { eu_map: "EU forest map", tree_cover: "Tree-cover map" };

export function TwoMaps({ plots, region, lens, setLens, under, done }: {
  plots: PlotFeature[]; region: Region | null; lens: Lens; setLens: (l: Lens) => void; under: Under; done: boolean;
}) {
  const known = plots.filter((p) => under[p.properties.id]);
  // Farms the EU map flags come first in both rows, so the two rows can be read against each other.
  const order = [...known].sort((a, b) => Number(asForest(under[b.properties.id], "eu_map")) - Number(asForest(under[a.properties.id], "eu_map")));
  return (
    <section aria-labelledby="two-maps" className="grid gap-x-8 gap-y-4 border-b border-line px-4 py-4 sm:px-6 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)_minmax(0,1fr)]">
      <div>
        <h1 id="two-maps" className="text-[1.65rem] leading-[1.12]">Same farms, two maps. The map a buyer picks decides who gets flagged.</h1>
        <p className="mt-1.5 max-w-[62ch] text-[.95rem] text-soft">Coffee here grows under shade trees. WorldCover maps tree cover, not forest: it is not wrong, it answers another question. We do not know which map any given buyer uses.</p>
      </div>
      {(["eu_map", "tree_cover"] as const).map((m) => {
        const n = known.filter((p) => asForest(under[p.properties.id], m)).length;
        const layer = region?.overlays.find((o) => o.id === region.profiles[m]);
        return (
          <button key={m} type="button" aria-pressed={lens === m} onClick={() => setLens(lens === m ? "run" : m)}
            className={`group flex flex-col items-start rounded-md border-[1.5px] px-4 pt-3 pb-3 text-left ${lens === m ? "border-ink bg-sheet shadow-[inset_0_-5px_0_var(--color-ink)]" : "border-rule bg-sheet hover:border-ink"}`}>
            <span className="flex w-full items-baseline justify-between gap-3"><span className="text-lg font-semibold">{NAME[m]}</span>
              <span className="link text-[.9rem]">{lens === m ? "Back to the run" : "Show on the map"}</span></span>
            <span className="text-[.88rem] text-soft">{layer?.label ?? region?.profiles[m] ?? " "}</span>
            <span className="mt-auto pt-2 text-lg leading-tight" aria-live="off">
              {known.length === 0 ? "Checking each plot against this map" : <><FlagMark /> <b className="font-semibold text-cherry">{n}</b> of {known.length} {done ? "plots" : "plots checked so far"} flagged as forest</>}
            </span>
            <span className="mt-1.5 flex min-h-4 w-full flex-wrap gap-[2px]" aria-hidden="true">
              {order.map((p) => <span key={p.properties.id} className={`h-4 w-[5px] ${asForest(under[p.properties.id], m) ? "bg-cherry" : "bg-sheet outline-1 -outline-offset-1 outline-leaf"}`} />)}
            </span>
          </button>
        );
      })}
    </section>
  );
}
