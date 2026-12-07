// The color grading engine: settings -> one 3D LUT. The preview (WebGL) and Resolve (.cube file) use the same LUT.
export type Wheel = [number, number, number, number];                 // r, g, b, master (0 = untouched)
export type Pts = [number, number][];
export type Curve = "luma" | "red" | "green" | "blue";
export type HueCurve = "hueHue" | "hueSat" | "hueLum" | "lumSat" | "satSat" | "satLum";
export type Grade = {
  lift: Wheel; gamma: Wheel; gain: Wheel; offset: Wheel;
  low: Wheel; mid: Wheel; high: Wheel; lowRange: number; highRange: number;
  temp: number; tint: number; contrast: number; pivot: number; shadows: number; highlights: number; boost: number; sat: number; hue: number;
  mixer: [number, number, number][];
  curves: Record<Curve, Pts>; hues: Record<HueCurve, Pts>;
};

const w = (): Wheel => [0, 0, 0, 0];
const line = (): Pts => [[0, 0], [1, 1]];
const wheelOfHues = (): Pts => [0, 1, 2, 3, 4, 5].map((i) => [i / 6, 0]);
const flat = (): Pts => [[0, 0], [0.5, 0], [1, 0]];
export const neutral = (): Grade => ({
  lift: w(), gamma: w(), gain: w(), offset: w(), low: w(), mid: w(), high: w(), lowRange: 0.333, highRange: 0.55,
  temp: 0, tint: 0, contrast: 1, pivot: 0.435, shadows: 0, highlights: 0, boost: 0, sat: 50, hue: 50,
  mixer: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
  curves: { luma: line(), red: line(), green: line(), blue: line() },
  hues: { hueHue: wheelOfHues(), hueSat: wheelOfHues(), hueLum: wheelOfHues(), lumSat: flat(), satSat: flat(), satLum: flat() },
});
export const isHue = (k: HueCurve) => k.startsWith("hue");

// Smooth curve through the points that never overshoots them, as a table over 0..1. `wrap`: both ends meet (hue).
const STEPS = 512;
export function table(points: Pts, wrap = false): Float32Array {
  let p = [...points].sort((a, b) => a[0] - b[0]);
  if (wrap) { const l = p[p.length - 1], l2 = p[p.length - 2] ?? l, f = p[0], f2 = p[1] ?? f;
    p = [[l2[0] - 1, l2[1]], [l[0] - 1, l[1]], ...p, [f[0] + 1, f[1]], [f2[0] + 1, f2[1]]]; }
  p = p.filter((q, i) => !i || q[0] - p[i - 1][0] > 1e-6);
  const n = p.length, d: number[] = [], m: number[] = new Array(n).fill(0);
  for (let i = 0; i < n - 1; i++) d.push((p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0]));
  for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : 2 / (1 / d[i - 1] + 1 / d[i]);
  if (n > 1) { m[0] = d[0]; m[n - 1] = d[n - 2]; }
  const out = new Float32Array(STEPS + 1);
  for (let s = 0, i = 0; s <= STEPS; s++) {
    const x = s / STEPS;
    while (i < n - 2 && x > p[i + 1][0]) i++;
    if (n < 2 || x <= p[0][0]) { out[s] = p[0][1]; continue; }
    if (x >= p[n - 1][0]) { out[s] = p[n - 1][1]; continue; }
    const h = p[i + 1][0] - p[i][0], t = (x - p[i][0]) / h, t2 = t * t, t3 = t2 * t;
    out[s] = (2 * t3 - 3 * t2 + 1) * p[i][1] + (t3 - 2 * t2 + t) * h * m[i] + (3 * t2 - 2 * t3) * p[i + 1][1] + (t3 - t2) * h * m[i + 1];
  }
  return out;
}
const clamp = (v: number, a = 0, b = 1) => (v < a ? a : v > b ? b : v);
const look = (t: Float32Array, x: number) => { const f = clamp(x) * STEPS, i = Math.min(STEPS - 1, Math.floor(f)); return t[i] + (t[i + 1] - t[i]) * (f - i); };
const smooth = (a: number, b: number, x: number) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
const LR = 0.2126, LG = 0.7152, LB = 0.0722;
const luma = (r: number, g: number, b: number) => r * LR + g * LG + b * LB;

/** Hue 0..1 of a color (0 red, 1/3 green, 2/3 blue). */
export function hueOf(r: number, g: number, b: number) {
  const hi = Math.max(r, g, b), c = hi - Math.min(r, g, b);
  if (c < 1e-6) return 0;
  const h = hi === r ? (g - b) / c : hi === g ? 2 + (b - r) / c : 4 + (r - g) / c;
  return (h / 6 + 1) % 1;
}

