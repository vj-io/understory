import { lazy, Suspense, useMemo, useState } from "react";
import { ApiError, getBlob, post, SNAPSHOT } from "../lib/api";
import { useGet } from "../lib/hooks";
import type { Board } from "../lib/replay";
import { boardAt } from "../lib/replay";
import { go, Link } from "../lib/route";
import { useFeed, usePlayer } from "../lib/run";
import { isRecorded, useSession } from "../lib/session";
import type { Cohort, PlotCollection, PlotFeature, Region } from "../lib/types";
import { Trouble, Waiting } from "../parts/bits";
import { PipelineBoard } from "../parts/board";
import { StartHere } from "../parts/guide";
import { lastTold, ReplayBar } from "../parts/replay-bar";
import { type Lens, TwoMaps, useUnder } from "../parts/two-maps";

const PlotMap = lazy(() => import("../parts/map"));
const NO_PLOTS: PlotFeature[] = [];

export function CohortView() {
  const { cohort, cohorts } = useSession();
  if (cohorts.error) return <div className="p-6"><Trouble error={cohorts.error} retry={cohorts.reload} /></div>;
  if (!cohorts.data) return <div className="px-6"><Waiting>Opening the desk…</Waiting></div>;
  if (!cohort) {
    return (
      <div className="px-6 py-14"><h1 className="max-w-2xl text-3xl">Upload a cohort to see which plots a buyer's screening will flag.</h1>
        {!SNAPSHOT && <p className="mt-5"><Link to="/upload" className="button button-main">Upload a cohort</Link></p>}</div>
    );
  }
  return <Desk cohort={cohort} />;
}

function Desk({ cohort }: { cohort: Cohort }) {
  const recorded = isRecorded(cohort);
  const plots = useGet<PlotCollection>(`/api/cohorts/${cohort.id}/plots`);
  const region = useGet<Region>(`/api/regions/${cohort.region}`);
  const feed = useFeed(cohort.id, !recorded);
  const player = usePlayer(recorded ? feed.events : NO_EVENTS);
  const now = useMemo(() => boardAt(feed.events, recorded ? 0 : feed.events.length), [feed.events, recorded]);
  const board = recorded ? player.board : now;
  const list = plots.data?.features ?? NO_PLOTS;
  const [lens, setLens] = useState<Lens>("run");
  const { under, done } = useUnder(plots.data ? list : null);

  if (plots.error) return <div className="p-6"><Trouble error={plots.error} retry={plots.reload} /></div>;
  return (
    <div className="flex flex-col">
      <TwoMaps plots={list} region={region.data} lens={lens} setLens={setLens} under={under} done={done} />
      <Counts cohort={cohort} plots={list} board={board} />
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.8fr)_minmax(24rem,1fr)]">
        <div className="h-[62vh] min-h-80 lg:sticky lg:top-0 lg:h-[max(26rem,calc(100vh-24.6rem))]">
          {region.data && plots.data ? (
            <Suspense fallback={<div className="grid h-full place-items-center bg-[#e4e5d8]"><Waiting>Drawing the map…</Waiting></div>}>
              <PlotMap region={region.data} plots={list} board={board} lens={lens} under={under} />
            </Suspense>
          ) : region.error ? <div className="p-6"><Trouble error={region.error} retry={region.reload}><p className="text-soft">The board still works.</p></Trouble></div>
            : <div className="grid h-full place-items-center bg-[#e4e5d8]"><Waiting>Drawing the map…</Waiting></div>}
        </div>
        <div className="px-4 pt-2 pb-4 sm:px-6 lg:border-l lg:border-line lg:px-4">
          {feed.error ? <Trouble error={feed.error}><p className="text-soft">Plots cannot be placed on the board without their history. Reload the page to try again.</p></Trouble>
            : !plots.data || !feed.loaded ? <Waiting>Reading the history of this run…</Waiting>
              : list.length === 0 ? <p>This cohort has no plots yet.</p> : <PipelineBoard plots={list} board={board} />}
        </div>
      </div>
      {recorded && feed.events.length > 0 && <ReplayBar player={player} events={feed.events} plots={list} recordedAt={cohort.recorded_at as string} />}
      {!recorded && !SNAPSHOT && (
        <section aria-label="Live run" className="sticky bottom-0 z-20 flex flex-wrap items-center gap-x-6 gap-y-1 border-t-[1.5px] border-ink bg-sheet px-4 py-3 sm:px-6">
          <p role="status" className="font-medium">{feed.link === "open" ? "Live: the board moves as the desk works." : feed.link === "lost" ? "The live connection dropped. Reconnecting; nothing is lost." : "Connecting to the live run…"}</p>
          <p className="mono min-w-0 truncate">{lastTold(feed.events, feed.events.length, list)}</p>
        </section>
      )}
    </div>
  );
}
const NO_EVENTS: never[] = [];

function Counts({ cohort, plots, board }: { cohort: Cohort; plots: PlotFeature[]; board: Board }) {
  const { cohorts } = useSession();
  const [trouble, setTrouble] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const runs = plots.map((p) => board[p.properties.id]);
  const items: [number, string, string?][] = [
    [plots.length || cohort.plots, "plots", "plot"], [runs.filter((r) => r?.everFlagged).length, "flagged"],
    [runs.filter((r) => r?.verdict === "REBUTTAL_READY").length, "rebuttals ready", "rebuttal ready"], [runs.filter((r) => r?.verdict === "FLAG_UPHELD").length, "flags stand", "flag stands"],
    [runs.filter((r) => r?.state === "AWAITING_FARMER").length, "with grower"],
  ];
  const attempt = async (what: () => Promise<void>) => {
    setBusy(true); setTrouble(null);
    try { await what(); } catch (e) { setTrouble(e instanceof ApiError ? e : new ApiError(0, "CLIENT", "That did not work.", String(e))); }
    setBusy(false);
  };
  const live = () => attempt(async () => {
    const made = await post<Cohort>("/api/demo/live-run", {});
    if (made) { cohorts.reload(); go(`/c/${made.id}`); }
  });
  const save = () => attempt(async () => {
    const url = URL.createObjectURL(await getBlob(`/api/cohorts/${cohort.id}/export.geojson`));
    const a = document.createElement("a");
    a.href = url; a.download = `${cohort.id}.geojson`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  });
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-line bg-sheet px-4 py-2 sm:px-6">
      <h2 className="sr-only">{cohort.name}</h2>
      <ul aria-label="Counts at this point in the run" className="flex flex-wrap gap-x-5">
        {items.map(([n, what, one]) => <li key={what} className={n && (what === "flagged" || what === "flags stand") ? "text-cherry" : ""}><b className="font-semibold tabular-nums">{n}</b> {n === 1 ? one ?? what : what}</li>)}
      </ul>
      <div className="flex flex-wrap gap-2 lg:ml-auto">
        <StartHere plots={plots} />
        {!SNAPSHOT && cohort.is_demo && <button type="button" className="button" onClick={live} disabled={busy}>Run live on five plots</button>}
        <button type="button" className="button" onClick={save} disabled={busy}>Export</button>
      </div>
      {trouble && <div className="w-full"><Trouble error={trouble}><p className="text-soft">{isRecorded(cohort) ? "The replay goes on." : ""}</p></Trouble></div>}
    </div>
  );
}
