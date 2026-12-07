import { useEffect, useMemo, useRef, useState } from "react";
import Reset from "./Reset";
import { Curve, Grade, HueCurve, Pts, SIZE, Wheel, cube, hueOf, isHue, lut, neutral, table } from "./grade";
import { Btn, Chip } from "./ui";

export type Style = { id?: string; name: string; look: Grade; video?: string; thumb?: string; resolve?: boolean };  // resolve: made on the Color page, has no look
export type Clip = { path: string; name: string; frames: string[]; hdr: boolean };
export const call = (cmd: string, args?: unknown) => window.editai.color(cmd, args);

const VERT = `#version 300 es
in vec2 p; out vec2 uv; void main() { uv = vec2(p.x, 1. - p.y); gl_Position = vec4(p * 2. - 1., 0, 1); }`;
const FRAG = `#version 300 es
precision highp float; precision highp sampler3D; in vec2 uv; out vec4 o; uniform sampler2D pic; uniform sampler3D look; uniform bool raw;
void main() { vec3 c = texture(pic, uv).rgb; o = vec4(raw ? c : texture(look, (c * ${SIZE - 1}. + .5) / ${SIZE}.).rgb, 1); }`;

// The picture with the grade on it, drawn by the graphics card.
function Picture({ src, grade, raw, canvas, onPick }: {
  src: string; grade: Grade; raw: boolean; canvas: React.RefObject<HTMLCanvasElement | null>; onPick?: (rgb: number[]) => void;
}) {
  const gl = useRef<WebGL2RenderingContext | null>(null), img = useRef<HTMLImageElement | null>(null);
  const [ready, setReady] = useState(0);
  const [bad, setBad] = useState(false);
  useEffect(() => {
    const g = canvas.current!.getContext("webgl2", { preserveDrawingBuffer: true });
    if (!g) { setBad(true); return; }
    const p = g.createProgram()!;
    for (const [type, text] of [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, FRAG]] as const) {
      const s = g.createShader(type)!; g.shaderSource(s, text); g.compileShader(s); g.attachShader(p, s);
    }
    g.linkProgram(p); g.useProgram(p);
    g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), g.STATIC_DRAW);
    const a = g.getAttribLocation(p, "p"); g.enableVertexAttribArray(a); g.vertexAttribPointer(a, 2, g.FLOAT, false, 0, 0);
    for (const [unit, kind, name] of [[0, g.TEXTURE_2D, "pic"], [1, g.TEXTURE_3D, "look"]] as const) {
      g.activeTexture(g.TEXTURE0 + unit); g.bindTexture(kind, g.createTexture()); g.uniform1i(g.getUniformLocation(p, name), unit);
      for (const k of [g.TEXTURE_WRAP_S, g.TEXTURE_WRAP_T, g.TEXTURE_WRAP_R]) if (kind === g.TEXTURE_3D || k !== g.TEXTURE_WRAP_R) g.texParameteri(kind, k, g.CLAMP_TO_EDGE);
      g.texParameteri(kind, g.TEXTURE_MIN_FILTER, g.LINEAR); g.texParameteri(kind, g.TEXTURE_MAG_FILTER, g.LINEAR);
    }
    gl.current = g;
  }, []);
  useEffect(() => {
    let here = true; const i = new Image();
    i.onload = () => {
      const g = gl.current, c = canvas.current;
      if (!here || !g || !c) return;
      img.current = i; c.width = i.width; c.height = i.height; c.style.setProperty("--ar", String(i.width / i.height)); g.viewport(0, 0, i.width, i.height);
      g.activeTexture(g.TEXTURE0); g.texImage2D(g.TEXTURE_2D, 0, g.RGB, g.RGB, g.UNSIGNED_BYTE, i); setReady((n) => n + 1);
    };
    i.src = src;
    return () => { here = false; };
  }, [src]);
  useEffect(() => {
    const g = gl.current;
    if (!g || !ready) return;
    g.activeTexture(g.TEXTURE1); g.texImage3D(g.TEXTURE_3D, 0, g.RGB16F, SIZE, SIZE, SIZE, 0, g.RGB, g.FLOAT, lut(grade));
    g.uniform1i(g.getUniformLocation(g.getParameter(g.CURRENT_PROGRAM), "raw"), raw ? 1 : 0);
    g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
  }, [ready, grade, raw]);
  const pick = (e: React.MouseEvent) => {
    if (!onPick || !img.current) return;
    const b = e.currentTarget.getBoundingClientRect(), c = document.createElement("canvas"), i = img.current;
    c.width = c.height = 1;
    const x = c.getContext("2d")!;
    x.drawImage(i, (e.clientX - b.left) / b.width * i.width - 2, (e.clientY - b.top) / b.height * i.height - 2, 5, 5, 0, 0, 1, 1);
    onPick([...x.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v / 255));
  };
  return <>{bad && <div className="card bad">This PC can't show the preview (no WebGL).</div>}
    <canvas ref={canvas} className={onPick ? "pick" : ""} onClick={pick} /></>;
}

