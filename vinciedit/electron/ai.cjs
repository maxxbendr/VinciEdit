// The user's AI provider: OpenAI, Anthropic or Google Gemini with their OWN API key (the API page, bottom left).
// Keys are encrypted with Electron safeStorage (Windows DPAPI: only this Windows user can read them) and never go back
// to the page: the page only sees "a key is saved, ending in …abcd". Main checks a key by listing the provider's models,
// keeps that list (newest first) and hands the key ONLY to the Python tools that ask the AI, in that one run's environment
// (tools/llm.py reads it). "Newest" = the newest full-size model of the provider, looked up again at every start.
const { safeStorage } = require("electron");
const fs = require("fs");
const path = require("path");

const PROVIDERS = ["anthropic", "openai", "gemini"];
const BASE = { anthropic: "https://api.anthropic.com", openai: "https://api.openai.com", gemini: "https://generativelanguage.googleapis.com" };
const KEYS_PAGE = { anthropic: "https://console.anthropic.com/settings/keys", openai: "https://platform.openai.com/api-keys",
  gemini: "https://aistudio.google.com/apikey" };
const MAKER = { anthropic: "Anthropic", openai: "OpenAI", gemini: "Google" };
const SMALL = /mini|nano|haiku|lite|small/i;                         // "newest" skips the small, cheap variants
const NOT_CHAT = /audio|realtime|tts|transcribe|whisper|image|dall-e|embedding|moderation|search|instruct|babbage|davinci|codex|computer-use|deep-research/i;
// Gemini models that can't answer a normal text + picture request (pictures/video/speech makers, embeddings, live audio...)
const GEMINI_NOT_CHAT = /embedding|aqa|imagen|veo|lyria|tts|audio|live|image|robotics|computer-use|learnlm|nano-banana|deep-research/i;
// Gemini's model list has no dates: newest = highest version number, then Pro before Flash before Flash-Lite, stable before
// preview/experimental, the plain name before dated copies.
const geminiRank = (id) => {
  const v = /^gemini-(\d+)(?:\.(\d+))?/.exec(id) || [];     // 3.10 is newer than 3.9: compare the numbers, not as decimals
  const tier = /lite/.test(id) ? 0 : /pro/.test(id) ? 2 : /flash/.test(id) ? 1 : 0;
  return [+(v[1] || 0), +(v[2] || 0), tier, /preview|exp/.test(id) ? 0 : 1, -id.length];
};
const byRank = (a, b) => { const x = geminiRank(a.id), y = geminiRank(b.id); for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return y[i] - x[i]; return a.id.localeCompare(b.id); };

