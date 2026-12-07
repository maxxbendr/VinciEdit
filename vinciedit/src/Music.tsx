import { useEffect, useRef, useState } from "react";
import Progress from "./Progress";
import Reset from "./Reset";
import { clock } from "./Pictures";
import { Btn, Chip } from "./ui";
import { fileUrl } from "./Workflow";

type Free = { id: string; title: string; artist: string; page: string; licence: string; licence_url: string; commercial: boolean;
  needs_credit: boolean; featuring?: string; bpm?: number | null; length_s?: number | null; tags: string[]; vocals: boolean;
  instrumental: boolean; why: string; credit: string };
type Hit = { id: string; title: string; artist: string; link: string; preview: string; cover: string; length_s: number; rank: number;
  explicit: boolean; sources: string[]; why: string; trending: boolean };
type Mine = { id: string; title: string; path: string; folder?: string; part?: { from_s: number; to_s: number } | null; length_s: number; bpm?: number | null; energy?: string; start_s: number; why: string };
type Brief = { summary: string; mood: string[] | string; energy: number; bpm_min: number; bpm_max: number; avoid?: string };
type Looked = { songs: number; considered: number; loose: number; folders: { path: string; why: string; songs: number }[];
  parts: { from_s: number; to_s: number; mood: string }[] };
type Run = { run: string; kind?: Kind; region?: string; folder?: string; songs?: number; looked?: Looked; source: "timeline" | "video"; timeline?: string; video?: string;
  duration: number; commercial?: boolean; note?: string; brief: Brief; options: (Free | Hit | Mine)[] };
type Kind = "mine" | "trending" | "free";
type Folder = { folder: string; exists: boolean; songs: number; folders: number; loose: number };

const VIDEO = /\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$/i;
const ENERGY = ["", "very calm", "calm", "medium", "lively", "very lively"];
// same list as REGIONS in tools/music.py (Deezer has "Top <country>" and "Trending <country>" lists for these)
const REGIONS = ["Worldwide", "USA", "UK", "Canada", "Australia", "Germany", "Austria", "Switzerland", "France", "Spain", "Italy",
  "Netherlands", "Belgium", "Sweden", "Poland", "Brazil", "Mexico"];
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const stored = (k: string, d: string) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };

// Energy of a song every 10 s as small bars; the part Claude suggests (from start_s) is highlighted.
function EnergyBars({ energy, start, length }: { energy: string; start: number; length: number }) {
  const from = Math.floor(start / 10);
  return <span className="mus-energy" title={`Loudness every 10 s; the suggested part starts at ${mmss(start)} of ${mmss(length)}`}>
    {[...energy].map((c, i) => <i key={i} className={i >= from ? "on" : ""} style={{ height: `${15 + Number(c) * 9}%` }} />)}</span>;
}

