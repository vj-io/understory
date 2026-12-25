import { Component, createRef, memo, type ReactNode } from "react";
import { hectares, person } from "../lib/format";
import { reducedMotion } from "../lib/hooks";
import type { Board } from "../lib/replay";
import { START } from "../lib/replay";
import { label, LANES, laneOf, statusOf } from "../lib/status";
import type { PlotFeature } from "../lib/types";
import { Link } from "../lib/route";
import { Glyph } from "./glyph";

type Places = Map<string, DOMRect>;

/**
 * Moves children marked `data-flip` from where they were to where they now are. The old places are read just before
 * the page changes, so a card that is still travelling sets off again from the point it had reached.
 */
class Flip extends Component<{ mark: unknown; children: ReactNode; className?: string }> {
  box = createRef<HTMLDivElement>();

  places(): Places {
    const at: Places = new Map();
    this.box.current?.querySelectorAll<HTMLElement>("[data-flip]").forEach((el) => at.set(el.dataset.flip as string, el.getBoundingClientRect()));
    return at;
  }

  override getSnapshotBeforeUpdate(before: Readonly<{ mark: unknown }>): Places | null {
    return before.mark !== this.props.mark && !reducedMotion() ? this.places() : null;
  }

  override componentDidUpdate(_p: unknown, _s: unknown, was: Places | null) {
    if (!was) return;
    const cards = [...(this.box.current?.querySelectorAll<HTMLElement>("[data-flip]") ?? [])];
    for (const el of cards) el.getAnimations().forEach((a) => a.id === "flip" && a.cancel());
    for (const [el, now] of cards.map((el) => [el, el.getBoundingClientRect()] as const)) {
      const old = was.get(el.dataset.flip as string);
      if (!old) continue;
      const x = old.left - now.left, y = old.top - now.top;
      if (Math.abs(x) + Math.abs(y) < 1) continue;
      el.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], { id: "flip", duration: 420, easing: "cubic-bezier(.3,.7,.2,1)" });
    }
  }

  override render() { return <div ref={this.box} className={this.props.className}>{this.props.children}</div>; }
}

/** Past this many plots a lane shows outlines only. */
const NAMED = 6;

/** Drawn again only when a plot moves: the player ticks far more often than that. */
export const PipelineBoard = memo(function PipelineBoard({ plots, board }: { plots: PlotFeature[]; board: Board }) {
  const lanes = LANES.map((lane) => ({ lane, items: plots.filter((p) => laneOf((board[p.properties.id] ?? START).state) === lane) }))
    .filter(({ lane, items }) => lane !== "Stopped" || items.length);         // an outage is not a stage every plot passes
  return (
    <Flip mark={board} className="flex flex-col overflow-x-clip">
      {lanes.map(({ lane, items }) => (
        <section key={lane} aria-label={`${lane}, ${items.length}`} className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-x-2 border-t border-line py-1">
          <h3 data-flip={`lane ${lane}`} className={`flex items-baseline gap-2 pt-1 text-[1rem] font-medium ${items.length ? "" : "text-soft"}`}><span className="w-6 text-right text-lg leading-none font-semibold tabular-nums">{items.length}</span>{lane}</h3>
          {items.length > 0 && (
            <ul className={items.length > NAMED ? "flex flex-wrap gap-0.5" : "grid grid-cols-2 gap-1"}>
              {items.map((p) => {
                const c = p.properties, now = board[c.id] ?? START, s = statusOf(now), who = person(c.producer_name);
                const all = `${who.name}${who.synthetic ? " (synthetic)" : ""}, ${hectares(c.declared_area_ha)}, ${label(now)}`;
                return (
                  <li key={c.id} data-flip={c.id} className="min-w-0">
                    <Link to={`/plots/${c.id}`} aria-label={all} title={all} className={`flex items-center gap-1.5 rounded-sm hover:bg-line/70 ${items.length > NAMED ? "p-px" : "bg-sheet px-1 py-1 outline-1 -outline-offset-1 outline-line"}`}>
                      <Glyph geometry={p.geometry} status={s} flagged={now.verdict === "FLAG_UPHELD"} />
                      {items.length <= NAMED && (
                        <span className="min-w-0 leading-tight">
                          <span className="block truncate text-[.95rem]">{who.name}</span>
                          <span className="block truncate text-[.82rem] text-soft">{s === "review" || s === "failed" ? label(now).replace("Review: ", "") : hectares(c.declared_area_ha)}</span>
                        </span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      ))}
    </Flip>
  );
});
