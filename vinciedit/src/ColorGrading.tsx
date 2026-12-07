import { useEffect, useRef, useState } from "react";
import Progress from "./Progress";
import ResolveGrade from "./ResolveGrade";
import ResolveClip from "./ResolveClip";
import ColorPreview from "./ColorPreview";
import ClipPick from "./ClipPick";
import GradeEditor, { Clip, Style, call } from "./GradeEditor";
import { match, neutral, stats } from "./grade";
import { Btn } from "./ui";

type View = { v: "list" } | { v: "new" } | { v: "video"; why: "look" | "own" | "edit"; from?: Clip; style?: Style }
  | { v: "resolve"; style?: Style } | { v: "clip" } | { v: "preview"; style: Style; path?: string } | { v: "clips"; style: Style } | { v: "edit"; style: Style; clip: Clip; from?: Clip };
const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;

// The pixels of small copies of all frames, to compare two videos.
export async function pixels(clip: Clip) {
  const all: number[] = [];
  for (const src of clip.frames) {
    const img = new Image(); img.src = src; await img.decode();
    const c = document.createElement("canvas"), k = 90 / Math.max(img.width, img.height);
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    const x = c.getContext("2d")!; x.drawImage(img, 0, 0, c.width, c.height);
    for (const v of x.getImageData(0, 0, c.width, c.height).data) all.push(v);
  }
  return all;
}

