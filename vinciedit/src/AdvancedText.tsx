import Reset from "./Reset";
import { useState, type CSSProperties } from "react";
import { Btn, Chip } from "./ui";
import { Switch } from "@astryxdesign/core/Switch";

// Advanced Text+ settings (tools/textplus.py). The list comes from Resolve itself once it has been read
// ("Read from Resolve"); until then it is the usual Fusion Text+ input list, not yet checked against Resolve.
export type AdvValue = number | string | [number, number];
export type Adv = Record<string, AdvValue>;
export type Item = {
  id: string; name: string; page: string; kind: "number" | "bool" | "choice" | "color" | "point" | "text";
  def: any; min?: number; max?: number; step?: number; options?: string[]; el?: number; ids?: string[];
};
export type Schema = { source: "resolve" | "builtin"; items: Item[]; elements: Record<string, string>; read_from: string | null };

const hex = (v: number) => Math.max(0, Math.min(255, Math.round(v * 255))).toString(16).padStart(2, "0");
const toHex = (r: number, g: number, b: number) => `#${hex(r)}${hex(g)}${hex(b)}`;
const fromHex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);

// current value of an item: the user's choice, else the default
export function valueOf(it: Item, adv: Adv): any {
  if (it.kind === "color") {
    const [r, g, b] = it.ids!.map((k) => adv[k]);
    return [r, g, b].every((v) => typeof v === "number") ? toHex(r as number, g as number, b as number) : it.def;
  }
  return adv[it.id] ?? it.def;
}
const isSet = (it: Item, adv: Adv) => (it.kind === "color" ? it.ids!.some((k) => k in adv) : it.id in adv);

