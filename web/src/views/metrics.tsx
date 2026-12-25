import { useGet } from "../lib/hooks";
import { duration, words } from "../lib/format";
import { stepName } from "../lib/status";
import { Trouble, Waiting } from "../parts/bits";

interface Metrics {
  plots_total?: number; plots_per_hour?: number; stage_latency_ms?: Record<string, Record<string, number>>;
  tokens_per_plot?: Record<string, number>; cost_per_plot_usd?: number | null; llm_outcomes?: Record<string, number>;
  tool_outcomes?: Record<string, number>; cache_hit_rate?: number; retries?: number; dead_jobs?: number; models_enabled?: boolean;
}

const TOKENS: Record<string, string> = { plots: "plots_counted", mean: "average", p50: "half_need_at_most", max: "most" };
const NOT = <span className="text-soft">not measured</span>;
const ORDER = ["intake", "geo", "screen", "evidence", "adjudicate", "outreach", "reply", "package"];
const place = (step: string) => (ORDER.indexOf(step) + 1) || ORDER.length + 1;
const pick = (o: Record<string, number>, ...keys: string[]) => keys.map((k) => o[k]).find((v) => typeof v === "number");

function Rows({ title, of, unit = "" }: { title: string; of: Record<string, number> | undefined; unit?: string }) {
  const rows = Object.entries(of ?? {});
  return (
    <section><h2 className="text-lg">{title}</h2>
      {rows.length ? <table className="table mt-1"><tbody>{rows.map(([k, v]) => <tr key={k}><th scope="row" className="border-b! border-line! align-top! font-normal">{words(k)}</th><td className="text-right tabular-nums">{v.toLocaleString("en")}{unit}</td></tr>)}</tbody></table> : <p className="mt-1">{NOT}</p>}
    </section>
  );
}

export function MetricsView() {
  const { data: m, error, reload } = useGet<Metrics>("/api/metrics");
  const stages = Object.entries(m?.stage_latency_ms ?? {}).map(([name, v]) => ({ name, p50: pick(v, "p50", "p50_ms", "median"), p95: pick(v, "p95", "p95_ms"), n: pick(v, "n", "count") })).sort((a, b) => place(a.name) - place(b.name));
  const top = Math.max(1, ...stages.map((s) => s.p95 ?? s.p50 ?? 0));
  const one = (name: string, v: string | null) => <div key={name} className="border-t-[1.5px] border-ink pt-2"><dt className="text-soft">{name}</dt><dd className="text-xl font-medium">{v ?? NOT}</dd></div>;
  return (
    <div className="px-4 py-6 sm:px-6">
      <h1 className="text-[1.75rem]">How the desk is running</h1>
      <p className="max-w-[72ch] text-soft">Counted from this service's own records. How often the desk is right is a separate question, answered in evaluation/RESULTS.md in the repository.</p>
      {error ? <div className="mt-5"><Trouble error={error} retry={reload} /></div> : !m ? <Waiting>Counting…</Waiting> : (
        <div className="mt-6 space-y-10">
          {m.models_enabled === false && <p className="font-medium">The desk is running on rules only, so there are no model figures.</p>}
          <dl className="grid grid-cols-2 gap-x-8 gap-y-5 md:grid-cols-3 lg:grid-cols-6">
            {one("Plots handled", m.plots_total?.toLocaleString("en") ?? null)}{one("Plots an hour", m.plots_per_hour?.toFixed(0) ?? null)}
            {one("Model cost a plot", m.cost_per_plot_usd != null ? `$${m.cost_per_plot_usd.toFixed(3)}` : null)}{one("Tool answers from cache", m.cache_hit_rate != null ? `${Math.round(m.cache_hit_rate * 100)}%` : null)}
            {one("Retries", m.retries?.toString() ?? null)}{one("Jobs given up", m.dead_jobs?.toString() ?? null)}
          </dl>
          <section>
            <h2 className="text-lg">Time each stage takes</h2>
            <p className="text-soft">The bar ends at the time half of all runs beat. The tick marks the time 95 in 100 beat.</p>
            {stages.length ? (
              <table className="table mt-2 max-w-4xl"><thead><tr><th scope="col">Stage</th><th scope="col" className="w-1/2"><span className="sr-only">Chart</span></th><th scope="col" className="text-right!">Half within</th><th scope="col" className="text-right!">95% within</th><th scope="col" className="text-right!">Runs</th></tr></thead>
                <tbody>{stages.map((s) => <tr key={s.name}><td>{stepName(s.name)}</td><td aria-hidden="true"><svg viewBox="0 0 100 10" preserveAspectRatio="none" className="mt-1.5 h-3 w-full"><rect width={((s.p50 ?? 0) / top) * 99} height="10" fill="var(--color-leaf)" />{s.p95 !== undefined && <rect x={(s.p95 / top) * 99} width=".7" height="10" fill="var(--color-ink)" />}</svg></td>
                  <td className="text-right whitespace-nowrap tabular-nums">{s.p50 !== undefined ? duration(s.p50) : NOT}</td><td className="text-right whitespace-nowrap tabular-nums">{s.p95 !== undefined ? duration(s.p95) : NOT}</td><td className="text-right tabular-nums">{s.n ?? NOT}</td></tr>)}</tbody></table>
            ) : <p>{NOT}</p>}
          </section>
          <div className="grid grid-cols-1 gap-x-10 gap-y-8 md:grid-cols-3"><Rows title="Tokens a plot" of={m.tokens_per_plot?.plots ? Object.fromEntries(Object.entries(m.tokens_per_plot).map(([k, v]) => [TOKENS[k] ?? k, Math.round(v)])) : undefined} /><Rows title="How model calls ended" of={m.llm_outcomes} /><Rows title="How tool calls ended" of={m.tool_outcomes} /></div>
        </div>
      )}
    </div>
  );
}
