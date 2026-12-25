import { useMemo, useState, type KeyboardEvent } from "react";
import { ApiError, post, SNAPSHOT } from "../lib/api";
import { evidenceName, factName } from "../lib/facts";
import { clock, coordinate, count, day, duration, hectares, words } from "../lib/format";
import { centre } from "../lib/geo";
import { type Loaded, useGet } from "../lib/hooks";
import { go, Link, useRoute } from "../lib/route";
import { isRecorded, useSession } from "../lib/session";
import { arrived, documentName, layerName, sentence, standing, statusOf, stepName, VERDICT } from "../lib/status";
import type { Chips, DocumentCheck, Evidence, LandRecord, PlotCollection, PlotDetail, PlotEvent, Policy, Screening, Series } from "../lib/types";
import { Flags, Person, Picture, StatusLabel, Trouble, Waiting } from "../parts/bits";
import { ChainCheck } from "../parts/chain-check";
import { Canopy } from "../parts/chips";
import { Glyph } from "../parts/glyph";
import { Guide, startPlots } from "../parts/guide";
import { Told } from "../parts/narrative";
import { NdviChart } from "../parts/ndvi-chart";
import { tell } from "../parts/replay-bar";
import { ReviewPanel, Signed } from "../parts/review-panel";

const TABS = [["evidence", "Evidence"], ["documents", "Documents"], ["assessment", "Assessment"], ["thread", "Thread"], ["log", "Log"]] as const;

const last = <T,>(plot: PlotDetail, kind: string) => {
  const e = plot.evidence.findLast((x) => x.kind === kind);
  return e && { item: e, payload: e.payload as unknown as T };
};

export function PlotView({ plot: loaded }: { plot: Loaded<PlotDetail> }) {
  const { cohort } = useSession();
  const { path, query } = useRoute();
  const policy = useGet<{ policy: Policy }>("/api/policy").data?.policy ?? null;
  const all = useGet<PlotCollection>(cohort ? `/api/cohorts/${cohort.id}/plots` : null).data;
  const [decided, setDecided] = useState<PlotDetail | null>(null);
  const plot = decided ?? loaded.data;
  if (loaded.error) {
    return <div className="p-6"><Trouble error={loaded.error} retry={loaded.error.status === 404 ? undefined : loaded.reload}><p className="mt-2"><Link to="/" className="link">Back to the cohort</Link></p></Trouble></div>;
  }
  if (!plot) return <div className="px-6"><Waiting>Fetching this plot's record…</Waiting></div>;

  const tab = TABS.find(([t]) => t === query.get("tab"))?.[0] ?? "evidence";
  const setTab = (t: string) => go(`${path}?tab=${t}`, true);
  const c = plot.card, at = centre(plot.geometry), s = statusOf(standing(c)), screening = last<Screening>(plot, "screening")?.payload;
  const guide = all && startPlots(all.features), guided = guide?.first?.properties.id === c.id;
  const recorded = isRecorded(cohort);
  const side = c.state === "IN_REVIEW" || !!plot.reviews?.length;
  const arrows = (e: KeyboardEvent) => {
    const i = TABS.findIndex(([t]) => t === tab), to = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : -1, next = TABS[(to + TABS.length) % TABS.length];
    if (to === -1 && e.key !== "ArrowLeft") return;
    if (next) { setTab(next[0]); document.getElementById(`tab-${next[0]}`)?.focus(); }
  };

  return (
    <>
      <div className="border-b border-line bg-sheet px-4 pt-4 sm:px-6">
        <div className="flex flex-wrap items-start gap-x-5 gap-y-3">
          <Glyph geometry={plot.geometry} status={s} flagged={c.verdict === "FLAG_UPHELD"} size={64} />
          <div className="min-w-0 flex-1 basis-64">
            <h1 className="text-[1.75rem] text-wrap break-words"><Person name={c.producer_name} /></h1>
            <p className="text-soft">{[c.village, plot.subdistrict, plot.district].filter(Boolean).join(", ") || "Village not given"}. {hectares(c.declared_area_ha)}{c.declared_area_ha ? " declared" : ""}{at && <span className="mono ml-2 whitespace-nowrap">{coordinate(at[1])}, {coordinate(at[0])}</span>}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-6 gap-y-1"><StatusLabel plot={standing(c)} /><Flags codes={c.flags} />
              {!!screening && c.flags.includes("FOREST_2020_OVERLAP") && <span className="text-[.95rem] text-soft">according to {layerName(screening.forest_layer)}</span>}</div>
          </div>
          {screening && <Link to={`/plots/${c.id}/dossier`} className="button">Open the dossier</Link>}
        </div>
        <div role="tablist" aria-label="Parts of this record" onKeyDown={arrows} className="mt-3 flex gap-x-6 overflow-x-auto">
          {TABS.map(([t, name]) => <button key={t} type="button" role="tab" id={`tab-${t}`} aria-selected={t === tab} aria-controls="panel" tabIndex={t === tab ? 0 : -1} onClick={() => setTab(t)}
            className={`px-0.5 py-1.5 text-[1.05rem] outline-offset-[-3px] ${t === tab ? "font-semibold shadow-[inset_0_-3px_0_var(--color-ink)]" : "text-soft hover:text-ink"}`}>{name}</button>)}
        </div>
      </div>
      {c.state === "FAILED" && <Stopped id={c.id} fixed={recorded} reload={loaded.reload} />}
      {guided && <Guide plot={plot} stands={guide?.stands ?? null} tab={tab} setTab={setTab} />}
      <div className={`px-4 py-6 sm:px-6 ${side ? "grid grid-cols-1 items-start gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_21rem]" : ""}`}>
        <div role="tabpanel" id="panel" aria-labelledby={`tab-${tab}`} className="min-w-0">
          {tab === "evidence" ? <EvidenceTab plot={plot} policy={policy} /> : tab === "documents" ? <DocumentsTab plot={plot} policy={policy} />
            : tab === "assessment" ? <AssessmentTab plot={plot} /> : tab === "thread" ? <ThreadTab plot={plot} recorded={recorded} reload={loaded.reload} />
              : <LogTab plot={plot} />}
        </div>
        {side && <aside className="space-y-6 xl:sticky xl:top-4">
          {c.state === "IN_REVIEW" && <ReviewPanel plot={plot} recorded={recorded} onDone={(p) => { if (p) setDecided(p); else loaded.reload(); }} />}
          <Signed plot={plot} />
        </aside>}
      </div>
    </>
  );
}

