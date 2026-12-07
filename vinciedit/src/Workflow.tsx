import { useEffect, useRef, useState } from "react";
import Captions from "./Captions";
import ColorGrading from "./ColorGrading";
import Progress from "./Progress";
import BRoll from "./BRoll";
import TrackPick from "./TrackPick";
import CaptionAdjust, { Adjust, TextOpts } from "./CaptionAdjust";
import { summary } from "./Presets";
import { matchedStyle, missingText, Preset, presets, videoColor } from "./presetData";
import EndPreset, { Used } from "./EndPreset";
import { Btn } from "./ui";

import Destination, { Clip, Timeline } from "./Destination";
type Step = "style" | "choose" | "captions" | "place" | "broll" | "color" | "done";
type Flow = { step: Step; path?: "steps" | "preset"; preset?: Preset; used?: Used; answered?: boolean; timeline?: string; note?: string; warn?: boolean; stopped?: boolean; track?: number; audio?: number | null; caption_name?: string; cut_only?: boolean };
type Named = { id: string; name: string };

export const fileUrl = (p: string) =>
  "file:///" + p.replace(/\\/g, "/").split("/").map((part, i) => (i === 0 ? part : encodeURIComponent(part))).join("/");

// Small live picture of the tracks in Resolve.
export function Tracks({ t, picked }: { t: Timeline; picked: boolean }) {
  const from = t.start ?? 0, len = Math.max(1, (t.end ?? from + 1) - from);
  const want = (k: string) => t.tracks.filter((x) => x.type === k && (x.clips.length || x.index <= 2));
  const video = want("video").sort((a, b) => b.index - a.index).slice(-3), audio = want("audio").sort((a, b) => a.index - b.index).slice(0, 2);
  const lifted = t.tracks.filter((x) => x.index === 2).flatMap((x) => x.clips.map((c) => ({ ...c, type: x.type })));
  const bar = (c: Clip, cls: string, key: string) =>
    <i key={key} className={cls} style={{ left: `${((c.start - from) / len) * 100}%`, width: `calc(${((c.end - c.start) / len) * 100}% - 1px)` }} />;
  return (
    <div className="wf-tl">
      {[...video, ...audio].map((x) => (
        <div key={x.type + x.index} className="wf-tr">
          <span>{x.type === "video" ? "V" : "A"}{x.index}</span>
          <div className={`wf-lane ${x.type}`}>
            {!picked && x.index === 1 && lifted.filter((c) => c.type === x.type).map((c, i) => bar(c, "hole", `h${i}`))}
            {x.clips.map((c, i) => bar(c, c.name === "Text+" ? "cap" : x.index === 2 || picked ? "keep" : "", String(i)))}
          </div>
        </div>
      ))}
    </div>
  );
}

