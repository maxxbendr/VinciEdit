import { useEffect, useState, type ReactNode } from "react";
import Progress from "./Progress";
import { fileUrl } from "./Workflow";
import { Btn } from "./ui";

type Pick = { title: string; src: string; license: string; author: string; page: string; w: number; h: number; thumb: string; needs_credit: boolean };
type Item = { id: string; at_s: number; end_s: number; concept: string; words: string; picks: Pick[]; reason: string; done?: Record<string, unknown> };
type Run = { run: string; source: "timeline" | "video"; timeline?: string; video?: string; duration: number; items: Item[] };

export const clock = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;

// Pictures from the internet: the AI reads the whole open timeline (or a video file), plans a picture about every 3-4 s,
// searches free-licence sites and picks by looking. Every suggestion shows where it goes; Add lays it over the timeline.
export default function Pictures({ connected, busy, setBusy, dropped, timeline, onBack, onDone, top }: {
  connected: boolean; busy: string; setBusy: (s: string) => void; dropped?: { paths: string[] } | null; timeline?: string;
  onBack: () => void; onDone?: (note: string) => void; top?: ReactNode;
}) {
  const [run, setRun] = useState<Run | null>(null);
  const [alt, setAlt] = useState<Record<string, number>>({});          // which candidate is showing per moment
  const [state, setState] = useState<Record<string, string>>({});     // "adding" | "added on V3" | "saved" | error text
  const [err, setErr] = useState("");
  const [signin, setSignin] = useState(false);
  const [credits, setCredits] = useState<string[]>([]);
  const flow = !!onDone;

  const fail = (e?: string) => { const m = e || "Something went wrong"; setSignin(m.startsWith("SETUP:")); setErr(m.replace(/^SETUP:\s*/, "")); };
  const scan = async (args: { source: "timeline" } | { source: "video"; path: string }) => {
    setErr(""); setSignin(false); setState({}); setAlt({}); setCredits([]);
    setBusy(args.source === "video" ? "Finding pictures for your video…" : "Finding pictures for your timeline…");
    const r = await window.editai.pictures("scan", args);
    setBusy("");
    if (r.ok) setRun(r.result); else fail(r.error);
  };
  const video = async (paths?: string[]) => {
    const p = (paths ?? await window.editai.pickVideos()).find((x) => VIDEO.test(x));
    if (p) scan({ source: "video", path: p }); else if (paths) setErr("That isn't a video file.");
  };
  useEffect(() => { if (dropped?.paths.length && !busy && !flow) video(dropped.paths); }, [dropped]);

  const act = async (cmd: "place" | "save", m: Item) => {
    const k = alt[m.id] ?? 0;
    setState((s) => ({ ...s, [m.id]: cmd === "place" ? "adding" : "saving" })); setBusy(cmd === "place" ? `Adding the picture at ${clock(m.at_s)}…` : "Saving the picture…");
    const r = await window.editai.pictures(cmd, { run: run!.run, item: m.id, pick: k });
    setBusy("");
    setState((s) => ({ ...s, [m.id]: r.ok ? (cmd === "place" ? `Added on V${r.result.track}` : "Saved") : `! ${r.error}` }));
    if (r.ok) { const c = await window.editai.pictures("credits", { run: run!.run }); if (c.ok) setCredits(c.result.credits); }
  };
  const added = Object.values(state).filter((s) => s.startsWith("Added")).length;
  const msg = err && <div className="card bad">{err}{signin && <> <Btn className="btn tiny" onClick={() => window.dispatchEvent(new Event("vinci:open-api"))}>Open API</Btn></>}</div>;

  if (busy && !run) return <div className="wf-page br pic">{top}<b>Pictures</b><div className="card"><Progress text={busy} /></div>
    <small className="muted">Claude reads what is said (never the footage) and looks at small previews of the pictures it finds on Wikimedia Commons and Openverse.</small></div>;

  if (!run) return (
    <div className="wf-page br pic">{top}
      <b>Pictures from the internet</b>
      <div className="wf-text">The AI listens to everything that is said, finds free pictures that fit, and suggests where each one goes, about every 3–4 seconds.</div>
      <div className="wf-styles">
        <button className="wf-opt pic-timeline" disabled={!connected} onClick={() => scan({ source: "timeline" })}>
          <span>Read my whole timeline<small>{connected ? `The open timeline${timeline ? ` "${timeline}"` : ""} — add the pictures you like right onto it` : "Start VinciEdit_Connections in Resolve first"}</small></span></button>
        {!flow && <button className="wf-opt pic-video" onClick={() => video()}>
          <span>Use a video file…<small>Or drop a video here. You get the pictures and where they'd go, to save and use anywhere</small></span></button>}
      </div>
      {msg}
      <span className="spacer" />
      <div className="row"><Btn className="btn wf-main" onClick={onBack}>Back</Btn></div>
    </div>);

  const usable = run.items.filter((m) => m.picks.length).length;
  return (
    <div className="wf-page br pic">{top}
      <b>{usable} picture{usable === 1 ? "" : "s"} for {run.source === "video" ? `"${run.video?.split(/[\\/]/).pop()}"` : `"${run.timeline}"`}</b>
      <small className="muted">The time on each one is where the AI would put it. {run.source === "timeline" ? "Add puts it there, picture only, on a free track; Undo takes it back." : "Save downloads the full picture with its credit line."}</small>
      {busy && <div className="card"><Progress text={busy} /></div>}
      {msg}
      <div className="pic-list">
        {run.items.map((m) => {
          const k = alt[m.id] ?? 0, p = m.picks[k], st = state[m.id] ?? "";
          return (
            <div key={m.id} className={`pic-item ${p ? "" : "none"}`}>
              <div className="pic-time" title="Where the picture would go">{clock(m.at_s)}<small>– {clock(m.end_s)}</small></div>
              {p ? <img className="pic-img" src={fileUrl(p.thumb)} alt={p.title} /> : <div className="pic-img empty">No good picture found</div>}
              <div className="pic-info">
                <b>{m.concept}</b>
                <small className="muted">“{m.words}”</small>
                {p && <small className="pic-lic" title={p.page}>{p.title} · {p.license}{p.needs_credit ? " · needs credit" : ""}</small>}
                <div className="row pic-btns">
                  {m.picks.length > 1 && <Btn className="btn tiny pic-next" disabled={!!busy || !!st && !st.startsWith("!")} title="Show the next picture the AI found"
                    onClick={() => setAlt((a) => ({ ...a, [m.id]: (k + 1) % m.picks.length }))}>{k + 1}/{m.picks.length} ›</Btn>}
                  {p && (st && !st.startsWith("!") && st !== "adding" && st !== "saving"
                    ? <small className="pic-done">✓ {st}</small>
                    : run.source === "timeline"
                      ? <Btn className="btn tiny primary pic-add" disabled={!!busy || !connected} onClick={() => act("place", m)}>Add</Btn>
                      : <Btn className="btn tiny primary pic-save" disabled={!!busy} onClick={() => act("save", m)}>Save</Btn>)}
                </div>
                {st.startsWith("!") && <small className="bad-text">{st.slice(2)}</small>}
              </div>
            </div>);
        })}
      </div>
      {credits.length > 0 && <div className="card pic-credits"><b>Credits for your video description</b>
        {credits.map((c) => <small key={c}>{c}</small>)}
        <Btn className="btn tiny" onClick={() => window.editai.copy(credits.join("\n"))}>Copy credits</Btn></div>}
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main" disabled={!!busy} onClick={() => { setRun(null); setErr(""); }}>New search</Btn>
        {run.source === "video" && <Btn className="btn wf-main" onClick={() => window.editai.openPictures()}>Open saved pictures</Btn>}
        {flow && <Btn className="btn primary wf-main" disabled={!!busy} onClick={() => onDone!(added ? `${added} picture${added === 1 ? "" : "s"} added` : "no pictures added")}>Continue</Btn>}
      </div>
    </div>);
}
