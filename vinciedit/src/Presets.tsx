import { useEffect, useRef, useState } from "react";
import Progress from "./Progress";
import Reset from "./Reset";
import { DEFAULTS, measure, missingText, Preset, presets, videoColor } from "./presetData";
import { Stats } from "./grade";
import { Btn } from "./ui";

type Named = { id: string; name: string };
type Found = { look: Record<string, unknown>; sample: string; examples: string[] };
type View = { v: "list" } | { v: "new" } | { v: "video" } | { v: "edit"; p: Preset; found?: Found | null; pad_from?: number };
const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;
const FOUND = "__found", MATCH = "__match", NONE = "__none";

// What a preset does; settings left unset are named separately (missingText) and asked for during the edit.
export const summary = (p: Preset, caps: Named[], cols: Named[]) => {
  const vc = videoColor(p);
  return [
    `${p.pad_s.toFixed(2)} s padding`,
    p.captions === false ? "no captions" : p.captions && `captions: ${caps.find((c) => c.id === p.captions)?.name ?? "deleted style"}`,
    p.color?.off ? "no color" : vc?.style ? `color: ${cols.find((c) => c.id === vc.style)?.name ?? "deleted style"}` : vc?.match ? "color: matched to its video" : null,
  ].filter(Boolean).join(" · ");
};

