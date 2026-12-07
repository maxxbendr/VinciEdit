import Reset from "./Reset";
import Progress from "./Progress";
import { useEffect, useRef, useState } from "react";
import PlatformOverlay, { Platform } from "./PlatformOverlay";
import AdvancedText, { Adv, Schema, SampleText } from "./AdvancedText";
import { Btn, Chip } from "./ui";
import { useTimelineFrame } from "./timelineFrame";
import { TEXT_DEFAULTS, TEXT_ROWS, TextOpts, example } from "./CaptionAdjust";

// The average caption's look. Same fields as data/caption_style.json (tools/captions.py).
export type Look = { font: string; style: string; size: number; x: number; y: number; color: string;
  aspect: "horizontal" | "vertical"; platform: Platform; adv: Adv; case: "normal" | "upper" | "lower"; max_chars: number;
  text?: { lower: boolean; punctuation: boolean; abbreviations: boolean } };   // caption text options used when placing
export type Style = { id?: string; name: string; look: Look };
export type Font = { family: string; styles: string[] };
export type Res = { ok: boolean; result?: any; error?: string };

export const call = (cmd: string, args?: unknown): Promise<Res> => window.editai.captions(cmd, args);
export const sampleText = (look: Look) => (look.case === "upper" ? "CAPTIONS" : "captions");
const CASES: [Look["case"], string][] = [["normal", "As spoken"], ["upper", "ALL CAPS"], ["lower", "all lowercase"]];
const POSITIONS: [string, number][] = [["Top", 0.85], ["Middle", 0.5], ["Bottom", 0.15]];
const PLATFORMS: [Platform, string][] = [["none", "None"], ["instagram", "Instagram"], ["tiktok", "TikTok"], ["youtube", "YouTube"]];

// Positioning grid over the preview: faint lines every 0.1, dashed thirds, solid centre lines, and labels that
// match the X / Y sliders (0 = left / bottom, 1 = right / top).
function Grid() {
  const tenths = Array.from({ length: 9 }, (_, i) => (i + 1) * 10);
  const line = (k: string, x1: number, y1: number, x2: number, y2: number, cls: string) =>
    <line key={k} x1={x1} y1={y1} x2={x2} y2={y2} className={cls} vectorEffect="non-scaling-stroke" />;
  const kind = (v: number) => (v === 50 ? "g-mid" : "g-fine");
  return (
    <div className="grid">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none">
        {tenths.map((v) => line(`v${v}`, v, 0, v, 100, kind(v)))}
        {tenths.map((v) => line(`h${v}`, 0, v, 100, v, kind(v)))}
        {[100 / 3, 200 / 3].map((v) => line(`tv${v}`, v, 0, v, 100, "g-third"))}
        {[100 / 3, 200 / 3].map((v) => line(`th${v}`, 0, v, 100, v, "g-third"))}
      </svg>
      {[0.25, 0.5, 0.75].map((v) => <span key={`x${v}`} className="g-lab" style={{ left: `${v * 100}%`, bottom: 2 }}>{v}</span>)}
      {[0.25, 0.5, 0.75].map((v) => <span key={`y${v}`} className="g-lab" style={{ top: `${(1 - v) * 100}%`, left: 3 }}>{v}</span>)}
    </div>
  );
}

// CSS approximation of a Text+ style name such as "Bold Italic" or "Semibold".
export function cssFor(style: string) {
  const s = style.toLowerCase();
  const weight = /black|heavy/.test(s) ? 900 : /extrabold|ultrabold/.test(s) ? 800 : /bold/.test(s) && !/semi|demi/.test(s) ? 700
    : /semibold|demibold/.test(s) ? 600 : /medium/.test(s) ? 500 : /semilight/.test(s) ? 350 : /extralight|ultralight|thin/.test(s) ? 200
    : /light/.test(s) ? 300 : 400;
  return { fontWeight: weight, fontStyle: /italic|oblique/.test(s) ? "italic" : "normal" } as const;
}