function Stopped({ id, fixed, reload }: { id: string; fixed: boolean; reload: () => void }) {
  const [error, setError] = useState<ApiError | null>(null);
  const again = () => post(`/api/plots/${id}/retry`, {}).then(reload, (e: ApiError) => setError(e));
  return (
    <div className="border-b border-line px-4 py-3 sm:px-6">
      <p><b className="font-medium">A step failed too often, so the desk stopped work on this plot.</b> Nothing was decided. The log names the error.</p>
      {error ? <Trouble error={error} /> : !SNAPSHOT && !fixed && <button type="button" className="button mt-2" onClick={again}>Start it again</button>}
    </div>
  );
}

/** Whether the last call of a tool failed: "not yet" and "could not" are different things to tell a person. */
const failed = (plot: PlotDetail, tool: string) => plot.events.findLast((e) => e.payload?.tool === tool && e.payload.status !== "started")?.payload?.status === "failed";

function EvidenceTab({ plot, policy }: { plot: PlotDetail; policy: Policy | null }) {
  const chips = last<Chips>(plot, "s2_chips"), series = last<Series>(plot, "s2_timeseries"), screening = last<Screening>(plot, "screening");
  const seasons = useMemo(() => [...new Set([...(series?.payload.seasons ?? []), ...(chips?.payload.chips.map((c) => c.season) ?? [])])].sort(), [series, chips]);
  const [season, setSeason] = useState(seasons.at(-1) ?? 0);
  return (
    <div className="space-y-10">
      {chips || series ? (
        <div className="grid grid-cols-1 items-start gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
          {chips ? <Canopy item={chips.item} series={series?.item} facts={plot.facts} policy={policy} season={season} setSeason={setSeason} /> : <p className="border-l-4 border-rule pl-4">{failed(plot, "s2_chips") ? "The satellite images could not be downloaded. The canopy was still measured." : "There are no satellite images of this plot yet."}</p>}
          {series ? <NdviChart series={series.payload} facts={plot.facts} policy={policy} season={season} setSeason={setSeason} /> : <p className="border-l-4 border-rule pl-4">The canopy has not been measured for this plot yet.</p>}
        </div>
      ) : <p className="max-w-[68ch]">{!screening ? "This plot has not been screened yet, so there is no evidence to show."
        : plot.card.flags.length ? `The satellite evidence for this plot has not been gathered yet.${failed(plot, "s2_timeseries") ? " The last try could not reach the image archive." : ""}` : "This plot raised no flag, so no further evidence was gathered. The screening result is below."}</p>}
      {!!series?.payload.contradictions.length && (
        <section className="max-w-3xl border-l-4 border-ink pl-4"><h2 className="text-xl">A reason for a person to look</h2>
          {series.payload.contradictions.map((c) => <p key={c}>{sentence(c)}.{c === "CANOPY_OPENED_THEN_GREENED" && ` This covers ${hectares(series.payload.opened_then_greened_ha)}. Replanting after clearing looks like this, and so does heavy pruning. It is not a verdict.`}</p>)}</section>
      )}
      {screening && <TwoAnswers s={screening.payload} />}
      <FactTable plot={plot} />
    </div>
  );
}

