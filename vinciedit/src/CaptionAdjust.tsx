import { useEffect, useRef, useState } from "react";
import Reset from "./Reset";
import { SampleText, Schema } from "./AdvancedText";
import { Look, Style, call, cssFor, sampleText } from "./CaptionEditor";
import { Btn, Chip } from "./ui";
import PlatformOverlay, { Platform } from "./PlatformOverlay";
import { useTimelineFrame } from "./timelineFrame";

const PLATFORMS: [Platform, string][] = [["none", "None"], ["instagram", "Instagram"], ["tiktok", "TikTok"], ["youtube", "YouTube"]];

export type Adjust = { x: number; y: number; size: number };
export type TextOpts = { lower: boolean; punctuation: boolean; abbreviations: boolean };
export const TEXT_DEFAULTS: TextOpts = { lower: false, punctuation: true, abbreviations: false };   // same as captions.py

// What the three text options do, on one example (the real rules are in tools/captions.py: lower case keeps "I";
// punctuation off keeps apostrophes and decimal points; short forms only join words said together).
export function example(t: TextOpts) {
  let s = "I am kind of tired, with you. It's 3.5!";
  if (t.abbreviations) s = s.replace("I am kind of", "I'm kinda").replace("with", "w/");
  if (t.lower) s = s.replace("It's", "it's");
  if (!t.punctuation) s = s.replace(/(?<!\d)[.,]|[.,](?!\d)|[!?]/g, "");
  return s;
}
export const TEXT_ROWS: [keyof TextOpts, string, string][] = [
  ["lower", "Lower case", "everything lower case except I"],
  ["punctuation", "Punctuation", "full stops, commas, ? and !"],
  ["abbreviations", "Short forms", "w/, kinda, I'm, don't…"],
];

