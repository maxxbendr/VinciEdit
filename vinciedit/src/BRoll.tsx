import { useState, type ReactNode } from "react";
import Pictures from "./Pictures";
import ClipPick from "./ClipPick";
import Progress from "./Progress";
import { fileUrl } from "./Workflow";
import { Btn } from "./ui";

type Made = { warning?: string; file: string; path: string; at_s: number; duration_s: number; title: string; reason: string; track: number | null; timeline: string };
type View = { v: "pick" } | { v: "how"; ids: string[] } | { v: "made"; ids: string[]; made: Made } | { v: "placed"; note: string };

import { clock } from "./Pictures";

// B-roll for the open timeline: pick the clips it may go over -> Claude finds the moment (or follows your description)
// and HyperFrames renders it -> look at it -> place it. In the Edit workflow, onDone/onSkip lead on to color.
type Props = { connected: boolean; busy: string; setBusy: (s: string) => void; timeline?: string; onHome?: () => void;
  onDone?: (note: string) => void; onSkip?: () => void; dropped?: { paths: string[] } | null; top?: ReactNode };

// B-roll has two parts: motion graphics the AI makes (HyperFrames) and pictures from the internet.
export default function BRoll(props: Props) {
  const [kind, setKind] = useState<"" | "motion" | "pictures">("");
  const [timelineName, setTimelineName] = useState("");
  const dropped = props.dropped;
  if (dropped?.paths.length && kind !== "pictures" && !props.onDone) setKind("pictures");        // a dropped video = pictures for it
  // on every page of either part: back to "What kind of b-roll?"
  const top = <div className="row br-top"><Btn className="btn tiny br-types" disabled={!!props.busy} onClick={() => setKind("")}>‹ B-roll types</Btn>
    <small className="muted">{kind === "motion" ? "Motion graphics" : "Pictures from the internet"}</small></div>;
  if (kind === "motion") return <Motion {...props} top={top} onHome={() => setKind("")} />;
  if (kind === "pictures") return <Pictures connected={props.connected} busy={props.busy} setBusy={props.setBusy} dropped={dropped} top={top}
    timeline={props.timeline ?? timelineName} onBack={() => setKind("")} onDone={props.onDone} />;
  const open = (k: "motion" | "pictures") => {
    setKind(k);
    if (k === "pictures") window.editai.bridge("GET", "/timeline").then((r: { data?: { name?: string } }) => setTimelineName(r?.data?.name ?? ""));
  };
  return (
    <div className="wf-page br br-kind">
      <b>What kind of b-roll?</b>
      <div className="wf-styles">
        <button className="wf-opt kind-motion" onClick={() => open("motion")}>
          <span>Motion graphics<small>The AI designs and animates a short clip for a moment in your video</small></span></button>
        <button className="wf-opt kind-pictures" onClick={() => open("pictures")}>
          <span>Pictures from the internet<small>The AI finds free pictures that fit what you say, about every 3–4 seconds, each with its spot</small></span></button>
      </div>
    </div>);
}

