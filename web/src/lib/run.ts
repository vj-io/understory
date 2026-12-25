// Where a cohort's events come from: a finished recording, or the live stream.
import { useEffect, useMemo, useState } from "react";
import { ApiError, get, locate, SNAPSHOT } from "./api";
import { reducedMotion } from "./hooks";
import { type Board, boardAt, countAt, merge, openingSpeed, timeline } from "./replay";
import type { PlotEvent } from "./types";

async function history(cohort: string, signal: AbortSignal): Promise<PlotEvent[]> {
  const all: PlotEvent[] = [];
  let after: string | null = null;
  do {
    const q: string = `limit=5000${after ? `&after=${encodeURIComponent(after)}` : ""}`;
    const page: { events: PlotEvent[]; next: string | null } = await get(`/api/cohorts/${cohort}/events?${q}`, signal);
    all.push(...page.events);
    after = SNAPSHOT ? null : page.next;               // a recording holds everything in its one file
  } while (after);
  return all;
}

const failure = (e: unknown) => e instanceof ApiError ? e : new ApiError(0, "CLIENT", "The history could not be read.", String(e));

export interface Feed { events: PlotEvent[]; loaded: boolean; error: ApiError | null; link: "none" | "opening" | "open" | "lost" }
const IDLE: Feed = { events: [], loaded: false, error: null, link: "none" };

/**
 * A live cohort opens its stream before it reads the history: read the other way round, events written in between
 * would be missed. What then arrives twice is dropped by (plot_id, seq).
 */
export function useFeed(cohort: string, live: boolean): Feed {
  const [feed, setFeed] = useState<{ cohort: string } & Feed>({ cohort, ...IDLE });
  useEffect(() => {
    const stop = new AbortController();
    const put = (f: (was: Feed) => Partial<Feed>) => {
      if (!stop.signal.aborted) setFeed((was) => { const base = was.cohort === cohort ? was : { ...IDLE }; return { ...base, ...f(base), cohort }; });
    };
    let source: EventSource | null = null, timer = 0, waits = 0, last: string | null = null;
    const listen = () => {
      const url = `/api/cohorts/${cohort}/stream${last ? `?after=${encodeURIComponent(last)}` : ""}`;
      source = new EventSource(locate(url));
      source.addEventListener("open", () => { waits = 0; put(() => ({ link: "open" })); });
      source.addEventListener("plot_event", (m: MessageEvent<string>) => {
        last = m.lastEventId || last;
        const e = JSON.parse(m.data) as PlotEvent;
        put((was) => ({ events: merge(was.events, [e]) }));
      });
      source.addEventListener("error", () => {
        put(() => ({ link: "lost" }));
        // The browser reconnects by itself unless the server refused. Then we try again, more slowly each time.
        if (source?.readyState === EventSource.CLOSED) timer = window.setTimeout(listen, Math.min(30_000, 1000 * 2 ** waits++));
      });
    };
    if (live && !SNAPSHOT) listen();
    history(cohort, stop.signal).then(
      (h) => put((was) => ({ events: merge(was.events, h), loaded: true, error: null })),
      (e: unknown) => put(() => ({ loaded: true, error: failure(e) })));
    return () => { stop.abort(); source?.close(); clearTimeout(timer); };
  }, [cohort, live]);
  return feed.cohort === cohort ? feed : IDLE;
}

export interface Player {
  n: number; t: number; total: number; board: Board; playing: boolean; speed: number; shortened: boolean; real: number;
  at: number[]; toggle: () => void; seek: (t: number) => void; setSpeed: (s: number) => void;
}

/** Plays recorded events back. With reduced motion it opens on the finished board and waits to be asked. */
export function usePlayer(events: PlotEvent[]): Player {
  const line = useMemo(() => timeline(events), [events]);
  const [pos, setPos] = useState<{ of: PlotEvent[]; t: number; n: number; board: Board }>({ of: [], t: 0, n: 0, board: {} });
  const [playing, setPlaying] = useState(() => !reducedMotion());
  const [chosen, setSpeed] = useState<number | null>(null);
  const speed = chosen ?? openingSpeed(line);

  const start = { of: events, t: reducedMotion() ? line.total : 0, n: 0, board: {} as Board };
  const now = pos.of === events ? pos : { ...start, n: countAt(line, start.t), board: boardAt(events, countAt(line, start.t)) };
  const moveTo = (t: number) => setPos((was) => {
    const from = was.of === events ? was : start, n = countAt(line, t);
    return { of: events, t, n, board: n === from.n && was.of === events ? from.board : boardAt(events, n, from) };
  });

  const running = playing && events.length > 0 && now.t < line.total;
  useEffect(() => {
    if (!running) return;
    let frame = 0, last = performance.now();
    const tick = (at: number) => {
      const step = Math.min(250, at - last) * speed;      // a hidden tab does not leap ahead when it comes back
      if (at - last >= 40) {
        last = at;
        setPos((was) => {
          const from = was.of === events ? was : { of: events, t: 0, n: 0, board: {} as Board };
          const t = Math.min(line.total, from.t + step), n = countAt(line, t);
          return { of: events, t, n, board: n === from.n ? from.board : boardAt(events, n, from) };
        });
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [running, speed, events, line]);

  return {
    n: now.n, t: now.t, total: line.total, board: now.board, playing: running, speed, shortened: line.shortened, real: line.real, at: line.at,
    toggle: () => { if (now.t >= line.total) { moveTo(0); setPlaying(true); } else setPlaying(!playing); },
    seek: moveTo, setSpeed,
  };
}
