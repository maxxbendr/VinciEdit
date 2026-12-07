import { useEffect, useRef, useState } from "react";
import { Style, call } from "./GradeEditor";
import { Btn } from "./ui";

type Clip = { id: string; name: string; track: number; start: number; end: number; kind: string; graded: boolean | null; alone?: boolean };
type Timeline = { name: string; fps: string; start: number; clips: Clip[] };
type Opened = { project: string; current: string | null; timelines: Timeline[]; home: string | null };
type Read = { full: boolean; thumb: string; clip: string; selected: boolean };

const ALONE = "Resolve crashes on its Color page when an adjustment clip has no video under it. Move it to a track above the video (V3 for example), then choose it again.";
const ago = (secs: number) => {
  const d = (Date.now() / 1000 - secs) / 86400;
  if (d < 1 / 24) return "just now";
  if (d < 1) return `${Math.round(d * 24)} h ago`;
  if (d < 2) return "yesterday";
  if (d < 30) return `${Math.round(d)} days ago`;
  return new Date(secs * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
};
const time = (frames: number, fps: string) => {
  const s = Math.max(0, Math.round(frames / (parseFloat(fps) || 24)));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

// A color style taken from a clip that is already graded in Resolve: project -> timeline -> clip, then its grade is read.
export default function ResolveClip({ setBusy, onSaved, onBack }: { setBusy: (s: string) => void; onSaved: (s: Style) => void; onBack: () => void }) {
  const [projects, setProjects] = useState<{ projects: string[]; current: string | null; updated?: Record<string, number> } | null>(null);
  const [find, setFind] = useState("");
  const [sort, setSort] = useState(() => localStorage.getItem("editai.projectSort") ?? "updated");
  const [asking, setAsking] = useState("");                         // another project: Resolve saves this one first
  const [opened, setOpened] = useState<Opened | null>(null);
  const [tl, setTl] = useState("");
  const [read, setRead] = useState<Read | null>(null);
  const [name, setName] = useState("");
  const [msg, setMsg] = useState("");
  const [wait, setWait] = useState(false);
  const last = useRef<Clip | null>(null);                          // the clip being read, for "Try again"
  const moved = useRef(false);                                      // we opened another project: go back when leaving

  const run = async (text: string, cmd: string, args: unknown = {}) => {
    setWait(true); setBusy(text);
    const r = await call(cmd, args);
    setBusy(""); setWait(false);
    if (!r.ok) setMsg(r.error || "Something went wrong");
    return r;
  };
  useEffect(() => { run("Asking Resolve for your projects…", "source_projects").then((r) => r.ok && setProjects(r.result)); }, []);

  const open = async (project: string, confirm = false) => {
    setMsg(""); setAsking("");
    const r = await run(`Opening "${project}"…`, "source_open", { project, confirm });
    if (!r.ok) return;
    if (r.result.home) moved.current = true;
    setOpened(r.result);
    setTl(r.result.timelines.find((t: Timeline) => t.name === r.result.current)?.name ?? r.result.timelines[0]?.name ?? "");
  };
  const pick = (p: string) => (p === projects?.current ? open(p) : setAsking(p));
  const take = async (c: Clip) => {
    setMsg(""); setRead(null); last.current = c;
    const r = await run(`Reading the grade of "${c.name}"…`, "source_read", { timeline: tl, id: c.id });
    if (r.ok) { setRead(r.result); setName(c.name.replace(/\.[^.]+$/, "")); }
  };
  const leave = async () => {
    if (moved.current) { const r = await run("Going back to your project…", "source_close"); if (!r.ok) return; moved.current = false; }
    return true;
  };
  const save = async () => {
    if (!name.trim() || wait) return;
    const r = await call("save_read", { name, thumb: read?.thumb });
    if (!r.ok) { setMsg(r.error || "Could not save"); return; }
    if (await leave()) onSaved(r.result);
  };
  const back = async () => {
    if (read) { setRead(null); setMsg(""); return; }
    if (await leave()) onBack();
  };

  const t = opened?.timelines.find((x) => x.name === tl);
  const tracks = [...new Set(t?.clips.map((c) => c.track))].sort((a, b) => b - a);
  return (
    <div className="body narrow">
      <div className="row cap-head">
        <Btn className="btn ghost" disabled={wait} onClick={back}>{read ? "← Clips" : "← Styles"}</Btn>
        <b>{read ? "Save this grade" : opened ? "Choose a clip" : "Choose a project"}</b>
      </div>
      {msg && <div className="card bad">{msg}</div>}

      {!opened && projects && <>
        <div className="row src-find">
          <input className="name" autoFocus value={find} placeholder="Search projects" onChange={(e) => setFind(e.target.value)} />
          <select value={sort} title="Sort" onChange={(e) => { setSort(e.target.value); localStorage.setItem("editai.projectSort", e.target.value); }}>
            <option value="updated">Last updated</option><option value="az">Name (A–Z)</option><option value="za">Name (Z–A)</option>
          </select>
        </div>
        {(() => {
          const u = projects.updated ?? {}, q = find.trim().toLowerCase();
          const list = projects.projects.filter((p) => !q || p.toLowerCase().includes(q))
            .sort(sort === "updated" ? (a, b) => (u[b] ?? 0) - (u[a] ?? 0) || a.localeCompare(b)
              : (a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }) * (sort === "za" ? -1 : 1));
          if (!list.length) return <div className="card muted">No project matches "{find}".</div>;
          return list.map((p) => (
            <button key={p} className="wf-opt" disabled={wait} onClick={() => pick(p)}>
              <span><b>{p}</b><small className="muted">{[p === projects.current && "Open now", u[p] && `Updated ${ago(u[p])}`].filter(Boolean).join(" · ")}</small></span>
            </button>
          ));
        })()}
        {asking && <div className="card">
          <b>Open "{asking}"?</b>
          <div className="wf-text">Resolve saves "{projects.current}" first and then opens "{asking}". When you're done, VinciEdit opens "{projects.current}" again.</div>
          <div className="asks"><Btn className="btn tiny primary" onClick={() => open(asking, true)}>Save and open</Btn>
            <Btn className="btn tiny" onClick={() => setAsking("")}>Cancel</Btn></div>
        </div>}
        <small className="muted">Projects in the folder that is open in Resolve's Project Manager.</small>
      </>}

      {opened && !read && <>
        <label className="src-tl">Timeline in "{opened.project}"
          <select value={tl} disabled={wait} onChange={(e) => setTl(e.target.value)}>
            {opened.timelines.map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}
          </select>
        </label>
        {!t?.clips.length && <div className="card muted">This timeline has no video clips.</div>}
        {tracks.map((n) => <div key={n} className="src-track">
          <div className="head">V{n}</div>
          {t!.clips.filter((c) => c.track === n).map((c) => (
            <button key={c.id} className="wf-opt src-clip" disabled={wait || c.graded === false} onClick={() => (c.alone ? setMsg(ALONE) : take(c))}
              title={c.graded === false ? "This clip has no color grade" : "Use the grade of this clip"}>
              <span><b>{c.name}</b><small className="muted">
                {time(c.start - t!.start, t!.fps)}–{time(c.end - t!.start, t!.fps)}{c.kind !== "footage" ? " · no footage (adjustment clip, title…)" : ""}{c.graded === false ? " · no grade" : ""}{c.alone && c.graded !== false ? " · no video under it" : ""}
              </small></span>
            </button>
          ))}
        </div>)}
      </>}

      {read && <>
        <div className="card src-read">
          {read.thumb && <img src={read.thumb} />}
          <span><b>{read.clip}</b><small className="muted">{read.full ? "The complete grade (with windows, blur…)" : "Only the colors"}</small></span>
        </div>
        {!read.full && <div className="card">
          {read.selected
            ? <><b>Is the Gallery open in Resolve?</b><div className="wf-text">Without it only the colors can be saved, not windows or blur. Click <b>Gallery</b> at the top left of the Color page, then try again.</div>
              <div className="asks"><Btn className="btn tiny primary" disabled={wait} onClick={() => take(last.current!)}>Try again</Btn></div></>
            : <div className="wf-text">Another clip lies on top of this one, so Resolve only gave out its colors, not windows or blur.</div>}
        </div>}
        <div className="row cap-head">
          <input className="name" autoFocus value={name} maxLength={60} placeholder="Name of the color style" onFocus={(e) => e.target.select()}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") save(); }} />
          <Btn className="btn primary" disabled={!name.trim() || wait} onClick={save}>Save</Btn>
        </div>
      </>}
    </div>
  );
}