// Presets tab: saved settings for a whole edit (padding, caption style, color). + makes one from scratch or works it
// out from a finished video. The Edit workflow's preset path uses them.
export default function Presets({ busy, setBusy, dropped, visible, onList }: {
  busy: string; setBusy: (s: string) => void; dropped: { paths: string[] } | null; visible?: boolean; onList?: (listing: boolean) => void;
}) {
  const [view, setView] = useState<View>({ v: "list" });
  const [list, setList] = useState<Preset[] | null>(null);
  const [caps, setCaps] = useState<Named[]>([]);
  const [cols, setCols] = useState<Named[]>([]);
  const [msg, setMsg] = useState("");
  const [deleting, setDeleting] = useState("");

  const refresh = async () => {
    const [p, c, k] = await Promise.all([presets("list"), window.editai.captions("styles"), window.editai.color("styles")]);
    if (p.ok) setList(p.result); else setMsg(p.error || "Could not read the presets");
    if (c.ok) setCaps(c.result); if (k.ok) setCols(k.result);
  };
  useEffect(() => { refresh(); }, []);
  useEffect(() => { if (visible) refresh(); }, [visible]);
  useEffect(() => { onList?.(view.v === "list"); return () => onList?.(true); }, [view.v]);
  const go = (v: View) => { setMsg(""); setDeleting(""); setView(v); };

  const scratch = async () => {
    const r = await presets("new");
    if (r.ok) go({ v: "edit", p: r.result }); else setMsg(r.error || "Could not start a preset");
  };
  const fromVideo = async (paths: string[]) => {
    const path = paths.find((p) => VIDEO.test(p));
    go({ v: "video" });
    if (!path) { setMsg("That isn't a video file (mp4, mov, mkv, avi, webm…)."); return; }
    if (busy) { setMsg("Still working on something else. Try again when it finishes."); return; }
    setBusy("Working out the preset…");
    const r = await presets("from_video", { path });
    if (!r.ok) { setBusy(""); setMsg(r.error || "Could not read that video"); return; }
    setBusy("Measuring the color…");
    let match: Stats | null = null;
    try { match = await measure(path); } catch { /* no color then */ }
    setBusy("");
    const base = await presets("new"), d = r.result;
    if (!base.ok) { setMsg(base.error || "Could not start a preset"); return; }
    const taken = (list ?? []).map((p) => p.name.toLowerCase());
    let name = d.name; for (let i = 2; taken.includes(name.toLowerCase()); i++) name = `${d.name} ${i}`;
    go({ v: "edit", found: d.caption, pad_from: d.pad_from,
      p: { ...base.result, name, video: d.video, pad_s: d.pad_s, captions: d.caption ? FOUND : null, color: match ? { style: null, match, made: null } : null } });
  };
  const lastDrop = useRef(dropped);                                 // a drop from before this tab opened isn't ours
  useEffect(() => { if (dropped && dropped !== lastDrop.current) { lastDrop.current = dropped; fromVideo(dropped.paths); } }, [dropped]);

  const remove = async (p: Preset) => {
    if (deleting !== p.id) { setDeleting(p.id); return; }
    const r = await presets("delete", { id: p.id });
    setDeleting(""); setMsg(r.ok ? `Deleted "${p.name}".` : r.error || "Could not delete");
    refresh();
  };

  const foot = <>
    {busy && <div className="card"><Progress text={busy} /></div>}
    {msg && <div className="card cap-msg">{msg}</div>}
  </>;
  const back = <Btn className="btn ghost" onClick={() => go({ v: "list" })}>← Presets</Btn>;

  if (view.v === "edit")
    return <PresetEditor key={view.p.id} view={view} caps={caps} cols={cols} busy={busy} onBack={() => go({ v: "list" })}
      onSaved={async (p) => { await refresh(); go({ v: "list" }); setMsg(`Saved "${p.name}".`); }} />;

  if (view.v === "new")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>New preset</b></div>
        <button className="card cap-choice pr-scratch" onClick={scratch}><b>From scratch</b><small className="muted">Choose the padding, caption style and color yourself.</small></button>
        <button className="card cap-choice pr-video" onClick={() => go({ v: "video" })}><b>From a video</b><small className="muted">Drop a finished video: VinciEdit works out its padding, captions and color.</small></button>
        {foot}
      </div>);

  if (view.v === "video")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>Preset from a video</b></div>
        {!busy && <div className="drop cap-drop">Drop a finished video here<small>or</small>
          <Btn className="btn primary pr-choose" onClick={async () => { const p = await window.editai.pickVideos(); if (p.length) fromVideo(p); }}>Choose a file…</Btn>
          <small>The video stays on this PC. It is watched for its cuts, listened to for the pauses, read for its captions and measured for its color. This takes a minute or two.</small>
        </div>}
        {foot}
      </div>);

  return (
    <div className="body cards">
      <div className="row cap-head"><b>Your presets</b>
        <Btn className="btn primary cap-plus pr-plus" title="New preset" onClick={() => go({ v: "new" })}>+ New preset</Btn></div>
      <small className="muted">A preset is a whole edit's settings. In Edit a video → With a preset, you only choose the clips to keep and whether to add b-roll.</small>
      {list?.length === 0 && <div className="card empty"><b>No presets yet</b>
        <small>Make one from scratch, or drop a finished video here and VinciEdit works out its padding, captions and color.</small>
        <Btn className="btn primary" onClick={() => go({ v: "new" })}>+ New preset</Btn></div>}
      {list?.map((p) => (
        <div key={p.id} className="card cap-style pr-item">
          <div className="cap-open"><span><b>{p.name}</b><small className="muted">{summary(p, caps, cols)}</small>
            {missingText(p) && <small className="pr-missing">{missingText(p)}</small>}</span></div>
          <Btn className="btn tiny pr-edit" disabled={!!busy} onClick={() => go({ v: "edit", p })}>Edit</Btn>
          <Btn className={`btn tiny pr-del ${deleting === p.id ? "danger" : ""}`} onClick={() => remove(p)}>{deleting === p.id ? "Delete?" : "✕"}</Btn>
        </div>
      ))}
      {foot}
    </div>);
}

