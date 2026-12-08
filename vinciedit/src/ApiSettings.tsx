import { useEffect, useState } from "react";
import { Btn } from "./ui";

// The API page (bottom left) and the first-start setup: which AI VinciEdit uses (OpenAI, Anthropic or Google Gemini, the user's own
// key), which model, switching between them. The key goes to Electron main once and never comes back here
// (electron/ai.cjs keeps it encrypted); this page only sees "a key ending in …abcd".
export type Provider = "anthropic" | "openai" | "gemini";
const ORDER: Provider[] = ["anthropic", "openai", "gemini"];
type Model = { id: string; name: string; created: number };
type One = { hasKey: boolean; unreadable?: boolean; hint: string; model: string; resolved: string | null; newest: string | null; models: Model[]; checked: number | null };
export type AiStatus = { provider: Provider | null; configured: boolean; fake: boolean; canEncrypt: boolean; providers: Record<Provider, One> };

const INFO: Record<Provider, { name: string; maker: string; sub: string; prefix: string }> = {
  anthropic: { name: "Claude", maker: "Anthropic", sub: "Anthropic API key (starts with sk-ant-)", prefix: "sk-ant-" },
  openai: { name: "ChatGPT", maker: "OpenAI", sub: "OpenAI API key (starts with sk-)", prefix: "sk-" },
  gemini: { name: "Gemini", maker: "Google", sub: "Gemini API key from Google AI Studio (starts with AIza)", prefix: "AIza" },
};
const day = (t: number) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "");
const ago = (t: number | null) => {
  if (!t) return "never";
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(t).toLocaleDateString();
};

