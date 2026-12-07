// Resolve's track headers as a small picture: which video / audio track the user has to click (turns orange) so the
// captions land there. Used by the Edit workflow's place step and the Captions tab.
export type Clip = { name: string; start: number; end: number };
export type Track = { type: string; index: number; clips: Clip[] };
export type Timeline = { name: string; fps: string; start?: number; end?: number; tracks: Track[]; error?: string };

/** the first audio track with nothing on it (Resolve refuses titles when the audio destination is a track with clips that we lock) */
export const emptyAudio = (t: Timeline | null) => t?.tracks.find((x) => x.type === "audio" && !x.clips.length)?.index ?? null;

export default function Destination({ t, video, audio }: { t: Timeline | null; video: number; audio?: number | null }) {
  const count = (k: string, want: number) => Math.max(want, ...(t?.tracks ?? []).filter((x) => x.type === k).map((x) => x.index));
  const list = (k: string, want: number) => Array.from({ length: count(k, want) }, (_, i) => i + 1).filter((i) => i <= 2 || i === want);
  const row = (k: "V" | "A", i: number, on: boolean) => (
    <div key={k + i} className={`ds-row ${k}`}>
      <span className={`ds-n ${on ? "on" : ""}`}>{k}{i}</span>
      <svg viewBox="0 0 16 16"><path d="M5 7V5a3 3 0 0 1 6 0v2M4 7h8v6H4z" /></svg>
      <span className="ds-lane">{!on && i === 1 && <i />}</span>
      {on && <b>← click {k}{i}</b>}
    </div>);
  return (
    <div className="ds">
      {list("video", video).reverse().map((i) => row("V", i, i === video))}
      <hr />
      {list("audio", audio ?? 1).map((i) => row("A", i, i === audio))}
    </div>);
}
