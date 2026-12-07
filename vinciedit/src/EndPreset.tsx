import { useState } from "react";
import { DEFAULTS, Preset, presets } from "./presetData";
import { Btn } from "./ui";

type Named = { id: string; name: string };
export type Used = { pad_s?: number; captions?: string; color?: { style: string } };
const NONE = "__none";

// At the end of an edit. Step by step: "Save these settings as a preset?" (steps that weren't used can be set now, or left
// not configured). With a preset that left some settings unset: "Update the preset with what you chose?" Nothing changes on No.
export default function EndPreset({ path, preset, used, list, caps, cols, onAnswered }: {
  path: "steps" | "preset"; preset?: Preset; used: Used; list: Preset[]; caps: Named[]; cols: Named[]; onAnswered: (msg: string) => void;
}) {
  const [name, setName] = useState("");
  const [cap, setCap] = useState("");                       // for a step that wasn't used: "" not set, NONE, a style
  const [col, setCol] = useState("");
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const capName = (id?: string) => caps.find((c) => c.id === id)?.name ?? "a deleted style";
  const colName = (id?: string) => cols.find((c) => c.id === id)?.name ?? "a deleted style";

  const save = async (args: Record<string, unknown>, msg: string) => {
    setErr(""); setSaving(true);
    const r = await presets("save", args);
    setSaving(false);
    if (r.ok) onAnswered(msg); else setErr(r.error || "Could not save");
  };

  if (path === "preset") {
    const live = list.find((p) => p.id === preset?.id);
    if (!live) return null;
    const learned = (["captions", "color"] as const).filter((k) => live[k] === null && used[k]);
    if (!learned.length) return null;
    const line = { captions: `Captions: ${capName(used.captions)}`, color: `Color grading: ${colName(used.color?.style)}` };
    return (
      <div className="card ep ep-update">
        <b>Update "{live.name}" with your new settings?</b>
        {learned.map((k) => <small key={k}>+ {line[k]}</small>)}
        <small className="muted">These weren't set in the preset. If you don't update it, it stays as it was.</small>
        {err && <small className="bad-text">{err}</small>}
        <div className="row">
          <Btn className="btn ep-keep" disabled={saving} onClick={() => onAnswered(`"${live.name}" stays as it was.`)}>Keep it as it was</Btn>
          <Btn className="btn primary ep-yes" disabled={saving} onClick={() => save({ ...live, ...Object.fromEntries(learned.map((k) => [k, k === "color" ? { style: used.color!.style } : used[k]])) },
            `Updated "${live.name}".`)}>Update preset</Btn>
        </div>
      </div>);
  }

  const ok = !!name.trim();
  const row = (label: string, value: React.ReactNode) => <div className="ep-row"><span>{label}</span>{value}</div>;
  const unset = (v: string, set: (v: string) => void, cls: string, none: string, opts: Named[]) => (
    <select className={cls} value={v} onChange={(e) => set(e.target.value)}>
      <option value="">Not set (asked next time)</option>
      <option value={NONE}>{none}</option>
      {opts.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
    </select>);
  const doSave = () => save({
    name: name.trim(), pad_s: used.pad_s ?? DEFAULTS.pad_s,
    captions: used.captions ?? (cap === NONE ? false : cap || null),
    color: used.color ? { style: used.color.style } : col === NONE ? { off: true } : col ? { style: col } : null,
  }, `Saved the preset "${name.trim()}".`);

  return (
    <div className="card ep ep-new">
      <b>Save these settings as a preset?</b>
      <small className="muted">Next time, Edit a video → With a preset does all of this for you. Steps you skipped can be set now, or left for the edit to ask.</small>
      <input className="name ep-name" value={name} maxLength={60} placeholder="Preset name" onChange={(e) => setName(e.target.value)} />
      {row("Padding", <b>{(used.pad_s ?? DEFAULTS.pad_s).toFixed(2)} s</b>)}
      {row("Captions", used.captions ? <b>{capName(used.captions)}</b> : unset(cap, setCap, "ep-cap", "No captions", caps))}
      {row("Color grading", used.color ? <b>{colName(used.color.style)}</b> : unset(col, setCol, "ep-col", "No color", cols))}
      {err && <small className="bad-text">{err}</small>}
      <div className="row">
        <Btn className="btn ep-no" disabled={saving} onClick={() => onAnswered("Not saved as a preset.")}>No thanks</Btn>
        <Btn className="btn primary ep-save" disabled={!ok || saving} onClick={doSave}>Save as preset</Btn>
      </div>
    </div>);
}
