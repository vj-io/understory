import { useState } from "react";
import { Link } from "../lib/route";
import { endGuide, guideOff } from "../lib/session";
import type { Chips, PlotDetail, PlotFeature } from "../lib/types";

/** The two plots the guided path visits: one whose flag was answered, one whose flag stands. */
export function startPlots(plots: PlotFeature[]): { first: PlotFeature | null; stands: PlotFeature | null } {
  const with_ = (v: string) => plots.filter((p) => p.properties.verdict === v)
    .sort((a, b) => Number(b.properties.state === "IN_REVIEW") - Number(a.properties.state === "IN_REVIEW"));
  return { first: with_("REBUTTAL_READY")[0] ?? plots.find((p) => p.properties.ever_flagged) ?? null, stands: with_("FLAG_UPHELD")[0] ?? null };
}

export function StartHere({ plots }: { plots: PlotFeature[] }) {
  const { first } = startPlots(plots);
  return first && <Link to={`/plots/${first.properties.id}`} className="button button-main">Start here: a flagged plot
    <svg width="16" height="12" viewBox="0 0 16 12" aria-hidden="true" className="shrink-0"><path d="M0 6h14M9 1l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg></Link>;
}

/** What to look at on each tab of the first plot. Every sentence is taken from that plot's own record. */
export function Guide({ plot, stands, tab, setTab }: { plot: PlotDetail; stands: PlotFeature | null; tab: string; setTab: (t: string) => void }) {
  const [off, setOff] = useState(guideOff);
  if (off) return null;
  const seasons = (plot.evidence.findLast((e) => e.kind === "s2_chips")?.payload as Chips | undefined)?.chips.length ?? 0;
  const doc = plot.decision?.documents?.find((d) => d.counted);
  const forest = plot.card.flags.includes("FOREST_2020_OVERLAP");
  const steps = [
    { tab: "evidence", name: "Evidence", text: `${forest ? "The buyer's map says forest." : "A satellite layer raised a flag."}${seasons ? ` Here are ${seasons} dry seasons of imagery over this plot.` : ""}` },
    { tab: "documents", name: "Documents", text: doc ? `The land record, read from a photo.${doc.on_or_before_cutoff ? " Its crop year is before the cutoff" : ""}${doc.extent_vs_plot_ratio ? ", and its area is set against the map." : "."}` : "What the grower sent, and what is still missing." },
    { tab: "assessment", name: "Assessment", text: `The verdict comes from a rule table. Point at any underlined number to see where it came from.${plot.challenge?.stands ? " A second agent tried to break this and could not." : ""}` },
  ];
  const at = steps.findIndex((s) => s.tab === tab);
  return (
    <aside aria-label="Guided path" className="flex flex-wrap items-center gap-x-6 gap-y-2 bg-leaf-wash px-4 pt-3 pb-2.5 sm:px-6">
      <ol className="flex flex-wrap gap-2">
        {steps.map((s, i) => (
          <li key={s.tab}><button type="button" aria-current={i === at ? "step" : undefined} onClick={() => setTab(s.tab)} className={`rounded-md border-[1.5px] px-3 pt-1 pb-0.5 ${i === at ? "border-ink bg-ink text-sheet" : "border-ink/50 hover:border-ink"}`}>{i + 1}. {s.name}</button></li>
        ))}
        {stands && <li><Link to={`/plots/${stands.properties.id}`} className="block rounded-md border-[1.5px] border-ink/50 px-3 pt-1 pb-0.5 hover:border-ink">4. A plot where the flag stands</Link></li>}
      </ol>
      <p className="min-w-0 flex-1 basis-72">{steps[at]?.text ?? "The messages and the log are the rest of this plot's record."}</p>
      <button type="button" className="link text-[.95rem]" onClick={() => { endGuide(); setOff(true); }}>Hide the guide</button>
    </aside>
  );
}