// ---- one slider; double-click puts it back ----
function Slide({ name, v, min, max, home, step, set }: { name: string; v: number; min: number; max: number; home: number; step: number; set: (v: number) => void }) {
  return (
    <label className={`gr-sl ${Math.abs(v - home) > 1e-6 ? "set" : ""}`} title="Double-click to reset" onDoubleClick={() => set(home)}>
      <span>{name}</span><input type="range" min={min} max={max} step={step} value={v} onChange={(e) => set(Number(e.target.value))} />
      <span className="val">{step < 1 ? v.toFixed(2) : Math.round(v)}</span>
      <Reset on={Math.abs(v - home) > 1e-6} what={name} to={() => set(home)} />
    </label>
  );
}

// ---- a color wheel (drag the dot toward a color) with a brightness slider under it ----
const ANGLE = [105, 225, 345].map((d) => d * Math.PI / 180);           // where red, green and blue sit
function ColorWheel({ name, v, color, master, set }: { name: string; v: Wheel; color: number; master: number; set: (v: Wheel) => void }) {
  const at = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const pos = (f: (a: number) => number) => ANGLE.reduce((s, a, i) => s + v[i] * f(a), 0) * 2 / 3 / color;
  const x = pos(Math.cos), y = pos(Math.sin), shown = Math.max(1, Math.hypot(x, y));
  const move = (e: React.PointerEvent) => {
    const s = at.current;
    if (!s) return;
    const size = e.currentTarget.getBoundingClientRect().width / 2;
    let nx = s.x + (e.clientX - s.px) / size * 0.5, ny = s.y - (e.clientY - s.py) / size * 0.5;       // half speed, for fine moves
    const far = Math.max(1, Math.hypot(nx, ny)); nx /= far; ny /= far;
    set([...ANGLE.map((a) => (nx * Math.cos(a) + ny * Math.sin(a)) * color), v[3]] as Wheel);
  };
  const end = () => { at.current = null; };
  return (
    <div className="gr-wheel">
      <span className="gr-name">{name}<Reset on={v.slice(0, 3).some((c) => Math.abs(c) > 1e-6)} what={`${name} color`} to={() => set([0, 0, 0, v[3]])} /></span>
      <div className="gr-disc" title="Double-click to reset" onDoubleClick={() => set([0, 0, 0, v[3]])}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); at.current = { x, y, px: e.clientX, py: e.clientY }; }}
        onPointerMove={move} onPointerUp={end} onPointerCancel={end}>
        <i style={{ left: `${50 + x / shown * 44}%`, top: `${50 - y / shown * 44}%` }} />
      </div>
      <span className="gr-master"><input type="range" min={-master} max={master} step={0.002} value={v[3]} title="Brightness · double-click to reset"
        onChange={(e) => set([v[0], v[1], v[2], Number(e.target.value)])} onDoubleClick={() => set([v[0], v[1], v[2], 0])} />
        <Reset on={Math.abs(v[3]) > 1e-6} what={`${name} brightness`} to={() => set([v[0], v[1], v[2], 0])} /></span>
    </div>
  );
}