module.exports = function makeAi(file) {
  let s = { provider: null, keys: {}, hints: {}, model: {}, models: {} };
  try { s = { ...s, ...JSON.parse(fs.readFileSync(file, "utf8")) }; } catch { /* first start */ }
  const save = () => { fs.mkdirSync(path.dirname(file), { recursive: true }); const t = file + ".tmp"; fs.writeFileSync(t, JSON.stringify(s, null, 1)); fs.renameSync(t, file); };
  const fake = () => !!process.env.EDITAI_FAKE_CLAUDE;              // tests: a stand-in answers instead of a real provider
  const base = (p) => {
    const t = process.env.EDITAI_AI_BASE || "";                     // tests only: a local fake server
    return /^http:\/\/127\.0\.0\.1:\d+$/.test(t) ? t : BASE[p];
  };
  const key = (p) => { try { return s.keys[p] ? safeStorage.decryptString(Buffer.from(s.keys[p], "base64")) : ""; } catch { return ""; } };
  // safeStorage's secret lives in each app copy's own settings folder: a key saved by ANOTHER copy of VinciEdit (the
  // file is shared, ~/.editai/ai.json) can't be decrypted here. Such a key counts as missing, so the user pastes it again.
  const has = (p) => !!s.keys[p] && !!key(p);

  // the key goes in a header, never in the address (Gemini would also take ?key=..., which can end up in logs)
  const get = async (p, url, headers) => {
    let r;
    try { r = await fetch(url, { headers, signal: AbortSignal.timeout(20000), redirect: "error" }); }
    catch (e) { throw new Error("Could not reach " + MAKER[p] + ". Check the internet connection."); }
    if (r.status === 401 || r.status === 403) throw new Error("This key was refused. Check that you copied the whole key.");
    if (r.status === 400 && p === "gemini") {               // Google answers a wrong key with 400 API_KEY_INVALID
      const t = await r.text().catch(() => "");
      if (/API_KEY_INVALID|API key not valid|API key expired/i.test(t)) throw new Error("This key was refused. Check that you copied the whole key.");
    }
    if (!r.ok) throw new Error(`The provider answered ${r.status}. Try again in a moment.`);
    return r.json();
  };
  async function list(p, k) {
    if (p === "gemini") {
      const out = [];
      let page = "";
      for (let i = 0; i < 10; i++) {                        // the list comes in pages
        const d = await get(p, base(p) + "/v1beta/models?pageSize=1000" + (page ? "&pageToken=" + encodeURIComponent(page) : ""), { "x-goog-api-key": k });
        for (const m of d.models || []) {
          const id = String(m.name || "").replace(/^models\//, "");
          if (/^gemini-/.test(id) && !GEMINI_NOT_CHAT.test(id) && (m.supportedGenerationMethods || []).includes("generateContent"))
            out.push({ id, name: m.displayName || id, created: 0 });
        }
        page = d.nextPageToken || "";
        if (!page) break;
      }
      return out.sort(byRank);
    }
    const headers = p === "anthropic" ? { "x-api-key": k, "anthropic-version": "2023-06-01" } : { Authorization: "Bearer " + k };
    const d = await get(p, base(p) + "/v1/models" + (p === "anthropic" ? "?limit=1000" : ""), headers);
    const out = (d.data || []).map((m) => p === "anthropic"
      ? { id: m.id, name: m.display_name || m.id, created: Math.floor(Date.parse(m.created_at || 0) / 1000) || 0 }
      : { id: m.id, name: m.id, created: m.created || 0 })
      .filter((m) => p === "anthropic" || (/^(gpt-|o\d|chatgpt-)/.test(m.id) && !NOT_CHAT.test(m.id)));
    return out.sort((a, b) => b.created - a.created || a.id.localeCompare(b.id));
  }
  const newest = (p) => { const l = s.models[p]?.list || []; return (l.find((m) => !SMALL.test(m.id)) || l[0])?.id || null; };
  const resolved = (p) => (s.model[p] && s.model[p] !== "auto" ? s.model[p] : newest(p));

  const status = () => ({
    provider: s.provider, fake: fake(),
    configured: fake() || (!!s.provider && has(s.provider) && !!resolved(s.provider)),
    canEncrypt: safeStorage.isEncryptionAvailable(),
    providers: Object.fromEntries(PROVIDERS.map((p) => [p, {
      hasKey: has(p), unreadable: !!s.keys[p] && !has(p), hint: has(p) ? s.hints[p] || "" : "", model: s.model[p] || "auto", resolved: resolved(p), newest: newest(p),
      models: s.models[p]?.list || [], checked: s.models[p]?.at || null }])),
  });

  async function refresh(p) {
    const k = key(p);
    if (!k) throw new Error("Add a key first.");
    s.models[p] = { at: Date.now(), list: await list(p, k) };
    if (s.model[p] && s.model[p] !== "auto" && !s.models[p].list.some((m) => m.id === s.model[p])) s.model[p] = "auto";   // retired model
    save();
  }

  const cmds = {
    status: async () => status(),
    set_key: async ({ provider: p, key: k }) => {
      if (!PROVIDERS.includes(p)) throw new Error("unknown provider");
      k = String(k || "").trim();
      if (!k || k.length > 400 || /\s/.test(k)) throw new Error("Paste the whole API key (one line, no spaces).");
      if (p === "anthropic" && !k.startsWith("sk-ant-")) throw new Error('Anthropic keys start with "sk-ant-".');
      if (p === "openai" && !k.startsWith("sk-")) throw new Error('OpenAI keys start with "sk-".');
      if (p === "gemini" && /^sk-/.test(k)) throw new Error("That looks like an OpenAI or Anthropic key. Gemini keys come from Google AI Studio (they usually start with AIza).");
      if (p === "gemini" && k.length < 30) throw new Error("Paste the whole API key: Gemini keys are about 39 characters long.");
      if (!safeStorage.isEncryptionAvailable()) throw new Error("Windows can't encrypt the key on this PC, so it isn't saved.");
      const models = await list(p, k);                                // also checks the key
      if (!models.length) throw new Error("This key works but has no models VinciEdit can use.");
      s.keys[p] = safeStorage.encryptString(k).toString("base64");
      s.hints[p] = "…" + k.slice(-4);
      s.models[p] = { at: Date.now(), list: models };
      s.model[p] = s.model[p] || "auto";
      if (!s.provider || !has(s.provider)) s.provider = p;
      save();
      return status();
    },
    remove_key: async ({ provider: p }) => {
      delete s.keys[p]; delete s.hints[p]; delete s.models[p];
      if (s.provider === p) s.provider = PROVIDERS.find((o) => has(o)) || null;
      save();
      return status();
    },
    set_provider: async ({ provider: p }) => {
      if (!has(p)) throw new Error("Add a key for it first.");
      s.provider = p; save();
      return status();
    },
    set_model: async ({ provider: p, model: m }) => {
      if (m !== "auto" && !(s.models[p]?.list || []).some((x) => x.id === m)) throw new Error("unknown model");
      s.model[p] = m; save();
      return status();
    },
    refresh: async ({ provider: p }) => { await refresh(p); return status(); },
  };

  return {
    PROVIDERS, KEYS_PAGE,
    call: async (cmd, args) => {
      if (!cmds[cmd]) return { ok: false, error: "unknown command" };
      try { return { ok: true, result: await cmds[cmd](args || {}) }; } catch (e) { return { ok: false, error: e.message }; }
    },
    // at start: look for new models of the provider in use (so "Newest" really is the newest); quiet on failure
    startup: () => { if (s.provider && has(s.provider)) refresh(s.provider).catch(() => {}); },
    // what ONE run of a tool that asks the AI gets on its stdin (never an environment: see tools/llm.py)
    config: () => {
      if (fake()) return {};
      const p = s.provider, k = p ? key(p) : "", m = p ? resolved(p) : null;
      return p && k && m ? { provider: p, model: m, key: k } : {};
    },
  };
};
