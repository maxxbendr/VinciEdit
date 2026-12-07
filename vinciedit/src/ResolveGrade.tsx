import { useEffect, useRef, useState } from "react";
import { Style, call } from "./GradeEditor";
import { Btn } from "./ui";

// A color style made on Resolve's own Color page: a clip opens there on a temporary timeline, and saving reads its grade back.
export default function ResolveGrade({ style, setBusy, onSaved, onBack }: {
  style?: Style; setBusy: (s: string) => void; onSaved: (s: Style) => void; onBack: () => void;
}) {
  const [state, setState] = useState<"opening" | "open" | "working" | "failed">("opening");
  const [name, setName] = useState(style?.name ?? "");
  const [naming, setNaming] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [half, setHalf] = useState<string | null>(null);              // read without windows and blur: the picture, until the user decides
  const [msg, setMsg] = useState("");
  const begun = useRef(false);

  const run = async (text: string, cmd: string, args: unknown = {}) => {
    setBusy(text);
    const r = await call(cmd, args);
    setBusy("");
    return r;
  };
  const open = async () => {
    setMsg(""); setState("opening");
    const r = await run("Opening Resolve's Color page…", "grade_begin", { style: style?.id });
    setState(r.ok ? "open" : "failed");
    if (!r.ok) setMsg(r.error || "Could not open the Color page");
  };
  useEffect(() => { if (!begun.current) { begun.current = true; open(); } }, []);

  const keep = async (thumb: string) => {
    const r = await call("save_read", { id: style?.id, name, thumb });
    if (!r.ok) { setMsg(r.error || "Could not save"); setState("open"); return; }
    await run("Going back to your timeline…", "grade_end");
    onSaved(r.result);
  };
  const save = async () => {
    if (!name.trim() || state !== "open") return;
    setMsg(""); setHalf(null); setState("working");
    const r = await run("Reading the grade from Resolve…", "grade_read");
    if (!r.ok) { setMsg(r.error || "Could not read the grade"); setState("open"); return; }
    if (r.result.full) await keep(r.result.thumb);
    else { setHalf(r.result.thumb); setState("open"); }
  };
  const back = async () => {
    if (state === "failed") { onBack(); return; }
    if (!leaving) { setLeaving(true); return; }
    setState("working");
    const r = await run("Going back to your timeline…", "grade_end");
    if (r.ok) onBack(); else { setMsg(r.error || "Could not go back"); setState("failed"); }
  };
  const wait = state === "opening" || state === "working";

  return (
    <div className="body narrow">
      <div className="row cap-head">
        <Btn className="btn ghost" disabled={wait} onClick={back}>{leaving ? "Discard this grade?" : "← Styles"}</Btn>
        <b>{style?.name ?? "New color style"}</b>
        {state === "open" && !naming && <Btn className="btn primary" onClick={() => { setLeaving(false); setNaming(true); }}>Save…</Btn>}
      </div>
      {naming && <div className="card cap-naming">
        <b>Name this color style</b>
        <div className="row cap-head">
          <input className="name" autoFocus value={name} maxLength={60} placeholder="e.g. Warm evening" onFocus={(e) => e.target.select()}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setNaming(false); }} />
          <Btn className="btn primary" disabled={!name.trim() || wait} onClick={save}>Save</Btn>
          <Btn className="btn ghost" disabled={wait} onClick={() => setNaming(false)}>Cancel</Btn>
        </div>
      </div>}
      {half !== null && <div className="card">
        <b>Is the Gallery open in Resolve?</b>
        <div className="wf-text">Without it only the colors can be saved, not windows or blur. Click <b>Gallery</b> at the top left of the Color page, then try again.</div>
        <div className="asks"><Btn className="btn tiny primary" disabled={wait} onClick={save}>Try again</Btn>
          <Btn className="btn tiny" disabled={wait} onClick={() => { setState("working"); keep(half); }}>Save only the colors</Btn></div>
      </div>}
      {msg && <div className="card bad">{msg}</div>}
      {wait ? <div className="card">{state === "opening" ? "Opening a clip on Resolve's Color page…" : "Working in Resolve…"}</div>
        : state === "failed" ? <Btn className="btn" onClick={open}>Try again</Btn>
          : <div className="card steps">
            <b>Grade it in Resolve</b>
            <ol><li>Your clip is open on Resolve's <b>Color</b> page.</li><li>Click <b>Gallery</b> at the top left there, so everything can be saved.</li>
              <li>Grade the clip, then press <b>Save…</b> here.</li></ol>
            <small className="muted">This is a temporary timeline. Your own timeline isn't changed.</small>
          </div>}
    </div>
  );
}
