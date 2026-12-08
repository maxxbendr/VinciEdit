import { useCallback, useEffect, useRef, useState } from "react";
import "./App.css";
import Captions from "./Captions";
import ColorGrading from "./ColorGrading";
import Workflow, { Tracks } from "./Workflow";
import BRoll from "./BRoll";
import Music from "./Music";
import Presets from "./Presets";
import Progress, { progressMessage, progressReset } from "./Progress";
import ApiSettings, { AiStatus } from "./ApiSettings";
import { Btn, IconBtn, Logo, Svg } from "./ui";
import Guard from "./Guard";
import { StatusDot } from "@astryxdesign/core/StatusDot";
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from "@astryxdesign/core/SideNav";

declare global {
  interface Window {
    editai: {
      scale(value?: number): Promise<number>;
      onProgress(cb: (msg: string) => void): () => void;
      pathFor(f: File): string;
      pickVideos(): Promise<string[]>;
      tighten(): Promise<{ ok: boolean; result?: any; error?: string }>;
      markPauses(): Promise<{ ok: boolean; result?: any; error?: string }>;
      captions(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      color(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      broll(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      pictures(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      music(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string; aborted?: boolean }>;
      openMusic(url: string): Promise<string>;
      stopMusic(): Promise<void>;
      pickMusicFolder(): Promise<{ ok: boolean; result?: any; error?: string; canceled?: boolean }>;
      showSong(path: string): Promise<{ ok: boolean; result?: any; error?: string }>;
      presets(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      openPictures(): Promise<string>;
      copy(text: string): Promise<void>;
      brain(cmd: "ask" | "run", args: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      ai(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string }>;
      aiKeysPage(provider: string): Promise<void>;
      workflow(cmd: string, args?: unknown): Promise<{ ok: boolean; result?: any; error?: string; aborted?: boolean }>;
      abortWorkflow(flow?: "cut"): Promise<{ ok: boolean; result?: any; error?: string }>;
      bridge(method: "GET" | "POST", route: string, body?: unknown): Promise<{ status?: number; data?: any; error?: string }>;
    };
  }
}

const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;

type Clip = { name: string; start: number; end: number; duration: number };
type Track = { type: string; index: number; name: string; clips: Clip[] };
type Timeline = { name: string; fps: string; start?: number; end?: number; tracks: Track[]; error?: string };
type LogEntry = { t: string; op: string; ok: boolean; error?: string };
type Button = { label: string; say?: string; run?: unknown; api?: string };
type Msg = { who: "user" | "ai"; text: string; did?: string[]; stopped?: string | null; undo?: boolean; buttons?: Button[] };
type Task = { id: number; checkpoint: string; failed: boolean } | null;
// All bridge traffic goes through Electron's main process, which holds the secret token.
async function call(method: "GET" | "POST", route: string, body?: unknown) {
  const r = await window.editai.bridge(method, route, body);
  if (r.error || (r.status ?? 500) >= 500) throw new Error(r.error || r.data?.error || "bridge error");
  return r.data;
}
const post = (route: string, body: unknown) => call("POST", route, body);

const LABELS: Record<string, string> = {
  begin_task: "Checkpoint saved", end_task: "Task finished", restore: "Restored checkpoint",
  disable_clip: "Toggled clip", delete_clip: "Deleted clip", add_marker: "Added marker",
  add_track: "Added track", trim_clip: "Trimmed clip", move_clip: "Moved clip",
};

type Tab = "activity" | "workflow" | "cut" | "presets" | "captions" | "color" | "broll" | "music" | "api";
const NAV: [Tab, string, string][] = [
  ["activity", "Home", "M3 9.5 10 3.5l7 6V17h-4.5v-4.5h-5V17H3z"],
  ["workflow", "Edit a video", "M6.5 7.5a2 2 0 1 0-.1 0M6.5 16.500a2 2 0 1 0-.1 0M8 6.700 17 14.500M8 13.300 17 5.500"],
  ["cut", "Cut a video", "M3 6.500h5.500v7H3zM11.500 6.500H17v7h-5.500zM10 3v2M10 7.500v2M10 12v2M10 16.500v1"],
  ["presets", "Presets", "M3 4.500h14v11H3zM6.500 4.500v11M13.500 4.500v11M3 10h3.500M13.500 10H17"],
  ["captions", "Captions", "M3 4.500h14v11H3zM5.500 12.500h5M12.500 12.500h2"],
  ["color", "Color grading", "M10 3a7 7 0 1 0 0 14V3zM10 6.500h4.500M10 10h6.500M10 13.500h4.500"],
  ["broll", "B-roll", "M2.500 5h11v10h-11zM13.500 8.500 17.500 6v8l-4-2.500M5 12.500l2.500-3 2 2 1.500-1.500"],
  ["music", "Music", "M8 14.500V4.500l8.500-1.500v10M8 14.500a2 2 0 1 1-.1 0M16.500 13a2 2 0 1 1-.1 0"],
  ["api", "API", "M7.500 12.500a3.500 3.500 0 1 1 2.800-1.400L17 17.500M13.500 14l1.500-1.500M15.500 16l1.500-1.500"],
];

const STARTS: Partial<Record<Tab, string>> = { api: "Which AI VinciEdit uses: your own OpenAI, Anthropic or Gemini API key, and the model", workflow: "From raw footage to a finished video, step by step or with a preset", cut: "Only cut out the pauses, nothing else", presets: "Saved settings for a whole edit, or worked out from a finished video",
  captions: "Design caption styles and put captions on your timeline", color: "Make color styles and color your clips", broll: "Motion graphics or pictures that fit what you say", music: "Songs that fit your video's mood, from your folder or the charts" };
// The sidebar's groups (Home stands alone at the top).
const GROUPS: [string, Tab[]][] = [["Make a video", ["workflow", "cut"]], ["Styles", ["presets", "captions", "color"]], ["Add to a video", ["broll", "music"]]];
const NAME = Object.fromEntries(NAV.map(([t, n]) => [t, n])) as Record<Tab, string>;
const ICON = Object.fromEntries(NAV.map(([t, , d]) => [t, <Svg d={d} />])) as Record<Tab, React.ReactNode>;
// Below this width the sidebar shows icons only.
function useNarrow(px = 860) {
  const q = `(max-width: ${px}px)`;
  const [n, setN] = useState(() => window.matchMedia(q).matches);
  useEffect(() => { const m = window.matchMedia(q); const f = () => setN(m.matches); m.addEventListener("change", f); return () => m.removeEventListener("change", f); }, [q]);
  return n;
}

export default function App() {
  const [connected, setConnected] = useState(false);
  const [project, setProject] = useState<string | null>(null);
  const [task, setTask] = useState<Task>(null);
  const [paused, setPaused] = useState<string | null>(null);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [log, setLog] = useState<LogEntry[]>([]);
  const [subs, setSubs] = useState<Partial<Record<Tab, boolean>>>({});  // screens now showing a page with its own back arrow
  const [seen, setSeen] = useState<Partial<Record<Tab, boolean>>>({});   // opened before: stays in place while hidden
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);        // the API page; null = still loading
  useEffect(() => { window.editai.ai("status").then((r) => r.ok && setAiStatus(r.result)); }, []);
  useEffect(() => {                                                       // "Open API" buttons on other screens
    const open = () => setTab("api");
    window.addEventListener("vinci:open-api", open);
    return () => window.removeEventListener("vinci:open-api", open);
  }, []);
  const [chat, setChat] = useState<Msg[]>([]);
  const chatEnd = useRef<HTMLDivElement>(null);
  const [tab, setTab] = useState<Tab>("activity");               // opens on the main menu
  const sub = !!subs[tab];
  const listing = useCallback((t: Tab) => (l: boolean) => setSubs((s) => (!!s[t] === !l ? s : { ...s, [t]: !l })), []);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const [scale, setScale] = useState(1);
  const [capDrop, setCapDrop] = useState<{ paths: string[] } | null>(null);
  const [presetDrop, setPresetDrop] = useState<{ paths: string[] } | null>(null);   // a finished video dropped outside the other tabs
  const narrow = useNarrow();

  // --- zoom: − / + at the top right, or Ctrl + − / = / 0 ---
  const zoom = useCallback(async (v: number) => setScale(await window.editai.scale(v)), []);
  useEffect(() => {                                       // dragging a side changes the scale in main: follow it
    const sync = () => window.editai.scale().then(setScale);
    sync();
    window.addEventListener("resize", sync);
    return () => window.removeEventListener("resize", sync);
  }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (!e.ctrlKey) return;
      if (e.key === "=" || e.key === "+") { e.preventDefault(); zoom(scale + 0.1); }
      else if (e.key === "-") { e.preventDefault(); zoom(scale - 0.1); }
      else if (e.key === "0") { e.preventDefault(); zoom(1.25); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [scale, zoom]);

  // --- Resolve bridge polling ---
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const s = await call("GET", "/status");
        if (!alive) return;
        setConnected(true); setProject(s.project); setTask(s.task ?? null); setPaused(s.paused ?? null);
        const [t, l] = await Promise.all(["/timeline", "/log"].map((p) => call("GET", p)));
        if (alive) { setTimeline(t); setLog(Array.isArray(l) ? l : []); }
      } catch { if (alive) { setConnected(false); setProject(null); setTimeline(null); } }
    };
    tick();
    const id = setInterval(tick, 3000);
    return () => { alive = false; clearInterval(id); };
  }, []);

  useEffect(() => window.editai.onProgress((m) => { const t = progressMessage(m); if (t) setBusy((b) => (b ? t : b)); }), []);
  useEffect(() => { if (!busy) progressReset(); }, [busy]);
  // which screen started the running job: its sidebar entry gets a pulsing dot while you look at another screen
  const [busyTab, setBusyTab] = useState<Tab | "">("");
  useEffect(() => setBusyTab((b) => (busy ? b || tab : "")), [busy]);
  const working = (t: Tab) => (busyTab === t && tab !== t ? <StatusDot variant="accent" isPulsing label="Working" /> : undefined);
  useEffect(() => { setCapDrop(null); setSeen((s) => ({ ...s, [tab]: true })); }, [tab]);

  const findPauses = async () => {
    if (busy) return;
    setNote(""); setBusy("Listening…");
    const r = await window.editai.markPauses();
    setBusy("");
    if (!r.ok) { setNote(r.error || "Something went wrong"); return; }
    const d = r.result;
    setNote(!d.pauses.length ? "No pauses of 0.6s or longer on audio track 1."
      : `${d.stopped ? "Stopped early: " + d.stopped + ". " : ""}Marked ${d.marked} of ${d.pauses.length} pause(s) in yellow` +
        `: ${d.pauses.map((p: any) => `${p.at_s}s (${p.seconds}s)`).join(", ")}`);
  };

  const tighten = async () => {
    if (busy) return;
    setNote(""); setBusy("Building a tighter copy…");
    const r = await window.editai.tighten();
    setBusy("");
    if (!r.ok) { setNote(r.error || "Something went wrong"); return; }
    const d = r.result;
    setNote(`Built "${d.new_timeline}": ${d.before_s}s → ${d.after_s}s. "${d.timeline}" is unchanged. Check clip volume.`);
  };

  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => { if (chat.length) chatEnd.current?.scrollIntoView({ block: "nearest" }); }, [chat, busy]);

  // --- drag & drop (anywhere in the window) ---
  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault(); dragDepth.current = 0; setDragging(false);
    const files = Array.from(e.dataTransfer.files);
    const paths = files.map((f) => window.editai.pathFor(f)).filter(Boolean);
    const videos = paths.filter((p) => VIDEO.test(p));
    if ((tab === "captions" || tab === "color" || tab === "broll" || tab === "music" || document.querySelector(".wf:not([hidden]) .cap-head"))) { setCapDrop({ paths }); return; }      // recreate captions from this video
    if (!videos.length) return;                              // anywhere else: a finished video makes a new preset
    setTab("presets"); setPresetDrop({ paths: videos });
  };
  const dnd = {
    onDragEnter: (e: React.DragEvent) => { e.preventDefault(); dragDepth.current++; setDragging(true); },
    onDragOver: (e: React.DragEvent) => e.preventDefault(),
    onDragLeave: () => { if (--dragDepth.current <= 0) { dragDepth.current = 0; setDragging(false); } },
    onDrop,
  };

  // --- prompts & undo ---
  const say = (m: Msg) => setChat((c) => [...c, m].slice(-40));
  const brain = async (cmd: "ask" | "run", args: unknown, first: string) => {
    setChat((c) => c.map((m) => ({ ...m, buttons: undefined })));          // an older question can't be answered any more
    setBusy(first);
    const r = await window.editai.brain(cmd, args);
    setBusy("");
    return r;
  };
  const show = (r: { ok: boolean; result?: any; error?: string }, prompt?: string) => {
    if (!r.ok) { say({ who: "ai", text: "", stopped: r.error || "Something went wrong" }); return; }
    const d = r.result;
    if (d.setup) {
      say({ who: "ai", text: "Add your OpenAI, Anthropic or Gemini API key first, then send this again. I send the AI your prompts and the names " +
        "and timings of your timeline, clips and styles, never your footage or sound.", buttons: [{ label: "Open API", api: prompt }] });
      return;
    }
    say({ who: "ai", text: [d.reply, d.ask].filter(Boolean).join("\n"), did: d.did, stopped: d.stopped, undo: d.undo, buttons: d.buttons });
  };
  const askBrain = async (t: string) => {
    const history = chat.map((m) => ({ who: m.who, text: [m.text, ...(m.did ?? []), m.stopped && `Stopped: ${m.stopped}`].filter(Boolean).join(" | ") }));
    show(await brain("ask", { prompt: t, styles: [], history: history.slice(-12) }, "Thinking…"), t);
  };
  const send = async () => {
    const t = text.trim();
    if (!t || busy) return;
    setTab("activity");
    setText(""); setNote(connected ? "" : "Resolve isn't connected: I can answer and suggest, but edits need VinciEdit_Connections running in Resolve.");
    say({ who: "user", text: t });
    await askBrain(t);
  };
  const press = async (b: Button) => {
    if (busy) return;
    if (b.api !== undefined) { setTab("api"); if (b.api) setText(b.api); return; }
    say({ who: "user", text: b.say ?? b.label });
    if (b.say) await askBrain(b.say);
    else if (b.run) show(await brain("run", b.run, "Working…"));
    else say({ who: "ai", text: "OK, I left it as it is." });
  };
  const undo = async () => {
    const r = await post("/op", { op: "restore", args: {} }).catch(() => null);
    setNote(r?.ok ? `Opened restored copy: ${r.result.restored_as}` : `Undo failed: ${r?.error ?? "no bridge"}`);
    setTab("activity");
  };

  const togglePause = async () => {
    const r = await post("/op", { op: paused ? "resume" : "pause", args: {} }).catch(() => null);
    if (r?.ok) setPaused(r.result.paused);
    setNote(!r?.ok ? "Could not reach the bridge." : r.result.paused
      ? "Paused. No new edits will start." : "Resumed.");
  };

  const state = !connected ? "Resolve not connected" : paused ? "Paused" : task ? (task.failed ? "Task failed" : "Editing") : "Ready";
  const full = tab !== "activity";                            // the prompt box is on the main menu only
  const clipCount = timeline?.tracks?.reduce((n, t) => n + t.clips.length, 0) ?? 0;

  const zoomer = (
    <span className="zoom" title="Size (Ctrl + − / = / 0)">
      <button onClick={() => zoom(scale - 0.1)} disabled={scale <= 0.6}>−</button>
      <button className="pct" onClick={() => zoom(1.25)}>{Math.round(scale * 100)}%</button>
      <button onClick={() => zoom(scale + 0.1)} disabled={scale >= 2.5}>+</button>
    </span>);

  // First start: VinciEdit needs the user's own OpenAI, Anthropic or Gemini key before anything else.
  if (aiStatus && !aiStatus.configured && !aiStatus.fake)
    return (
      <div className="shell win setup-shell">
        <div className="setup-main"><div className="setup-logo"><Logo /><b>VinciEdit</b></div>
          <Guard name="API" show={tab === "api"}><ApiSettings status={aiStatus} onChange={setAiStatus} setup /></Guard></div>
      </div>);

  return (
    <>
    <div className={`shell win ${dragging ? "dragging" : ""}`} {...dnd}>
      <div className="bar">
        <span className="status-pill" title={connected ? `Connected to Resolve${project ? `, project "${project}"` : ""}` : "Start VinciEdit_Connections in Resolve: Workspace → Scripts → Utility"}>
          <StatusDot label={state} variant={!connected ? "error" : paused || (task && !task.failed) ? "warning" : "success"} />
          <span className="status">{state}</span>{connected && project && <span className="project" title="Resolve project">{project}</span>}</span>
        {connected && timeline?.name && !timeline.error && <span className="tl-name" title="The timeline open in Resolve">Timeline: <b>{timeline.name}</b></span>}
        <span className="spacer" />
        <IconBtn i={paused ? "play" : "pause"} className="icon nodrag" title={paused ? `Resume (${paused})` : "Pause: no new edits start until you resume"}
          onClick={togglePause} disabled={!connected} />
        <IconBtn i="undo" className="icon nodrag" title="Undo: open the last checkpoint as a new timeline" onClick={undo} disabled={!connected} />
        <span className="bar-sep" />
        {zoomer}
      </div>

      <SideNav className={narrow ? "side collapsed" : "side"} collapsible={{ isCollapsed: narrow, hasButton: false }}
        header={<SideNavHeading heading="VinciEdit" subheading="for DaVinci Resolve" icon={<Logo />} />}
        footer={<SideNavSection title="Settings" isHeaderHidden>
          <SideNavItem label="API" icon={ICON.api} isSelected={tab === "api"} onClick={() => setTab("api")}
            endContent={aiStatus && !aiStatus.configured ? <StatusDot variant="warning" label="No API key" /> : undefined} />
        </SideNavSection>}>
        <SideNavSection title="Start" isHeaderHidden>
          <SideNavItem label="Home" icon={ICON.activity} isSelected={tab === "activity"} onClick={() => setTab("activity")} endContent={working("activity")} />
        </SideNavSection>
        {GROUPS.map(([title, tabs]) => <SideNavSection key={title} title={title}>
          {tabs.map((t) => <SideNavItem key={t} label={NAME[t]} icon={ICON[t]} isSelected={tab === t} onClick={() => setTab(t)} endContent={working(t)} />)}
        </SideNavSection>)}
      </SideNav>
      <div className={`main ${tab}`}>

      {tab !== "activity" && !sub && (
        <div className="tabs nodrag">
          <div className="page-title"><b>{NAME[tab]}</b><small>{STARTS[tab]}</small></div>
        </div>
      )}

      {tab === "activity" && (
        <div className="body home">
          <div className="home-tools">
          <div className="head">Open timeline</div>
          {!connected ? <div className="card muted">Resolve isn't connected. In Resolve choose <b>Workspace → Scripts → Utility → VinciEdit_Connections</b>.</div>
            : timeline && !timeline.error ? <div className="tl-card">
              {timeline.tracks && <Tracks t={timeline} picked={false} />}
              <div className="tl-meta"><b>{timeline.name}</b><small>{timeline.fps} fps · {timeline.tracks.length} tracks · {clipCount} clips</small></div>
            </div> : <div className="card muted">No timeline is open in Resolve.</div>}
          {connected && <>
            <div className="head">Quick tools</div>
            <button className="wf-opt tool" disabled={!!busy} onClick={findPauses}>
              <span>Find pauses<small>Puts a yellow marker on every pause. Nothing is cut.</small></span></button>
            <button className="wf-opt tool" disabled={!!busy} onClick={tighten}>
              <span>Cut pauses into a new timeline<small>The original timeline stays as it is.</small></span></button>
          </>}
          {note && <div className="card">{note}</div>}
          {log.length > 0 && <div className="head">Recent actions</div>}
          {[...log].reverse().slice(0, 8).map((e, i) => (
            <div key={i} className={`track ${e.ok ? "" : "bad"}`}>
              <span>{e.ok ? "✓" : "✗"} {LABELS[e.op] ?? e.op}{!e.ok && e.error ? ` — ${e.error}` : ""}</span><small>{e.t.slice(11, 16)}</small>
            </div>
          ))}
          </div>
          <div className="home-chat">
          {!chat.length && !busy && <div className="hello"><Logo /><b>What do you want to edit?</b>
            <span>Describe it below, or start here:</span>
            <div className="starts">{NAV.slice(1).map(([t, name, d]) =>
              <button key={t} className="wf-opt" onClick={() => setTab(t)}><Svg d={d} /><span><b>{name}</b><small>{STARTS[t]}</small></span></button>)}</div></div>}
          {chat.map((m, i) => (
            <div key={i} className={`msg ${m.who}`}>
              {m.text && <div className="say">{m.text}</div>}
              {m.did?.map((d, n) => <div key={n} className="did">✓ {d}</div>)}
              {m.stopped && <div className="stop">✗ {m.stopped}</div>}
              {m.undo && i === chat.length - 1 && <Btn className="btn tiny" disabled={!!busy} onClick={undo}>↶ Undo</Btn>}
              {m.buttons && m.buttons.length > 0 && (
                <div className="asks">{m.buttons.map((b, n) => (
                  <Btn key={n} className={`btn tiny ${n === 0 ? "primary" : ""}`} disabled={!!busy} onClick={() => press(b)}>{b.label}</Btn>
                ))}</div>
              )}
            </div>
          ))}
          {busy && (
            <div className="card"><Progress text={busy} />
            </div>
          )}
          <div ref={chatEnd} />
          </div>
        </div>
      )}

      {(seen.workflow || tab === "workflow") && <Guard name="Edit a video" show={tab === "workflow"}><Workflow visible={tab === "workflow"} onList={listing("workflow")} connected={connected} paused={!!paused} timeline={timeline} busy={busy} setBusy={setBusy}
        dropped={tab === "workflow" ? capDrop : null} togglePause={togglePause} openPresets={() => setTab("presets")} /></Guard>}

      {(seen.cut || tab === "cut") && <Guard name="Cut a video" show={tab === "cut"}><Workflow visible={tab === "cut"} cutOnly onList={listing("cut")} connected={connected} paused={!!paused} timeline={timeline} busy={busy} setBusy={setBusy}
        dropped={null} togglePause={togglePause} openPresets={() => setTab("presets")} /></Guard>}

      {(seen.presets || tab === "presets") && <div className="page" hidden={tab !== "presets"}>
        <Guard name="Presets" show={tab === "presets"}><Presets visible={tab === "presets"} busy={busy} setBusy={setBusy} dropped={presetDrop} onList={listing("presets")} /></Guard></div>}

      {(seen.captions || tab === "captions") && <div className="page" hidden={tab !== "captions"}>
        <Guard name="Captions" show={tab === "captions"}><Captions visible={tab === "captions"} connected={connected} busy={busy} setBusy={setBusy} dropped={tab === "captions" ? capDrop : null} onList={listing("captions")} timeline={timeline} /></Guard></div>}

      {(seen.color || tab === "color") && <div className="page" hidden={tab !== "color"}>
        <Guard name="Color grading" show={tab === "color"}><ColorGrading visible={tab === "color"} connected={connected} busy={busy} setBusy={setBusy} dropped={tab === "color" ? capDrop : null} onList={listing("color")} /></Guard></div>}

      {(seen.broll || tab === "broll") && <div className="page" hidden={tab !== "broll"}>
        <Guard name="B-roll" show={tab === "broll"}><BRoll connected={connected} busy={busy} setBusy={setBusy} onHome={() => setTab("activity")} dropped={tab === "broll" ? capDrop : null} /></Guard></div>}

      {tab === "api" && <div className="page api-page"><Guard name="API" show={tab === "api"}><ApiSettings status={aiStatus} onChange={setAiStatus} /></Guard></div>}
      {(seen.music || tab === "music") && <div className="page" hidden={tab !== "music"}>
        <Guard name="Music" show={tab === "music"}><Music visible={tab === "music"} connected={connected} busy={busy} setBusy={setBusy} onHome={() => setTab("activity")} dropped={tab === "music" ? capDrop : null} /></Guard></div>}

      {!full && <div className="prompt nodrag">
        <input ref={inputRef} value={text} placeholder="Ask anything about your video, or describe an edit…"
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()} />
        <IconBtn i="send" className="send primary" title="Send" disabled={!!busy || !text.trim()} onClick={send} />
      </div>}
      </div>
    </div>
    </>
  );
}