export default function ApiSettings({ status, onChange, setup }: { status: AiStatus | null; onChange: (s: AiStatus) => void; setup?: boolean }) {
  const [view, setView] = useState<Provider>(status?.provider ?? "anthropic");      // the provider whose settings are shown
  const [key, setKey] = useState("");
  const [replacing, setReplacing] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ bad?: boolean; text: string } | null>(null);
  const [sure, setSure] = useState(false);
  useEffect(() => { setKey(""); setReplacing(false); setSure(false); setMsg(null); }, [view]);
  useEffect(() => { if (status?.provider && !setup) setView(status.provider); }, [status?.provider]);

  const run = async (label: string, cmd: string, args: unknown, done?: string) => {
    setBusy(label); setMsg(null);
    const r = await window.editai.ai(cmd, args);
    setBusy("");
    if (!r.ok) { setMsg({ bad: true, text: r.error || "Something went wrong" }); return false; }
    onChange(r.result);
    if (done) setMsg({ text: done });
    return true;
  };
  if (!status) return <div className="body api"><div className="card muted">Loading…</div></div>;

  const one = status.providers[view], info = INFO[view], active = status.provider === view;
  const saveKey = async () => {
    if (await run("Checking the key…", "set_key", { provider: view, key }, `Key saved. ${info.name} is ready.`)) { setKey(""); setReplacing(false); }
  };
  const model = (m: Model) => `${m.name}${m.name !== m.id ? ` (${m.id})` : ""}${m.created ? ` · ${day(m.created)}` : ""}`;
  const resolvedName = one.models.find((m) => m.id === one.resolved)?.name ?? one.resolved;

  return (
    <div className={`body api ${setup ? "api-setup" : ""}`}>
      {setup ? <div className="api-welcome">
        <b>Welcome to VinciEdit</b>
        <span>VinciEdit's AI (typed prompts, b-roll, pictures and music) runs on your own API key. Choose OpenAI, Anthropic or Google Gemini and paste a key to start. You can switch or change the model any time under <b>API</b>, bottom left.</span>
      </div> : status.fake && <div className="card muted">Test mode: a stand-in answers instead of a real AI.</div>}

      <div className="section-head"><b>AI provider</b></div>
      <div className="wf-styles api-providers">
        {ORDER.map((p) => {
          const o = status.providers[p], inUse = status.provider === p;
          return (
            <button key={p} className={`wf-opt api-prov api-${p} ${view === p ? "on" : ""}`} onClick={() => setView(p)}>
              <span>{INFO[p].maker} · {INFO[p].name}
                <small>{o.hasKey ? `Key saved (${o.hint})` : o.unreadable ? "Saved key can't be read by this copy: paste it again" : "No key yet"}</small></span>
              {inUse && <i className="api-badge">In use</i>}
            </button>);
        })}
      </div>

      <div className="card api-panel">
        <div className="api-row"><b>{info.maker} API key</b>
          <Btn className="btn ghost tiny api-get" onClick={() => window.editai.aiKeysPage(view)}>Get a key ↗</Btn></div>
        {one.hasKey && !replacing ? (
          <div className="api-row">
            <span className="api-key">Saved key {one.hint}</span><span className="spacer" />
            <Btn className="btn tiny api-replace" disabled={!!busy} onClick={() => setReplacing(true)}>Replace key</Btn>
            <Btn className={`btn tiny api-remove ${sure ? "danger" : ""}`} disabled={!!busy}
              onClick={() => { if (!sure) return setSure(true); setSure(false); run("Removing…", "remove_key", { provider: view }, "Key removed."); }}>
              {sure ? "Really remove?" : "Remove"}</Btn>
          </div>
        ) : (
          <div className="api-row">
            <input className="api-input" type="password" autoComplete="off" spellCheck={false} placeholder={`Paste your ${info.sub}`} value={key}
              onChange={(e) => setKey(e.target.value)} onKeyDown={(e) => e.key === "Enter" && key.trim() && saveKey()} />
            {replacing && <Btn className="btn tiny" disabled={!!busy} onClick={() => { setReplacing(false); setKey(""); }}>Cancel</Btn>}
            <Btn className="btn primary api-save" disabled={!!busy || !key.trim()} onClick={saveKey}>Save key</Btn>
          </div>
        )}
        {!status.canEncrypt && <small className="warn-text">Windows can't encrypt keys on this PC right now, so a key can't be saved.</small>}
        <small className="muted">Saved encrypted on this PC for your Windows account only. VinciEdit gives it to its own AI tools and never shows it again. The provider bills you for what you use.</small>

        {one.hasKey && <>
          <div className="api-row api-model-head"><b>Model</b><span className="spacer" />
            <small className="muted">Checked {ago(one.checked)}</small>
            <Btn className="btn tiny api-refresh" disabled={!!busy} onClick={() => run("Looking for new models…", "refresh", { provider: view }, "Model list is up to date.")}>Check for new models</Btn></div>
          <select className="api-model" value={one.model} disabled={!!busy}
            onChange={(e) => run("Saving…", "set_model", { provider: view, model: e.target.value })}>
            <option value="auto">Newest (updates by itself){one.newest ? ` · now ${one.models.find((m) => m.id === one.newest)?.name ?? one.newest}` : ""}</option>
            {one.models.map((m) => <option key={m.id} value={m.id}>{model(m)}</option>)}
          </select>
          <small className="muted">{one.model === "auto"
            ? `VinciEdit looks for new ${info.maker} models at every start and uses the newest full-size one: right now ${resolvedName ?? "none"}.`
            : `Always ${resolvedName}. Choose "Newest" to move up automatically.`}</small>
        </>}
      </div>

      {one.hasKey && !active && <div className="row">
        <Btn className="btn primary api-use" disabled={!!busy} onClick={() => run("Switching…", "set_provider", { provider: view }, `VinciEdit now uses ${info.maker}.`)}>Use {info.maker} ({info.name})</Btn>
        {status.provider && <small className="muted">Now in use: {INFO[status.provider].maker}</small>}</div>}

      {busy && <div className="card muted api-busy">{busy}</div>}
      {msg && <div className={`card ${msg.bad ? "bad" : ""} api-msg`}>{msg.text}</div>}

      {!setup && <div className="card muted api-what"><b>What the AI gets</b>
        <small>Your typed prompts, the words spoken in your video with their times, names and timings of clips and styles, and for b-roll pictures small previews of pictures found online. Never your footage or sound files.</small></div>}
    </div>
  );
}
