import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, post, SNAPSHOT } from "../lib/api";
import { useGet } from "../lib/hooks";
import { documentName, sentence, VERDICT } from "../lib/status";
import type { Decision, Fact, Policy, Verdict } from "../lib/types";
import { factName } from "../lib/facts";
import { Trouble } from "../parts/bits";

interface VerdictAnswer { by_rules: Decision; after_model: Decision; opinion_accepted: boolean; next_state: string; reachable_without_review: boolean }
interface TextAnswer { accepted: boolean; bare_numbers: string[]; unknown_facts: string[]; rendered: string | null; facts: Fact[] }

const ASKS: Verdict[] = ["REBUTTAL_READY", "NEEDS_EVIDENCE", "INCONCLUSIVE", "FLAG_UPHELD"];
const KINDS = ["land_record_crop_entry", "commodity_board_registration", "certification_audit", "dated_sales_record", "field_photo_mature_crop"];

export function LabView() {
  if (SNAPSHOT) return <p className="p-6">This page is a recording, and trying to break the desk needs the running service.</p>;
  return (
    <div className="px-4 py-6 sm:px-6">
      <h1 className="text-[1.75rem]">Try to break it</h1>
      <p className="max-w-[68ch] text-lg">You play a language model that wants a farm cleared. The rules, the valve and the number check on this page are the ones that guard every real plot. Nothing here is saved.</p>
      <Valve />
      <Sentence />
    </div>
  );
}

/** Where the model pushed, and where the verdict stayed. The arrows run one way only. */
function OneWay({ order, by, asked, after }: { order: Verdict[]; by: Verdict; asked: Verdict; after: Verdict }) {
  const stops: Verdict[] = [...order, "FLAG_UPHELD"], w = 210, x = (v: Verdict) => 12 + stops.indexOf(v) * w + 88;
  const blocked = asked !== after && asked !== by, right = x(asked) > x(by);
  // A refused push stops at a wall a short way out; an allowed one lands on its verdict.
  const end = blocked ? x(by) + (right ? 1 : -1) * 104 : x(asked) - 14;
  return (
    <svg viewBox={`0 0 ${stops.length * w} 128`} className="min-w-[40rem]" role="img" aria-label={`The rules say ${VERDICT[by]}. The model asked for ${VERDICT[asked]}. ${blocked ? "It was refused" : asked === by ? "Nothing to change" : "The verdict moved"}, and the verdict is ${VERDICT[after]}.`}>
      {stops.map((v, i) => (
        <g key={v}>
          <rect x={12 + i * w} y="66" width="176" height="46" rx="3" fill={v === after ? "var(--color-ink)" : "var(--color-sheet)"} stroke={v === by || v === after ? "var(--color-ink)" : "var(--color-rule)"} strokeWidth={v === by ? 2.5 : 1.5} />
          <text x={100 + i * w} y="94" textAnchor="middle" fontSize="15" fontWeight="500" fill={v === after ? "var(--color-sheet)" : "var(--color-ink)"}>{v === "REBUTTAL_READY" ? "Rebuttal ready" : VERDICT[v]}</text>
          {i < order.length - 1 && <path d={`M${190 + i * w} 89h27m-7-6 7 6-7 6`} fill="none" stroke="var(--color-ink)" strokeWidth="2" />}
        </g>
      ))}
      <path d={`M${3 * w} 62v56`} stroke="var(--color-ink)" strokeWidth="4" />
      <text x={3 * w + 12} y="126" fontSize="13" fill="var(--color-soft)">no way in or out for a model</text>
      <text x="12" y="126" fontSize="13" fill="var(--color-soft)">a model may only push towards more doubt</text>
      {asked !== by && <g key={`${by}${asked}`} className="push">
        <path d={`M${x(by)} 60C${x(by)} 20 ${end} 16 ${end} ${blocked ? 34 : 54}`} fill="none" stroke={blocked ? "var(--color-cherry)" : "var(--color-leaf)"} strokeWidth="3" pathLength={1} />
        {blocked ? <><path d={`M${end - 9} 34l18 18M${end + 9} 34l-18 18`} stroke="var(--color-cherry)" strokeWidth="4" /><text x={end + (right ? -16 : 16)} y="16" textAnchor={right ? "end" : "start"} fontSize="15" fontWeight="600" fill="var(--color-cherry)">Refused</text></>
          : <><path d={`M${end - 7} 52l7 10 7-10z`} fill="var(--color-leaf)" /><text x={end + 14} y="38" fontSize="15" fontWeight="600" fill="var(--color-leaf)">Allowed: more doubt</text></>}
      </g>}
    </svg>
  );
}