function PresetEditor({ view, caps, cols, busy, onBack, onSaved }: {
  view: Extract<View, { v: "edit" }>; caps: Named[]; cols: Named[]; busy: string; onBack: () => void; onSaved: (p: Preset) => void;
}) {
  const p0 = view.p;
  const [name, setName] = useState(p0.name);
  const [pad, setPad] = useState(String(p0.pad_s));
  const [cap, setCap] = useState(p0.captions === false ? NONE : p0.captions ?? "");
  const vc0 = videoColor(p0);
  const [col, setCol] = useState(p0.color?.off ? NONE : vc0?.style ?? (vc0?.match ? MATCH : ""));
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const found = view.found ?? null, match = vc0?.match ?? null;

  const num = (s: string, lo: number, hi: number) => { const v = Number(s); return s.trim() !== "" && Number.isFinite(v) && v >= lo && v <= hi ? v : null; };
  const padV = num(pad, 0, 5);
  const ok = name.trim() && padV !== null;

  const save = async () => {
    if (!ok || saving) return;
    setErr(""); setSaving(true);
    try {
      let captions: string | false | null = cap === NONE ? false : cap || null;
      if (cap === FOUND && found) {                                 // the look found in the video becomes a caption style
        let r = null;
        for (let i = 1; i < 20; i++) {
          r = await window.editai.captions("save_style", { name: `${name.trim()} captions${i > 1 ? ` ${i}` : ""}`, look: found.look });
          if (r.ok || !/already a style/.test(r.error || "")) break;
        }
        if (!r?.ok) throw new Error(r?.error || "Could not save the caption style");
        captions = r.result.id;
      }
      const r = await presets("save", { id: p0.id, name: name.trim(), pad_s: padV, video: p0.video,
        captions,
        color: col === "" ? null : col === NONE ? { off: true } : { style: col !== MATCH ? col : null, match: col === MATCH ? match : null, made: vc0?.made ?? null } });
      if (!r.ok) throw new Error(r.error || "Could not save");
      onSaved(r.result);
    } catch (e) { setErr((e as Error).message); setSaving(false); }
  };

  return (
    <div className="body cards pr-editor">
      <div className="row cap-head"><Btn className="btn ghost" onClick={onBack}>← Presets</Btn><b>{p0.name ? "Preset" : "New preset"}</b></div>
      <label className="wf-pad"><span><b>Name</b></span>
        <input className="name pr-name" value={name} maxLength={60} placeholder="e.g. Shorts, fast" onChange={(e) => setName(e.target.value)} /></label>
      {p0.video && <small className="muted">Worked out from {p0.video.split(/[\\/]/).pop()}. Check the values before saving.</small>}

      <label className="wf-pad">
        <span><b>Padding after each clip</b><small className="muted">Seconds of the pause kept after a clip when the deadspace is cut.
          {view.pad_from ? ` Measured on ${view.pad_from} cuts in the video.` : p0.video ? " Not enough cuts after speech to measure; this is the default." : ""}</small></span>
        <span className="row"><input type="number" className="pr-pad" min={0} max={5} step={0.05} value={pad} onChange={(e) => setPad(e.target.value)} /> s
          <Reset on={Number(pad) !== DEFAULTS.pad_s} what="padding" to={() => setPad(String(DEFAULTS.pad_s))} /></span>
      </label>

      <label className="wf-pad">
        <span><b>Captions</b><small className="muted">The caption style. Make or change styles in the Captions tab.</small></span>
        <span className="row"><select className="pr-cap" value={cap} onChange={(e) => setCap(e.target.value)}>
          <option value="">Not set (asked during the edit)</option>
          <option value={NONE}>No captions</option>
          {found && <option value={FOUND}>The captions found in the video (saved as a new style)</option>}
          {caps.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          {cap && cap !== FOUND && cap !== NONE && !caps.some((c) => c.id === cap) && <option value={cap}>(deleted style)</option>}
        </select><Reset on={cap !== ""} what="captions" to={() => setCap("")} /></span>
      </label>
      {cap === FOUND && found?.examples[0] && <img className="cap-example" src={found.examples[0]} alt="captions in the video" />}

      <label className="wf-pad">
        <span><b>Color</b><small className="muted">A color style, or the video's own color matched to your footage each time the preset is used.</small></span>
        <span className="row"><select className="pr-col" value={col} onChange={(e) => setCol(e.target.value)}>
          <option value="">Not set (asked during the edit)</option>
          <option value={NONE}>No color</option>
          {match && <option value={MATCH}>The video's color, matched to your footage</option>}
          {cols.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          {col && col !== MATCH && col !== NONE && !cols.some((c) => c.id === col) && <option value={col}>(deleted style)</option>}
        </select><Reset on={col !== ""} what="color" to={() => setCol("")} /></span>
      </label>

      {err && <div className="card bad">{err}</div>}
      <span className="spacer" />
      <div className="row cap-sticky">
        <Btn className="btn" onClick={onBack}>Cancel</Btn>
        <Btn className="btn primary pr-save" disabled={!ok || saving || !!busy} onClick={save}>{saving ? "Saving…" : "Save preset"}</Btn>
      </div>
    </div>);
}
