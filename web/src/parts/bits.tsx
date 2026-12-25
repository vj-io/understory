import { useEffect, useRef, useState, type ReactNode } from "react";
import { type ApiError, locate, SNAPSHOT } from "../lib/api";
import { person } from "../lib/format";
import { FLAG, label, type Standing, statusOf } from "../lib/status";
import { Sign } from "./glyph";

/** What happened and what to do about it. */
export function Trouble({ error, retry, children }: { error: ApiError; retry?: () => void; children?: ReactNode }) {
  return (
    <div role="alert" className="max-w-xl border-l-4 border-ink bg-sheet px-5 py-4">
      <p className="font-medium">{error.message}</p>
      {error.detail && <p className="text-soft">{error.detail}</p>}
      {children}
      {retry && <button type="button" className="button mt-3" onClick={retry}>Try again</button>}
    </div>
  );
}

export const Waiting = ({ children }: { children: ReactNode }) =>
  <p role="status" className="py-6 text-soft">{children}</p>;

export function Person({ name }: { name: string }) {
  const p = person(name);
  return <>{p.name}{p.synthetic && <span className="ml-1.5 text-[.82em] font-normal text-soft">synthetic</span>}</>;
}

const TONE = { clear: "text-leaf", working: "text-soft", grower: "text-amber", review: "text-ink", packaged: "text-leaf", stands: "text-cherry", failed: "text-ink" };

export function StatusLabel({ plot, name = label(plot) }: { plot: Standing; name?: string }) {
  const s = statusOf(plot), up = plot.verdict === "FLAG_UPHELD";
  return (
    <span className={`inline-flex items-center gap-1.5 font-medium ${s === "review" && up ? "text-cherry" : TONE[s]}`}>
      <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true" className="shrink-0">
        {s === "clear" || s === "working" ? <circle r="4.8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeDasharray={s === "working" ? "3 2" : undefined} />
          : s === "stands" ? <rect x="-5.5" y="-5.5" width="11" height="11" fill="url(#hatch)" stroke="currentColor" /> : <Sign status={s} flagged={up} />}
      </svg>
      {name}
    </span>
  );
}

export const FlagMark = () => (
  <svg width="11" height="13" viewBox="0 0 11 13" aria-hidden="true" className="inline-block shrink-0"><path d="M1.2 0v13M1.2 1h8.6L7 4l2.8 3H1.2" fill="var(--color-cherry)" stroke="var(--color-cherry)" strokeWidth="1.4" /></svg>
);

export const Flags = ({ codes }: { codes: string[] }) => codes.length === 0 ? null : (
  <ul className="flex flex-wrap gap-x-4 gap-y-1">
    {codes.map((c) => <li key={c} className="inline-flex items-center gap-1.5 font-medium text-cherry"><FlagMark />{FLAG[c] ?? c}</li>)}
  </ul>
);

/**
 * An image kept by its content hash. A recording saves it with an extension that the address does not give, so there
 * each likely name is tried before the picture is called missing.
 */
export function Picture({ url, alt, className, onMissing }: { url: string; alt: string; className?: string; onMissing?: () => void }) {
  const at = locate(url), names = SNAPSHOT && !/\.\w+$/.test(at) ? [`${at}.jpg`, `${at}.png`, at] : [at];
  const [state, setState] = useState({ url, miss: 0 });
  const miss = state.url === url ? state.miss : 0, src = names[miss];
  if (!src) return <div role="img" aria-label={`${alt} (not available)`} className={`grid place-items-center bg-line/60 p-4 text-center text-soft ${className ?? ""}`}>This image is not available.</div>;
  return <img src={src} alt={alt} className={className} draggable={false} onError={() => { setState({ url, miss: miss + 1 }); if (miss + 1 >= names.length) onMissing?.(); }} />;
}

export function Dialog({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (open && d && !d.open) d.showModal(); else if (!open) d?.close(); }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title} className="m-auto w-[min(44rem,calc(100vw-2rem))] border-[1.5px] border-ink bg-sheet p-0 text-ink backdrop:bg-ink/50">
      <div className="p-6 sm:p-8">
        <div className="mb-3 flex items-start justify-between gap-4"><h2 className="text-2xl">{title}</h2><button type="button" className="link shrink-0" onClick={onClose}>Close</button></div>
        {children}
      </div>
    </dialog>
  );
}
