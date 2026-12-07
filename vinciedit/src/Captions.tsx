import { useEffect, useRef, useState } from "react";
import TrackPick from "./TrackPick";
import CaptionAdjust, { Adjust, TextOpts } from "./CaptionAdjust";
import Destination, { emptyAudio, Timeline } from "./Destination";
import { SampleText, Schema } from "./AdvancedText";
import Progress from "./Progress";
import CaptionEditor, { Font, Look, Style, call, cssFor, sampleText } from "./CaptionEditor";
import { Btn } from "./ui";

type Found = { look: Look; seen: number; examples: string[]; sample: string; font_match: number; other_fonts: string[] };
type View = { v: "list" } | { v: "new" } | { v: "video" } | { v: "found"; video: string; styles: Found[] }
  | { v: "edit"; style: Style; examples?: string[] };
const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;

// Small picture of a caption style, always fitted to the box (its place in the frame isn't shown here).
function Mini({ look, schema }: { look: Look; schema: Schema | null }) {
  const px = 22, w = px / look.size;                  // the frame width this text size would belong to
  return (
    <div className="cap-mini">
      <SampleText text={sampleText(look)} adv={look.adv ?? {}} items={schema?.items ?? []} w={w} h={look.aspect === "vertical" ? w * 16 / 9 : w * 9 / 16}
        sizePx={px} color={look.color} pos={{ left: "50%", top: "50%" }}
        base={{ fontFamily: `"${look.font}", sans-serif`, fontSize: px, ...cssFor(look.style) }} />
    </div>
  );
}