function TwoAnswers({ s }: { s: Screening }) {
  return (
    <section>
      <h2 className="text-xl">What each forest map says about this plot</h2>
      <table className="table mt-2 max-w-3xl"><thead><tr><th scope="col">Map</th><th scope="col">Share called forest</th><th scope="col">Result</th></tr></thead>
        <tbody>{Object.entries(s.forest_frac).map(([id, f]) => {
          const flagged = Object.entries(s.flagged_under).some(([p, codes]) => codes?.includes("FOREST_2020_OVERLAP") && (p === "eu_map") === id.startsWith("jrc"));
          return <tr key={id}><td>{layerName(id)}{id === s.forest_layer && <span className="block text-[.92rem] text-soft">The map used for this cohort</span>}</td><td className="tabular-nums">{Math.round(f * 100)}%</td><td>{flagged ? <Flags codes={["FOREST_2020_OVERLAP"]} /> : "Not flagged"}</td></tr>;
        })}</tbody></table>
      <p className="mt-2 max-w-[72ch] text-[.95rem] text-soft">WorldCover maps tree cover, not forest: shade trees over coffee count as tree cover.</p>
    </section>
  );
}

function FactTable({ plot }: { plot: PlotDetail }) {
  if (!plot.facts.length) return null;
  const groups = plot.evidence.map((e) => ({ e, facts: plot.facts.filter((f) => f.source === e.id && !/^s2\.chip\./.test(f.id)) })).filter((g) => g.facts.length);
  const loose = plot.facts.filter((f) => !plot.evidence.some((e) => e.id === f.source));
  return (
    <section>
      <h2 className="text-xl">Every figure, and where it came from</h2>
      <p className="max-w-[72ch] text-soft">Code measured these. Any figure in the written assessment is copied from this table.</p>
      <div className="mt-3 overflow-x-auto"><table className="table"><thead><tr><th scope="col">Figure</th><th scope="col">Value</th><th scope="col" className="max-sm:hidden">Fact id</th></tr></thead>
        {[...groups, ...(loose.length ? [{ e: null, facts: loose }] : [])].map((g) => (
          <tbody key={g.e?.id ?? "loose"}>
            <tr><th scope="rowgroup" colSpan={3} className="pt-4!">{g.e ? evidenceName(g.e.kind) : "Other"} {g.e && <span className="mono font-normal text-soft">{g.e.tool}</span>}</th></tr>
            {g.facts.map((f) => <tr key={f.id}><td>{factName(f.id)}<span className="mono block break-all text-soft sm:hidden">{f.id}</span></td><td className="min-w-24 font-medium tabular-nums">{f.id.endsWith("forest_layer") ? layerName(String(f.value)) : f.id.endsWith(".kind") ? documentName(String(f.value)) : f.rendered ?? String(f.value)}</td><td className="mono text-soft max-sm:hidden">{f.id}</td></tr>)}
          </tbody>))}
      </table></div>
    </section>
  );
}