/** Turns settings into a function that colors one pixel (values 0..1, written back into `c`). */
export function grader(g: Grade): (c: number[]) => void {
  const changed = (a: unknown, b: unknown) => JSON.stringify(a) !== JSON.stringify(b), n = neutral();
  const all = (x: Wheel, i: number) => x[i] + x[3];
  const lift = [0, 1, 2].map((i) => all(g.lift, i)), gain = [0, 1, 2].map((i) => Math.max(0, 1 + all(g.gain, i)));
  const power = [0, 1, 2].map((i) => 2 ** (-2 * all(g.gamma, i))), off = [0, 1, 2].map((i) => all(g.offset, i));
  const t = g.temp / 4000 * 0.22, q = g.tint / 100 * 0.16;             // warm = more red and less blue; tint + = magenta
  const bal = [1 + t + q / 2, 1 - q, 1 - t + q / 2], keep = 1 / luma(bal[0], bal[1], bal[2]);
  const zones = changed([g.low, g.mid, g.high], [n.low, n.mid, n.high]), lo = Math.min(g.lowRange, g.highRange - 0.05);
  const mix = changed(g.mixer, n.mixer), custom = changed(g.curves, n.curves), hues = changed(g.hues, n.hues);
  const cv = { l: table(g.curves.luma), c: [table(g.curves.red), table(g.curves.green), table(g.curves.blue)] };
  const hc = Object.fromEntries((Object.keys(g.hues) as HueCurve[]).map((k) => [k, table(g.hues[k], isHue(k))])) as Record<HueCurve, Float32Array>;
  const sat = g.sat / 50, boost = g.boost / 100, turn = (g.hue - 50) / 50 * Math.PI;
  return (c) => {
    for (let i = 0; i < 3; i++) {
      let v = c[i] * bal[i] * keep;
      v = v * gain[i] + lift[i] * (1 - v) + off[i];                    // gain moves the whites, lift the blacks, offset everything
      if (v > 0 && power[i] !== 1) v = v ** power[i];                  // gamma: the middle
      c[i] = (v - g.pivot) * g.contrast + g.pivot;
    }
    if (g.shadows || g.highlights) {
      const l = clamp(luma(c[0], c[1], c[2])), s = g.shadows / 100, h = g.highlights / 100;
      const k = (1 + s * (s > 0 ? 1.5 : 0.8) * (1 - l) ** 3) * (1 + 0.3 * h * l * l);
      c[0] *= k; c[1] *= k; c[2] *= k;
    }
    if (zones) {
      const l = luma(c[0], c[1], c[2]), a = 1 - smooth(lo - 0.15, lo + 0.15, l), b = smooth(g.highRange - 0.15, g.highRange + 0.15, l) * (1 - a), m = 1 - a - b;
      for (let i = 0; i < 3; i++) c[i] += a * all(g.low, i) + m * all(g.mid, i) + b * all(g.high, i);
    }
    if (mix) { const [r, gr, b] = c; for (let i = 0; i < 3; i++) c[i] = r * g.mixer[i][0] + gr * g.mixer[i][1] + b * g.mixer[i][2]; }
    if (custom) for (let i = 0; i < 3; i++) c[i] = look(cv.c[i], look(cv.l, c[i]));
    let l = luma(c[0], c[1], c[2]), rot = turn, k = sat;
    const chroma = Math.max(c[0], c[1], c[2]) - Math.min(c[0], c[1], c[2]);
    if (boost) k *= 1 + boost * (boost > 0 ? 1.5 : 1) * (1 - clamp(chroma * 1.4)) ;   // mostly the pale colors
    let lum = 1;
    if (hues) {
      const h = hueOf(c[0], c[1], c[2]), colored = clamp(chroma * 4);    // grays have no hue to act on
      rot += look(hc.hueHue, h) * Math.PI / 2;
      k *= Math.max(0, 1 + look(hc.hueSat, h) * 2) * Math.max(0, 1 + look(hc.lumSat, l) * 2) * Math.max(0, 1 + look(hc.satSat, chroma) * 2);
      lum = Math.max(0, 1 + look(hc.hueLum, h) * colored) * Math.max(0, 1 + look(hc.satLum, chroma));
    }
    if (rot || k !== 1 || lum !== 1) {
      let cb = (c[2] - l) / 1.8556 * k, cr = (c[0] - l) / 1.5748 * k;
      if (rot) { const s = Math.sin(rot), o = Math.cos(rot); [cb, cr] = [cb * o - cr * s, cb * s + cr * o]; }
      l *= lum; cb *= lum; cr *= lum;
      c[0] = l + 1.5748 * cr; c[2] = l + 1.8556 * cb; c[1] = (l - LR * c[0] - LB * c[2]) / LG;
    }
    for (let i = 0; i < 3; i++) c[i] = clamp(c[i]);
  };
}

