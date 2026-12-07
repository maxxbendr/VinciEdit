// Presets (tools/presets.py) as the app sees them, and matching a preset's video color to a timeline's footage.
import { pixels } from "./ColorGrading";
import { Clip } from "./GradeEditor";
import { cube, match, stats, Stats } from "./grade";

export type Color = { style: string | null; match: Stats | null; made: string | null; off?: undefined } | { off: true };
// null = not configured: the Edit workflow stops at that step and lets you set it (or skip). false / off = none.
export type Preset = { id: string; name: string; pad_s: number; captions: string | false | null; color: Color | null; video: string };
export const MISSING: Record<string, string> = { captions: "captions", color: "color grading" };
export const missing = (p: Preset) => (["captions", "color"] as const).filter((k) => p[k] === null);
export const missingText = (p: Preset) => { const m = missing(p).map((k) => MISSING[k]); return m.length ? `${m.length > 1 ? m.slice(0, -1).join(", ") + " & " + m[m.length - 1] : m[0]} not configured` : ""; };
export const videoColor = (p: Preset) => (p.color && !p.color.off ? p.color : null);
export const presets = (cmd: string, args?: unknown) => window.editai.presets(cmd, args);
export const DEFAULTS = { pad_s: 0.1 };

// The color of a finished video, measured on its still frames.
export async function measure(path: string): Promise<Stats> {
  const r = await window.editai.color("frames", { path });
  if (!r.ok) throw new Error(r.error || "Could not read the video");
  return stats(await pixels(r.result as Clip));
}

// Turn "the video's color" into a color style for the open timeline's footage: match, save as "<preset> look", remember it.
export async function matchedStyle(p: Preset): Promise<string> {
  const f = await window.editai.workflow("footage");
  if (!f.ok) throw new Error(f.error || "Could not read the timeline");
  if (!f.result.paths.length) throw new Error("There is no footage on this timeline to color.");
  const mine: number[] = [];
  for (const path of f.result.paths.slice(0, 2)) {
    const r = await window.editai.color("frames", { path });
    if (!r.ok) throw new Error(r.error || "Could not read the footage");
    for (const v of await pixels(r.result as Clip)) mine.push(v);
  }
  const look = match(stats(mine), videoColor(p)!.match!, mine);
  const live = await presets("list");
  const now = live.ok ? (live.result as Preset[]).find((x) => x.id === p.id) : undefined;
  let made = now ? videoColor(now)?.made ?? null : null;
  let name = `${p.name} look`, s = null;
  for (let i = 2; i < 20 && !s; i++) {
    const r = await window.editai.color("save", { id: made ?? undefined, name, look, video: f.result.paths[0], thumb: "", cube: cube(look) });
    if (r.ok) s = r.result; else if (/deleted/.test(r.error || "")) made = null; else if (/already a color style/.test(r.error || "")) name = `${p.name} look ${i}`; else throw new Error(r.error || "Could not save the color");
  }
  if (!s) throw new Error("Could not save the color");
  await presets("set_made", { id: p.id, made: s.id });
  return s.id;
}
