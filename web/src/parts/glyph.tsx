import { outlinePath } from "../lib/geo";
import type { Status } from "../lib/status";
import type { PlotGeometry } from "../lib/types";

const INK: Record<Status, string> = {
  clear: "var(--color-leaf)", working: "#6d766f", grower: "#b0730c", review: "var(--color-ink)",
  packaged: "var(--color-leaf)", stands: "var(--color-cherry)", failed: "var(--color-ink)",
};
const FILL: Partial<Record<Status, string>> = { packaged: "var(--color-leaf)", stands: "url(#hatch)" };

/** The small sign that goes with a status, drawn around 0,0. Colour is never the only difference. */
export function Sign({ status, flagged }: { status: Status; flagged?: boolean }) {
  switch (status) {
    case "grower": return <g fill="var(--color-sheet)" stroke="#8a5a0b" strokeWidth="1.3"><path d="M-5-3.5h10v7H-5z" /><path d="M-5-3.5 0 .6 5-3.5" fill="none" /></g>;
    case "review": return <circle r="3.6" fill={flagged ? "var(--color-cherry)" : "var(--color-ink)"} stroke="var(--color-sheet)" strokeWidth="1.2" />;
    case "packaged": return <g fill="var(--color-sheet)" stroke="var(--color-leaf)" strokeWidth="1"><path d="M-3.6-4.8h4.6l2.6 2.6v7h-7.2z" /><path d="M-1.8.2h3.6M-1.8 2.4h3.6" /></g>;
    case "failed": return <path d="M-3.4-3.4 3.4 3.4M3.4-3.4-3.4 3.4" stroke="var(--color-ink)" strokeWidth="2.2" />;
    default: return null;
  }
}

/** One farm, drawn as its own outline. The same shape stands for it on the board, in the lists and on its page. */
export function Glyph({ geometry, status, flagged = false, size = 28 }: {
  geometry: PlotGeometry | null | undefined; status: Status; flagged?: boolean; size?: number;
}) {
  const d = outlinePath(geometry, 28, 3) ?? "M14 5a9 9 0 1 0 .01 0z";
  return (
    <svg width={size} height={size} viewBox="0 0 28 28" aria-hidden="true" className="block shrink-0">
      <path d={d} fill={FILL[status] ?? "none"} stroke={INK[status]} strokeLinejoin="round"
        strokeWidth={status === "review" || status === "failed" ? 2 : 1.6}
        className={status === "working" ? "march" : undefined} strokeDasharray={status === "working" ? "4 3" : undefined} />
      <g transform="translate(14 14)"><Sign status={status} flagged={flagged} /></g>
    </svg>
  );
}

/** Shared by every hatched shape. Rendered once, at the top of the page. */
export const Hatch = () => (
  <svg width="0" height="0" className="absolute" aria-hidden="true">
    <defs>
      <pattern id="hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="4" height="4" fill="#d9808c" /><rect width="2" height="4" fill="var(--color-cherry)" />
      </pattern>
    </defs>
  </svg>
);