// Color grading tab: saved color styles, + (from scratch / from a video), and putting one on the timeline.
// With `pick` (workflow menu) the list only chooses a style; `onList` says when a style is being made instead.
export default function ColorGrading({ connected, busy, setBusy, dropped, pick, skip, onList, visible }: {
  connected: boolean; busy: string; setBusy: (s: string) => void; dropped: { paths: string[] } | null;
  pick?: (s: Style, ids: string[]) => void; skip?: () => void; onList?: (listing: boolean) => void; visible?: boolean;
}) {
  const [view, setView] = useState<View>({ v: "list" });
  const [styles, setStyles] = useState<Style[] | null>(null);
  const [msg, setMsg] = useState("");
  const [asking, setAsking] = useState(false);                      // "which style?" is open
  const [chosen, setChosen] = useState("");
  const [deleting, setDeleting] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const keepOld = useRef(false);                                    // Escape: leave the name as it was

  useEffect(() => { onList?.(view.v === "list"); return () => onList?.(true); }, [view.v]);
  const refresh = () => call("styles").then((r) => (r.ok ? setStyles(r.result) : setMsg(r.error || "Could not read the color styles")));
  useEffect(() => { refresh(); }, []);
  useEffect(() => { if (visible) refresh(); }, [visible]);          // it may have changed on another screen
  const go = (v: View) => { setMsg(""); setAsking(false); setDeleting(""); setView(v); };

  const open = async (path: string): Promise<Clip | null> => {
    setMsg(""); setBusy("Reading the video…");
    const r = await call("frames", { path });
    setBusy("");
    if (!r.ok) setMsg(r.error || "Could not read that video");
    return r.ok ? r.result : null;
  };
  const chose = async (paths: string[]) => {                        // a video was dropped or picked
    if (view.v === "preview") {
      const path = paths.find((p) => VIDEO.test(p));
      if (path) go({ ...view, path }); else setMsg("That isn't a video file (mp4, mov, mkv, avi, webm…).");
      return;
    }
    if (view.v === "edit" || view.v === "resolve" || view.v === "clip") return;
    const v = view.v === "video" ? view : { v: "video" as const, why: "look" as const, from: undefined, style: undefined };
    if (view.v !== "video") go(v);
    const path = paths.find((p) => VIDEO.test(p));
    if (!path) { setMsg("That isn't a video file (mp4, mov, mkv, avi, webm…)."); return; }
    if (busy) { setMsg("Still working on something else. Try again when it finishes."); return; }
    const clip = await open(path);
    if (!clip) return;
    if (v.why === "look") { go({ v: "video", why: "own", from: clip }); return; }
    if (v.why === "own") {
      const mine = await pixels(clip), look = match(stats(mine), stats(await pixels(v.from!)), mine);
      go({ v: "edit", clip, from: v.from, style: { name: "", look } });
    } else go({ v: "edit", clip, style: v.style ?? { name: "", look: neutral() } });
  };
  const lastDrop = useRef(dropped);                                 // a drop from before this tab opened isn't ours
  useEffect(() => { if (dropped && dropped !== lastDrop.current) { lastDrop.current = dropped; chose(dropped.paths); } }, [dropped]);

  const grade = (s?: Style) => {                                    // on Resolve's own Color page
    if (connected) go({ v: "resolve", style: s });
    else setMsg("Start VinciEdit_Connections in Resolve first (Workspace → Scripts → Utility).");
  };
  const edit = async (s: Style) => {
    if (busy) return;
    if (s.resolve) { grade(s); return; }
    const clip = s.video ? await open(s.video) : null;
    if (clip) { go({ v: "edit", style: s, clip }); return; }
    go({ v: "video", why: "edit", style: s });
    setMsg("The video this style was made on can't be opened. Choose another one to see your changes on.");
  };
  const use = async (s: Style, ids?: string[]) => {
    if (busy) return;
    if (!ids) { go({ v: "clips", style: s }); return; }                // first: which clips
    setMsg(""); setAsking(false); setBusy(`Adding "${s.name}"…`);
    go({ v: "list" });
    const r = await call("apply", { style: s.id, ids });
    setBusy("");
    setMsg(r.ok ? `"${s.name}" is on ${r.result.graded} clip${r.result.graded === 1 ? "" : "s"} of "${r.result.timeline}". Undo (↶) goes back.` : r.error || "Something went wrong");
  };
  const rename = async (s: Style) => {                              // when the name box is left (Enter or clicking away)
    const name = renaming?.name.trim();
    setRenaming(null);
    if (keepOld.current || !name || name === s.name) return;
    const r = await call("rename", { id: s.id, name });
    setMsg(r.ok ? "" : r.error || "Could not rename");
    refresh();
  };
  const remove = async (s: Style) => {
    if (deleting !== s.id) { setDeleting(s.id!); return; }
    const r = await call("delete", { id: s.id });
    setDeleting("");
    if (!r.ok) setMsg(r.error || "Could not delete");
    refresh();
  };

  const saved = async (s: Style) => { await refresh(); setChosen(s.id!); go({ v: "list" }); setMsg(`Saved "${s.name}".`); };
  if (view.v === "resolve") return <ResolveGrade style={view.style} setBusy={setBusy} onBack={() => go({ v: "list" })} onSaved={saved} />;
  if (view.v === "clips")
    return <ClipPick title={`Where should "${view.style.name}" go?`} busy={!!busy} onCancel={() => go({ v: "list" })}
      onPick={(ids) => (pick ? pick(view.style, ids) : use(view.style, ids))} />;
  if (view.v === "preview" && view.path)
    return <ColorPreview style={view.style} path={view.path} onBack={() => go({ v: "list" })} onOther={() => go({ v: "preview", style: view.style })} />;
  if (view.v === "clip") return <ResolveClip setBusy={setBusy} onBack={() => go({ v: "list" })} onSaved={saved} />;
  if (view.v === "edit")
    return <GradeEditor style={view.style} clip={view.clip} from={view.from} onBack={() => go({ v: "list" })} onSaved={saved} />;

  const foot = <>
    {busy && <div className="card"><Progress text={busy} /></div>}
    {msg && <div className="card cap-msg">{msg}</div>}
  </>;
  const back = <Btn className="btn ghost" onClick={() => go({ v: "list" })}>← Styles</Btn>;
  const mini = (s: Style) => <div className="cap-mini">{s.thumb && <img src={s.thumb} />}</div>;

  if (view.v === "new")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>New color style</b></div>
        <button className="card cap-choice" disabled={!!busy} onClick={() => grade()}><b>From scratch</b><small className="muted">Grade one of your clips on DaVinci Resolve's Color page.</small></button>
        <button className="card cap-choice" disabled={!!busy} onClick={() => (connected ? go({ v: "clip" }) : setMsg("Start VinciEdit_Connections in Resolve first (Workspace → Scripts → Utility)."))}>
          <b>From a clip in Resolve</b><small className="muted">Use the grade of a clip you already colored, in any of your projects.</small></button>
        {foot}
      </div>
    );

  if (view.v === "preview")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>Preview: {view.style.name}</b></div>
        <div className="drop cap-drop">Drop a video to see it with these colors<small>or</small>
          <Btn className="btn primary" onClick={async () => { const p = await window.editai.pickVideos(); if (p.length) chose(p); }}>Choose a file…</Btn>
          <small>The video stays on this PC and isn't changed.</small>
        </div>
        {foot}
      </div>
    );

  if (view.v === "video") {
    const [title, text] = { edit: ["Choose a video to color", "Drop your video here"], look: ["1 · The finished video", "Drop the video whose colors you like"],
      own: ["2 · Your own video", "Now drop a video of yours that isn't colored yet"] }[view.why];
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>{title}</b></div>
        <div className="drop cap-drop">{text}<small>or</small>
          <Btn className="btn primary" disabled={!!busy} onClick={async () => { const p = await window.editai.pickVideos(); if (p.length) chose(p); }}>Choose a file…</Btn>
          <small>The video stays on this PC and isn't changed.</small>
        </div>
        {foot}
      </div>
    );
  }

  if (pick) {
    const on = styles?.find((s) => s.id === chosen) ?? styles?.[0];
    return (
      <div className="body pick">
        <div className="row cap-head"><b>Add color grading? (optional)</b>
          <Btn className="btn primary cap-plus" title="New color style" onClick={() => go({ v: "new" })}>+ New style</Btn></div>
        {styles?.length === 0 && <div className="card muted">No color styles yet. Make one below, or skip this.</div>}
        {styles?.map((s) => (
          <button key={s.id} className={`wf-opt ${s === on ? "on" : ""}`} onClick={() => setChosen(s.id!)}>{mini(s)}<span>{s.name}</span></button>
        ))}
        <div className="head">New color style</div>
        <button className="card cap-choice pick-scratch" disabled={!!busy} onClick={() => grade()}><b>From scratch</b><small className="muted">Grade one of your clips on DaVinci Resolve's Color page.</small></button>
        <button className="card cap-choice pick-clip" disabled={!!busy} onClick={() => (connected ? go({ v: "clip" }) : setMsg("Start VinciEdit_Connections in Resolve first (Workspace → Scripts → Utility)."))}>
          <b>From a clip in Resolve</b><small className="muted">Use the grade of a clip you already colored, in any of your projects.</small></button>
        {foot}
        <span className="spacer" />
        <div className="row">
          {skip && <Btn className="btn wf-main" disabled={!!busy} onClick={skip}>Skip</Btn>}
          {on && <Btn className="btn primary wf-main" disabled={!!busy || !connected} onClick={() => go({ v: "clips", style: on })}>Add color…</Btn>}
        </div>
      </div>
    );
  }

  return (
    <div className="body cards">
      <div className="row cap-head"><b>{asking ? "Which color style?" : "Color styles"}</b>
        {asking ? <Btn className="btn ghost" onClick={() => setAsking(false)}>Cancel</Btn>
          : <Btn className="btn primary cap-plus" title="New color style" onClick={() => go({ v: "new" })}>+ New style</Btn>}
      </div>
      {styles?.length === 0 && <div className="card empty"><b>No color styles yet</b>
        <small>A color style is a grade you can put on any clip. Grade it in Resolve, or take the grade from a clip you already colored.</small>
        <Btn className="btn primary" onClick={() => go({ v: "new" })}>+ New color style</Btn></div>}
      {styles?.map((s) => (
        <div key={s.id} className={`card cap-style ${asking ? "ask" : ""}`}>
          {asking ? <button className="cap-open" title="Use this style" onClick={() => use(s)}>{mini(s)}<span><b>{s.name}</b></span></button>
            : <div className="cap-open" title="Double-click to rename"
              onDoubleClick={() => { if (renaming?.id !== s.id) { keepOld.current = false; setRenaming({ id: s.id!, name: s.name }); } }}>
              {mini(s)}
              <span>{renaming?.id === s.id
                ? <input className="name" autoFocus value={renaming!.name} maxLength={60} onFocus={(e) => e.target.select()}
                    onChange={(e) => setRenaming({ id: s.id!, name: e.target.value })} onBlur={() => rename(s)}
                    onKeyDown={(e) => { if (e.key === "Escape") keepOld.current = true; if (e.key === "Enter" || e.key === "Escape") e.currentTarget.blur(); }} />
                : <b>{s.name}</b>}</span>
            </div>}
          {!asking && <>
            <Btn className="btn tiny" title="See a video of yours with these colors" onClick={() => go({ v: "preview", style: s })}>Preview</Btn>
            <Btn className="btn tiny edit-style" disabled={!!busy} onClick={() => edit(s)}>Edit</Btn>
            <Btn className={`btn tiny ${deleting === s.id ? "danger" : ""}`} onClick={() => remove(s)}>{deleting === s.id ? "Delete?" : "✕"}</Btn>
          </>}
        </div>
      ))}
      {asking ? <small className="muted">It goes on every video clip. A style made in Resolve replaces all color there, others only the basic correction.</small>
        : connected ? <>
          <div className="section-head"><b>Color on the timeline</b></div>
          <div className="card tl-steps"><div className="tl-step other">
            <span><b>Color clips</b><small>{styles?.length ? "Choose a color style, then the clips of the open timeline to put it on. A checkpoint is saved first, so Undo brings the old colors back." : "Make a color style first."}</small></span>
            <span className="tl-btns"><Btn className="btn primary" disabled={!!busy || !styles?.length} onClick={() => { setMsg(""); setAsking(true); }}>Color this timeline…</Btn></span></div></div>
        </> : <div className="card muted">Start VinciEdit_Connections in Resolve to color a timeline.</div>}
      {foot}
    </div>
  );
}