// Edit workflow, captions step: move and resize the chosen caption style for THIS video (the saved style stays as it is,
// unless "Also save" is ticked). Drag the text in the frame, or use the X / Y / Size sliders; each has a reset arrow
// back to the style's own value.
export default function CaptionAdjust({ styleId, busy, connected, title, next, onBack, onNext }: {
  styleId: string; busy: boolean; connected: boolean; title?: string; next: string;
  onBack?: () => void; onNext: (adjust: Adjust | null, text: TextOpts) => void;
}) {
  const [style, setStyle] = useState<Style | null>(null);
  const [schema, setSchema] = useState<Schema | null>(null);
  const [adj, setAdj] = useState<Adjust | null>(null);
  const [keep, setKeep] = useState(false);
  const [text, setText] = useState<TextOpts>(TEXT_DEFAULTS);
  const [msg, setMsg] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const [boxW, setBoxW] = useState(400);
  const [boxH, setBoxH] = useState(225);
  const dragging = useRef(false);
  const frame = useTimelineFrame(connected);
  const [aspect, setAspect] = useState<Look["aspect"] | null>(null);       // preview only: null = the timeline's own shape
  const [platform, setPlatform] = useState<Platform | null>(null);

  useEffect(() => {
    call("styles").then((r) => {
      const s: Style | undefined = r.ok ? r.result.find((x: Style) => x.id === styleId) : undefined;
      if (!s) { setMsg(r.ok ? "That caption style was deleted. Choose another one." : r.error || "Could not read the caption styles"); return; }
      setStyle(s); setAdj({ x: s.look.x, y: s.look.y, size: s.look.size }); setText({ ...TEXT_DEFAULTS, ...s.look.text });
    });
    call("adv_schema").then((r) => r.ok && setSchema(r.result));
  }, [styleId]);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => { setBoxW(e.contentRect.width); setBoxH(e.contentRect.height); });
    ro.observe(box.current);
    return () => ro.disconnect();
  }, [style?.look.aspect, aspect, frame?.aspect]);

  if (!style || !adj) return <div className="body narrow">{msg ? <div className="card bad">{msg}</div> : <div className="card muted">Loading the caption style…</div>}
    {msg && onBack && <Btn className="btn" onClick={onBack}>← Caption styles</Btn>}</div>;

  const shape = aspect ?? frame?.aspect ?? style.look.aspect;
  const app = platform ?? style.look.platform ?? "none";
  const look: Look = { ...style.look, ...adj, aspect: shape, platform: app };
  const home = style.look;
  const set = (p: Partial<Adjust>) => setAdj({ ...adj, ...p });
  const moveTo = (e: React.PointerEvent) => {
    const b = box.current!.getBoundingClientRect();
    const clamp = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000;
    set({ x: clamp((e.clientX - b.left) / b.width), y: clamp(1 - (e.clientY - b.top) / b.height) });
  };
  const homeText: TextOpts = { ...TEXT_DEFAULTS, ...home.text };                  // the style's own text options
  const moved = (["x", "y", "size"] as const).some((k) => adj[k] !== home[k]);
  const textChanged = (Object.keys(TEXT_DEFAULTS) as (keyof TextOpts)[]).some((k) => text[k] !== homeText[k]);
  const changed = moved || textChanged;
  const slider = (label: string, k: keyof Adjust, min: number, max: number) => (
    <label className="row">{label}
      <input className={`ca-${k}`} type="range" min={min} max={max} step={0.005} value={adj[k]} onChange={(e) => set({ [k]: Number(e.target.value) })} />
      <span className="val">{adj[k].toFixed(3)}</span>
      <Reset on={adj[k] !== home[k]} what={label} to={() => set({ [k]: home[k] })} />
    </label>);
  const go = async () => {
    setMsg("");
    if (keep && changed) {
      const r = await call("save_style", { id: style.id, name: style.name, look: { ...style.look, ...adj, text } });
      if (!r.ok) { setMsg(r.error || "Could not save the style"); return; }
    }
    onNext(moved ? adj : null, text);
  };

  return (
    <div className="body ca">
      <div className="row cap-head">
        {onBack && <Btn className="btn ghost" onClick={onBack}>← Caption styles</Btn>}
        <b>{title ?? `Captions: "${style.name}"`}</b>
      </div>
      <small className="muted">Drag the text or use the sliders to place and size the captions for this video.</small>
      <div className="ca-grid">
      <div className="ca-stage">
      <div className={`cap-preview ${look.aspect === "vertical" ? "vertical" : ""}`} ref={box}
        onPointerDown={(e) => { dragging.current = true; (e.target as HTMLElement).setPointerCapture?.(e.pointerId); moveTo(e); }}
        onPointerMove={(e) => dragging.current && moveTo(e)}
        onPointerUp={() => { dragging.current = false; }}>
        {frame && <img className="cap-bg" src={frame.image} alt="" />}
        <SampleText text={sampleText(look)} adv={look.adv ?? {}} items={schema?.items ?? []} w={boxW} h={boxH} sizePx={look.size * boxW}
          color={look.color} pos={{ left: `${look.x * 100}%`, top: `${(1 - look.y) * 100}%` }}
          base={{ fontFamily: `"${look.font}", sans-serif`, fontSize: `${look.size * boxW}px`, ...cssFor(look.style) }} />
        <PlatformOverlay platform={app} w={boxW} h={boxH} />
      </div>
      {frame && <small className="muted ca-frame-note">Behind the text: "{frame.clip}" from "{frame.timeline}" ({frame.aspect === "vertical" ? "vertical" : "horizontal"} footage).</small>}
      </div>
      <div className="ca-side">
      <div className="head">Place and size</div>
      <div className="row">App
        {PLATFORMS.map(([p, name]) => (
          <Chip key={p} className={`chip ca-app ${app === p ? "on" : ""}`}
            onClick={() => { setPlatform(p); if (p === "instagram" || p === "tiktok") setAspect("vertical"); }}>{name}</Chip>
        ))}
        <Reset on={app !== (style.look.platform ?? "none")} what="App" to={() => setPlatform(null)} />
      </div>
      <div className="row">Frame
        {(["horizontal", "vertical"] as const).map((a) => (
          <Chip key={a} className={`chip ca-aspect ${shape === a ? "on" : ""}`} onClick={() => setAspect(a)}>
            {a === "horizontal" ? "Horizontal 16:9" : "Vertical 9:16"}</Chip>
        ))}
        <Reset on={aspect !== null} what="Frame" to={() => setAspect(null)} />
      </div>
      {slider("X", "x", 0, 1)}
      {slider("Y", "y", 0, 1)}
      {slider("Size", "size", 0.03, 0.2)}
      <div className="head">Caption text</div>
      {TEXT_ROWS.map(([k, label, what]) => (
        <div key={k} className="row ca-text" title={what}>{label}
          <Chip className={`chip ca-${k} ${text[k] ? "on" : ""}`} onClick={() => setText({ ...text, [k]: true })}>On</Chip>
          <Chip className={`chip ca-${k}-off ${!text[k] ? "on" : ""}`} onClick={() => setText({ ...text, [k]: false })}>Off</Chip>
          <Reset on={text[k] !== homeText[k]} what={label} to={() => setText({ ...text, [k]: homeText[k] })} />
          <small className="muted">{what}</small>
        </div>))}
      <small className="muted ca-example">Example: <b>{example(text)}</b></small>
      <label className="row ca-keep"><input type="checkbox" checked={keep} disabled={!changed} onChange={(e) => setKeep(e.target.checked)} />
        Also save these settings in "{style.name}"</label>
      </div>
      </div>
      {msg && <div className="card bad">{msg}</div>}
      <span className="spacer" />
      <Btn className="btn primary wf-main ca-next" disabled={busy || !connected} onClick={go}>{next}</Btn>
    </div>
  );
}
