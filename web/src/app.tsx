import { useEffect, useMemo, useState } from "react";
import { SNAPSHOT } from "./lib/api";
import { useGet } from "./lib/hooks";
import { go, Link, useRoute } from "./lib/route";
import { type Session, SessionContext } from "./lib/session";
import type { Cohort, Health, PlotDetail } from "./lib/types";
import { Dialog } from "./parts/bits";
import { Hatch } from "./parts/glyph";
import { About } from "./views/about";
import { CohortView } from "./views/cohort";
import { DossierView } from "./views/dossier";
import { LabView } from "./views/lab";
import { MetricsView } from "./views/metrics";
import { PlotView } from "./views/plot";
import { QueueView } from "./views/queue";
import { UploadView } from "./views/upload";

const TITLES: Record<string, string> = { review: "Review queue", metrics: "Metrics", upload: "Upload", lab: "Try to break it" };

export function App() {
  const { path } = useRoute();
  const [view = "", id = "", sub = ""] = path.split("/").slice(1);
  const health = useGet<Health>("/api/healthz").data;
  const cohorts = useGet<Cohort[]>("/api/cohorts");
  const [about, setAbout] = useState(false);
  // The cohort on the desk: named in the address, or the one the last page belonged to, or the recorded demo.
  const [last, setLast] = useState<string | null>(null);
  const plotPath = view === "plots" && id ? `/api/plots/${id}` : null;
  const plot = useGet<PlotDetail>(plotPath);
  const wanted = view === "c" ? id : plot.data?.cohort_id ?? last;
  const list = cohorts.data;
  const cohort = useMemo(() => list?.find((c) => c.id === wanted) ?? (view === "c" ? null : list?.find((c) => c.recorded_at) ?? list?.[0] ?? null), [list, wanted, view]);
  if (cohort && cohort.id !== last) setLast(cohort.id);
  const unknown = view === "c" && !!list && !cohort;

  useEffect(() => { document.title = `${view === "plots" ? plot.data?.card.producer_name ?? "Plot" : TITLES[view] ?? cohort?.name ?? "Cohort"}, Understory`; }, [view, plot.data, cohort]);

  const session: Session = { health, cohorts, cohort };
  const nav = (to: string, name: string, on: boolean) =>
    <li key={to}><Link to={to} aria-current={on ? "page" : undefined} className={`block px-0.5 pt-1.5 pb-1 ${on ? "font-semibold shadow-[inset_0_-2.5px_0_var(--color-ink)]" : "hover:shadow-[inset_0_-1px_0_var(--color-ink)]"}`}>{name}</Link></li>;
  const home = cohort ? `/c/${cohort.id}` : "/";

  return (
    <SessionContext.Provider value={session}>
      <Hatch />
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-sheet focus:p-3" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to the content</a>
      <header className="border-b border-line bg-sheet">
        <div className="flex flex-wrap items-center gap-x-8 gap-y-1 px-4 pt-2 pb-1.5 sm:px-6">
          <Link to={home} className="flex items-center gap-2 text-[1.35rem] font-semibold tracking-[-.01em]">
            <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true"><path d="M4 23 8 7l12-4 9 9-4 15-13 2z" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round" /><circle cx="16.5" cy="16" r="3.8" fill="var(--color-cherry)" /></svg>
            <span className="translate-y-[.06em]">Understory</span>
          </Link>
          <nav aria-label="Main" className="min-w-0"><ul className="flex flex-wrap gap-x-5">
            {nav(home, "Cohort", view === "" || view === "c" || view === "plots")}
            {nav("/review", "Review queue", view === "review")}
            {nav("/metrics", "Metrics", view === "metrics")}
            {!SNAPSHOT && nav("/upload", "Upload", view === "upload")}
            {!SNAPSHOT && nav("/lab", "Try to break it", view === "lab")}
          </ul></nav>
          {list && list.length > 0 && (
            <label className="flex min-w-0 items-center gap-2 lg:ml-auto"><span className="sr-only">Cohort on the desk</span>
              <select className="field max-w-80 min-w-0 py-1!" value={cohort?.id ?? ""} onChange={(e) => go(`/c/${e.target.value}`)}>
                {!cohort && <option value="">Choose a cohort</option>}
                {list.map((c) => <option key={c.id} value={c.id}>{c.name}{c.recorded_at ? " (recorded)" : ""}</option>)}
              </select></label>
          )}
        </div>
      </header>
      <Notices health={health} onAbout={() => setAbout(true)} />
      <main id="main" tabIndex={-1} className="outline-none">
        {view === "plots" && sub === "dossier" ? <DossierView id={id} plot={plot} />
          : view === "plots" ? <PlotView key={id} plot={plot} />
            : view === "review" ? <QueueView />
              : view === "metrics" ? <MetricsView />
                : view === "upload" ? <UploadView />
                  : view === "lab" ? <LabView />
                    : unknown ? <Missing /> : <CohortView key={cohort?.id} />}
      </main>
      <Dialog open={about} onClose={() => setAbout(false)} title="What is this?">{about && <About />}</Dialog>
    </SessionContext.Provider>
  );
}

const Missing = () => (
  <div className="px-6 py-10"><h1 className="text-2xl">There is no such cohort</h1><p className="mt-2"><Link to="/" className="link">Go to the demo cohort</Link></p></div>
);

function Notices({ health, onAbout }: { health: Health | null; onAbout: () => void }) {
  return (
    <div className="border-b border-line px-4 pt-1.5 pb-1 text-[.92rem] sm:px-6">
      {import.meta.env.VITE_FIXTURES && <p className="font-semibold">Development fixtures. Nothing on this page is real.</p>}
      <div className="flex flex-wrap justify-between gap-x-6">
        <p>Demo data: grower identities and documents are synthetic. Terrain and satellite imagery are real.{SNAPSHOT && " This page is a recording: nothing on it can be changed."}</p>
        <button type="button" className="link" onClick={onAbout}>What is this?</button>
      </div>
      {health?.models_enabled === false && <p className="font-medium">No language model is configured. Records are not read and no narrative is written.</p>}
      {health?.status === "degraded" && <p className="font-medium">The service is running with a fault{health.db ? "" : ": its database does not answer"}. What you see may be out of date.</p>}
    </div>
  );
}