// ---- curve: click to add a point, drag it, double-click it to remove it ----
function CurveBox({ pts, set, range, wrap, kind }: { pts: Pts; set: (p: Pts) => void; range: [number, number]; wrap?: boolean; kind: string }) {
  const box = useRef<SVGSVGElement>(null), drag = useRef(-1), fresh = useRef(0);
  const [lo, hi] = range, Y = (v: number) => 100 - (v - lo) / (hi - lo) * 100;
  const clamp = (v: number, a: number, z: number) => Math.min(z, Math.max(a, v));
  const spot = (e: React.MouseEvent): [number, number] => {
    const b = box.current!.getBoundingClientRect();
    return [clamp((e.clientX - b.left) / b.width, 0, 1), clamp(hi - (e.clientY - b.top) / b.height * (hi - lo), lo, hi)];
  };
  const hit = (e: React.MouseEvent) => {
    const [x, y] = spot(e), b = box.current!.getBoundingClientRect();
    return pts.findIndex((p) => Math.hypot((p[0] - x) * b.width, (Y(p[1]) - Y(y)) / 100 * b.height) < 11);
  };
  const down = (e: React.PointerEvent) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    let i = hit(e);
    if (i < 0) {
      const s = spot(e);
      i = pts.findIndex((p) => p[0] > s[0]);
      if (i < 0) i = pts.length;
      set([...pts.slice(0, i), s, ...pts.slice(i)]);
      fresh.current = e.timeStamp;
    }
    drag.current = i;
  };
  const move = (e: React.PointerEvent) => {
    const i = drag.current;
    if (i < 0 || !pts[i]) return;
    const [x, y] = spot(e), a = i ? pts[i - 1][0] + 0.01 : 0, z = i < pts.length - 1 ? pts[i + 1][0] - 0.01 : 1;
    set(pts.map((p, n) => (n === i ? [clamp(x, a, z), y] : p)));
  };
  const remove = (e: React.MouseEvent) => {
    const i = hit(e);
    if (e.timeStamp - fresh.current < 600) return;                     // a double-click on an empty spot just added this one
    if (i >= 0 && (wrap ? pts.length > 3 : i > 0 && i < pts.length - 1)) set(pts.filter((_, n) => n !== i));
  };
  const end = () => { drag.current = -1; };
  const t = table(pts, wrap), path = Array.from({ length: 129 }, (_, i) => `${i ? "L" : "M"}${i / 1.28} ${Y(clamp(t[i * 4], lo, hi))}`).join("");
  return (
    <div className={`gr-curve ${kind}`}>
      <svg ref={box} viewBox="0 0 100 100" preserveAspectRatio="none" onPointerDown={down} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onDoubleClick={remove}>
        {[25, 50, 75].map((v) => <g key={v}><line x1={v} x2={v} y1={0} y2={100} /><line y1={v} y2={v} x1={0} x2={100} /></g>)}
        <path d={path} />
      </svg>
      {pts.map((p, i) => <i key={i} style={{ left: `${p[0] * 100}%`, top: `${Y(p[1])}%` }} />)}
    </div>
  );
}

const PAGES = ["Wheels", "Log", "Curves", "Hue", "Mixer"] as const;
type Page = typeof PAGES[number];
const CURVES: [Curve, string][] = [["luma", "All"], ["red", "Red"], ["green", "Green"], ["blue", "Blue"]];
const HUES: [HueCurve, string][] = [["hueHue", "Hue → Hue"], ["hueSat", "Hue → Sat"], ["hueLum", "Hue → Light"],
  ["lumSat", "Light → Sat"], ["satSat", "Sat → Sat"], ["satLum", "Sat → Light"]];
const PARTS: Record<Page, (keyof Grade)[]> = {
  Wheels: ["lift", "gamma", "gain", "offset", "temp", "tint", "contrast", "pivot", "shadows", "highlights", "boost", "sat", "hue"],
  Log: ["low", "mid", "high", "lowRange", "highRange"], Curves: ["curves"], Hue: ["hues"], Mixer: ["mixer"] };
const NEUTRAL = neutral();
const differs = (a: unknown, b: unknown) => JSON.stringify(a) !== JSON.stringify(b);
const touched = (g: Grade, p: Page) => PARTS[p].some((k) => differs(g[k], NEUTRAL[k]));
type Single = "temp" | "tint" | "contrast" | "pivot" | "shadows" | "highlights" | "boost" | "sat" | "hue" | "lowRange" | "highRange";
type Round = "lift" | "gamma" | "gain" | "offset" | "low" | "mid" | "high";