const MATCH: Record<string, string> = { match: "matches", partial: "matches in part", mismatch: "does not match", unclear: "cannot be matched with confidence" };

function DocumentsTab({ plot, policy }: { plot: PlotDetail; policy: Policy | null }) {
  const docs = plot.evidence.filter((e) => ["land_record", "unread_document", "photo"].includes(e.kind));
  const checks = plot.decision?.documents ?? [];
  const asked = plot.open_requests ?? [];
  return (
    <div className="space-y-10">
      {asked.length > 0 && !["REBUTTAL_READY", "FLAG_UPHELD"].includes(plot.decision?.verdict ?? "") && <section className="max-w-3xl border-l-4 border-amber pl-4"><h2 className="text-xl">Still missing</h2><ul>{asked.map((r, i) => <li key={i}><b className="font-medium">{documentName(r.kind)}.</b> {r.why && `${sentence(r.why).replace(/\.$/, "")}.`} {r.text}</li>)}</ul></section>}
      {docs.length === 0 && <p>{asked.length ? "The grower has been asked and has not sent a document yet." : "No document was needed or sent for this plot."}</p>}
      {docs.map((e, i) => <OneDocument key={e.id} item={e} n={i + 1} check={checks.find((d) => d.evidence_id === e.id)} policy={policy} />)}
    </div>
  );
}

