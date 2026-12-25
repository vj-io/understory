import type { Json } from "./types";

/** Set at build time to host a recording without a server. */
export const SNAPSHOT: string | null = import.meta.env.VITE_SNAPSHOT_BASE || null;
/** Set at build time in a recording: where the same desk runs with a server. */
export const LIVE_DESK: string | null = import.meta.env.VITE_LIVE_DESK || null;

/**
 * Where an API path lives. With a server that is the path itself. In a recording each JSON response is a file named
 * after its path; images keep their own names, and the dossier is saved as a page.
 */
export function locate(path: string, base: string | null = SNAPSHOT): string {
  if (!base) return path;
  const bare = path.replace(/[?#].*$/, "").replace(/^\/api\//, "");
  const root = base.replace(/\/$/, "");
  if (/^plots\/[^/]+\/dossier$/.test(bare)) return `${root}/${bare}.html`;
  if (/^blobs\/|\.(png|jpe?g)$/.test(bare)) return `${root}/${bare}`;
  return `${root}/${bare}.json`;
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, title: string, readonly detail = "") {
    super(title);
  }
}

async function problem(r: Response): Promise<ApiError> {
  const p = await r.json().catch(() => null) as { code?: string; title?: string; detail?: string } | null;
  return new ApiError(r.status, p?.code ?? "HTTP_ERROR", p?.title ?? `The service answered with an error (${r.status}).`,
    typeof p?.detail === "string" ? p.detail : "");
}

async function send(url: string, init?: RequestInit): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(url, init);
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "UNREACHABLE", "The service did not answer.", "Check the connection, then try again.");
  }
  if (!r.ok) throw await problem(r);
  return r;
}

export async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await send(locate(path), { signal: signal ?? null });
  const text = await r.text();
  try {
    return JSON.parse(text) as T;
  } catch {
    // A static host may answer a missing file with its front page.
    if (SNAPSHOT) throw new ApiError(404, "NOT_RECORDED", "This was not saved with the recording.");
    throw new ApiError(r.status, "BAD_RESPONSE", "The service sent something that is not JSON.");
  }
}

export async function getText(path: string): Promise<string> {
  return (await send(locate(path))).text();
}

export async function getBlob(path: string): Promise<Blob> {
  return (await send(locate(path))).blob();
}

export async function post<T>(path: string, body: Json | FormData, headers: Record<string, string> = {}): Promise<T | null> {
  if (SNAPSHOT) throw new ApiError(0, "RECORDING", "This page is a recording: nothing can be sent.");
  const form = body instanceof FormData;
  const r = await send(path, {
    method: "POST",
    body: form ? body : JSON.stringify(body),
    headers: form ? headers : { "Content-Type": "application/json", ...headers },
  });
  const text = await r.text();
  try {
    return text ? JSON.parse(text) as T : null;
  } catch {
    return null;
  }
}
