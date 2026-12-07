import { useEffect, useState } from "react";
import { Btn } from "./ui";

type Track = { type: string; index: number; clips: { name: string }[] };

// Which video track the captions go on: a new one on top, or one of the open (empty) ones.
export default function TrackPick({ onPick, onCancel, busy, next = "Continue", note }: {
  onPick: (track: number | null) => void; onCancel: () => void; busy?: boolean; next?: string; note?: string;
}) {
  const [tracks, setTracks] = useState<Track[] | null>(null);
  const [err, setErr] = useState("");
  const [on, setOn] = useState<number | null>(null);
  useEffect(() => {
    window.editai.bridge("GET", "/timeline").then((r: { data?: { tracks?: Track[]; error?: string }; error?: string }) => {
      const t = r?.data;
      if (t?.tracks) setTracks(t.tracks.filter((x) => x.type === "video"));
      else setErr(r?.error || t?.error || "Open a timeline in Resolve first.");
    });
  }, []);
  const top = Math.max(0, ...(tracks ?? []).filter((x) => x.clips.length).map((x) => x.index));    // highest track with something on it
  const open = (tracks ?? []).filter((x) => !x.clips.length).sort((a, b) => b.index - a.index);
  const count = tracks?.length ?? 0;
  return (
    <div className="wf-page">
      <b>Which video track should the captions go on?</b>
      {err && <div className="card bad">{err}</div>}
      {tracks && <div className="wf-styles">
        <button className={`wf-opt ${on === null ? "on" : ""}`} onClick={() => setOn(null)}>
          <span>New empty track on top (V{count + 1})<small>A completely empty track above everything, always visible</small></span></button>
        {open.map((x) => (
          <button key={x.index} className={`wf-opt ${on === x.index ? "on" : ""}`} onClick={() => setOn(x.index)}>
            <span>V{x.index} (empty)<small className={x.index < top ? "warn-text" : ""}>
              {x.index < top ? `Below the clips on V${top}: the captions would be hidden behind them` : "Above your video"}</small></span>
          </button>))}
      </div>}
      <small className="muted">{note ?? "A copy of your timeline gets the captions; your timeline stays as it is."}</small>
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main" disabled={busy} onClick={onCancel}>Back</Btn>
        <Btn className="btn primary wf-main" disabled={busy || !tracks} onClick={() => onPick(on)}>{next}</Btn>
      </div>
    </div>
  );
}
