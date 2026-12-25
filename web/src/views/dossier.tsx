import { useEffect, useRef, useState } from "react";
import { ApiError, getText, locate } from "../lib/api";
import { person } from "../lib/format";
import type { Loaded } from "../lib/hooks";
import { Link } from "../lib/route";
import type { PlotDetail } from "../lib/types";
import { Trouble, Waiting } from "../parts/bits";

export function DossierView({ id, plot }: { id: string; plot: Loaded<PlotDetail> }) {
  const url = `/api/plots/${id}/dossier`, frame = useRef<HTMLIFrameElement>(null);
  const [state, setState] = useState<{ id: string; error: ApiError | null } | null>(null);
  const [tall, setTall] = useState(1200);
  // Asked for first: inside the frame an error would show as raw JSON.
  useEffect(() => {
    let gone = false;
    getText(url).then(() => { if (!gone) setState({ id, error: null }); },
      (e: unknown) => { if (!gone) setState({ id, error: e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The dossier could not be opened.", String(e)) }); });
    return () => { gone = true; };
  }, [id, url]);
  const ready = state?.id === id ? state : null;
  const name = plot.data ? person(plot.data.card.producer_name).name : null;
  return (
    <div className="px-4 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[1.6rem]">Dossier{name ? ` for ${name}` : ""}</h1>
        <div className="flex gap-2"><Link to={`/plots/${id}`} className="button">Back to the plot</Link>
          <button type="button" className="button button-main" disabled={!ready || !!ready.error} onClick={() => frame.current?.contentWindow?.print()}>Print or save as PDF</button></div>
      </div>
      {!ready ? <Waiting>Fetching the dossier…</Waiting> : ready.error ? <div className="mt-5"><Trouble error={ready.error}>{ready.error.status === 409 && <p className="mt-2">Only plots that were flagged and assessed have a dossier.</p>}</Trouble></div> : (
        // No scripts run in the frame. It is same-origin so that its height can be read and it can be printed.
        <iframe ref={frame} src={locate(url)} title="Evidence dossier" sandbox="allow-same-origin allow-modals" style={{ height: tall }}
          onLoad={() => setTall(Math.max(600, (frame.current?.contentDocument?.documentElement.scrollHeight ?? 1200) + 8))}
          className="mx-auto mt-4 block w-full max-w-[60rem] bg-white outline-1 outline-rule" />
      )}
    </div>
  );
}