// The preview's sample caption, drawn like Text+ does it: every ENABLED shading element is its own layer of the
// same text (element 1 on top, higher numbers behind), with its shape (text fill / text outline / border fill /
// border outline), level (whole text / line / word / character), color, opacity, thickness, softness (blur),
// offset and border extend/round. Text and Layout settings (tracking, line spacing, anchors, underline,
// strikeout, rotation X/Y/Z) move or shape the whole caption. Approximate: Resolve's render is the real one.
export function SampleText({ text, adv, items, w, h, sizePx, color, base, pos }: {
  text: string; adv: Adv; items: Item[]; w: number; h: number; sizePx: number; color: string;
  base: CSSProperties; pos: { left: string; top: string };    // base = font only; pos = Center in the preview
}) {
  const byId = new Map(items.map((i) => [i.id, i]));
  const v = (id: string, d?: any) => { const it = byId.get(id); return it ? valueOf(it, adv) : d; };
  const n = (id: string, d: number) => { const x = Number(v(id, d)); return Number.isFinite(x) ? x : d; };
  const els = [1, 2, 3, 4, 5, 6, 7, 8].filter((e) => n(`Enabled${e}`, e === 1 ? 1 : 0) > 0 &&
    (e === 1 || byId.has(`Enabled${e}`)));

  // whole caption: anchors, rotation, tracking, line spacing, underline/strikeout
  const hv = n("HorizontalLeftCenterRight", 0), vv = n("VerticalTopCenterBottom", 0);
  const ax = n("AngleX", 0), ay = n("AngleY", 0), az = n("AngleZ", 0);
  const deco = [n("Underline", 0) > 0 && "underline", n("Strikeout", 0) > 0 && "line-through"].filter(Boolean).join(" ");
  const shared: CSSProperties = {
    ...base, letterSpacing: `${(n("CharacterSpacing", 1) - 1) * 0.5}em`, lineHeight: n("LineSpacing", 1),
    textDecoration: deco || undefined, textDecorationColor: "currentColor",
  };
  const outer: CSSProperties = {
    transform: `translate(${-50 * (1 + hv)}%, ${-50 * (1 + vv)}%) perspective(${sizePx * 12}px) rotateX(${ax}deg) rotateY(${-ay}deg) rotate(${-az}deg)`,
    textShadow: "none",
  };

  const layer = (e: number) => {
    const shape = n(`ElementShape${e}`, e === 4 ? 2 : e === 2 ? 1 : 0);
    const level = n(`Level${e}`, 0);
    const c = e === 1 ? color : String(v(`Color${e}`, "#000000"));
    const th = n(`Thickness${e}`, e === 2 ? 0.05 : 0) * sizePx * 0.6;
    const soft = Math.max(n(`SoftnessX${e}`, 0), n(`SoftnessY${e}`, 0)) * sizePx * 0.05;
    const off = (v(`Offset${e}`, [0, 0]) as [number, number]) ?? [0, 0];
    const ex = n(`ExtendHorizontal${e}`, 0) * w * 0.25, ey = n(`ExtendVertical${e}`, 0) * h * 0.25;
    const round = n(`Round${e}`, 0) * sizePx * 0.6;
    const css: CSSProperties = {
      ...shared, gridArea: "1 / 1", opacity: n(`Opacity${e}`, 1),
      transform: `translate(${off[0] * w}px, ${-off[1] * h}px)`, filter: soft ? `blur(${soft}px)` : undefined,
    };
    let pieceCss: CSSProperties | null = null;
    if (shape === 0) {                                             // text fill (thickness makes it bolder)
      css.color = c;
      if (th > 0) { css.WebkitTextStroke = `${th}px ${c}`; css.paintOrder = "stroke fill"; }
    } else if (shape === 1) {                                      // text outline
      css.color = "transparent";
      css.WebkitTextStroke = `${Math.max(0.5, th || 0.03 * sizePx)}px ${c}`;
      if (n(`OutsideOnly${e}`, 0) > 0) { css.WebkitTextStroke = `${2 * Math.max(0.5, th || 0.03 * sizePx)}px ${c}`; css.paintOrder = "stroke fill"; }
    } else {                                                       // border fill / border outline: a box
      css.color = "transparent";
      const box: CSSProperties = {
        padding: `${0.08 * sizePx + ey}px ${0.15 * sizePx + ex}px`, borderRadius: round, margin: `${-(0.08 * sizePx + ey)}px ${-(0.15 * sizePx + ex)}px`,
        ...(shape === 2 ? { background: c } : { boxShadow: `inset 0 0 0 ${Math.max(1, th || 0.04 * sizePx)}px ${c}` }),
        WebkitBoxDecorationBreak: "clone",
      };
      if (level <= 1) Object.assign(css, box); else pieceCss = { ...box, display: "inline-block" };   // negative margins keep the letters in line
      css.textDecoration = "none";
    }
    const pieces = level === 3 ? [...text] : level === 2 ? text.split(/(\s+)/) : [text];
    return (
      <span key={e} className={`cs-layer el${e}`} style={css}>
        {pieceCss ? pieces.map((p, i) => (/^\s+$/.test(p) ? p : <span key={i} style={pieceCss!}>{p}</span>)) : text}
      </span>
    );
  };

  return (
    <span className="cap-sample" style={{ ...base, ...outer, ...pos }}>
      <span className="cs-stack">{[...els].reverse().map(layer)}</span>
    </span>
  );
}

function Field({ it, adv, set }: { it: Item; adv: Adv; set: (p: Adv, drop?: string[]) => void }) {
  const val = valueOf(it, adv);
  const reset = () => set({}, it.kind === "color" ? it.ids : [it.id]);
  const num = (n: number) => (Math.abs(n) >= 100 || Number.isInteger(n) ? String(Math.round(n * 100) / 100) : n.toFixed(3));
  let ctl;
  if (it.kind === "bool")
    ctl = <Switch size="sm" label={it.name} isLabelHidden value={Number(val) > 0} onChange={(on) => set({ [it.id]: on ? 1 : 0 })} />;
  else if (it.kind === "choice")
    ctl = <select value={Number(val)} onChange={(e) => set({ [it.id]: Number(e.target.value) })}>
      {it.options!.map((o, i) => <option key={i} value={i}>{o}</option>)}
    </select>;
  else if (it.kind === "color")
    ctl = <input type="color" value={val} onChange={(e) => {
      const [r, g, b] = fromHex(e.target.value); set({ [it.ids![0]]: r, [it.ids![1]]: g, [it.ids![2]]: b });
    }} />;
  else if (it.kind === "text")
    ctl = <input type="text" value={val} maxLength={200} onChange={(e) => set({ [it.id]: e.target.value })} />;
  else if (it.kind === "point") {
    const [x, y] = val as [number, number];
    ctl = <span className="adv-pt">
      {[x, y].map((c, i) => (
        <span key={i} className="adv-pt-ax">{i ? "Y" : "X"}
          <input type="range" min={it.min} max={it.max} step={it.step} value={c}
            onChange={(e) => set({ [it.id]: (i ? [x, Number(e.target.value)] : [Number(e.target.value), y]) as [number, number] })} />
          <span className="val">{num(c)}</span>
        </span>))}
    </span>;
  } else
    ctl = <>
      <input type="range" min={it.min} max={it.max} step={it.step} value={val} onChange={(e) => set({ [it.id]: Number(e.target.value) })} />
      <span className="val">{num(Number(val))}</span>
    </>;
  return (
    <label className={`row adv-row ${isSet(it, adv) ? "set" : ""}`} title={it.id}>
      <span className="adv-name">{it.name}</span>
      {ctl}
      <Reset on={isSet(it, adv)} what={it.name} to={reset} />
    </label>
  );
}

