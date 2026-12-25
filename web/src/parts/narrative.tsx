import { useId, useState } from "react";
import { evidenceName, factName } from "../lib/facts";
import { pieces } from "../lib/spans";
import type { Evidence, Fact, Span } from "../lib/types";

/** A figure the code put into the text. Hover, focus or tap shows where it came from. */
function Figure({ text, factId, facts, evidence }: { text: string; factId: string; facts: Fact[]; evidence: Evidence[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const fact = facts.find((f) => f.id === factId), from = evidence.find((e) => e.id === fact?.source);
  return (
    <span className="relative inline-block" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-describedby={open ? id : undefined} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
        onClick={() => setOpen(true)} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
        className="cursor-help border-b-2 border-leaf bg-leaf-wash px-0.5 font-medium">{text}</button>
      {open && (
        <span role="tooltip" id={id} className="absolute bottom-full left-1/2 z-30 w-72 max-w-[80vw] -translate-x-1/2 pb-1.5 max-sm:fixed max-sm:inset-x-4 max-sm:bottom-4 max-sm:w-auto max-sm:max-w-none max-sm:translate-x-0">
          <span className="block rounded-md bg-ink px-3.5 pt-2.5 pb-2 text-left text-[.92rem] leading-snug font-normal text-sheet">
            {fact ? <><span className="block font-medium">{factName(fact.id)}</span><span className="mono block break-all">{fact.id}</span>
              <span className="mt-1 block">{from ? <>From {evidenceName(from.kind).toLowerCase()}, measured by code <span className="mono">{from.tool}</span></> : <>From evidence <span className="mono">{fact.source}</span></>}</span></>
              : <>This figure points to <span className="mono">{factId}</span>, which is not in the record.</>}
          </span>
        </span>
      )}
    </span>
  );
}

export function Told({ text, spans, facts, evidence }: { text: string; spans: Span[] | undefined; facts: Fact[]; evidence: Evidence[] }) {
  return <>{pieces(text, spans).map((p, i) => p.factId ? <Figure key={i} text={p.text} factId={p.factId} facts={facts} evidence={evidence} /> : <span key={i}>{p.text}</span>)}</>;
}
