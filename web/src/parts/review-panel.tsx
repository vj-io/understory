import { useState, type FormEvent } from "react";
import { ApiError, post, SNAPSHOT } from "../lib/api";
import { day } from "../lib/format";
import { useSession } from "../lib/session";
import type { PlotDetail } from "../lib/types";
import { Trouble } from "./bits";

export const LEAST = 20;
// Kept while the page is open, never stored: the token opens every review.
let token = "", reviewer = "";

export const DECISION: Record<string, string> = { approve: "Approved", reject: "Rejected, the flag stands", request_evidence: "Sent back for more evidence" };

export function ReviewPanel({ plot, recorded, onDone }: { plot: PlotDetail; recorded: boolean; onDone: (p: PlotDetail | null) => void }) {
  const { health } = useSession();
  const [why, setWhy] = useState("");
  const [name, setName] = useState(reviewer);
  const [pass, setPass] = useState(token);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const upheld = plot.card.verdict === "FLAG_UPHELD";
  const short = LEAST - why.trim().length;

  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const decision = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null)?.value;
    if (!decision || short > 0) return;
    token = pass; reviewer = name;
    setBusy(true); setError(null);
    try {
      onDone(await post<PlotDetail>(`/api/plots/${plot.card.id}/review`, { decision, justification: why.trim(), ...(name.trim() ? { reviewer: name.trim() } : {}) }, pass ? { "X-Reviewer-Token": pass } : {}));
    } catch (x) {
      setError(x instanceof ApiError ? x : new ApiError(0, "CLIENT", "The decision was not sent.", String(x)));
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="decide" className="border-[1.5px] border-ink bg-sheet p-5">
      <h2 id="decide" className="text-xl">A person decides here</h2>
      <p className="mt-1 text-soft">{upheld ? "The rules say the flag stands. Rejecting confirms it." : "The rules make a recommendation. Nothing leaves this desk until a person signs."}</p>
      {SNAPSHOT || recorded ? (
        <p className="mt-3 border-l-4 border-rule pl-3">{SNAPSHOT ? "This page is a recording, so nothing can be decided on it." : "This cohort is a recording of a finished run, so its plots take no more decisions. Start a live run from the cohort page to sign one yourself."}</p>
      ) : (
        <form className="mt-3 space-y-3" onSubmit={send}>
          <label className="block"><span className="font-medium">Your reasons</span>
            {upheld && <span className="block text-[.92rem] text-soft">To approve against the rules, state the evidence that the loss lies within land in agricultural use before the cutoff.</span>}
            <textarea className="field mt-1 min-h-28" required minLength={LEAST} maxLength={2000} value={why} onChange={(e) => setWhy(e.target.value)} aria-describedby="least" />
            <span id="least" className="block text-[.92rem] text-soft">{short > 0 ? `${short} more ${short === 1 ? "character" : "characters"} needed. This is kept in the history and printed on the dossier.` : "Kept in the history and printed on the dossier."}</span></label>
          <label className="block"><span className="font-medium">Your name</span><input className="field mt-1" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" placeholder="reviewer" /></label>
          {(!health?.demo_mode || error?.status === 401) && <label className="block"><span className="font-medium">Reviewer token</span><input className="field mt-1" type="password" value={pass} onChange={(e) => setPass(e.target.value)} autoComplete="off" /></label>}
          {error && <Trouble error={error} />}
          <div className="flex flex-col gap-2">
            {upheld ? <>
              <button className="button button-main" value="reject" disabled={busy || short > 0}>Reject: the flag stands</button>
              <button className="button" value="request_evidence" disabled={busy || short > 0}>Ask for more evidence</button>
              <button className="button" value="approve" disabled={busy || short > 0}>Override and approve</button>
            </> : <>
              <button className="button button-main" value="approve" disabled={busy || short > 0}>Approve the rebuttal</button>
              <button className="button" value="request_evidence" disabled={busy || short > 0}>Ask for more evidence</button>
              <button className="button" value="reject" disabled={busy || short > 0}>Reject: the flag stands</button>
            </>}
          </div>
        </form>
      )}
    </section>
  );
}

export const Signed = ({ plot }: { plot: PlotDetail }) => !plot.reviews?.length ? null : (
  <section aria-label="Decisions" className="border-t-[1.5px] border-ink pt-3">
    <h2 className="text-lg">Signed</h2>
    {plot.reviews.map((r) => <div key={r.created_at} className="mt-2"><p className="font-medium">{DECISION[r.decision] ?? r.decision}</p><p className="whitespace-pre-wrap">{r.justification}</p><p className="text-[.92rem] text-soft">{r.reviewer}, {day(r.created_at)}</p></div>)}
  </section>
);