function Motion({ connected, busy, setBusy, onDone, onHome, timeline, top }: Props) {
  const [view, setView] = useState<View>({ v: "pick" });
  const [mode, setMode] = useState<"auto" | "describe">("auto");
  const [context, setContext] = useState("");
  const [err, setErr] = useState("");
  const [signin, setSignin] = useState(false);
  const flow = !!onDone;

  const fail = (e?: string) => {
    const m = e || "Something went wrong";
    setSignin(m.startsWith("SETUP:"));
    setErr(m.replace(/^SETUP:\s*/, ""));
  };
  const make = async (ids: string[]) => {
    setErr(""); setSignin(false); setBusy("Making the b-roll…");
    const r = await window.editai.broll("make", { ids, context: mode === "describe" ? context : "" });
    setBusy("");
    if (r.ok) setView({ v: "made", ids, made: r.result }); else fail(r.error);
  };
  const place = async (m: Made) => {
    setErr(""); setBusy("Placing the b-roll…");
    const r = await window.editai.broll("place", { file: m.file, at_s: m.at_s, timeline: timeline ?? m.timeline });
    setBusy("");
    if (!r.ok) return fail(r.error);
    const note = `b-roll "${m.title || "clip"}" on V${r.result.track} at ${clock(r.result.at_s)}`;
    if (flow) onDone!(note); else setView({ v: "placed", note });
  };

  const msg = err && <div className="card bad">{err}{signin && <> <Btn className="btn tiny" onClick={() => window.dispatchEvent(new Event("vinci:open-api"))}>Open API</Btn></>}</div>;
  const extra = null;                                        // in the Edit workflow its own Skip / Stop here row is below

  if (!connected) return <div className="wf-page br">{top}<b>B-roll</b><div className="card muted">Start VinciEdit_Connections in Resolve first.</div></div>;
  if (busy && view.v !== "placed") return <div className="wf-page br"><b>B-roll</b><div className="card"><Progress text={busy} /></div>
    <small className="muted">Claude reads what is said in your clips (never the footage) and writes the clip; HyperFrames draws it on this PC.</small></div>;

  if (view.v === "pick") return <div className="br br-pick">{top}
    <ClipPick title="Where may the b-roll go?" verb="Use" start="none" back="Back" busy={!!busy}
      hint="Click a track number for a whole track, or click single clips. The b-roll goes over a moment inside the blue clips."
      onCancel={() => onHome?.()} onPick={(ids) => { setErr(""); setView({ v: "how", ids }); }} />
    {msg}{extra}</div>;

  if (view.v === "how") return (
    <div className="wf-page br">{top}
      <b>What should the b-roll show?</b>
      <div className="wf-styles">
        <button className={`wf-opt ${mode === "auto" ? "on" : ""}`} onClick={() => setMode("auto")}>
          <span>Let the AI choose<small>It finds the most relevant moment in the {view.ids.length} clip{view.ids.length === 1 ? "" : "s"} and what to show</small></span></button>
        <button className={`wf-opt ${mode === "describe" ? "on" : ""}`} onClick={() => setMode("describe")}>
          <span>Describe it<small>Say what it should show and how it should look</small></span></button>
      </div>
      {mode === "describe" && <textarea className="br-ctx" rows={4} value={context} maxLength={1500} autoFocus
        placeholder='e.g. "a robot arm picking up a cube, dark blue, techy, numbers counting up"' onChange={(e) => setContext(e.target.value)} />}
      {msg}
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main" onClick={() => setView({ v: "pick" })}>Back</Btn>
        <Btn className="btn primary wf-main make-broll" disabled={mode === "describe" && !context.trim()} onClick={() => make(view.ids)}>Make b-roll</Btn>
      </div>
      {extra}
    </div>);

  if (view.v === "made") { const m = view.made; return (
    <div className="wf-page br">{top}
      <b>{m.title || "Your b-roll"}</b>
      <video className="br-video" key={m.path} src={fileUrl(m.path)} controls autoPlay loop muted playsInline />
      <div className="wf-text">{m.reason}</div>
      {m.warning && <small className="muted">HyperFrames noted style issues in this one; if it looks wrong, press Make another.</small>}
      <small className="muted">{m.duration_s.toFixed(1)} s at {clock(m.at_s)} on {m.track ? `V${m.track}` : "a new video track on top"}, picture only. Your clips, captions and sound don't move.</small>
      {msg}
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main" onClick={() => setView({ v: "how", ids: view.ids })}>Make another</Btn>
        <Btn className="btn primary wf-main place-broll" onClick={() => place(m)}>Place it</Btn>
      </div>
      {extra}
    </div>); }

  return (
    <div className="wf-page br">{top}
      <b>B-roll added</b>
      <div className="card">Added the {view.note}. Undo takes it back.</div>
      <span className="spacer" />
      <Btn className="btn primary wf-main" onClick={() => { setErr(""); setView({ v: "pick" }); }}>Make another b-roll</Btn>
    </div>);
}