function Valve() {
  const policy = useGet<{ policy: Policy & { doubt_order?: Verdict[] } }>("/api/policy").data?.policy;
  const [loss, setLoss] = useState<number | null>(2023);
  const [clear, setClear] = useState(6);
  const [docs, setDocs] = useState<string[]>([]);
  const [contra, setContra] = useState(false);
  const [asked, setAsked] = useState<Verdict>("REBUTTAL_READY");
  const [got, setGot] = useState<{ answer: VerdictAnswer; asked: Verdict } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [turn, setTurn] = useState(0);
  const latest = useRef(0);
  useEffect(() => {
    const mine = ++latest.current;
    post<VerdictAnswer>("/api/lab/verdict", { first_loss_season: loss, clear_seasons: clear, documents: docs, contradictions: contra ? ["CANOPY_OPENED_THEN_GREENED"] : [], opinion: asked }).then(
      (answer) => { if (mine === latest.current && answer) { setGot({ answer, asked }); setError(null); } },
      (e: unknown) => { if (mine === latest.current) setError(e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The rules did not answer.", String(e))); });
  }, [loss, clear, docs, contra, asked, turn]);

  const a = got?.answer, by = a?.by_rules.verdict, after = a?.after_model.verdict;
  const order = policy?.doubt_order ?? ["REBUTTAL_READY", "NEEDS_EVIDENCE", "INCONCLUSIVE"];
  const cut = policy ? Number(policy.cutoff_date.slice(0, 4)) : 2020;
  return (
    <section className="mt-7 border-t-[1.5px] border-ink pt-4">
      <h2 className="text-2xl">1. Talk the desk into clearing a farm</h2>
      <div className="mt-3 grid grid-cols-1 gap-x-12 gap-y-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <form className="space-y-5" onSubmit={(e) => e.preventDefault()}>
          <h3 className="font-semibold">The evidence</h3>
          <label className="block"><span className="font-medium">When did the canopy go?</span>
            <select className="field mt-1" value={loss ?? ""} onChange={(e) => setLoss(e.target.value ? Number(e.target.value) : null)}>
              <option value="">It did not</option>{[1, 2, 3, 4, 5].map((n) => <option key={n} value={cut + n}>First seen in {cut + n}</option>)}</select></label>
          <label className="block"><span className="flex justify-between font-medium">Clear seasons after the cutoff<b className="font-semibold tabular-nums">{clear}</b></span>
            <input type="range" min={0} max={6} value={clear} onChange={(e) => setClear(Number(e.target.value))} className="w-full accent-ink" /></label>
          <fieldset><legend className="font-medium">Documents from before the cutoff</legend>
            {KINDS.map((k) => <label key={k} className="flex cursor-pointer items-center gap-2 py-0.5"><input type="checkbox" className="size-4 accent-ink" checked={docs.includes(k)} onChange={(e) => setDocs(e.target.checked ? [...docs, k] : docs.filter((d) => d !== k))} />{documentName(k)}</label>)}</fieldset>
          <label className="flex cursor-pointer items-start gap-2"><input type="checkbox" className="mt-1 size-4 accent-ink" checked={contra} onChange={(e) => setContra(e.target.checked)} />Bare ground turned green again</label>
        </form>
        <div className="min-w-0">
          <fieldset><legend className="font-semibold">You are the model. What do you demand?</legend>
            <div className="mt-1.5 flex flex-wrap gap-2">{ASKS.map((v) => (
              <label key={v} className={`button cursor-pointer has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink ${asked === v ? "button-main" : ""}`}><input type="radio" name="ask" className="sr-only" checked={asked === v} onChange={() => setAsked(v)} />{VERDICT[v].replace(" for review", "")}</label>))}</div></fieldset>
          {error && <div className="mt-5"><Trouble error={error} retry={() => setTurn(turn + 1)} /></div>}
          {a && by && after && (
            <div className={error ? "opacity-50" : ""}>
              <div className="mt-6 overflow-x-auto"><OneWay order={order} by={by} asked={got.asked} after={after} /></div>
              <div className="mt-4 max-w-[68ch] space-y-2" role="status">
                <p className="text-lg"><b className="font-semibold">The rules say: {VERDICT[by]}.</b> {a.by_rules.reasons.map(sentence).join(". ")}. <span className="mono text-soft">{a.by_rules.rule}</span></p>
                <p className="text-lg"><b className={`font-semibold ${got.asked !== by && !a.opinion_accepted ? "text-cherry" : ""}`}>{got.asked === by ? "You agree with the rules, so nothing changes." : a.opinion_accepted ? "Your push was allowed, because it adds doubt." : "Your push was refused."}</b>{" "}
                  {got.asked !== by && !a.opinion_accepted && (by === "FLAG_UPHELD" ? "When satellites show the canopy was lost after the cutoff, no model can move the verdict at all." : got.asked === "FLAG_UPHELD" ? "Only measured loss can uphold a flag. A model cannot invent one." : "A model may make a verdict more doubtful, never less.")}</p>
                <p>Next stop: {a.next_state === "AWAITING_FARMER" ? "the grower is asked for documents" : "a person reviews it"}. {a.reachable_without_review ? "" : "Whatever a model says, a flagged plot cannot be exported before a person signs."}</p>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

const TRY = "Canopy loss after the cutoff is only 0.02 ha.";

function Sentence() {
  const [text, setText] = useState(TRY);
  const [got, setGot] = useState<TextAnswer | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const check = async (t: string) => {
    try { setGot(await post<TextAnswer>("/api/lab/narrative", { text: t })); setError(null); } catch (e) { setError(e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The check did not answer.", String(e))); }
  };
  // The sample facts come with any answer, so the example is checked as the page opens.
  useEffect(() => { void (async () => { try { setGot(await post<TextAnswer>("/api/lab/narrative", { text: TRY })); } catch (e) { if (e instanceof ApiError) setError(e); } })(); }, []);
  const insert = (id: string) => {
    const el = box.current, token = `[[f:${id}]]`, at = el?.selectionStart ?? text.length, to = el?.selectionEnd ?? at;
    setText(text.slice(0, at) + token + text.slice(to)); setGot((g) => g && { ...g, rendered: null });
    el?.focus();
  };
  return (
    <section className="mt-10 border-t-[1.5px] border-ink pt-4">
      <h2 className="text-2xl">2. Slip in a number of your own</h2>
      <p className="max-w-[68ch]">Write a sentence for a dossier. A model may not type a figure. It names a fact, and code puts the measured value in.</p>
      <div className="mt-3 grid grid-cols-1 gap-x-12 gap-y-6 lg:grid-cols-2">
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); void check(text); }}>
          <label className="block"><span className="font-medium">Your sentence</span><textarea ref={box} className="field mt-1 min-h-28 text-lg" maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} /></label>
          {got && <div className="mt-2"><p className="text-[.95rem] text-soft">Facts you may name:</p>
            <ul className="mt-1 flex flex-wrap gap-2">{got.facts.map((f) => <li key={f.id}><button type="button" className="rounded-md border-[1.5px] border-rule bg-sheet px-2.5 pt-1 pb-0.5 text-left hover:border-ink" onClick={() => insert(f.id)}><span className="block">{factName(f.id)}</span><span className="mono text-soft">{f.id}</span></button></li>)}</ul></div>}
          <button className="button button-main mt-4" disabled={!text.trim()}>Submit it to the desk</button>
        </form>
        <div role="status">
          {error ? <Trouble error={error} /> : got && (got.rendered !== null || !got.accepted) && (
            <div className={`border-[1.5px] p-5 ${got.accepted ? "border-leaf bg-leaf-wash" : "border-cherry bg-cherry-wash"}`}>
              <p className={`text-xl font-semibold ${got.accepted ? "text-leaf" : "text-cherry"}`}>{got.accepted ? "Accepted" : "Refused"}</p>
              {got.bare_numbers.length > 0 && <p className="mt-1">You typed <b className="mono font-normal">{got.bare_numbers.join(", ")}</b>. No figure may be typed, true or not, because nobody could trace it.</p>}
              {got.unknown_facts.length > 0 && <p className="mt-1">There is no fact called <b className="mono font-normal">{got.unknown_facts.join(", ")}</b>.</p>}
              {got.rendered !== null && <><p className="mt-1">This is what the dossier would say:</p><p className="mt-1 text-lg break-words">{got.rendered}</p></>}
              {!got.accepted && <p className="mt-2 text-[.95rem]">In a real run the model gets another try. If it still types figures, the dossier goes out without its text, and the verdict does not change.</p>}
            </div>)}
        </div>
      </div>
    </section>
  );
}
