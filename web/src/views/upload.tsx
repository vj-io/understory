import { useState, type DragEvent, type FormEvent } from "react";
import { ApiError, post, SNAPSHOT } from "../lib/api";
import { useGet } from "../lib/hooks";
import { Link } from "../lib/route";
import { useFeed } from "../lib/run";
import { boardAt, START } from "../lib/replay";
import { useSession } from "../lib/session";
import { count, words } from "../lib/format";
import { sentence, statusOf } from "../lib/status";
import type { Cohort, PlotCollection, Region } from "../lib/types";
import { Person, StatusLabel, Trouble } from "../parts/bits";

const PLOTS = /\.(csv|xlsx|geojson|json|kml|gpx)$/i;

export function UploadView() {
  const { cohorts, health } = useSession();
  const region = useGet<Region>(health?.region ? `/api/regions/${health.region}` : null).data;
  const [file, setFile] = useState<File | null>(null);
  const [papers, setPapers] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [made, setMade] = useState<Cohort | null>(null);
  if (SNAPSHOT) return <p className="p-6">This page is a recording: nothing can be uploaded to it.</p>;
  if (made) return <Result cohort={made} again={() => { setMade(null); setFile(null); setPapers([]); }} />;

  const take = (list: FileList | null) => {
    const all = [...(list ?? [])], plots = all.find((f) => PLOTS.test(f.name));
    setError(all.length && !plots && !all.some((f) => /\.(jpe?g|png|pdf|webp)$/i.test(f.name)) ? new ApiError(0, "KIND", "That file type is not read here.", "Use CSV, XLSX, GeoJSON, KML or GPX for plots, and photos or PDF for documents.") : null);
    if (plots) setFile(plots);
    setPapers((was) => [...was, ...all.filter((f) => /\.(jpe?g|png|pdf|webp)$/i.test(f.name))]);
  };
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!file) return setError(new ApiError(0, "NO_FILE", "Choose a file of plots first."));
    const form = new FormData(e.currentTarget);
    form.set("file", file); form.set("region", health?.region ?? "kodagu"); form.set("commodity", "coffee");
    papers.forEach((p) => form.append("documents", p));
    setBusy(true); setError(null);
    try { const c = await post<Cohort>("/api/cohorts", form); if (c) { setMade(c); cohorts.reload(); } } catch (x) { setError(x instanceof ApiError ? x : new ApiError(0, "CLIENT", "The upload did not work.", String(x))); }
    setBusy(false);
  };
  return (
    <div className="max-w-4xl px-4 py-6 sm:px-6">
      <h1 className="text-[1.75rem]">Upload a cohort</h1>
      <p className="max-w-[68ch] text-soft">One file with one row or shape per plot. Messy columns are fine: the desk reads them, and shows what it did with every row.</p>
      <form className="mt-5 space-y-6" onSubmit={send}>
        <div onDragOver={(e: DragEvent) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e: DragEvent) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}
          className={`rounded-md border-2 border-dashed px-6 py-9 text-center ${over ? "border-ink bg-leaf-wash" : "border-rule bg-sheet"}`}>
          <p className="text-lg font-medium">{file ? file.name : "Drop a file here"}</p>
          <p className="text-soft">{file ? `${(file.size / 1024).toFixed(0)} kB` : "CSV, XLSX, GeoJSON, KML or GPX. Photos of documents can come along."}</p>
          <label className="button mt-3 cursor-pointer focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-ink">{file ? "Choose another file" : "Choose files"}<input type="file" multiple className="sr-only" accept=".csv,.xlsx,.geojson,.json,.kml,.gpx,image/*,application/pdf" onChange={(e) => take(e.target.files)} /></label>
          {papers.length > 0 && <p className="mt-3">{count(papers.length, "document")} attached. <button type="button" className="link" onClick={() => setPapers([])}>Remove</button></p>}
        </div>
        <label className="block max-w-lg"><span className="font-medium">Name of the cohort</span><input name="name" required maxLength={120} className="field mt-1" /></label>
        <fieldset><legend className="font-medium">Which forest map decides the flag?</legend>
          <div className="mt-1 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {([["eu_map", "EU forest map", "Maps forest. Shade coffee is mostly left out."], ["tree_cover", "Tree-cover map", "Maps tree cover, not forest. Shade coffee is mostly counted."]] as const).map(([v, name, text]) => (
              <label key={v} className="flex cursor-pointer gap-3 rounded-md border-[1.5px] border-rule bg-sheet p-4 has-checked:border-ink has-focus-visible:outline-3 has-focus-visible:outline-ink"><input type="radio" name="profile" value={v} defaultChecked={v === "eu_map"} className="mt-1 size-4 accent-ink" />
                <span><b className="block font-semibold">{name}</b>{text}<span className="block text-[.92rem] text-soft">{region?.overlays.find((o) => o.id === region.profiles[v])?.label}</span></span></label>
            ))}
          </div></fieldset>
        {error && <Trouble error={error} />}
        <button className="button button-main" disabled={busy}>{busy ? "Uploading…" : "Upload and screen"}</button>
      </form>
    </div>
  );
}

function Result({ cohort, again }: { cohort: Cohort; again: () => void }) {
  const plots = useGet<PlotCollection>(`/api/cohorts/${cohort.id}/plots`), feed = useFeed(cohort.id, true);
  const board = boardAt(feed.events, feed.events.length);
  return (
    <div className="px-4 py-6 sm:px-6">
      <h1 className="text-[1.75rem]">{count(cohort.plots, "plot")} taken in from this file</h1>
      <p className="text-soft">Rows are checked one by one. This list keeps itself up to date.</p>
      <p className="mt-3 flex flex-wrap gap-2"><Link to={`/c/${cohort.id}`} className="button button-main">See them on the map</Link><button type="button" className="button" onClick={again}>Upload another file</button></p>
      {plots.error && <div className="mt-4"><Trouble error={plots.error} retry={plots.reload} /></div>}
      <div className="mt-5 overflow-x-auto"><table className="table min-w-[40rem]"><thead><tr><th scope="col">Grower</th><th scope="col">Status</th><th scope="col">What was found or repaired</th></tr></thead>
        <tbody>{(plots.data?.features ?? []).map((p) => {
          const c = p.properties, now = board[c.id] ?? START, mine = feed.events.filter((e) => e.plot_id === c.id);
          const notes = mine.flatMap((e) => [...((e.payload?.issues_found ?? e.payload?.problems ?? []) as unknown[]).map((x) => typeof x === "string" ? sentence(x) : sentence(String((x as { code?: string }).code ?? "problem"))), ...((e.payload?.repairs ?? []) as string[]).map((r) => `Repaired: ${words(r).toLowerCase()}`)]);
          return <tr key={c.id}><td><Link to={`/plots/${c.id}`} className="link"><Person name={c.producer_name} /></Link></td><td><StatusLabel plot={now} /></td><td>{notes.length ? [...new Set(notes)].join(". ") : <span className="text-soft">{statusOf(now) === "working" && mine.length < 4 ? "Not read yet" : "Nothing"}</span>}</td></tr>;
        })}</tbody></table></div>
    </div>
  );
}