// Color one video; the settings are saved as a style. from = the finished video it was started from.
export default function GradeEditor({ style, clip, from, onSaved, onBack }: {
  style: Style; clip: Clip; from?: Clip; onSaved: (s: Style) => void; onBack: () => void;
}) {
  const [g, setG] = useState<Grade>(() => ({ ...neutral(), ...style.look }));
  const [page, setPage] = useState<Page>("Wheels");
  const [curve, setCurve] = useState<Curve>("luma");
  const [hueK, setHueK] = useState<HueCurve>("hueSat");
  const [frame, setFrame] = useState(Math.floor(clip.frames.length / 2));
  const [raw, setRaw] = useState(false);
  const [tall, setTall] = useState(false);
  const [name, setName] = useState(style.name);
  const [naming, setNaming] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [msg, setMsg] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  const start = useMemo(() => JSON.stringify(g), []);
  useEffect(() => { const i = new Image(); i.onload = () => setTall(i.height > i.width); i.src = clip.frames[0]; }, []);
  const put = (p: Partial<Grade>) => { setG((old) => ({ ...old, ...p })); setLeaving(false); };
  const slide = (k: Single, label: string, min: number, max: number, step = 1) =>
    <Slide key={k} name={label} v={g[k]} min={min} max={max} step={step} home={NEUTRAL[k]} set={(v) => put({ [k]: v })} />;
  const wheel = (k: Round, label: string, color: number, master: number) =>
    <ColorWheel key={k} name={label} v={g[k]} color={color} master={master} set={(v) => put({ [k]: v })} />;

  const save = async () => {
    if (!name.trim()) return;
    setRaw(false);
    await new Promise((r) => setTimeout(r, 60));                       // the picture is drawn with the grade on it
    const c = canvas.current!, small = document.createElement("canvas"), k = 320 / Math.max(c.width, c.height);
    small.width = Math.round(c.width * k); small.height = Math.round(c.height * k);
    small.getContext("2d")!.drawImage(c, 0, 0, small.width, small.height);
    const r = await call("save", { id: style.id, name, look: g, video: clip.path, thumb: small.toDataURL("image/jpeg", 0.85), cube: cube(g) });
    if (r.ok) onSaved(r.result); else setMsg(r.error || "Could not save");
  };
  const back = () => { if ((from || JSON.stringify(g) !== start) && !leaving) setLeaving(true); else onBack(); };
  const cancel = () => { setName(style.name); setNaming(false); };
  const pickHue = (rgb: number[]) => {                                 // clicking a color in the picture adds its point to the curve
    const h = hueOf(rgb[0], rgb[1], rgb[2]), p = g.hues[hueK];
    if (Math.max(...rgb) - Math.min(...rgb) < 0.03) { setMsg("That spot is gray. Click something with a color."); return; }
    setMsg("");
    if (p.some((q) => Math.abs(q[0] - h) < 0.02)) return;
    const v = table(p, true)[Math.round(h * 512)];
    put({ hues: { ...g.hues, [hueK]: [...p, [h, v] as [number, number]].sort((a, b) => a[0] - b[0]) } });
  };
  const hold = { onPointerDown: () => setRaw(true), onPointerUp: () => setRaw(false), onPointerLeave: () => setRaw(false) };

  return (
    <div className={`body gr ${tall ? "tall" : ""}`}>
      <div className="row cap-head">
        <Btn className="btn ghost" onClick={back}>{leaving ? "Discard changes?" : "← Styles"}</Btn>
        <b>{style.id ? style.name : "New color style"}</b>
        {!naming && <Btn className="btn primary" onClick={() => { setMsg(""); setNaming(true); }}>Save…</Btn>}
      </div>
      {naming && <div className="card cap-naming">
        <b>Name this color style</b>
        <div className="row cap-head">
          <input className="name" autoFocus value={name} maxLength={60} placeholder="e.g. Warm evening" onFocus={(e) => e.target.select()}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") cancel(); }} />
          <Btn className="btn primary" disabled={!name.trim()} onClick={save}>Save</Btn>
          <Btn className="btn ghost" onClick={cancel}>Cancel</Btn>
        </div>
      </div>}
      {msg && <div className="card bad">{msg}</div>}
      {clip.hdr && <div className="card bad">This is an HDR video. Its colors can look different in Resolve.</div>}
      <div className="gr-stage">
        <div className="gr-view">
          <div className="gr-pics">
            <Picture src={clip.frames[frame]} grade={g} raw={raw} canvas={canvas} onPick={page === "Hue" && isHue(hueK) ? pickHue : undefined} />
            {from && <img src={from.frames[Math.floor(from.frames.length / 2)]} title="The finished video" />}
          </div>
          <div className="row">
            {clip.frames.length > 1 && <input type="range" title="Other moments of the video" min={0} max={clip.frames.length - 1} value={frame} onChange={(e) => setFrame(Number(e.target.value))} />}
            <Chip className={`chip ${raw ? "on" : ""}`} title="Hold to see it without the color" {...hold}>Before</Chip>
          </div>
        </div>
        <div className="gr-side">
          <div className="row wrap">{PAGES.map((p) => <Chip key={p} className={`chip ${p === page ? "on" : ""} ${touched(g, p) ? "used" : ""}`} onClick={() => setPage(p)}>{p}</Chip>)}</div>
          <div className="gr-panel">
            {page === "Wheels" && <>
              <div className="gr-wheels">{wheel("lift", "Lift", 0.15, 0.3)}{wheel("gamma", "Gamma", 0.25, 0.5)}{wheel("gain", "Gain", 0.4, 0.8)}{wheel("offset", "Offset", 0.15, 0.3)}</div>
              {slide("temp", "Temp", -4000, 4000, 10)}{slide("tint", "Tint", -100, 100)}{slide("contrast", "Contrast", 0, 2, 0.01)}{slide("pivot", "Pivot", 0, 1, 0.005)}
              {slide("shadows", "Shadows", -100, 100)}{slide("highlights", "Highlights", -100, 100)}{slide("boost", "Color boost", -100, 100)}
              {slide("sat", "Saturation", 0, 100)}{slide("hue", "Hue", 0, 100)}
            </>}
            {page === "Log" && <>
              <div className="gr-wheels">{wheel("low", "Shadow", 0.2, 0.3)}{wheel("mid", "Midtone", 0.2, 0.3)}{wheel("high", "Highlight", 0.2, 0.3)}</div>
              {slide("lowRange", "Low range", 0.05, 0.6, 0.005)}{slide("highRange", "High range", 0.3, 0.95, 0.005)}
            </>}
            {page === "Curves" && <>
              <div className="row wrap">{CURVES.map(([k, n]) => <Chip key={k} className={`chip ${k === curve ? "on" : ""}`} onClick={() => setCurve(k)}>{n}</Chip>)}
                <Reset on={differs(g.curves[curve], NEUTRAL.curves[curve])} what={`the ${CURVES.find((c) => c[0] === curve)![1]} curve`} to={() => put({ curves: { ...g.curves, [curve]: neutral().curves[curve] } })} /></div>
              <CurveBox key={curve} kind={curve} pts={g.curves[curve]} range={[0, 1]} set={(p) => put({ curves: { ...g.curves, [curve]: p } })} />
              <small className="muted">Click to add a point, double-click a point to remove it.</small>
            </>}
            {page === "Hue" && <>
              <div className="row wrap">{HUES.map(([k, n]) => <Chip key={k} className={`chip ${k === hueK ? "on" : ""}`} onClick={() => setHueK(k)}>{n}</Chip>)}
                <Reset on={differs(g.hues[hueK], NEUTRAL.hues[hueK])} what={HUES.find((c) => c[0] === hueK)![1]} to={() => put({ hues: { ...g.hues, [hueK]: neutral().hues[hueK] } })} /></div>
              <CurveBox key={hueK} kind={`wide ${isHue(hueK) ? "huebar" : ""}`} pts={g.hues[hueK]} range={[-0.5, 0.5]} wrap={isHue(hueK)} set={(p) => put({ hues: { ...g.hues, [hueK]: p } })} />
              <small className="muted">{isHue(hueK) ? "Click a color in the picture to get its point, then drag that up or down." : "Drag a point up or down."}</small>
            </>}
            {page === "Mixer" && (["Red", "Green", "Blue"] as const).map((out, o) => (
              <div key={out} className="gr-mix"><small className="muted">{out} is made of</small>
                {["Red", "Green", "Blue"].map((n, i) => <Slide key={n} name={n} v={g.mixer[o][i]} min={-2} max={2} step={0.01} home={o === i ? 1 : 0}
                  set={(v) => put({ mixer: g.mixer.map((r, a) => r.map((x, b) => (a === o && b === i ? v : x)) as [number, number, number]) })} />)}
              </div>))}
            {touched(g, page) && <Btn className="btn tiny gr-reset" onClick={() => put(Object.fromEntries(PARTS[page].map((k) => [k, neutral()[k]])))}>Reset this page</Btn>}
          </div>
        </div>
      </div>
    </div>
  );
}