// Captions tab: saved caption styles, + (from scratch / from a video), and putting captions on the timeline.
// With `pick` (workflow menu) the list only chooses a style; `onList` says when a style is being made instead.
export default function Captions({ connected, busy, setBusy, dropped, pick, onList, visible, timeline }: {
  connected: boolean; busy: string; setBusy: (s: string) => void; dropped: { paths: string[] } | null;
  pick?: (s: Style) => void; onList?: (listing: boolean) => void; visible?: boolean; timeline?: Timeline | null;
}) {
  const [view, setView] = useState<View>({ v: "list" });
  const [styles, setStyles] = useState<Style[] | null>(null);
  const [fonts, setFonts] = useState<Font[]>([]);
  const [schema, setSchema] = useState<Schema | null>(null);
  const [msg, setMsg] = useState("");
  const [prepared, setPrepared] = useState<{ timeline: string; track: number } | null>(null);
  const [asking, setAsking] = useState<"place" | "restyle" | null>(null);
  // Generate Captions (same steps as the Edit workflow): style -> place/size + text -> track -> copy -> set Resolve's destinations -> place
  const [gen, setGen] = useState<{ reuse: boolean; style?: Style; adjust?: Adjust | null; text?: TextOpts } | null>(null);
  const [chosen, setChosen] = useState("");
  const [deleting, setDeleting] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const keepOld = useRef(false);                                    // Escape: leave the name as it was
  const [picked, setPicked] = useState<number[]>([]);

  useEffect(() => { onList?.(view.v === "list"); return () => onList?.(true); }, [view.v]);

  const refresh = () => call("styles").then((r) => (r.ok ? setStyles(r.result) : setMsg(r.error || "Could not read the caption styles")));
  useEffect(() => {
    refresh();
    call("fonts").then((r) => r.ok && setFonts(r.result));
    call("adv_schema").then((r) => r.ok && setSchema(r.result));
  }, []);

  useEffect(() => { if (visible) refresh(); }, [visible]);          // it may have changed on another screen
  const freeName = (base: string, taken: string[]) => {
    const all = [...(styles ?? []).map((s) => s.name), ...taken].map((n) => n.toLowerCase());
    let n = base, i = 2;
    while (all.includes(n.toLowerCase())) n = `${base} ${i++}`;
    return n;
  };
  const go = (v: View) => { setMsg(""); setAsking(null); setDeleting(""); setView(v); };

  const scratch = async () => {
    const r = await call("new_look");
    if (r.ok) go({ v: "edit", style: { name: "", look: r.result } }); else setMsg(r.error || "Could not start a new style");
  };

  const fromVideo = async (paths: string[]) => {
    const path = paths.find((p) => VIDEO.test(p));
    go({ v: "video" });
    if (!path) { setMsg("That isn't a video file (mp4, mov, mkv, avi, webm…)."); return; }
    if (busy) { setMsg("Still working on something else. Try again when it finishes."); return; }
    setBusy("Looking for captions in the video…");
    const r = await call("from_video", { path });
    setBusy("");
    if (!r.ok) { setMsg(r.error || "Could not read that video"); return; }
    const found: Found[] = r.result.styles, base = r.result.video.replace(/\.[^.]+$/, "").slice(0, 45);
    if (!found.length) { setMsg("No captions found in that video. It needs a few different captions that share one look."); return; }
    if (found.length === 1) go({ v: "edit", style: { name: freeName(base, []), look: found[0].look }, examples: found[0].examples });
    else { setPicked([]); go({ v: "found", video: base, styles: found }); }
  };
  const lastDrop = useRef(dropped);                                 // a drop from before this tab opened isn't ours
  useEffect(() => { if (dropped && dropped !== lastDrop.current) { lastDrop.current = dropped; fromVideo(dropped.paths); } }, [dropped]);

  const saveFound = async (video: string, list: Found[]) => {
    const names: string[] = [];
    for (const f of list) {
      const name = freeName(list.length > 1 ? `${video} · ${f.sample.slice(0, 12)}` : video, names);
      const r = await call("save_style", { name, look: f.look });
      if (!r.ok) { setMsg(r.error || "Could not save"); await refresh(); return; }
      names.push(name);
    }
    await refresh();
    go({ v: "list" });
    setMsg(`Saved ${names.length} caption style${names.length > 1 ? "s" : ""}. Double-click one to rename it.`);
  };

  const step = async (label: string, cmd: string, args: unknown, done: (d: any) => string) => {
    if (busy) return;
    setMsg(""); setAsking(null); setBusy(label);
    const r = await call(cmd, args);
    setBusy("");
    setMsg(r.ok ? done(r.result) : r.error || "Something went wrong");
    return r;
  };
  const prepare = async (reuse: boolean, track: number | null) => {
    const r = await step(reuse ? "Checking the open copy…" : "Making a copy of your timeline for the captions…", reuse ? "reuse" : "prepare", { track }, () => "");
    if (r?.ok) setPrepared(r.result);
  };
  const refused = (d: any) => (d.style_not_applied?.length ? ` Could not set: ${d.style_not_applied.join(", ")}.` : "");
  const use = async (s: Style) => {
    if (asking === "restyle") {
      await step(`Restyling captions as "${s.name}"…`, "restyle", { style: s.id }, (d) =>
        `Restyled ${d.restyled} captions on V${d.track} as "${s.name}". Undo (↶) goes back.` + refused(d));
    } else {
      setAsking(null); setGen((g) => ({ reuse: !!g?.reuse, style: s }));
    }
  };
  const place = async () => {
    const g = gen!, s = g.style!;
    const r = await step(`Listening and placing "${s.name}" captions… (a few minutes)`, "place", { style: s.id, adjust: g.adjust ?? null, text: g.text }, (d) =>
      `Placed ${d.captions} captions on V${d.track} of "${d.timeline}" as "${s.name}".` +
      (d.shortened_to_5s ? ` ${d.shortened_to_5s} were cut to 5 s (Resolve's title length).` : "") + refused(d));
    if (r?.ok) { setPrepared(null); setGen(null); }
  };
  const startGen = (reuse: boolean) => { setMsg(""); setPrepared(null); setGen({ reuse }); setAsking("place"); };
  const rename = async (s: Style) => {                              // when the name box is left (Enter or clicking away)
    const name = renaming?.name.trim();
    setRenaming(null);
    if (keepOld.current || !name || name === s.name) return;
    const r = await call("save_style", { ...s, name });
    setMsg(r.ok ? "" : r.error || "Could not rename");
    refresh();
  };
  const remove = async (s: Style) => {
    if (deleting !== s.id) { setDeleting(s.id!); return; }
    const r = await call("delete_style", { id: s.id });
    setDeleting("");
    if (!r.ok) setMsg(r.error || "Could not delete");
    refresh();
  };

  if (view.v === "edit")
    return <CaptionEditor key={view.style.id ?? "new"} style={view.style} examples={view.examples} fonts={fonts} schema={schema} setSchema={setSchema}
      connected={connected} busy={busy} setBusy={setBusy} onBack={() => go({ v: "list" })}
      onSaved={async (s) => { await refresh(); if (s.id) setChosen(s.id); go({ v: "list" }); setMsg(`Saved "${s.name}".`); }} />;

  const foot = <>
    {busy && <div className="card"><Progress text={busy} /></div>}
    {msg && <div className="card cap-msg">{msg}</div>}
  </>;
  const back = <Btn className="btn ghost" onClick={() => go({ v: "list" })}>← Styles</Btn>;

  if (view.v === "new")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>New caption style</b></div>
        <button className="card cap-choice" onClick={scratch}><b>From scratch</b><small className="muted">Pick the font, size, position, color and effects yourself.</small></button>
        <button className="card cap-choice" onClick={() => go({ v: "video" })}><b>From video</b><small className="muted">Recreate the captions used in a finished video.</small></button>
        {foot}
      </div>
    );

  if (view.v === "video")
    return (
      <div className="body narrow">
        <div className="row cap-head">{back}<b>Captions from a video</b></div>
        <div className="drop cap-drop">Drop a video here<small>or</small>
          <Btn className="btn primary" disabled={!!busy} onClick={async () => { const p = await window.editai.pickVideos(); if (p.length) fromVideo(p); }}>Choose a file…</Btn>
          <small>The video stays on this PC. This takes about half a minute.</small>
        </div>
        {foot}
      </div>
    );

  if (view.v === "found") {
    const toggle = (i: number) => setPicked(picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i]);
    return (
      <div className="body cards">
        <div className="row cap-head">{back}<b>{view.styles.length} caption styles found</b></div>
        <small className="muted">Click the ones you want, or save them all. Top: your video. Bottom: the recreated style (closest installed font).</small>
        {view.styles.map((f, i) => (
          <button key={i} className={`card cap-found ${picked.includes(i) ? "on" : ""}`} onClick={() => toggle(i)}>
            <img className="cap-example" src={f.examples[0]} />
            <Mini look={f.look} schema={schema} />
            <small className="muted">{picked.includes(i) ? "✓ " : ""}{f.look.font} {f.look.style} · seen in {f.seen} frame{f.seen > 1 ? "s" : ""}</small>
          </button>
        ))}
        <div className="row cap-sticky">
          <Btn className="btn primary" disabled={!picked.length} onClick={() => saveFound(view.video, picked.map((i) => view.styles[i]))}>Save selected ({picked.length})</Btn>
          <Btn className="btn" onClick={() => saveFound(view.video, view.styles)}>Save all {view.styles.length}</Btn>
        </div>
        {foot}
      </div>
    );
  }

  if (gen?.style && !pick) {
    const cancel = <Btn className="btn ghost" disabled={!!busy} onClick={() => { setGen(null); setPrepared(null); }}>Cancel</Btn>;
    if (gen.adjust === undefined)
      return <div className="body"><CaptionAdjust key={gen.style.id} styleId={gen.style.id!} busy={!!busy} connected={connected} next="Next: which track"
        onBack={() => { setGen({ reuse: gen.reuse }); setAsking("place"); }} onNext={(adjust, text) => { setGen({ ...gen, adjust, text }); refresh(); }} /></div>;
    if (!prepared)
      return <div className="body"><TrackPick busy={!!busy} next={gen.reuse ? "Use the open copy" : "Generate Captions"}
        note={gen.reuse ? "Uses the captions copy that is open in Resolve." : undefined}
        onCancel={() => setGen({ ...gen, adjust: undefined })} onPick={(t) => prepare(gen.reuse, t)} />{foot}</div>;
    const audio = timeline?.name === prepared.timeline ? emptyAudio(timeline) : null;
    return (
      <div className="body wf-page cap-dest">
        <b>First select V{prepared.track} in Resolve</b>
        <div className="wf-text">"{prepared.timeline}" is now open in Resolve. Left of its tracks, click <b>V{prepared.track}</b> and {audio ? <b>A{audio}</b> : "a new, empty audio track"} so they turn orange, otherwise the captions can't be placed:</div>
        <Destination t={timeline?.name === prepared.timeline ? timeline : null} video={prepared.track} audio={audio} />
        {foot}
        <span className="spacer" />
        <div className="row wf-actions">{cancel}<span className="spacer" />
          <Btn className="btn primary wf-main cap-place" disabled={!!busy || !connected} onClick={place}>Place captions</Btn></div>
      </div>);
  }

  if (pick) {
    const on = styles?.find((s) => s.id === chosen) ?? styles?.[0];
    return (
      <div className="body pick">
        <div className="row cap-head"><b>Which caption style?</b>
          <Btn className="btn primary cap-plus" title="New caption style" onClick={() => go({ v: "new" })}>+ New style</Btn></div>
        {styles?.length === 0 && <div className="card muted">No caption styles yet. Make one below.</div>}
        {styles?.map((s) => (
          <button key={s.id} className={`wf-opt ${s === on ? "on" : ""}`} onClick={() => setChosen(s.id!)}>
            <Mini look={s.look} schema={schema} /><span>{s.name}</span></button>
        ))}
        <div className="head">New caption style</div>
        <button className="card cap-choice pick-scratch" onClick={scratch}><b>From scratch</b><small className="muted">Pick the font, size, position, color and effects yourself.</small></button>
        <button className="card cap-choice pick-video" onClick={() => go({ v: "video" })}><b>From video</b><small className="muted">Recreate the captions used in a finished video.</small></button>
        {msg && <div className="card cap-msg">{msg}</div>}
        <span className="spacer" />
        <Btn className="btn primary wf-main" disabled={!!busy || !connected || !on} onClick={() => on && pick(on)}>{on ? `Use "${on.name}"` : "Create captions"}</Btn>
      </div>
    );
  }

  return (
    <div className="body cards">
      <div className="row cap-head"><b>{asking ? "Which caption style?" : "Caption styles"}</b>
        {asking ? <Btn className="btn ghost" onClick={() => { setAsking(null); setGen(null); }}>Cancel</Btn>
          : <Btn className="btn primary cap-plus" title="New caption style" onClick={() => go({ v: "new" })}>+ New style</Btn>}
      </div>
      {styles?.length === 0 && <div className="card empty"><b>No caption styles yet</b>
        <small>A caption style is the look of your captions: font, size, place, color and effects. Make one yourself, or let VinciEdit copy the look of a finished video.</small>
        <Btn className="btn primary" onClick={() => go({ v: "new" })}>+ New caption style</Btn></div>}
      {styles?.map((s) => (
        <div key={s.id} className={`card cap-style ${asking ? "ask" : ""}`}>
          {asking ? <button className="cap-open" title="Use this style" onClick={() => use(s)}>
            <Mini look={s.look} schema={schema} />
            <span><b>{s.name}</b><small className="muted">{s.look.font} {s.look.style}</small></span>
          </button> : <div className="cap-open" title="Double-click to rename"
            onDoubleClick={() => { if (renaming?.id !== s.id) { keepOld.current = false; setRenaming({ id: s.id!, name: s.name }); } }}>
            <Mini look={s.look} schema={schema} />
            <span>{renaming?.id === s.id
              ? <input className="name" autoFocus value={renaming!.name} maxLength={60} onFocus={(e) => e.target.select()}
                  onChange={(e) => setRenaming({ id: s.id!, name: e.target.value })} onBlur={() => rename(s)}
                  onKeyDown={(e) => { if (e.key === "Escape") keepOld.current = true; if (e.key === "Enter" || e.key === "Escape") e.currentTarget.blur(); }} />
              : <b>{s.name}</b>}<small className="muted">{s.look.font} {s.look.style}</small></span>
          </div>}
          {!asking && <>
            <Btn className="btn tiny" onClick={() => go({ v: "edit", style: s })}>Edit</Btn>
            <Btn className={`btn tiny ${deleting === s.id ? "danger" : ""}`} onClick={() => remove(s)}>{deleting === s.id ? "Delete?" : "✕"}</Btn>
          </>}
        </div>
      ))}
      {!asking && (connected ? <>
        <div className="section-head"><b>Captions on the timeline</b></div>
        <div className="card tl-steps">
          <div className="tl-step"><i>1</i>
            <span><b>Generate captions</b><small>Pick a caption style, place and size it, choose the track. VinciEdit copies the open timeline and puts one editable Text+ caption per phrase on the copy. The original stays as it is.</small></span>
            <span className="tl-btns"><Btn className="btn ghost" disabled={!!busy || !styles?.length} title="Use a captions copy that is already open in Resolve" onClick={() => startGen(true)}>Use the open copy…</Btn>
              <Btn className="btn primary cap-gen" disabled={!!busy || !styles?.length} title={!styles?.length ? "Make a caption style first" : ""} onClick={() => startGen(false)}>Generate Captions…</Btn></span></div>
          <div className="tl-step other">
            <span><b>Restyle captions</b><small>Give the captions already on the open timeline another style.</small></span>
            <span className="tl-btns"><Btn className="btn" disabled={!!busy || !styles?.length} onClick={() => setAsking("restyle")}>Change the style of the captions…</Btn></span></div>
        </div>
      </> : <div className="card muted">Start VinciEdit_Connections in Resolve to place or restyle captions.</div>)}
      {foot}
    </div>
  );
}