export const SIZE = 33;
/** The whole look as a size³ table, red fastest (the order of .cube files and of WebGL 3D textures). */
export function lut(g: Grade, size = SIZE): Float32Array {
  const f = grader(g), out = new Float32Array(size ** 3 * 3), c = [0, 0, 0];
  let o = 0;
  for (let b = 0; b < size; b++) for (let gr = 0; gr < size; gr++) for (let r = 0; r < size; r++) {
    c[0] = r / (size - 1); c[1] = gr / (size - 1); c[2] = b / (size - 1);
    f(c);
    out[o++] = c[0]; out[o++] = c[1]; out[o++] = c[2];
  }
  return out;
}
export function cube(g: Grade): string {
  const t = lut(g), rows = [`LUT_3D_SIZE ${SIZE}`];
  for (let i = 0; i < t.length; i += 3) rows.push(`${t[i].toFixed(6)} ${t[i + 1].toFixed(6)} ${t[i + 2].toFixed(6)}`);
  return rows.join("\n") + "\n";
}

// ---- recreating the look of a finished video: ordinary settings that bring one picture's tones and color strength to another's ----
export type Stats = { q: number[][]; chroma: number };                 // per channel: dark, middle, bright; how colorful
export function stats(px: ArrayLike<number>): Stats {                  // RGBA bytes
  const ch: number[][] = [[], [], []]; let chroma = 0, n = 0;
  for (let i = 0; i + 3 < px.length; i += 4) {
    const r = px[i] / 255, g = px[i + 1] / 255, b = px[i + 2] / 255;
    ch[0].push(r); ch[1].push(g); ch[2].push(b);
    chroma += Math.max(r, g, b) - Math.min(r, g, b); n++;
  }
  return { q: ch.map((v) => { v.sort((a, b) => a - b); return [0.05, 0.5, 0.95].map((p) => v[Math.floor(p * (v.length - 1))] ?? 0); }), chroma: chroma / Math.max(1, n) };
}
export function match(from: Stats, to: Stats, sampleOf: ArrayLike<number>): Grade {
  const g = neutral(), lift: number[] = [], gain: number[] = [], gamma: number[] = [];
  for (let i = 0; i < 3; i++) {
    const [x0, x1, x2] = from.q[i], [y0, y1, y2] = to.q[i].map((v) => clamp(v, 0.002, 1));
    let e = 1;
    if (x2 - x0 > 0.05 && y2 - y0 > 0.05) {                            // the gamma that puts the middle where it belongs
      const want = (x1 - x0) / (x2 - x0); let a = 0.4, b = 2.5;        // out = (gain*x + lift*(1-x)) ^ (1/e)
      for (let k = 0; k < 40; k++) { e = (a + b) / 2; if ((y1 ** e - y0 ** e) / (y2 ** e - y0 ** e) > want) a = e; else b = e; }
    }
    const slope = clamp((y2 ** e - y0 ** e) / Math.max(0.05, x2 - x0), 0.3, 3), base = y0 ** e - slope * x0;
    lift.push(clamp(base, -0.4, 0.4)); gain.push(clamp(slope + base - 1, -0.7, 1.5)); gamma.push(clamp(Math.log2(e) / 2, -0.6, 0.6));
  }
  const wheel = (v: number[]): Wheel => { const m = (v[0] + v[1] + v[2]) / 3; return [v[0] - m, v[1] - m, v[2] - m, m].map((x) => Math.round(x * 1000) / 1000) as Wheel; };
  g.lift = wheel(lift); g.gain = wheel(gain); g.gamma = wheel(gamma);
  const f = grader(g), px = Array.from(sampleOf), c = [0, 0, 0];       // how colorful it is after that, so saturation does the rest
  for (let i = 0; i + 3 < px.length; i += 4) { c[0] = px[i] / 255; c[1] = px[i + 1] / 255; c[2] = px[i + 2] / 255; f(c); for (let k = 0; k < 3; k++) px[i + k] = c[k] * 255; }
  g.sat = Math.round(clamp(50 * to.chroma / Math.max(0.01, stats(px).chroma), 15, 90));
  return g;
}