// Edit one caption style (new or saved). examples = pictures from the video it was recreated from.
export default function CaptionEditor({ style, examples, fonts, schema, setSchema, connected, busy, setBusy, onSaved, onBack }: {
  style: Style; examples?: string[]; fonts: Font[]; schema: Schema | null; setSchema: (s: Schema) => void;
  connected: boolean; busy: string; setBusy: (s: string) => void; onSaved: (s: Style) => void; onBack: () => void;
}) {
  const [look, setLook] = useState<Look>(style.look);
  const [name, setName] = useState(style.name);
  const [naming, setNaming] = useState(false);                 // Save asks for the name first
  const [leaving, setLeaving] = useState(false);
  const [msg, setMsg] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const [boxW, setBoxW] = useState(400);
  const [boxH, setBoxH] = useState(225);
  const dragging = useRef(false);
  const [grid, setGrid] = useState(() => { try { return localStorage.getItem("editai.grid") === "on"; } catch { return false; } });
  useEffect(() => { try { localStorage.setItem("editai.grid", grid ? "on" : "off"); } catch { /* ignore */ } }, [grid]);

  const [advOpen, setAdvOpen] = useState(false);
  const frame = useTimelineFrame(connected);                    // the timeline's footage behind the preview
  useEffect(() => { if (frame && !style.id) setLook((l) => ({ ...l, aspect: frame.aspect })); }, [frame]);   // a new style starts in the timeline's shape

  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => { setBoxW(e.contentRect.width); setBoxH(e.contentRect.height); });
    ro.observe(box.current);
    return () => ro.disconnect();
  }, [look.aspect]);                     // the frame is a new element when the aspect changes

  const set = (p: Partial<Look>) => { setLook({ ...look, ...p }); setLeaving(false); };
  const styles = fonts.find((f) => f.family === look.font)?.styles ?? [look.style];
  const changed = JSON.stringify(look) !== JSON.stringify(style.look);

  // drag the sample text in the preview to place it (Text+ Center: 0..1, y counts from the bottom)
  const moveTo = (e: React.PointerEvent) => {
    const b = box.current!.getBoundingClientRect();
    const clamp = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000;
    set({ x: clamp((e.clientX - b.left) / b.width), y: clamp(1 - (e.clientY - b.top) / b.height) });
  };

  const save = async () => {
    if (!name.trim()) return;
    const r = await call("save_style", { id: style.id, name, look });
    if (r.ok) onSaved(r.result); else setMsg(r.error || "Could not save");
  };
  const back = () => { if (changed && !leaving) setLeaving(true); else onBack(); };
  const readTextplus = async () => {
    if (busy) return;
    setMsg(""); setBusy("Reading Text+ settings from Resolve…");
    const r = await call("read_textplus");
    setBusy("");
    if (r.ok) { setSchema(r.result); setMsg(`Read ${r.result.items.length} Text+ settings from "${r.result.read_from}".`); }
    else setMsg(r.error || "Could not read the Text+ settings");
  };
  const [home, setHome] = useState<Look | null>(null);         // what each reset goes back to
  useEffect(() => { call("new_look").then((r) => r.ok && setHome(r.result)); }, []);
  const reset = (what: string, ...keys: (keyof Look)[]) =>
    <Reset on={!!home && keys.some((k) => look[k] !== home[k])} what={what} to={() => home && set(Object.fromEntries(keys.map((k) => [k, home[k]])))} />;
  const pickFont = (family: string) => {                       // keep the weight when the new font has it
    const f = fonts.find((x) => x.family === family);
    set({ font: family, style: f?.styles.includes(look.style) ? look.style : f?.styles[0] ?? "Regular" });
  };
  const adv = look.adv ?? {};
  const vertical = look.aspect === "vertical";
  const sizeInput = <input type="range" min={0.03} max={0.2} step={0.005} value={look.size}
    onChange={(e) => set({ size: Number(e.target.value) })} />;
  const xInput = <input type="range" min={0} max={1} step={0.005} value={look.x} onChange={(e) => set({ x: Number(e.target.value) })} />;
  const posChips = POSITIONS.map(([name, y]) => (
    <Chip key={name} className={`chip ${Math.abs(look.y - y) < 0.02 && Math.abs(look.x - 0.5) < 0.02 ? "on" : ""}`}
      onClick={() => set({ x: 0.5, y })}>{name}</Chip>
  ));
  const preview = (
    <div className={`cap-preview ${vertical ? "vertical" : ""}`} ref={box}
      onPointerDown={(e) => { dragging.current = true; (e.target as HTMLElement).setPointerCapture?.(e.pointerId); moveTo(e); }}
      onPointerMove={(e) => dragging.current && moveTo(e)}
      onPointerUp={() => { dragging.current = false; }}>
      {frame && <img className="cap-bg" src={frame.image} alt="" />}
      {grid && <Grid />}
      <SampleText text={sampleText(look)} adv={adv} items={schema?.items ?? []} w={boxW} h={boxH} sizePx={look.size * boxW}
        color={look.color} pos={{ left: `${look.x * 100}%`, top: `${(1 - look.y) * 100}%` }}
        base={{ fontFamily: `"${look.font}", sans-serif`, fontSize: `${look.size * boxW}px`, ...cssFor(look.style) }} />
      <PlatformOverlay platform={look.platform ?? "none"} w={boxW} h={boxH} />
    </div>
  );
  return (
    <div className="body">
      <div className="row cap-head">
        <Btn className="btn ghost" onClick={back}>{leaving ? "Discard changes?" : "← Styles"}</Btn>
        <b>{style.id ? style.name : "New caption style"}</b>
        {!naming && <Btn className="btn primary" onClick={() => { setMsg(""); setNaming(true); }}>Save…</Btn>}
      </div>
      {naming && <div className="card cap-naming">
        <b>Name this caption style</b>
        <div className="row cap-head">
          <input className="name" autoFocus value={name} maxLength={60} placeholder="e.g. White with shadow" onFocus={(e) => e.target.select()}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") { setName(style.name); setNaming(false); } }} />
          <Btn className="btn primary" disabled={!name.trim()} onClick={save}>Save</Btn>
          <Btn className="btn ghost" onClick={() => { setName(style.name); setNaming(false); }}>Cancel</Btn>
        </div>
      </div>}
      {msg && <div className="card bad">{msg}</div>}
      {!!examples?.length && <>
        <small className="muted">From your video. Compare it with the preview below and adjust what's off (the font is the closest installed one).</small>
        <img className="cap-example" src={examples[0]} />
      </>}
      <div className="ed-cols"><div className="ed-view">
      <div className="row">App
        {PLATFORMS.map(([p, name]) => (
          <Chip key={p} className={`chip ${(look.platform ?? "none") === p ? "on" : ""}`}
            onClick={() => set({ platform: p, ...(p === "instagram" || p === "tiktok" ? { aspect: "vertical" as const } : {}) })}>
            {name}
          </Chip>
        ))}
        {reset("App", "platform")}
      </div>
      <div className="row">Frame
        {(["horizontal", "vertical"] as const).map((a) => (
          <Chip key={a} className={`chip ${look.aspect === a ? "on" : ""}`} onClick={() => set({ aspect: a })}>
            {a === "horizontal" ? "Horizontal 16:9" : "Vertical 9:16"}
          </Chip>
        ))}
        {reset("Frame", "aspect")}
      </div>
      <div className="row">Grid
        <Chip className={`chip ${grid ? "on" : ""}`} onClick={() => setGrid(true)}>On</Chip>
        <Chip className={`chip ${!grid ? "on" : ""}`} onClick={() => setGrid(false)}>Off</Chip>
        <Reset on={grid} what="Grid" to={() => setGrid(false)} />
      </div>
      {vertical ? (
        // vertical frame: position (X and Y as upright sliders + Top/Middle/Bottom) on the left, Size upright on the
        // right; on all three, dragging the dot UP increases the value. The caption moves in the frame meanwhile.
        <div className="cap-stage">
          <div className="cap-side left">
            <div className="v-pair">
              {([["X", "x"], ["Y", "y"]] as const).map(([label, k]) => (
                <label key={k} className="side-ctl v">{label}<span className="val">{look[k].toFixed(3)}</span>{reset(label, k)}
                  <input type="range" className="v-range" min={0} max={1} step={0.005} value={look[k]}
                    onChange={(e) => set({ [k]: Number(e.target.value) })} />
                </label>
              ))}
            </div>
            <div className="side-pos">{posChips}</div>
          </div>
          {preview}
          <div className="cap-side right">
            <label className="side-ctl v">Size<span className="val">{look.size.toFixed(3)}</span>{reset("Size", "size")}
              <input type="range" className="v-range" min={0.03} max={0.2} step={0.005} value={look.size}
                onChange={(e) => set({ size: Number(e.target.value) })} />
            </label>
          </div>
        </div>
      ) : preview}
      <small className="muted">{look.platform && look.platform !== "none" ? "The app's buttons and post text are drawn on top (approximate layout) so you can keep captions clear of them. " : ""}Drag the text or use X / Y (0 = left / bottom, 1 = right / top). The preview is approximate; Resolve's own rendering decides.</small>

      </div><div className="ed-side">
      <div className="row">Font
        <select value={look.font} onChange={(e) => pickFont(e.target.value)}>
          {!fonts.some((f) => f.family === look.font) && <option>{look.font}</option>}
          {fonts.map((f) => <option key={f.family} value={f.family}>{f.family}</option>)}
        </select>
        <Reset on={!!home && look.font !== home.font} what="Font" to={() => home && pickFont(home.font)} />
        <select value={look.style} onChange={(e) => set({ style: e.target.value })}>
          {styles.map((s) => <option key={s}>{s}</option>)}
        </select>
        <Reset on={!!home && look.style !== home.style && styles.includes(home.style)} what="Font weight" to={() => home && set({ style: home.style })} />
      </div>
      {!vertical && <>
        <label className="row">Size{sizeInput}<span className="val">{look.size.toFixed(3)}</span>{reset("Size", "size")}</label>
        <div className="row">Position{posChips}{reset("Position", "x", "y")}</div>
        <label className="row">X{xInput}<span className="val">{look.x.toFixed(3)}</span>{reset("X", "x")}</label>
        <label className="row">Y
          <input type="range" min={0} max={1} step={0.005} value={look.y} onChange={(e) => set({ y: Number(e.target.value) })} />
          <span className="val">{look.y.toFixed(3)}</span>{reset("Y", "y")}
        </label>
      </>}
      <label className="row">Color
        <input type="color" value={look.color} onChange={(e) => set({ color: e.target.value })} />
        <span className="val">{look.color}</span>{reset("Color", "color")}
      </label>
      <div className="row">Capitals
        {CASES.map(([c, label]) => <Chip key={c} className={`chip ${look.case === c ? "on" : ""}`} onClick={() => set({ case: c })}>{label}</Chip>)}
        {reset("Capitals", "case")}
      </div>
      <label className="row">Letters per caption
        <input type="range" min={4} max={40} step={1} value={look.max_chars} onChange={(e) => set({ max_chars: Number(e.target.value) })} />
        <span className="val">{look.max_chars}</span>{reset("Letters per caption", "max_chars")}
      </label>
      <div className="head ce-text-head">Caption text</div>
      {TEXT_ROWS.map(([k, label, what]) => {
        const t: TextOpts = { ...TEXT_DEFAULTS, ...look.text }, h: TextOpts = { ...TEXT_DEFAULTS, ...home?.text };
        return (
          <div key={k} className="row ce-text" title={what}>{label}
            <Chip className={`chip ce-${k} ${t[k] ? "on" : ""}`} onClick={() => set({ text: { ...t, [k]: true } })}>On</Chip>
            <Chip className={`chip ce-${k}-off ${!t[k] ? "on" : ""}`} onClick={() => set({ text: { ...t, [k]: false } })}>Off</Chip>
            <Reset on={!!home && t[k] !== h[k]} what={label} to={() => set({ text: { ...t, [k]: h[k] } })} />
            <small className="muted">{what}</small>
          </div>);
      })}
      <small className="muted ce-example">Example: <b>{example({ ...TEXT_DEFAULTS, ...look.text })}</b> · used when captions are made with this style; each edit can still change it</small>
      <Btn className="btn adv-toggle" onClick={() => setAdvOpen(!advOpen)}>
        {advOpen ? "▾" : "▸"} Advanced Text+ settings{Object.keys(adv).length ? ` (${Object.keys(adv).length} changed)` : ""}
      </Btn>
      {advOpen && (schema
        ? <AdvancedText schema={schema} adv={adv} onChange={(a) => set({ adv: a })} connected={connected}
            busy={!!busy} onRead={readTextplus} />
        : <div className="card muted">Loading Text+ settings…</div>)}

      {changed && <div className="row"><Btn className="btn" onClick={() => { setLook(style.look); setName(style.name); setLeaving(false); }}>Revert</Btn></div>}
      {busy && <div className="card"><Progress text={busy} /></div>}
      </div></div>
    </div>
  );
}
