import { useCallback, useEffect, useState } from "react";
import { ApiError, get } from "./api";

export interface Loaded<T> { data: T | null; error: ApiError | null; reload: () => void }

const asError = (e: unknown) => e instanceof ApiError ? e : new ApiError(0, "CLIENT", "This page ran into a problem.", String(e));

/** Loads one JSON response. `null` waits. The last answer stays on screen while a reload is under way. */
export function useGet<T>(path: string | null): Loaded<T> {
  const [turn, setTurn] = useState(0);
  const [got, setGot] = useState<{ path: string | null; data: T | null; error: ApiError | null }>({ path: null, data: null, error: null });
  useEffect(() => {
    if (!path) return;
    const stop = new AbortController();
    get<T>(path, stop.signal).then(
      (data) => setGot({ path, data, error: null }),
      (e: unknown) => { if (!stop.signal.aborted) setGot({ path, data: null, error: asError(e) }); });
    return () => stop.abort();
  }, [path, turn]);
  const reload = useCallback(() => setTurn((n) => n + 1), []);
  const current = got.path === path;
  return { data: current ? got.data : null, error: current ? got.error : null, reload };
}

const quiet = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
export const reducedMotion = () => quiet?.matches ?? false;
