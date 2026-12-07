import { useEffect, useRef, useState } from "react";
import { Style, call } from "./GradeEditor";
import { fileUrl } from "./Workflow";
import { Btn } from "./ui";

const VERT = `#version 300 es
in vec2 p; out vec2 uv; void main() { uv = vec2(p.x, 1. - p.y); gl_Position = vec4(p * 2. - 1., 0, 1); }`;
const frag = (n: number) => `#version 300 es
precision highp float; precision highp sampler3D; in vec2 uv; out vec4 o; uniform sampler2D pic; uniform sampler3D look;
void main() { vec3 c = texture(pic, uv).rgb; o = vec4(texture(look, (c * ${n - 1}. + .5) / ${n}.).rgb, 1); }`;

// A .cube file (red changes fastest, like a 3D texture) -> size + values.
export function readCube(text: string) {
  const n = Number(/LUT_3D_SIZE\s+(\d+)/.exec(text)?.[1]);
  const nums = text.split("\n").filter((l) => /^\s*[-\d.]/.test(l)).flatMap((l) => l.trim().split(/\s+/).map(Number));
  if (!n || nums.length !== n * n * n * 3) throw new Error("That look could not be read.");
  return { n, data: new Float32Array(nums) };
}

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

// Before and after, side by side: the video plays once, and the "after" side redraws each of its frames with the style's colors.
export default function ColorPreview({ style, path, onBack, onOther }: { style: Style; path: string; onBack: () => void; onOther: () => void }) {
  const video = useRef<HTMLVideoElement>(null), canvas = useRef<HTMLCanvasElement>(null);
  const [msg, setMsg] = useState("");
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const [len, setLen] = useState(0);
  const [tall, setTall] = useState(false);

  useEffect(() => {
    const v = video.current!, c = canvas.current!;
    const g = c.getContext("webgl2", { preserveDrawingBuffer: true });
    if (!g) { setMsg("This PC can't show the preview (no WebGL)."); return; }
    let stop = false, cube: { n: number; data: Float32Array } | null = null;
    const p = g.createProgram()!;
    for (const [type, text] of [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, frag(33)]] as const) {
      const s = g.createShader(type)!; g.shaderSource(s, text); g.compileShader(s); g.attachShader(p, s);
    }
    const ready = call("cube", { id: style.id }).then((r) => {
      if (!r.ok) throw new Error(r.error);
      cube = readCube(r.result);
      if (cube.n !== 33) {                                         // the shader is built for the cube's own size
        const s = g.createShader(g.FRAGMENT_SHADER)!; g.shaderSource(s, frag(cube.n)); g.compileShader(s);
        g.getAttachedShaders(p)?.filter((x) => g.getShaderParameter(x, g.SHADER_TYPE) === g.FRAGMENT_SHADER).forEach((x) => g.detachShader(p, x));
        g.attachShader(p, s);
      }
      g.linkProgram(p); g.useProgram(p);
      g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), g.STATIC_DRAW);
      const a = g.getAttribLocation(p, "p"); g.enableVertexAttribArray(a); g.vertexAttribPointer(a, 2, g.FLOAT, false, 0, 0);
      for (const [unit, kind, name] of [[0, g.TEXTURE_2D, "pic"], [1, g.TEXTURE_3D, "look"]] as const) {
        g.activeTexture(g.TEXTURE0 + unit); g.bindTexture(kind, g.createTexture()); g.uniform1i(g.getUniformLocation(p, name), unit);
        for (const k of [g.TEXTURE_WRAP_S, g.TEXTURE_WRAP_T, g.TEXTURE_WRAP_R]) if (kind === g.TEXTURE_3D || k !== g.TEXTURE_WRAP_R) g.texParameteri(kind, k, g.CLAMP_TO_EDGE);
        g.texParameteri(kind, g.TEXTURE_MIN_FILTER, g.LINEAR); g.texParameteri(kind, g.TEXTURE_MAG_FILTER, g.LINEAR);
      }
      g.activeTexture(g.TEXTURE1); g.texImage3D(g.TEXTURE_3D, 0, g.RGB16F, cube.n, cube.n, cube.n, 0, g.RGB, g.FLOAT, cube.data);
    }).catch((e) => setMsg(String(e.message || e) || "That look could not be read."));
    const draw = () => {
      if (stop || !cube || v.readyState < 2) return;
      if (c.width !== v.videoWidth) { c.width = v.videoWidth; c.height = v.videoHeight; g.viewport(0, 0, c.width, c.height); }
      try { g.activeTexture(g.TEXTURE0); g.texImage2D(g.TEXTURE_2D, 0, g.RGB, g.RGB, g.UNSIGNED_BYTE, v); }
      catch { setMsg("This video can't be shown with the colors (Chromium refused it)."); stop = true; return; }
      g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
    };
    const loop = () => { draw(); if (!stop) v.requestVideoFrameCallback(loop); };
    v.requestVideoFrameCallback(loop);
    const once = () => { ready.then(draw); setLen(v.duration || 0); setTall(v.videoHeight > v.videoWidth); };
    const tick = () => { setT(v.currentTime); if (v.paused) ready.then(draw); };
    v.addEventListener("loadeddata", once); v.addEventListener("seeked", tick); v.addEventListener("timeupdate", tick);
    return () => { stop = true; v.removeEventListener("loadeddata", once); v.removeEventListener("seeked", tick); v.removeEventListener("timeupdate", tick); v.pause(); };
  }, [path, style.id]);

  const play = () => { const v = video.current!; if (v.paused) v.play(); else v.pause(); };
  return (
    <div className="body narrow cp">
      <div className="row cap-head">
        <Btn className="btn ghost" onClick={onBack}>← Styles</Btn><b>Preview: {style.name}</b>
        <Btn className="btn tiny" onClick={onOther}>Other video</Btn>
      </div>
      {msg && <div className="card bad">{msg}</div>}
      <div className={`cp-pair ${tall ? "tall" : ""}`}>
        <figure><figcaption>Before</figcaption>
          <video ref={video} src={fileUrl(path)} loop muted playsInline onClick={play} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
            onError={() => setMsg("This video can't be played here (moved file or a format Chromium can't play).")} /></figure>
        <figure><figcaption>After</figcaption><canvas ref={canvas} onClick={play} /></figure>
      </div>
      <div className="row cp-bar">
        <Btn className="btn primary cp-play" onClick={play}>{playing ? "❚❚ Pause" : "▶ Play"}</Btn>
        <input type="range" min={0} max={len || 1} step={0.01} value={t} onChange={(e) => { video.current!.currentTime = Number(e.target.value); setT(Number(e.target.value)); }} />
        <small className="muted">{clock(t)} / {clock(len)}</small>
      </div>
      {style.resolve && <small className="muted">Made in Resolve: the preview shows its colors only. Windows, blur and other effects appear when it's on your timeline.</small>}
      <small className="muted">The video stays on this PC and isn't changed.</small>
    </div>
  );
}
