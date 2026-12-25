import { useState } from "react";
import { ApiError, get } from "../lib/api";
import { type ChainResult, checkChain } from "../lib/chain";
import { reducedMotion } from "../lib/hooks";
import type { ChainLink } from "../lib/types";
import { Trouble } from "./bits";

/** Changes one digit or letter in the middle of one event, the way a quiet edit would. */
export function tamper(links: ChainLink[]): { links: ChainLink[]; at: number; from: string; to: string } | null {
  const at = Math.floor(links.length / 2), link = links[at];
  const i = link ? link.body.search(/\d(?=[^\d]*$)/) : -1;
  if (!link || i < 0) return null;
  const from = link.body[i] as string, to = String((Number(from) + 1) % 10);
  return { links: links.map((l, n) => n === at ? { ...l, body: l.body.slice(0, i) + to + l.body.slice(i + 1) } : l), at, from, to };
}

type Run = { links: ChainLink[]; done: number; result: ChainResult | null; changed: { at: number; from: string; to: string } | null };

export function ChainCheck({ plotId, head }: { plotId: string; head: string | null }) {
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const able = typeof crypto !== "undefined" && !!crypto.subtle;
  const busy = !!run && !run.result;

  const check = async (withEdit: boolean) => {
    setError(null);
    try {
      const got = (await get<{ links: ChainLink[] }>(`/api/plots/${plotId}/chain`)).links;
      const edit = withEdit ? tamper(got) : null, links = edit?.links ?? got;
      setRun({ links, done: 0, result: null, changed: edit });
      const pause = reducedMotion() ? 0 : Math.min(45, 1600 / links.length);
      const result = await checkChain(links, plotId, async (done) => {
        setRun((r) => r && { ...r, done });
        if (pause) await new Promise((next) => setTimeout(next, pause));
      });
      setRun((r) => r && { ...r, result });
    } catch (e) {
      setRun(null);
      setError(e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The check could not run.", String(e)));
    }
  };

  const r = run?.result, same = r?.head && r.head === head;
  return (
    <section aria-label="Check the history" className="border-[1.5px] border-ink bg-sheet p-5">
      <h3 className="text-lg">Check this history yourself</h3>
      <p className="mt-1 max-w-[68ch]">Each event carries a fingerprint made from its own text and the fingerprint before it. Your browser can work all of them out again, without trusting this service.</p>
      {!able && <p role="alert" className="mt-3 font-medium">This page was opened without a secure connection, so the browser will not compute fingerprints. Open it over https or on localhost.</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="button button-main" disabled={!able || busy} onClick={() => void check(false)}>{r && !run.changed ? "Check again" : "Check in this browser"}</button>
        <button type="button" className="button" disabled={!able || busy} onClick={() => void check(true)}>Change one character and check</button>
      </div>
      {error && <div className="mt-4"><Trouble error={error} /></div>}
      {run && (
        <>
          <ol className="mt-4 flex flex-wrap gap-y-1.5" aria-hidden="true">
            {run.links.map((l, i) => {
              const bad = r?.brokenAt === i, ok = i < run.done, after = r && r.brokenAt !== null && i > r.brokenAt;
              return (
                <li key={l.seq} className="flex items-center">
                  {i > 0 && <span className={`h-[1.5px] w-1.5 ${ok ? "bg-leaf" : bad ? "bg-cherry" : "bg-rule"}`} />}
                  <span className={`grid size-[1.05rem] place-items-center border-[1.5px] ${bad ? "border-cherry bg-cherry text-sheet" : ok ? "border-leaf bg-leaf text-sheet" : `border-rule ${after ? "opacity-50" : ""}`}`}>
                    {(ok || bad) && <svg width="9" height="9" viewBox="0 0 9 9"><path d={bad ? "M1.5 1.5l6 6M7.5 1.5l-6 6" : "M1 4.8 3.4 7.2 8 1.8"} fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>}
                  </span>
                </li>
              );
            })}
          </ol>
          <div role="status" className="mt-3">
            {!r ? <p>Working through {run.links.length} events…</p>
              : r.brokenAt === null ? (
                <p className="max-w-[72ch]"><b className="font-semibold text-leaf">All {r.checked} links hold.</b> The last fingerprint, computed here, is <span className="mono break-all">{r.head}</span>
                  {same ? ", the same as the one printed on this plot's record and dossier." : head ? ". That is not the one printed on this record: the page may be older than the history. Reload and check again." : "."}</p>
              ) : (
                <p className="max-w-[72ch]"><b className="font-semibold text-cherry">The chain breaks at event {r.brokenAt + 1}.</b> {r.why}{run.changed && r.brokenAt === run.changed.at && ` This is the event where one character was changed, from ${run.changed.from} to ${run.changed.to}, in this browser only.`} Nothing after it can be relied on.</p>
              )}
          </div>
        </>
      )}
      <p className="mt-3 max-w-[72ch] text-[.95rem] text-soft">What this shows: the history has not been altered since the fingerprint on the dossier was printed. What it does not show: that the evidence itself is true.</p>
    </section>
  );
}
