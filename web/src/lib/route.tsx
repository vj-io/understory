import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent } from "react";
import { SNAPSHOT } from "./api";

// A recording may sit on a host that cannot send unknown addresses to index.html, so it keeps its address after a #.
const hash = SNAPSHOT !== null;
const read = () => (hash ? location.hash.slice(1) || "/" : location.pathname + location.search);
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());
addEventListener("popstate", tell);
addEventListener("hashchange", tell);

export const href = (to: string) => (hash ? `#${to}` : to);

export function go(to: string, replace = false) {
  history[replace ? "replaceState" : "pushState"](null, "", href(to));
  if (!replace) scrollTo(0, 0);
  tell();
}

export function useRoute(): { path: string; query: URLSearchParams } {
  const at = useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, read);
  const [path = "/", search = ""] = at.split("?");
  return { path, query: new URLSearchParams(search) };
}

export function Link({ to, onClick, ...rest }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  const click = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    go(to);
  };
  return <a href={href(to)} onClick={click} {...rest} />;
}