// What to click in Resolve: the track numbers left of the tracks (orange = selected).
// The video workflow menu: cut deadspace -> choose clips -> captions -> b-roll -> color. Two paths: step by step (each step
// chosen by hand) or with a preset (captions and color run by themselves; the user picks the clips, sets Resolve's caption
// destination and says yes/no to b-roll). It stays in place while hidden, so a running step keeps going on another screen.
export default function Workflow({ visible, cutOnly, onList, connected, paused, timeline, busy, setBusy, dropped, togglePause, openPresets }: {
  visible: boolean; cutOnly?: boolean; onList: (listing: boolean) => void;
  connected: boolean; paused: boolean; timeline: Timeline | null; busy: string; setBusy: (s: string) => void;
  dropped: { paths: string[] } | null; togglePause: () => void; openPresets: () => void;
}) {
  const [flow, setFlow] = useState<Flow | null>(null);
  const [running, setRunning] = useState("");
  const [err, setErr] = useState("");
  const [path, setPath] = useState<"steps" | "preset">("steps");   // start page: which way to edit
  const [list, setList] = useState<Preset[]>([]);
  const [names, setNames] = useState<{ caps: Named[]; cols: Named[] }>({ caps: [], cols: [] });
  const [chosenId, setChosenId] = useState("");               // preset chosen on the start page
  const [broll, setBroll] = useState(false);                  // preset path: the user said yes to b-roll
  const [endMsg, setEndMsg] = useState("");
  const tried = useRef("");                                   // the automatic preset step already started for this step + timeline
  const [sure, setSure] = useState(false);
  const [listing, setListing] = useState(true);             // false while a caption style is being made
  const [capStyle, setCapStyle] = useState("");             // caption style chosen; next: its place and size, then which track
  const [capAdj, setCapAdj] = useState<Adjust | null | undefined>(undefined);   // undefined = not set yet; null = as saved
  const [capText, setCapText] = useState<TextOpts | null>(null);    // lower case / punctuation / short forms
  const [pad, setPad] = useState("0.1");                    // seconds of each cut pause kept after a clip (data/cut.json)

  const wf = (cmd: string, args: unknown = {}) => window.editai.workflow(cmd, cutOnly ? { ...(args as object), flow: "cut" } : args);   // Cut a video keeps its own progress
  useEffect(() => { wf("get").then((r) => setFlow(r.ok ? r.result : { step: "style" })); }, []);
  useEffect(() => { wf("cut_settings").then((r) => r.ok && setPad(String(r.result.pad_s))); }, []);
  useEffect(() => {                                           // the presets may have changed on the Presets screen
    if (!visible) return;
    presets("list").then((r) => r.ok && setList(r.result));
    Promise.all([window.editai.captions("styles"), window.editai.color("styles")])
      .then(([c, k]) => setNames({ caps: c.ok ? c.result : [], cols: k.ok ? k.result : [] }));
  }, [visible, flow?.step]);

  const go = async (cmd: string, args: unknown = {}): Promise<Flow | null> => {
    setErr(""); setRunning(cmd); setBusy("Working…");
    const r = await wf(cmd, args);
    if (r.aborted) return null;                              // abort() takes it from here
    setBusy(""); setRunning("");
    if (r.ok) { setFlow(r.result); setCapStyle(""); setCapAdj(undefined); return r.result; }
    setErr(r.error || "Something went wrong");
    const s = await wf("get");           // a failed step can send us back one
    if (s.ok) setFlow(s.result);
    return null;
  };
  const abort = async () => {
    if (!sure) { setSure(true); setTimeout(() => setSure(false), 4000); return; }
    setSure(false); setErr(""); setRunning("abort"); setBusy("Stopping…");
    const r = await window.editai.abortWorkflow(cutOnly ? "cut" : undefined);
    setBusy(""); setRunning("");
    if (r.ok) { setFlow(r.result); setChosenId(""); setBroll(false); tried.current = ""; } else setErr(r.error || "Could not stop");
  };
  const join = () => go("join");
  const keepAll = () => go("keep_all");

  // Preset path: captions and color run by themselves, once per step and timeline (a failure waits for "Try again").
  const auto = async (f: Flow) => {
    const p = f.preset!;
    if (f.step === "captions") return go("skip");          // (a preset with a caption style asks for place and size first)
    if (f.step === "color") {
      const vc = videoColor(p);
      if (vc?.style) return go("color", { color_style: vc.style });
      if (!vc?.match) return go("skip");
      setErr(""); setRunning("color"); setBusy("Matching the color to your footage…");
      try { const id = await matchedStyle(p); setBusy(""); setRunning(""); return go("color", { color_style: id }); }
      catch (e) { setBusy(""); setRunning(""); setErr((e as Error).message); return null; }
    }
    return null;
  };
  const KEY = { captions: "captions", color: "color" } as Record<string, "captions" | "color">;
  const presetStep = flow?.path === "preset" && !!flow.preset && !!KEY[flow.step];
  const unsetStep = presetStep && flow!.preset![KEY[flow!.step]] === null;      // the preset leaves this step to the user
  const capPreset = presetStep && flow!.step === "captions" && typeof flow!.preset!.captions === "string" ? flow!.preset!.captions as string : "";
  const autoStep = presetStep && !unsetStep && !capPreset;
  useEffect(() => {
    if (!flow || !autoStep || !visible || !connected || busy || running) return;
    const key = `${flow.step}|${flow.timeline}`;
    if (tried.current === key) return;
    tried.current = key;
    auto(flow);
  }, [flow, visible, connected, busy, running]);
  useEffect(() => { if (flow?.step !== "broll") setBroll(false); }, [flow?.step]);

  useEffect(() => { if (visible) onList(listing); }, [visible, listing]);

  if (!flow) return <div className="body" hidden={!visible} />;
  const step = flow.step;
  const only = !!cutOnly;   // main menu > Cut a video: cut, choose, done
  const now = only ? (running === "start" || step === "style" ? 0 : step === "choose" ? 1 : 2)
    : running === "start" ? 1 : { style: 0, choose: 2, captions: 3, place: 3, broll: 4, color: 5, done: 6 }[step];
  const byPreset = flow.path === "preset" && !!flow.preset;
  const chosen = list.find((p) => p.id === chosenId) ?? list[0];
  const v2 = timeline?.tracks?.find((t) => t.type === "video" && t.index === 2)?.clips ?? [];
  const here = !flow.timeline || timeline?.name === flow.timeline;
  const off = !!busy || !connected;
  // the page's main button, in an action bar that stays in view at the bottom of the page
  const main = (label: string, onClick: () => void, disabled = false) =>
    <div className="row wf-actions"><Btn className="btn primary wf-main" disabled={off || disabled} onClick={onClick}>{label}</Btn></div>;
  const working = running && running !== "reset";
  const padS = Number(pad), padOk = pad.trim() !== "" && Number.isFinite(padS) && padS >= 0 && padS <= 5;
  const padding = (
    <label className="wf-pad">
      <span><b>Padding after each clip</b><small className="muted">Seconds of the pause kept after a clip. 0 = cut right where its sound ends. Clips always start right where their sound starts.</small></span>
      <span className="row"><input type="number" min={0} max={5} step={0.05} value={pad} onChange={(e) => setPad(e.target.value)} /> s</span>
    </label>);
  const title = { abort: "Stopping this edit", start: "Cutting the deadspace", join: "Joining your clips", keep_all: "Keeping all clips", captions: "Getting ready for captions",
    place: "Creating the captions", broll_done: "Going on to color", color: "Adding the color", skip: "Skipping this step", finish: "Stopping here" }[running] ?? "Working";

  const extra = <>
    {!connected && <div className="card muted">In Resolve: Workspace → Scripts → Utility → VinciEdit_Connections</div>}
    {err && <div className="card bad">{err}</div>}
  </>;

  return (
    <div className="wf" hidden={!visible}>
      {listing && (step !== "place" || working) && timeline?.tracks && !timeline.error && <Tracks t={timeline} picked={now >= 3} />}
      {listing && <div className="wf-steps">{(only ? ["Cut", "Choose"] : [byPreset ? "Preset" : "Start", "Cut", "Choose", "Captions", "B-roll", "Color"]).map((n, i) =>
        <span key={n} className={i < now ? "done" : i === now ? "now" : ""}>{i < now ? "✓ " : ""}{n}</span>)}</div>}

      {working ? (
        <div className="wf-page">
          <b>{title}</b>
          <Progress text={busy} />
          <span className="spacer" />
          {!["place", "captions", "skip_color", "abort"].includes(running) &&
            <div className="row wf-actions"><Btn className="btn wf-main" onClick={togglePause}>{paused ? "Continue" : "Pause"}</Btn></div>}
        </div>
      ) : step === "style" && only ? (
        <div className="wf-page">
          <b>Cut the deadspace</b>
          <div className="wf-text">{timeline?.name ? `Cuts the pauses out of "${timeline.name}" into a new timeline; the original stays as it is.` : "Open the timeline to cut in Resolve."}
            {" "}Then keep all the clips, or pick the ones you want.</div>
          {padding}
          {extra}<span className="spacer" />
          {main("Cut", () => go("start", { only_cut: true, pad_s: padS }), !timeline?.name || !padOk)}
        </div>
      ) : step === "style" ? (
        <div className="wf-page">
          <b>How do you want to edit?</b>
          {timeline?.name && <div className="wf-text">For the open timeline: {timeline.name}</div>}
          <div className="wf-styles">
            <button className={`wf-opt wf-path-steps ${path === "steps" ? "on" : ""}`} onClick={() => setPath("steps")}>
              <span>Step by step<small>Cut first, then choose the captions, b-roll and color yourself, one step at a time</small></span></button>
            <button className={`wf-opt wf-path-preset ${path === "preset" ? "on" : ""}`} onClick={() => setPath("preset")}>
              <span>With a preset<small>Padding, captions and color come from a preset. You choose the clips to keep, check the caption text and place, pick the caption track and whether to add b-roll</small></span></button>
          </div>
          {path === "steps" ? padding : <>
            <div className="head">Which preset?</div>
            <div className="wf-styles">{list.map((p) => (
              <button key={p.id} className={`wf-opt wf-preset ${p === chosen ? "on" : ""}`} onClick={() => setChosenId(p.id)}>
                <span>{p.name}<small>{summary(p, names.caps, names.cols)}</small>{missingText(p) && <small className="pr-missing">{missingText(p)}: asked during the edit</small>}</span></button>))}</div>
            {!list.length && <div className="card">No presets yet. <Btn className="btn tiny" onClick={openPresets}>Make one</Btn></div>}
          </>}
          {extra}<span className="spacer" />
          {path === "steps" ? main("Start", () => go("start", { pad_s: padS }), !padOk || !timeline?.name)
            : main(chosen ? `Start with "${chosen.name}"` : "Start", () => go("start", { preset: chosen!.id }), !chosen || !timeline?.name)}
        </div>
      ) : step === "choose" ? (
        <div className="wf-page">
          <b>{here && v2.length ? `${v2.length} clip${v2.length > 1 ? "s" : ""} picked` : "Choose your clips"}</b>
          <div className="wf-text">{here ? "The deadspace is cut out. Keep all the clips, or move the ones you want up to V2 (their sound down to A2) and join those." : `Open "${flow.timeline}" in Resolve.`}</div>
          {flow.note && <small className="muted">{flow.note}</small>}
          {extra}<span className="spacer" />
          <div className="row wf-actions">
            <Btn className="btn wf-main keep-all" disabled={off || !here} title="Use every clip of the cut timeline" onClick={keepAll}>Keep all clips</Btn>
            {main(v2.length ? `Join the ${v2.length} picked clip${v2.length > 1 ? "s" : ""}` : "Join the picked clips", join, !here || !v2.length)}</div>
        </div>
      ) : autoStep ? (
        <div className="wf-page">
          <b>{{ captions: "Captions", color: "Color" }[step as "color"]} from "{flow.preset!.name}"</b>
          <div className="wf-text">{flow.note}</div>
          {extra}<span className="spacer" />
          {main("Try again", () => { tried.current = ""; setErr(""); auto(flow); })}
        </div>
      ) : step === "captions" && capPreset && capAdj === undefined ? (
        <><CaptionAdjust key={capPreset} styleId={capPreset} busy={!!busy} connected={connected} title={`Captions from "${flow.preset!.name}"`}
          next="Next: which track" onNext={(a, t) => { setCapText(t); setCapAdj(a); }} />{extra}</>
      ) : step === "captions" && capPreset ? (     // the track is never part of a preset: the user picks it every time
        <><TrackPick busy={!!busy} next="Generate Captions" onCancel={() => setCapAdj(undefined)}
          onPick={(track) => go("captions", { caption_style: capPreset, track, adjust: capAdj, text: capText })} />{extra}</>
      ) : step === "captions" && capStyle && capAdj === undefined ? (
        <><CaptionAdjust key={capStyle} styleId={capStyle} busy={!!busy} connected={connected} next="Next: which track"
          onBack={() => setCapStyle("")} onNext={(a, t) => { setCapText(t); setCapAdj(a); }} />{extra}</>
      ) : step === "captions" && capStyle ? (
        <><TrackPick busy={!!busy} next="Generate Captions" onCancel={() => setCapAdj(undefined)} onPick={(track) => go("captions", { caption_style: capStyle, track, adjust: capAdj, text: capText })} />{extra}</>
      ) : step === "captions" ? (<>
        {listing && unsetStep && <div className="wf-notes"><div className="card muted wf-unset">"{flow.preset!.name}" has no captions set. Choose a caption style, or skip it.</div></div>}
        {listing && (flow.warn || err || !connected) && <div className="wf-notes">{flow.warn && <div className="card bad">{flow.note}</div>}{extra}</div>}
        <Captions visible={visible} connected={connected} busy={busy} setBusy={setBusy} dropped={dropped} onList={setListing}
          pick={(s) => setCapStyle(s.id!)} />
      </>) : step === "place" ? (
        <div className="wf-page">
          <b>First select V{flow.track} in Resolve</b>
          {extra}
          <div className="wf-text">Otherwise the captions can't be placed. Left of the tracks, click <b>V{flow.track}</b> and {flow.audio ? <b>A{flow.audio}</b> : "a new, empty audio track"} so they turn orange:</div>
          <Destination t={here ? timeline : null} video={flow.track ?? 3} audio={flow.audio} />
          <span className="spacer" />
          {main("Place captions", () => go("place"))}
        </div>
      ) : step === "broll" && byPreset && !broll ? (
        <div className="wf-page">
          <b>Add b-roll?</b>
          <div className="wf-text">{flow.note}. Motion graphics or pictures from the internet over your clips; the color comes after this.</div>
          {extra}<span className="spacer" />
          <div className="row wf-actions">
            <Btn className="btn wf-main wf-no-broll" disabled={off} onClick={() => go("skip")}>No b-roll</Btn>
            {main("Add b-roll", () => setBroll(true))}</div>
        </div>
      ) : step === "broll" ? (<>
        {listing && (err || !connected) && <div className="wf-notes">{extra}</div>}
        <BRoll key={flow.timeline} connected={connected} busy={busy} setBusy={setBusy} timeline={flow.timeline}
          onDone={(note) => go("broll_done", { note })} onSkip={() => go("skip")} />
      </>) : step === "color" ? (<>
        {listing && unsetStep && <div className="wf-notes"><div className="card muted wf-unset">"{flow.preset!.name}" has no color grading set. Choose a color style, or skip it.</div></div>}
        {listing && (err || !connected) && <div className="wf-notes">{extra}</div>}
        <ColorGrading visible={visible} connected={connected} busy={busy} setBusy={setBusy} dropped={dropped} onList={setListing}
          pick={(s, ids) => go("color", { color_style: s.id, ids })} />
      </>) : (
        <div className="wf-page">
          <b>{flow.stopped ? "Stopped here" : only ? "Your cut is ready" : "Your video is ready"}</b>
          <div className="wf-text">"{flow.timeline}" in Resolve. {flow.note}.</div>
          {!only && !flow.answered && !endMsg && flow.used && flow.path &&
            <EndPreset path={flow.path} preset={flow.preset} used={flow.used} list={list} caps={names.caps} cols={names.cols}
              onAnswered={async (m) => { setEndMsg(m); const r = await wf("answered"); if (r.ok) setFlow(r.result); presets("list").then((x) => x.ok && setList(x.result)); }} />}
          {endMsg && <div className="card ep-msg">{endMsg}</div>}
          <span className="spacer" />
          {main(only ? "Cut another video" : "New video", () => { setEndMsg(""); go("reset"); })}
        </div>
      )}
      {listing && step !== "done" && (!only || working || step !== "style") && running !== "abort" && <div className="row wf-skip wf-foot">
        {!working && !only && step !== "choose" && (!byPreset || unsetStep) && !(step === "style" && path === "preset") && <Btn className="btn wf-main" disabled={off} title={step === "style" ? "Make a copy to work on without cutting the deadspace" : "Leave this step out"}
          onClick={() => go("skip")}>{step === "style" ? "Skip cutting" : "Skip this step"}</Btn>}
        {!working && !only && step !== "style" && <Btn className="btn wf-main" disabled={!!busy} title="End the edit here, with what is done so far" onClick={() => go("finish")}>Stop here</Btn>}
        <span className="spacer" />
        {(working || step !== "style") &&
          <Btn className={`btn wf-stop ${sure ? "danger" : "ghost"}`} disabled={!!busy && !working} onClick={abort}>{sure ? "Really stop this edit?" : "Stop and start a new edit"}</Btn>}
      </div>}
    </div>
  );
}
