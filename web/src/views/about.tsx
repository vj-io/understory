import { useGet } from "../lib/hooks";
import { useSession } from "../lib/session";
import type { Chips, PlotCollection, PlotDetail } from "../lib/types";
import { startPlots } from "../parts/guide";
import { ChipFrame } from "../parts/chips";

export function About() {
  const { cohort } = useSession();
  const plots = useGet<PlotCollection>(cohort ? `/api/cohorts/${cohort.id}/plots` : null).data;
  const first = plots && startPlots(plots.features).first;
  const plot = useGet<PlotDetail>(first ? `/api/plots/${first.properties.id}` : null).data;
  const item = plot?.evidence.findLast((e) => e.kind === "s2_chips"), chips = item?.payload as Chips | undefined;
  const last = (chips?.chips.length ?? 0) - 1, chip = chips?.chips[last], url = item?.blob_urls?.[last];
  return (
    <div className="grid grid-cols-1 gap-6 sm:grid-cols-[minmax(0,1fr)_15rem]">
      <div className="space-y-3 text-[1.05rem]">
        <p>From 30 December 2026, coffee can enter the EU only if every plot it came from is mapped and shown not to have been forest after 2020.</p>
        <p>Buyers check plots against satellite maps, and from above, coffee under shade trees can look like forest.</p>
        <p>Understory gathers the evidence for each flagged plot. Code measures and decides, a person signs, and when the evidence shows loss the flag stands.</p>
      </div>
      {chip && url && chips && (
        <figure><ChipFrame url={url} chips={chips} alt={`Satellite image of a coffee plot in the ${chip.season} dry season, its boundary drawn in white.`} />
          <figcaption className="mt-1 text-[.9rem] text-soft">A flagged plot from this cohort. The outline is the boundary the grower gave.</figcaption></figure>
      )}
    </div>
  );
}
