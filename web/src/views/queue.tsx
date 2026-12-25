import { useEffect, useMemo, useState } from "react";
import { useGet } from "../lib/hooks";
import { duration, hectares } from "../lib/format";
import { go, Link } from "../lib/route";
import { isRecorded, useSession } from "../lib/session";
import { standing, VERDICT } from "../lib/status";
import type { PlotCollection } from "../lib/types";
import { Flags, Person, StatusLabel, Trouble, Waiting } from "../parts/bits";
import { Glyph } from "../parts/glyph";

const ORDER = ["FLAG_UPHELD", "INCONCLUSIVE", "REBUTTAL_READY"];

export function QueueView() {
  const { cohort, cohorts } = useSession();
  const plots = useGet<PlotCollection>(cohort ? `/api/cohorts/${cohort.id}/plots` : null);
  const rows = useMemo(() => (plots.data?.features ?? []).filter((p) => p.properties.state === "IN_REVIEW")
    .sort((a, b) => ORDER.indexOf(a.properties.verdict ?? "") - ORDER.indexOf(b.properties.verdict ?? "") || (a.properties.updated_at ?? "").localeCompare(b.properties.updated_at ?? "")), [plots.data]);
  const [at, setAt] = useState(0);
  const [opened] = useState(() => Date.now());
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target instanceof HTMLElement && e.target.closest("input, select, textarea, dialog"))) return;
      const step = e.key === "j" ? 1 : e.key === "k" ? -1 : 0;
      if (step) { setAt((n) => { const to = Math.max(0, Math.min(rows.length - 1, n + step)); document.getElementById(`row-${to}`)?.focus(); return to; }); e.preventDefault(); }
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, [rows]);

  // A recording is as old as the day it was made, so its waiting times run to the moment it was saved.
  const now = isRecorded(cohort) ? Date.parse(cohort?.recorded_at ?? "") : opened;
  return (
    <div className="px-4 py-6 sm:px-6">
      <h1 className="text-[1.75rem]">Waiting for a person</h1>
      <p className="max-w-[68ch] text-soft">A plot leaves this list only when someone signs a decision. Plots where the flag stands come first. Press J and K to move, Enter to open.</p>
      {plots.error ? <div className="mt-5"><Trouble error={plots.error} retry={plots.reload} /></div> : !cohort && cohorts.data?.length === 0 ? <p className="mt-6 text-lg">There is no cohort yet. <Link to="/upload" className="link">Upload a grower list</Link></p>
        : !plots.data ? <Waiting>Fetching the queue…</Waiting>
        : rows.length === 0 ? <p className="mt-6 text-lg">Nothing is waiting for a decision. <Link to="/" className="link">Back to the cohort</Link></p> : (
          <ul className="mt-5 border-t-[1.5px] border-ink">
            {rows.map((p, i) => {
              const c = p.properties, age = now - Date.parse(c.updated_at ?? "");
              return (
                <li key={c.id} className="border-b border-line">
                  <a id={`row-${i}`} href={`/plots/${c.id}`} onFocus={() => setAt(i)} onClick={(e) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); go(`/plots/${c.id}?tab=assessment`); } }}
                    className={`grid grid-cols-1 items-center gap-x-6 gap-y-1 px-2 py-3 outline-offset-[-3px] hover:bg-sheet sm:grid-cols-[3rem_minmax(0,1.2fr)_minmax(0,1.4fr)_minmax(0,1.3fr)_7rem] ${i === at ? "bg-sheet" : ""}`}>
                    <Glyph geometry={p.geometry} status="review" flagged={c.verdict === "FLAG_UPHELD"} size={44} />
                    <span className="min-w-0"><span className="block truncate text-lg font-medium"><Person name={c.producer_name} /></span><span className="block text-soft">{c.village ?? "Village not given"}, {hectares(c.declared_area_ha)}</span></span>
                    <Flags codes={c.flags} />
                    <span><StatusLabel plot={standing(c)} /><span className="block text-[.92rem] text-soft">{c.verdict ? VERDICT[c.verdict] : "Not assessed"}{c.rule && <>, rule <span className="mono">{c.rule}</span></>}</span></span>
                    <span className="text-soft">{Number.isFinite(age) && age >= 0 ? `waiting ${duration(age)}` : ""}</span>
                  </a>
                </li>
              );
            })}
          </ul>
        )}
    </div>
  );
}
