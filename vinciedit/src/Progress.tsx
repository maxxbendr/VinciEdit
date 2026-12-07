import { useEffect, useState } from "react";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";

// How far the running tool is (from tools/prog.py): it is at `at` and should reach `to` in `secs`; `left` = until all is done.
type Pos = { at: number; to: number; secs: number; left: number; t: number };
let pos: Pos | null = null, held = 0, shown = 0;

/** Takes a progress message from a tool and gives back its text ("" = nothing new to say). */
export function progressMessage(m: string): string {
  if (m === "paused") { held = Date.now(); return "Paused"; }
  if (m === "resumed") { if (pos && held) pos.t += Date.now() - held; held = 0; return ""; }
  if (!m.startsWith("{")) { pos = null; shown = 0; return m[0].toUpperCase() + m.slice(1); }
  const d = JSON.parse(m);
  if (d.new) shown = 0;
  pos = { ...d, t: Date.now() };
  return d.text;
}
export function progressReset() { pos = null; held = 0; shown = 0; }

function now() {
  if (!pos) return null;
  const spent = ((held || Date.now()) - pos.t) / 1000, x = pos.secs > 0 ? spent / pos.secs : 1;
  const f = x < 0.9 ? x : 1 - 0.1 * Math.exp(-(x - 0.9) * 3);              // slows down instead of claiming to be finished
  shown = Math.max(shown, Math.min(0.99, pos.at + (pos.to - pos.at) * f));   // never runs backwards
  return { pct: Math.round(shown * 100), left: pos.left - spent };
}
const time = (s: number) => s >= 90 ? `about ${Math.round(s / 60)} min left` : s >= 8 ? `about ${Math.round(s / 5) * 5}s left` : "almost done";

export default function Progress({ text }: { text: string }) {
  const [, redraw] = useState(0);
  useEffect(() => { const i = setInterval(() => redraw((n) => n + 1), 250); return () => clearInterval(i); }, []);
  const p = now();
  return (
    <div className="prog">
      <div className="prog-text"><span>{text}</span>{p && <span>{p.pct}%{held ? "" : ` · ${time(p.left)}`}</span>}</div>
      <ProgressBar label={text} isLabelHidden value={p?.pct ?? 0} isIndeterminate={!p} />
    </div>
  );
}
