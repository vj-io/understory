import { useMemo } from "react";
import { clock, day, duration, person } from "../lib/format";
import { SPEEDS } from "../lib/replay";
import type { Player } from "../lib/run";
import { FLAG, VERDICT } from "../lib/status";
import type { PlotEvent, PlotFeature, Verdict } from "../lib/types";

const TOOL: Record<string, string> = {
  screen: "screened against the forest maps", s2_timeseries: "canopy measured season by season", s2_chips: "satellite images saved",
  s2_change_date: "date of the change narrowed down", landcover_context: "other land-cover maps read",
  neighbour_consistency: "neighbouring plots compared", read_document: "document read",
};

/** One event in plain words, or null when it is only bookkeeping. */
export function tell(e: PlotEvent): string | null {
  const p = e.payload ?? {};
  if (e.type === "EVIDENCE_ADDED") return TOOL[p.tool as string] ?? "evidence added";
  if (e.type === "MESSAGE") return p.direction === "in" ? "the grower replied" : "message sent to the grower";
  if (e.type === "REVIEW") return ({ approve: "a person approved it", reject: "a person signed: the flag stands", request_evidence: "a person asked for more evidence" } as Record<string, string>)[String(p.decision)] ?? "a person decided";
  if (e.type === "ERROR") return p.outcome === "dead-lettered" ? "a step failed too often and was given up" : `a step failed, ${String(p.outcome ?? "recorded")}`;
  if (e.type !== "STATE_CHANGED") return null;
  if (e.to_state === "SCREENED_FLAGGED") return `flagged: ${((p.flags as string[] | undefined) ?? []).map((f) => FLAG[f] ?? f).join(", ").toLowerCase()}`;
  if (e.to_state === "IN_REVIEW") return `ready for a person: ${(VERDICT[p.verdict as Verdict] ?? "not assessed").toLowerCase()}`;
  if (e.to_state === "PACKAGED") return "packaged for export";
  if (e.to_state === "GEO_VALID" && (p.repairs as string[] | undefined)?.length) return `boundary repaired: ${(p.repairs as string[]).join(", ").replace(/_/g, " ")}`;
  if (e.to_state === "RECEIVED") return e.from_state ? "started again after an error" : "submission received";
  return null;
}

export function lastTold(events: PlotEvent[], n: number, plots: PlotFeature[]): string {
  for (let i = n - 1; i >= Math.max(0, n - 60); i--) {
    const e = events[i] as PlotEvent, text = tell(e);
    if (text) return `${clock(e.created_at)}  ${person(plots.find((p) => p.properties.id === e.plot_id)?.properties.producer_name ?? "A plot").name}: ${text}`;
  }
  return "";
}

const BINS = 180;

export function ReplayBar({ player, events, plots, recordedAt }: { player: Player; events: PlotEvent[]; plots: PlotFeature[]; recordedAt: string }) {
  const { at, total } = player;
  const { bars, flags } = useMemo(() => {
    const n = Array<number>(BINS).fill(0), f = new Set<number>();
    events.forEach((e, i) => {
      const b = Math.min(BINS - 1, Math.floor(((at[i] ?? 0) / Math.max(1, total)) * BINS));
      n[b] = (n[b] ?? 0) + 1;
      if (e.to_state === "SCREENED_FLAGGED") f.add(b);
    });
    const top = Math.max(1, ...n);
    return { bars: n.map((v) => (v ? Math.max(2, Math.sqrt(v / top) * 26) : 0)), flags: f };
  }, [events, at, total]);
  // The control moves in whole steps, so its last stop can fall just short of the end.
  const step = Math.max(1, Math.round(total / 400)), seek = (t: number) => player.seek(t + step > total ? total : t);
  const upTo = (player.t / Math.max(1, total)) * BINS, ended = player.t >= total;
  return (
    <section aria-label="Replay" className="sticky bottom-0 z-20 border-t-[1.5px] border-ink bg-sheet px-4 py-2.5 sm:px-6">
      <div className="grid grid-cols-1 items-center gap-x-5 gap-y-1.5 sm:grid-cols-[auto_minmax(0,1fr)_auto]">
        <button type="button" className="button button-main min-w-32" onClick={player.toggle}>
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" fill="currentColor">{player.playing ? <path d="M1 0h3.6v12H1zM7.4 0H11v12H7.4z" /> : <path d="M1.5 0 11.5 6l-10 6z" />}</svg>
          {player.playing ? "Pause" : ended ? "Play again" : "Play"}
        </button>
        <div className="relative h-8 border-b border-rule">
          <svg viewBox={`0 0 ${BINS} 32`} preserveAspectRatio="none" className="absolute inset-0 size-full" aria-hidden="true">
            {bars.map((h, i) => h > 0 && <rect key={i} x={i + 0.12} width="0.76" y={32 - h} height={h} fill={flags.has(i) ? "var(--color-cherry)" : i < upTo ? "var(--color-ink)" : "var(--color-rule)"} />)}
          </svg>
          <input type="range" className="scrub absolute inset-0" min={0} max={Math.max(1, Math.round(total))} step={step} value={Math.round(player.t)} onChange={(e) => seek(Number(e.target.value))}
            aria-label="Position in the run" aria-valuetext={`${player.n} of ${events.length} events`} />
        </div>
        <label className="flex items-center gap-2 max-sm:absolute max-sm:top-2.5 max-sm:right-4"><span className="text-[.95rem]">Speed</span>
          <select className="field w-auto! py-1.5" value={player.speed} onChange={(e) => player.setSpeed(Number(e.target.value))}>{SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}</select></label>
      </div>
      <div className="mt-1.5 flex flex-wrap justify-between gap-x-6 text-[.9rem]">
        <p><b className="font-medium">Replay of a real run recorded {day(recordedAt)}{player.shortened ? ", waiting time shortened" : ""}.</b> <span className="text-soft">The run took {duration(player.real)}.</span></p>
        <p className="mono min-h-5 min-w-0 truncate">{lastTold(events, player.n, plots)}</p>
      </div>
    </section>
  );
}