export default function AdvancedText({ schema, adv, onChange, connected, busy, onRead }: {
  schema: Schema; adv: Adv; onChange: (a: Adv) => void; connected: boolean; busy: boolean; onRead: () => void;
}) {
  const pages = [...new Set(schema.items.map((i) => i.page))];
  const [page, setPage] = useState(pages.includes("Shading") ? "Shading" : pages[0]);
  const [el, setEl] = useState(1);
  const set = (p: Adv, drop: string[] = []) => {
    const next = { ...adv, ...p };
    for (const k of drop) delete next[k];
    onChange(next);
  };
  const cur = pages.includes(page) ? page : pages[0];
  const items = schema.items.filter((i) => i.page === cur);
  const els = [...new Set(items.filter((i) => i.el).map((i) => i.el!))].sort((a, b) => a - b);
  // Like Resolve's Inspector, only show what the element's shape uses: Level and border extend/round need a border
  // shape, "Outside only" an outline; thickness isn't used by a border fill.
  const shapeOf = (n: number) => {
    const it = schema.items.find((i) => i.id === `ElementShape${n}`);
    return it ? Number(valueOf(it, adv)) : null;
  };
  const applies = (i: Item) => {
    const s = i.el ? shapeOf(i.el) : null;
    if (s === null) return true;
    const base = i.id.replace(/[1-8]$/, "");
    if (["Level", "ExtendHorizontal", "ExtendVertical", "Round"].includes(base)) return s >= 2;
    if (base === "OutsideOnly") return s === 1;
    if (base === "Thickness") return s !== 2;
    return true;
  };
  const shown = (els.length ? items.filter((i) => !i.el || i.el === el) : items).filter(applies);
  const nSet = Object.keys(adv).length;
  const elOn = (n: number) => Number(valueOf(schema.items.find((i) => i.id === `Enabled${n}`) ?? { id: "", def: n === 1 ? 1 : 0 } as Item, adv)) > 0;

  return (
    <div className="adv">
      <small className="muted">
        {schema.source === "resolve"
          ? `Settings read from Resolve's Text+ (on "${schema.read_from}"). `
          : "Standard Text+ settings, not yet read from your Resolve: a setting Resolve doesn't accept is reported after placing/applying. "}
        Only settings you change (marked) are sent; the rest stay at Resolve's defaults. The preview shows outline, shadow,
        border, tracking and rotation roughly.
      </small>
      <div className="row">
        {connected && <Btn className="btn" disabled={busy} onClick={onRead}>
          {schema.source === "resolve" ? "Read again from Resolve" : "Read the settings from Resolve"}</Btn>}
        <Btn className="btn" disabled={!nSet} onClick={() => onChange({})}>Reset all ({nSet})</Btn>
      </div>
      <div className="row wrap">{pages.map((p) => (
        <Chip key={p} className={`chip ${cur === p ? "on" : ""}`} onClick={() => setPage(p)}>{p}</Chip>))}
      </div>
      {els.length > 0 && <div className="row wrap">Element
        {els.map((n) => (
          <Chip key={n} className={`chip ${el === n ? "on" : ""} ${elOn(n) ? "" : "dim"}`} onClick={() => setEl(n)}
            title={elOn(n) ? "enabled" : "off"}>{n} {schema.elements[n] ?? ""}</Chip>))}
      </div>}
      {els.length > 0 && el === 1 && <small className="muted">Element 1 is the text itself; its color is the Color above.</small>}
      {shown.map((it) => <Field key={it.id} it={it} adv={adv} set={set} />)}
    </div>
  );
}