function OneDocument({ item, n, check, policy }: { item: Evidence; n: number; check: DocumentCheck | undefined; policy: Policy | null }) {
  const x = item.payload.extraction as LandRecord | undefined, url = item.blob_urls?.[0];
  const photo = item.payload.assessment as Record<string, string | boolean | null> | undefined;
  const [big, setBig] = useState(false);
  const field = (name: string, key: string, v: string | null | undefined) =>
    <tr key={key}><th scope="row" className="border-b! border-line! align-top! font-normal text-soft">{name}</th><td className="break-words">{v ? v : x?.illegible.includes(key) ? <span className="border-b-2 border-dotted border-amber text-amber">Not legible</span> : <span className="text-soft">Not on the document</span>}</td></tr>;
  return (
    <section className="grid grid-cols-1 items-start gap-x-10 gap-y-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <div>
        {url ? <button type="button" onClick={() => setBig(!big)} className={`block w-full cursor-zoom-in overflow-auto bg-line outline-1 outline-rule ${big ? "max-h-none cursor-zoom-out" : "max-h-[34rem]"}`} aria-label={big ? "Make the document smaller" : "Make the document larger"}>
          <Picture url={url} alt={`Photo of document ${n}, as the grower sent it.`} className={big ? "w-[160%] max-w-none" : "w-full"} /></button> : <p>The photo of this document is not available.</p>}
        <p className="mt-1.5 text-[.95rem] text-soft">{x?.is_marked_synthetic || check?.synthetic ? "Synthetic document, made for this demo and marked so. " : ""}Select the picture to enlarge it.</p>
      </div>
      <div>
        <h2 className="text-xl">Document {n}: {documentName(x?.document_type ?? check?.kind ?? item.kind)}</h2>
        {x ? <>
          <p className="text-soft">Read from the photo by a language model. Code then compared it with the plot.</p>
          <table className="table mt-3"><tbody>
            {field("Holder", "holder_names", x.holder_names.join(", "))}{field("Village", "village", x.village)}{field("Survey number", "survey_number", x.survey_number)}
            {field("Extent", "extent_text", x.extent_text && `${x.extent_text}${check?.extent_ha != null ? ` (${hectares(check.extent_ha)})` : ""}`)}{field("Issued", "issue_date", x.issue_date && day(x.issue_date))}{field("Registration", "registration_number", x.registration_number)}
          </tbody></table>
          {x.crop_entries.length > 0 && <table className="table mt-4"><caption className="text-left font-medium">Crop entries</caption><thead><tr><th scope="col">Crop, as written</th><th scope="col">Read as</th><th scope="col">Crop year</th></tr></thead>
            <tbody>{x.crop_entries.map((c, i) => <tr key={i}><td>{c.crop}</td><td>{c.crop_normalised}</td><td>{c.crop_year}{policy && c.year_end > Number(policy.cutoff_date.slice(0, 4)) && <span className="text-soft">, after the cutoff</span>}</td></tr>)}</tbody></table>}
        </> : photo ? <PhotoRead photo={photo} /> : <p>It could not be read{item.payload.reason ? `: ${String(item.payload.reason)}` : ""}.</p>}
        {check && (
          <div className="mt-5"><h3 className="font-semibold">What code checked</h3>
            <ul className="mt-1 space-y-1">
              {check.holder_match && <li>The holder's name {MATCH[check.holder_match] ?? words(check.holder_match).toLowerCase()}.</li>}
              {check.village_match && <li>The village {MATCH[check.village_match] ?? words(check.village_match).toLowerCase()}.</li>}
              {check.extent_vs_plot_ratio != null && <li>The mapped plot is {check.extent_vs_plot_ratio.toFixed(2)} times the area on the record.</li>}
              {check.latest_crop_year != null && <li>The latest crop year is {check.latest_crop_year}, {check.on_or_before_cutoff ? "on or before" : "after"} the cutoff.</li>}
              {check.contradictions.map((c) => <li key={c} className="font-medium text-cherry">{sentence(c)}.</li>)}
            </ul>
            <p className="mt-2 font-medium">{check.counted ? "This document counts as evidence." : "This document does not count as evidence."}</p></div>
        )}
      </div>
    </section>
  );
}

/** A field photo only supports other evidence, so what was seen in it is listed and nothing is concluded from it. */
const PhotoRead = ({ photo }: { photo: Record<string, string | boolean | null> }) => (
  <table className="table mt-3"><tbody>
    {([["Coffee plants in view", photo.shows_commodity_plants], ["Shade trees in view", photo.shade_canopy_visible], ["Age of the plants", photo.apparent_maturity],
      ["Taken inside the plot", photo.exif_inside_plot == null ? "the photo does not say" : photo.exif_inside_plot ? "yes" : "no"], ["Notes", photo.notes]] as const)
      .map(([name, v]) => <tr key={name}><th scope="row" className="border-b! border-line! align-top! font-normal text-soft">{name}</th><td className="break-words">{String(v || "none")}</td></tr>)}
  </tbody></table>
);

function AssessmentTab({ plot }: { plot: PlotDetail }) {
  const { health } = useSession();
  const d = plot.decision, n = plot.narrative, ch = plot.challenge;
  if (!d) return <p className="max-w-[68ch]">{plot.card.flags.length || plot.card.ever_flagged ? "This plot has not been assessed yet. The rules need its evidence first." : "This plot raised no flag, so there is nothing to assess."}</p>;
  const by = d.policy_verdict ?? d.verdict, told = (key: "summary" | "canopy_assessment" | "documentary_assessment" | "opinion_reason") => n && <Told text={n[key]} spans={n.spans?.[key]} facts={plot.facts} evidence={plot.evidence} />;
  const refused = n && n.opinion !== by && !d.moved_by_model;
  return (
    <div className="max-w-4xl space-y-9">
      <section>
        <h2 className={`text-[1.75rem] ${d.verdict === "FLAG_UPHELD" ? "text-cherry" : ""}`}>{VERDICT[d.verdict]}</h2>
        <ul className="mt-2 text-lg">{d.reasons.map((r) => <li key={r}>{sentence(r)}.</li>)}</ul>
        <div className="mt-4 grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-2">
          <div className="bg-sheet p-4"><h3 className="font-semibold">The rules decided</h3><p>{VERDICT[by]}, by rule <span className="mono">{d.rule}</span> of policy version {d.policy_version}. Evidence score {d.evidence_score}.</p></div>
          <div className="bg-sheet p-4"><h3 className="font-semibold">The language model's opinion</h3>
            <p>{!n ? "None was given." : <>{VERDICT[n.opinion]}. {d.moved_by_model ? "The policy lets a model add doubt, so the verdict moved." : refused ? "The policy does not let a model move the verdict that way, so it had no effect." : "It agrees, and changes nothing."}</>}</p></div>
        </div>
      </section>
      {n ? (
        <section className="space-y-3 text-[1.08rem] leading-[1.6]">
          <h2 className="text-xl">In words</h2>
          <p className="text-[.95rem] text-soft">Written by a language model. It cannot type a number: each underlined figure was put in by code. Point at one to see where it came from.</p>
          <p>{told("summary")}</p><p>{told("canopy_assessment")}</p><p>{told("documentary_assessment")}</p>
          <div><h3 className="mt-5 font-semibold">What this evidence cannot show</h3><ul className="list-disc pl-5">{n.limitations.map((l, i) => <li key={i}><Told text={l} spans={n.spans?.[`limitations.${i}`]} facts={plot.facts} evidence={plot.evidence} /></li>)}</ul></div>
        </section>
      ) : (
        <section className="border-l-4 border-rule pl-4"><h2 className="text-xl">No written summary</h2>
          <p>{health?.models_enabled === false ? "No language model is configured. Records are not read and no narrative is written." : d.narrative_unavailable ? "The model's text did not pass the checks, so it was left out." : "No text was written for this plot."} The verdict above does not depend on it.</p></section>
      )}
      <section>
        <h2 className="text-xl">A second agent tried to break it</h2>
        {!ch ? <p>{by === "REBUTTAL_READY" ? "The challenge has not run." : "Only a rebuttal is challenged, so this plot was not."}</p> : ch.findings.length === 0 ? <p>No findings that stop the rebuttal.</p>
          : <><ul className="mt-1 space-y-1">{ch.findings.map((f, i) => <li key={i}><b className="font-medium">{sentence(f.code)}.</b> {f.detail}</li>)}</ul><p className="mt-1">{ch.stands ? "The rebuttal still stands." : "The rebuttal does not stand."}</p></>}
      </section>
      <section>
        <h2 className="text-xl">Similar plots people decided before</h2>
        {plot.precedents?.length ? <ul className="mt-1 space-y-2">{plot.precedents.map((p, i) => <li key={i}><b className="font-medium">{VERDICT[p.verdict as keyof typeof VERDICT] ?? p.verdict}, {words(p.decision).toLowerCase()}.</b> {p.justification}</li>)}</ul> : <p>None yet.</p>}
      </section>
    </div>
  );
}

const LANGUAGE: Record<string, string> = { kn: "Kannada", ml: "Malayalam", ta: "Tamil", en: "English", hi: "Hindi", te: "Telugu" };

function ThreadTab({ plot, recorded, reload }: { plot: PlotDetail; recorded: boolean; reload: () => void }) {
  const { health } = useSession();
  return (
    <div className="max-w-4xl">
      {plot.messages.length === 0 ? <p>Nobody has written to this grower. Messages are sent only when the evidence needs something from them.</p> : (
        <ol>
          {plot.messages.map((m, i) => {
            const foreign = /[\u0250-\u1FFF\u2C00-\uFFFF]/.test(m.body), language = foreign ? m.language : "en";
            return <li key={i} className="border-t border-line py-4 first:border-0 first:pt-0">
              <p className="mb-1 text-[.95rem] text-soft"><b className="font-semibold text-ink">{m.direction === "out" ? "Sent to the grower" : "From the grower"}</b>, {day(m.created_at)} {clock(m.created_at)} UTC, in {LANGUAGE[language] ?? language}</p>
              <div className="grid grid-cols-1 gap-x-8 gap-y-2 sm:grid-cols-2">
                <p lang={language} className={`text-[1.08rem] break-words whitespace-pre-wrap ${m.direction === "in" ? "border-l-4 border-amber pl-3" : "border-l-4 border-leaf pl-3"}`}>{m.body || "(no text)"}</p>
                {foreign && <p className="break-words whitespace-pre-wrap">{m.english_gloss ?? <span className="text-soft">No English translation was made.</span>}</p>}
              </div>
              {!!m.blob_urls?.length && <div className="mt-2 flex flex-wrap gap-3">{m.blob_urls.map((u, k) => <Picture key={k} url={u} alt={`Attachment ${k + 1} from the grower`} className="h-40 w-auto outline-1 outline-rule" />)}</div>}
            </li>;
          })}
        </ol>
      )}
      {plot.card.state === "AWAITING_FARMER" && (SNAPSHOT || recorded ? <p className="mt-6 border-l-4 border-rule pl-4">This is a recording, so no reply can be sent. On a live run you can answer here as the grower.</p>
        : health?.demo_mode && <GrowerBox id={plot.card.id} onSent={reload} />)}
    </div>
  );
}

function GrowerBox({ id, onSent }: { id: string; onSent: () => void }) {
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState<ApiError | null>(null);
  const send = async (form: HTMLFormElement) => {
    const data = new FormData(form);
    // An empty file field still sends one nameless, empty file.
    const files = data.getAll("attachments").filter((f): f is File => f instanceof File && f.size > 0);
    data.delete("attachments");
    files.forEach((f) => data.append("attachments", f));
    if (!files.length && !String(data.get("body")).trim()) return setError(new ApiError(0, "EMPTY", "Write a reply or attach a photo first."));
    setState("sending"); setError(null);
    try { await post(`/api/plots/${id}/messages`, data); setState("sent"); form.reset(); setTimeout(onSent, 1500); } catch (e) { setError(e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The reply was not sent.", String(e))); setState("idle"); }
  };
  return (
    <form className="mt-6 max-w-2xl border-[1.5px] border-amber bg-amber-wash p-5" onSubmit={(e) => { e.preventDefault(); void send(e.currentTarget); }}>
      <h2 className="text-xl">Answer as the grower</h2>
      <p>For this demo you play the grower. No real person is contacted. Attach a photo of a record, or say that you have none.</p>
      <label className="mt-3 block"><span className="font-medium">Reply</span><textarea name="body" maxLength={4000} className="field mt-1 min-h-20" /></label>
      <label className="mt-3 block"><span className="font-medium">Photos</span><input type="file" name="attachments" accept="image/*,application/pdf" multiple className="field mt-1" /></label>
      {error && <div className="mt-3"><Trouble error={error} /></div>}
      <div className="mt-3 flex items-center gap-4"><button className="button button-main" disabled={state === "sending"}>Send the reply</button>{state === "sent" && <p role="status">Sent. The desk is reading it.</p>}</div>
    </form>
  );
}

function LogTab({ plot }: { plot: PlotDetail }) {
  const took = plot.events.length > 1 ? Date.parse(plot.events.at(-1)?.created_at ?? "") - Date.parse(plot.events[0]?.created_at ?? "") : 0;
  return (
    <div className="space-y-8">
      {plot.events.length > 0 && <ChainCheck plotId={plot.card.id} head={plot.chain_head} />}
      <section>
        <h2 className="text-xl">Everything that happened</h2>
        <p className="text-soft">{count(plot.events.length, "event")}{took > 0 ? ` over ${duration(took)}` : ""}. Times are in UTC. Rows are only ever added.</p>
        <div className="mt-3 overflow-x-auto"><table className="table min-w-[46rem]"><thead><tr><th scope="col">No.</th><th scope="col">Time</th><th scope="col">What happened</th><th scope="col">Who</th><th scope="col">Fingerprint</th></tr></thead>
          <tbody>{plot.events.map((e) => <LogRow key={e.seq} e={e} />)}</tbody></table></div>
      </section>
    </div>
  );
}

function LogRow({ e }: { e: PlotEvent }) {
  const told = tell(e), p = e.payload ?? {};
  const what = told ?? (e.type === "STATE_CHANGED" ? arrived(e.to_state ?? "") : e.type === "AGENT_STEP" ? `${stepName(String(p.step ?? "step"))}: ${String(p.status ?? p.intent ?? "")}`
    : e.type === "TOOL_CALL" ? `tool ${String(p.tool ?? "")} ${String(p.status ?? "called")}` : words(e.type));
  const text = what.charAt(0).toUpperCase() + what.slice(1);
  return (
    <tr><td className="tabular-nums">{e.seq}</td><td className="mono whitespace-nowrap">{clock(e.created_at)}</td>
      <td>{Object.keys(p).length === 0 ? <span className="pl-[1.1rem]">{text}</span> : <details><summary className="cursor-pointer marker:text-rule">{text}</summary><pre className="mono max-w-[60ch] overflow-x-auto whitespace-pre-wrap break-all">{JSON.stringify(p, null, 1)}</pre></details>}</td>
      <td>{e.actor}</td><td className="mono text-soft" title={e.hash}>{e.hash.slice(0, 12)}</td></tr>
  );
}