// My music: the user's own folder (data/music.json); Claude picks from the songs there by name and measured energy, and
// says where to start. They play here from that point.
// Music: Claude reads what is said in the video (or timeline) plus its pace and look and writes a short music brief.
// Popular songs: the tool gathers what is trending on Deezer (charts, Trending / TikTok lists of the region, editors' mood
// lists, and real songs Claude knows are used for this kind of video) and Claude picks from those; 30 s previews play here.
// Free to use: ccMixter (Creative Commons); listening happens on ccMixter's page (it blocks playing elsewhere).
export default function Music({ visible = true, connected, busy, setBusy, dropped }: {
  visible?: boolean; connected: boolean; busy: string; setBusy: (s: string) => void; dropped?: { paths: string[] } | null; onHome: () => void;
}) {
  const [run, setRun] = useState<Run | null>(null);
  const [note, setNote] = useState("");
  const [kind, setKind] = useState<Kind | "">("");                     // "" = the Music menu (pick one of the three)
  const [folder, setFolder] = useState<Folder | null>(null);
  const [region, setRegionRaw] = useState(REGIONS.includes(stored("editai.musicRegion", "")) ? stored("editai.musicRegion", "") : "Worldwide");
  const [commercial, setCommercial] = useState(true);
  const [err, setErr] = useState("");
  const [signin, setSignin] = useState(false);
  const [copied, setCopied] = useState("");
  const [playing, setPlaying] = useState("");
  const audio = useRef<HTMLAudioElement>(null);
  const setRegion = (r: string) => { setRegionRaw(r); localStorage.setItem("editai.musicRegion", r); };

  const stop = () => { audio.current?.pause(); setPlaying(""); };
  const play = (id: string, src: string, start = 0) => {
    const a = audio.current!;
    if (playing === id) { stop(); return; }
    a.src = start > 0 ? `${src}#t=${start}` : src;
    a.play().then(() => setPlaying(id), () => { setPlaying(""); setErr("This song can't be played here."); });
  };
  const loadFolder = () => window.editai.music("settings").then((r) => r.ok && setFolder(r.result));
  useEffect(() => { if (visible) loadFolder(); }, [visible, kind]);
  // The folder is only chosen in Windows' own folder picker; it is saved (data/music.json) and kept until changed.
  const pickFolder = async () => {
    setErr("");
    const r = await window.editai.pickMusicFolder();
    if (r.ok) setFolder(r.result); else if (!r.canceled) setErr(r.error || "Could not use that folder");
  };
  useEffect(() => { if (busy || !run || !visible) stop(); }, [busy, run, visible]);

  const fail = (e?: string) => { const m = e || "Something went wrong"; setSignin(m.startsWith("SETUP:")); setErr(m.replace(/^SETUP:\s*/, "")); };
  const scan = async (args: { source: "timeline" } | { source: "video"; path: string }, k: Kind) => {
    setErr(""); setSignin(false); setCopied("");
    setBusy(args.source === "video" ? "Finding music for your video…" : "Finding music for your timeline…");
    const r = await window.editai.music("scan", { ...args, note: note.trim(), kind: k, region, commercial });
    setBusy("");
    if (r.ok) setRun(r.result); else if (!r.aborted) fail(r.error);
  };
  const video = async (k: Kind, paths?: string[]) => {
    const p = (paths ?? await window.editai.pickVideos()).find((x) => VIDEO.test(x));
    if (p) scan({ source: "video", path: p }, k); else if (paths) setErr("That isn't a video file.");
  };
  useEffect(() => {                                          // a dropped video: the open option, or My music from the menu
    if (!dropped?.paths.length || busy) return;
    const k: Kind = kind || (folder?.songs ? "mine" : "trending");
    setKind(k); setRun(null); video(k, dropped.paths);
  }, [dropped]);
  const copy = (id: string, text: string) => { window.editai.copy(text); setCopied(id); };
  // ‹ Back: from an option (its page, a running search or its results) to the Music menu; from the menu to the main menu.
  // A running search is stopped first (it only reads, so nothing is lost).
  const toMenu = async () => { stop(); if (busy && !run) await window.editai.stopMusic(); setRun(null); setErr(""); setSignin(false); setKind(""); };
  // The Music menu itself has no Back button (user request); only the pages under it lead back to the menu.
  const top = kind ? <div className="row br-top">
    <Btn className="btn tiny mus-back" title="Back to the Music menu" onClick={toMenu}>‹ Music</Btn>
    <small className="muted">{{ mine: "My music", trending: "Popular & trending", free: "Free to use" }[kind]}</small></div> : null;
  const msg = err && <div className="card bad">{err}{signin && <> <Btn className="btn tiny" onClick={() => window.dispatchEvent(new Event("vinci:open-api"))}>Open API</Btn></>}</div>;
  const player = <audio ref={audio} onEnded={() => setPlaying("")} hidden />;
  const songs = (n: number) => `${n} song${n === 1 ? "" : "s"}`;

  if (!kind) return (
    <div className="wf-page mus mus-menu">{top}{player}
      <b>Music for your video</b>
      <div className="wf-text">The AI reads what your video says, how fast it is cut and how it looks, works out what music would fit, and finds several songs to choose from. Where should they come from?</div>
      <div className="wf-styles mus-kinds">
        <button className="wf-opt mus-kind-mine" onClick={() => setKind("mine")}>
          <span>My music<small>{!folder ? "…" : !folder.folder ? "Add the folder with your songs first" : !folder.exists ? "Your music folder isn't there any more: choose it again"
            : `${songs(folder.songs)}${folder.folders ? ` in ${folder.folders} folder${folder.folders === 1 ? "" : "s"}` : ""} from your own folder`}</small></span></button>
        <button className="wf-opt mus-kind-trend" onClick={() => setKind("trending")}>
          <span>Popular & trending<small>Hits and viral songs that fit, with 30-second previews (copyrighted)</small></span></button>
        <button className="wf-opt mus-kind-free" onClick={() => setKind("free")}>
          <span>Free to use<small>Creative Commons music from ccMixter you may put in your video (with a credit line)</small></span></button>
      </div>
      {msg}
    </div>);

  if (busy && !run) return <div className="wf-page mus">{top}{player}<b>Music</b><div className="card"><Progress text={busy} />
      <div className="asks"><Btn className="btn tiny mus-stop" onClick={() => window.editai.stopMusic()}>Stop</Btn></div></div>
    <small className="muted">Claude reads what is said (never the footage or sound). {kind === "mine" ? "New songs in your folder are measured once (only on this PC)." : kind === "trending" ? "Songs come from Deezer's charts and playlists." : "Songs come from ccMixter."}</small></div>;

  const noSongs = kind === "mine" && !(folder?.exists && folder.songs);
  if (!run) return (
    <div className="wf-page mus">{top}{player}
      <b>{{ mine: "Music from your folder", trending: "Popular & trending music", free: "Free music" }[kind]}</b>
      <small className="muted mus-kind-note">{kind === "mine" ? "The AI works out the mood of your video, then looks in the folders that fit (several if it isn't sure or the mood changes) and in the songs that are in no folder. Only file names and measured loudness go to Claude, never the files."
        : kind === "trending" ? "Hits and viral songs that fit your video. They are copyrighted: add them from TikTok's or Instagram's own sound library when you post. On YouTube a copyright claim is likely."
        : "Creative Commons music from ccMixter that you may put in your video yourself (with a credit line)."}</small>
      {kind === "mine" && <div className="card mus-folder-card">
        {folder?.folder ? <>
          <div className="row mus-folder-row"><b>Music folder</b>
            <span className="mus-folder" title={folder.folder}>{folder.folder}</span>
            <Btn className="btn tiny mus-folder-change" onClick={pickFolder}>Change folder…</Btn></div>
          <small className={folder.exists ? "muted mus-folder-count" : "bad-text mus-folder-count"}>{!folder.exists ? "This folder isn't there any more. Choose it again or pick another one."
            : `${songs(folder.songs)} · ${folder.folders} folder${folder.folders === 1 ? "" : "s"} · ${folder.loose} not in a folder`}</small>
        </> : <>
          <b>Add your music folder</b>
          <small className="muted">Choose the folder on your PC that holds your songs (audio or video files). VinciEdit remembers it; you can change it any time.</small>
          <Btn className="btn primary mus-folder-add" onClick={pickFolder}>Add music folder…</Btn>
        </>}
        <div className={`mus-tip ${folder?.exists && !folder.folders ? "warn" : ""}`}>
          <b>{folder?.exists && !folder.folders ? "Sort your songs into folders for much better results" : "Tip: sort your songs into folders"}</b>
          <small>The AI picks the folders that match your video's mood first, so name each folder after a mood or the kind of video it's for, for example:</small>
          <div className="mus-tags">{["Hype", "Sad", "Calm & chill", "Happy", "Epic", "Dark & tense", "Nostalgic", "Funny", "Motivational", "Romantic", "Intro & outro", "Sound effects"].map((x) =>
            <span key={x} className="mus-badge">{x}</span>)}</div>
          <small className="muted">Folders inside folders work too (e.g. "Vlogs/Hype", "Emotional/Sad"). Songs in no folder are always considered.</small>
        </div>
      </div>}
      {kind === "trending" && <label className="row">Region
        <select className="mus-region" value={region} onChange={(e) => setRegion(e.target.value)}>
          {REGIONS.map((r) => <option key={r} value={r}>{r}</option>)}</select>
        <Reset on={region !== "Worldwide"} what="Region" to={() => setRegion("Worldwide")} />
        <small className="muted">what's trending where your viewers are</small>
      </label>}
      <label className="row mus-note-row">Your wish
        <input className="mus-note" value={note} placeholder={kind !== "free" ? "optional, e.g. upbeat, no rap, like Sunset Lover" : "optional, e.g. calm piano, no vocals"} maxLength={300} onChange={(e) => setNote(e.target.value)} />
        <Reset on={note !== ""} what="Your wish" to={() => setNote("")} />
      </label>
      {kind === "free" && <div className="row">For monetized videos
        <Chip className={`chip mus-com ${commercial ? "on" : ""}`} onClick={() => setCommercial(true)}>Yes</Chip>
        <Chip className={`chip mus-com-off ${!commercial ? "on" : ""}`} onClick={() => setCommercial(false)}>No</Chip>
        <Reset on={!commercial} what="For monetized videos" to={() => setCommercial(true)} />
        <small className="muted">{commercial ? "only songs that allow commercial use" : "also songs for non-commercial use only"}</small>
      </div>}
      <div className="wf-styles">
        <button className="wf-opt mus-timeline" disabled={!connected || !!busy || noSongs} onClick={() => scan({ source: "timeline" }, kind)}>
          <span>Read my whole timeline<small>{connected ? "The timeline open in Resolve" : "Start VinciEdit_Connections in Resolve first"}</small></span></button>
        <button className="wf-opt mus-video" disabled={!!busy || noSongs} onClick={() => video(kind)}>
          <span>Use a video file…<small>Or drop a video here</small></span></button>
      </div>
      {msg}
      <span className="spacer" />
      <div className="row"><Btn className="btn wf-main mus-menu-back" onClick={toMenu}>Back</Btn></div>
    </div>);

  const b = run.brief;
  const name = run.source === "video" ? `"${run.video?.split(/[\\/]/).pop()}"` : `"${run.timeline}"`;
  const hits = run.kind === "trending", own = run.kind === "mine";
  return (
    <div className="wf-page mus">{top}{player}
      <b>{run.options.length} {own ? "of your " : hits ? "popular " : "free "}song{run.options.length === 1 ? "" : "s"} for {name}</b>
      <div className="card mus-brief">
        <span>{b.summary}</span>
        <small className="muted">Mood: {Array.isArray(b.mood) ? b.mood.join(", ") : b.mood} · {ENERGY[b.energy] ?? ""} · about {b.bpm_min}–{b.bpm_max} BPM{b.avoid ? ` · avoid: ${b.avoid}` : ""}{hits && run.region ? ` · ${run.region}` : ""}</small>
      </div>
      {own && run.looked && <div className="card mus-looked">
        {run.looked.parts.length > 1 && <small className="mus-parts">The mood changes: {run.looked.parts.map((p) => `${mmss(p.from_s)}–${mmss(p.to_s)} ${p.mood}`).join(" · ")}</small>}
        <small>Looked in:</small>
        <div className="mus-tags">{run.looked.folders.map((f) => <span key={f.path} className="mus-badge hot" title={f.why}>{f.path} ({f.songs})</span>)}
          {run.looked.loose > 0 && <span className="mus-badge" title="Songs that are in no folder are always considered">not in a folder ({run.looked.loose})</span>}</div>
        <small className="muted">{run.looked.considered} of your {run.looked.songs} songs considered. Hover a folder to see why.</small>
      </div>}
      <small className="muted">{own ? "▶ plays from the suggested start. " : hits ? "Play the 30-second previews here. " : "The AI can't hear these songs: it picked them from their tags, tempo and descriptions. Listen before you use one. "}Video length {clock(run.duration)}.</small>
      {msg}
      {!run.options.length && <div className="card muted">No fitting songs found. Try another wish.</div>}
      <div className="mus-list">
        {own ? (run.options as Mine[]).map((s, i) => (
          <div key={s.id} className={`card mus-item mus-own ${playing === s.id ? "playing" : ""}`}>
            <div className="mus-hit-row">
              <button className="mus-cover mus-note-icon mus-play" title={playing === s.id ? "Stop" : `Play from ${mmss(s.start_s)}`} onClick={() => play(s.id, fileUrl(s.path), s.start_s)}>
                <span>{playing === s.id ? "■" : "▶"}</span></button>
              <div className="mus-hit-info">
                <div className="row mus-head"><b>{i + 1}. {s.title}</b></div>
                <div className="mus-tags"><span className="mus-badge mus-from">{s.folder || "not in a folder"}</span>
                  {s.part && <span className="mus-badge hot mus-part">for {mmss(s.part.from_s)}–{mmss(s.part.to_s)} of the video</span>}</div>
                <small className="muted mus-facts">{mmss(s.length_s)}{s.length_s - s.start_s < (s.part ? s.part.to_s - s.part.from_s : run.duration) ? " (shorter than its part of the video from there)" : ""}
                  {s.start_s > 0 ? ` · start at ${mmss(s.start_s)}` : ""}</small>
                {s.energy && <EnergyBars energy={s.energy} start={s.start_s} length={s.length_s} />}
              </div>
            </div>
            <span className="mus-why">{s.why}</span>
            <div className="row mus-btns">
              <Btn className="btn tiny primary mus-play-btn" onClick={() => play(s.id, fileUrl(s.path), s.start_s)}>{playing === s.id ? "■ Stop" : "▶ Play"}</Btn>
              <Btn className="btn tiny mus-show" onClick={() => window.editai.showSong(s.path)}>Show in folder</Btn>
              <Btn className="btn tiny mus-copy" onClick={() => copy(s.id, s.path)}>{copied === s.id ? "✓ Copied" : "Copy path"}</Btn>
            </div>
          </div>)) : hits ? (run.options as Hit[]).map((s, i) => (
          <div key={s.id} className={`card mus-item mus-hit ${playing === s.id ? "playing" : ""}`}>
            <div className="mus-hit-row">
              <button className="mus-cover mus-play" title={playing === s.id ? "Stop the preview" : "Play a 30-second preview"} onClick={() => play(s.id, s.preview)}>
                {s.cover && <img src={s.cover} alt="" />}<span>{playing === s.id ? "■" : "▶"}</span></button>
              <div className="mus-hit-info">
                <div className="row mus-head"><b>{i + 1}. {s.title}</b><small className="muted">by {s.artist}</small></div>
                <small className="muted mus-facts">{mmss(s.length_s)}{s.length_s < run.duration ? " (shorter than the video)" : ""}{s.explicit ? " · explicit lyrics" : ""}</small>
                <div className="mus-tags">{s.trending && <span className="mus-badge hot">Trending</span>}
                  {s.sources.slice(0, 3).map((x) => <span key={x} className="mus-badge">{x === "known for this kind of video" ? "used in videos like yours" : x}</span>)}</div>
              </div>
            </div>
            <span className="mus-why">{s.why}</span>
            <div className="row mus-btns">
              <Btn className="btn tiny primary mus-play-btn" onClick={() => play(s.id, s.preview)}>{playing === s.id ? "■ Stop" : "▶ Preview"}</Btn>
              <Btn className="btn tiny mus-open" onClick={() => window.editai.openMusic(s.link)}>Open in Deezer</Btn>
              <Btn className="btn tiny mus-copy" onClick={() => copy(s.id, `${s.artist} - ${s.title}`)}>{copied === s.id ? "✓ Copied" : "Copy name"}</Btn>
            </div>
          </div>)) : (run.options as Free[]).map((s, i) => (
          <div key={s.id} className="card mus-item">
            <div className="row mus-head"><b>{i + 1}. {s.title}</b><small className="muted">by {s.artist}{s.featuring ? ` ft. ${s.featuring}` : ""}</small></div>
            <span className="mus-why">{s.why}</span>
            <small className="muted mus-facts">
              {s.length_s ? `${mmss(s.length_s)}${s.length_s < run.duration ? " (shorter than the video)" : ""}` : "length unknown"}
              {s.bpm ? ` · ${s.bpm} BPM` : ""}{s.instrumental ? " · instrumental" : s.vocals ? " · vocals" : ""}
              {s.tags.length ? ` · ${s.tags.filter((t) => t !== "instrumental").slice(0, 6).join(", ")}` : ""}
            </small>
            <small className={`mus-lic ${s.commercial ? "" : "bad-text"}`}>{s.licence}{s.commercial ? "" : " · NOT for monetized videos"}{s.needs_credit ? " · credit needed" : ""}</small>
            <div className="row mus-btns">
              <Btn className="btn tiny primary mus-open" onClick={() => window.editai.openMusic(s.page)}>Listen on ccMixter</Btn>
              <Btn className="btn tiny mus-copy" onClick={() => copy(s.id, s.credit)}>{copied === s.id ? "✓ Copied" : "Copy credit"}</Btn>
            </div>
          </div>))}
      </div>
      <small className="muted">{own
        ? "To use one: drag the file from its folder onto an audio track in Resolve and start it at the suggested time."
        : hits
        ? "These songs are copyrighted. On TikTok / Instagram / Shorts: search the song in the app's sound library when you post. On YouTube: expect a copyright claim (the music owner gets the ad money)."
        : "Download the song on its ccMixter page, then put it on an audio track in Resolve. Put the credit line in your video description."}</small>
      <span className="spacer" />
      <div className="row">
        <Btn className="btn wf-main mus-new" disabled={!!busy} onClick={() => { setRun(null); setErr(""); }}>New search</Btn>
        <Btn className="btn wf-main mus-menu-back" onClick={toMenu}>Back</Btn>
      </div>
    </div>);
}
