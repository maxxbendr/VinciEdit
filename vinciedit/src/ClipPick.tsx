import { useEffect, useState } from "react";
import { call } from "./GradeEditor";
import { Btn } from "./ui";

type Clip = { id: string; name: string; start: number; end: number; footage: boolean };
type Track = { index: number; locked: boolean; clips: Clip[] };
type Tl = { name: string; start: number; end: number; tracks: Track[] };

// Which clips get the color: whole tracks (click V1, V2…) or single clips (click them). All footage is ticked at first.
// verb/what: the words on the buttons ("Color" … "clips"); start: which clips are ticked at first; hint: the line under the title.
export default function ClipPick({ title, onPick, onCancel, busy, verb = "Color", start = "footage", hint, back = "Back" }: {
  title: string; onPick: (ids: string[]) => void; onCancel: () => void; busy?: boolean; verb?: string; start?: "footage" | "none"; hint?: string; back?: string }) {
  const [tl, setTl] = useState<Tl | null>(null);
  const [on, setOn] = useState<Set<string>>(new Set());
  const [err, setErr] = useState("");
  useEffect(() => {
    call("clips").then((r) => {
      if (!r.ok) { setErr(r.error || "Could not read the timeline"); return; }
      setTl(r.result);
      if (start === "footage") setOn(new Set(r.result.tracks.flatMap((t: Track) => (t.locked ? [] : t.clips.filter((c) => c.footage).map((c) => c.id)))));
    });
  }, []);
  const usable = (t: Track) => (t.locked ? [] : t.clips.filter((c) => c.footage));
  const flip = (ids: string[], to?: boolean) => setOn((s) => {
    const n = new Set(s), add = to ?? !ids.every((i) => s.has(i));
    for (const i of ids) if (add) n.add(i); else n.delete(i);
    return n;
  });
  const all = tl?.tracks.flatMap(usable) ?? [];
  const len = Math.max(1, (tl?.end ?? 1) - (tl?.start ?? 0));
  const tracks = [...(tl?.tracks ?? [])].filter((t) => t.clips.length).sort((a, b) => b.index - a.index);
  return (
    <div className="wf-page cpk">
      <b>{title}</b>
      <div className="wf-text">{hint ?? "Click a track number to color the whole track, or click single clips. Blue clips get the color."}</div>
      {err && <div className="card bad">{err}</div>}
      {tl && <>
        <div className="row cpk-quick">
          <Btn className="btn tiny" title="Every clip on every track" onClick={() => flip(all.map((c) => c.id), true)}>All clips</Btn>
          <Btn className="btn tiny" onClick={() => flip(all.map((c) => c.id), false)}>None</Btn>
          <small className="muted">{on.size} of {all.length} clip{all.length === 1 ? "" : "s"}</small>
        </div>
        <div className="cpk-tl">
          {tracks.map((t) => {
            const u = usable(t), full = u.length > 0 && u.every((c) => on.has(c.id));
            return (
              <div key={t.index} className="cpk-tr">
                <button className={`cpk-n ${full ? "on" : u.some((c) => on.has(c.id)) ? "some" : ""}`} disabled={!u.length}
                  title={t.locked ? "This track is locked" : u.length ? `${verb} all of V${t.index}` : "Nothing to color on this track"}
                  onClick={() => flip(u.map((c) => c.id))}>V{t.index}</button>
                <div className="cpk-lane">
                  {t.clips.map((c) => (
                    <button key={c.id} className={`cpk-c ${!c.footage || t.locked ? "off" : on.has(c.id) ? "on" : ""}`} disabled={!c.footage || t.locked}
                      title={c.footage ? c.name : `${c.name}: not a video clip`}
                      style={{ left: `${((c.start - tl.start) / len) * 100}%`, width: `calc(${((c.end - c.start) / len) * 100}% - 2px)` }}
                      onClick={() => flip([c.id])}><span>{c.name}</span></button>
                  ))}
                </div>
              </div>);
          })}
        </div>
        {!all.length && <div className="card muted">There are no video clips to color on this timeline.</div>}
      </>}
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main" disabled={busy} onClick={onCancel}>{back}</Btn>
        <Btn className="btn primary wf-main" disabled={busy || !on.size} onClick={() => onPick([...on])}>{verb} {on.size} clip{on.size === 1 ? "" : "s"}</Btn>
      </div>
    </div>
  );
}
