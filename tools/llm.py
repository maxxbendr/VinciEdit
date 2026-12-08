"""VinciEdit's AI: the user's own OpenAI, Anthropic or Google Gemini API key (chosen in the app's API page).

Electron main keeps the key encrypted and hands it ONLY to the tools that need it (brain/broll/pictures/music), as ONE
JSON line on that run's stdin ({"provider", "model", "key"}; main sets VINCI_AI_STDIN=1). So the key is never in any
process environment: programs these tools start (HyperFrames/node, ffmpeg, PowerShell) cannot inherit it.
Those tools import this module FIRST, before they start anything. For tests/CLI the old variables VINCI_AI_PROVIDER /
VINCI_AI_MODEL / VINCI_AI_KEY still work, and are removed from os.environ the moment they are read.
The key is never printed, logged or written anywhere; every error message goes through _redact().
ask(system, content, schema) -> the answer as a dict that follows `schema` (a JSON schema object).
content: a string, or Anthropic-style blocks [{"type": "text", "text": ...}, {"type": "image", "source": {"type": "base64", ...}}]
(turned into OpenAI's or Gemini's format when needed). No tools, no web access: the model only answers.
Tests: EDITAI_FAKE_CLAUDE (a stand-in program, the old Claude-CLI style) or EDITAI_AI_BASE (a fake server on 127.0.0.1).
"""
import json, os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request

ANTHROPIC = "https://api.anthropic.com"
OPENAI = "https://api.openai.com"
GEMINI = "https://generativelanguage.googleapis.com"
PROVIDERS = ("anthropic", "openai", "gemini")
SETUP = "SETUP: add your OpenAI, Anthropic or Gemini API key first (API, bottom left)."
REFUSED = "SETUP: the API key was refused. Check it in API (bottom left)."
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SPIKE = os.path.normcase(os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spike")))
_CFG = {}                                         # provider/model/key of THIS run, kept only in memory


def _load():
    if os.environ.pop("VINCI_AI_STDIN", "") == "1":         # from Electron main: one JSON line on stdin
        try:
            got = json.loads(sys.stdin.readline() or "{}")
        except ValueError:
            got = {}
        _CFG.update({k: str(got.get(k) or "") for k in ("provider", "model", "key")})
    for k in ("provider", "model", "key"):                  # tests / CLI: from the environment, then gone from it
        v = os.environ.pop("VINCI_AI_" + k.upper(), None)
        if v is not None:
            _CFG[k] = v


_load()


def _redact(text):
    """Never let a key reach a message, log or screen: the exact key and anything that looks like one."""
    text = str(text)
    k = _CFG.get("key")
    if k:
        text = text.replace(k, "[key]")
    text = re.sub(r"(sk-[A-Za-z0-9_\-]{3})[A-Za-z0-9_\-]{6,}", lambda m: m.group(1) + "…", text)
    return re.sub(r"AIza[A-Za-z0-9_\-]{10,}", "AIza…", text)                 # Google (Gemini) keys


def _base(provider):
    test = os.environ.get("EDITAI_AI_BASE", "")
    if test:                                     # tests only, and only ever a local fake server
        if not re.fullmatch(r"http://127\.0\.0\.1:\d+", test):
            raise SystemExit("EDITAI_AI_BASE must be http://127.0.0.1:<port>")
        return test
    return {"anthropic": ANTHROPIC, "gemini": GEMINI}.get(provider, OPENAI)


def settings():
    _load()
    p, m, k = (_CFG.get(n, "") for n in ("provider", "model", "key"))
    if p not in PROVIDERS or not m or not k:
        raise SystemExit(SETUP)
    return p, m, k


def ready():
    _load()
    return bool(_fake_script()) or _CFG.get("provider") in PROVIDERS and bool(_CFG.get("key")) and bool(_CFG.get("model"))


def name():
    _load()
    return {"anthropic": "Claude", "openai": "ChatGPT", "gemini": "Gemini"}.get(_CFG.get("provider", ""), "The AI")


def _fake_script():
    """Tests only: a stand-in program, and only one of the project's own spike/ scripts (never any other program)."""
    f = os.environ.get("EDITAI_FAKE_CLAUDE", "")
    if not f:
        return ""
    real = os.path.normcase(os.path.realpath(f))
    if os.path.dirname(real) != SPIKE or not real.endswith(".py"):
        raise SystemExit("EDITAI_FAKE_CLAUDE must be a .py file in the project's spike folder")
    return real


ANSWER_RULE = ("\n\nAlways give your whole answer by calling the `answer` tool exactly once, with every required field. "
               "Write nothing outside that call.")


def _from_text(text, text_key):
    """The model answered in plain text instead of the answer format: use it if it is JSON, or as the reply (chat)."""
    text = re.sub(r"^```\w*|```$", "", (text or "").strip()).strip()
    try:
        out = json.loads(text)
        if isinstance(out, dict):
            return out
    except ValueError:
        pass
    return {text_key: text} if text_key and text else None


def ask(system, content, schema, timeout=400, max_tokens=16000, text_key=None):
    """text_key: the field that may hold a plain-text answer (chat replies), when the model doesn't use the format."""
    if _fake_script():
        return _fake(system, content, schema, timeout)
    provider, model, key = settings()
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    if provider == "anthropic":
        # tool_choice "auto": the newest Claude models (Opus 5.5, Sonnet 5.5, Fable 5.1/5.2) refuse a FORCED tool (400),
        # so the system prompt asks for the answer tool instead. Thinking is left at each model's default.
        body = {"model": model, "max_tokens": max_tokens, "system": system + ANSWER_RULE, "messages": [{"role": "user", "content": blocks}],
                "tools": [{"name": "answer", "description": "Give your whole answer here.", "input_schema": schema}],
                "tool_choice": {"type": "auto"}}
        out = _post(_base(provider) + "/v1/messages", body, {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
        if out.get("stop_reason") == "refusal":
            raise SystemExit("Claude declined to answer that. Nothing was changed.")
        content_ = out.get("content") or []
        use = next((b for b in content_ if b.get("type") == "tool_use" and b.get("name") == "answer"), None)
        if use is not None and isinstance(use.get("input"), dict):
            return use["input"]
        got = _from_text("".join(b.get("text", "") for b in content_ if b.get("type") == "text"), text_key)
        if got is None:
            raise SystemExit("Claude's answer was cut off. Nothing was changed; try again." if out.get("stop_reason") == "max_tokens"
                             else "Claude's answer could not be read. Nothing was changed; try again.")
        return got
    if provider == "gemini":
        return _gemini(system, blocks, schema, model, key, timeout, text_key)
    parts = []
    for b in blocks:
        if b.get("type") == "image":
            s = b["source"]
            parts.append({"type": "image_url", "image_url": {"url": f"data:{s['media_type']};base64,{s['data']}"}})
        else:
            parts.append({"type": "text", "text": b.get("text", "")})
    body = {"model": model, "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": parts}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": False}}}
    out = _post(_base(provider) + "/v1/chat/completions", body, {"Authorization": "Bearer " + key}, timeout)
    try:
        msg = out["choices"][0]["message"]
        if msg.get("refusal"):
            raise SystemExit(_redact("ChatGPT refused: " + str(msg["refusal"])[:300]))
        got = _from_text(msg.get("content") or "", text_key)
        if got is None:
            raise ValueError
        return got
    except (KeyError, IndexError, ValueError, TypeError):
        cut = (out.get("choices") or [{}])[0].get("finish_reason") == "length" if isinstance(out, dict) else False
        raise SystemExit("ChatGPT's answer was cut off. Nothing was changed; try again." if cut
                         else "ChatGPT's answer could not be read. Nothing was changed; try again.")


class _Rejected(Exception):
    """Gemini said 400 about the request itself (not the key): retried once without the answer format."""


SCHEMA_RULE = "\n\nAnswer with ONE JSON object only (no other text) that follows this JSON schema:\n"
GEMINI_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"}


def _gemini(system, blocks, schema, model, key, timeout, text_key):
    """Google's Gemini API (generateContent). The key goes in the x-goog-api-key header, never in the address.
    The answer format is asked for with responseJsonSchema; if Google refuses that (older models, a schema feature it
    doesn't take) it is asked once more with the schema written into the instructions instead."""
    parts = []
    for b in blocks:
        if b.get("type") == "image":
            s = b["source"]
            parts.append({"inlineData": {"mimeType": s["media_type"], "data": s["data"]}})
        else:
            parts.append({"text": b.get("text", "")})
    url = _base("gemini") + "/v1beta/models/" + urllib.parse.quote(model, safe="-._") + ":generateContent"
    head = {"x-goog-api-key": key}

    def body(strict):
        # no maxOutputTokens: each model's own maximum (thinking tokens count against it on Gemini)
        return {"systemInstruction": {"parts": [{"text": system if strict else system + SCHEMA_RULE + json.dumps(schema)}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"responseMimeType": "application/json", **({"responseJsonSchema": schema} if strict else {})}}
    try:
        out = _post(url, body(True), head, timeout, retry_400=True)
    except _Rejected:
        out = _post(url, body(False), head, timeout)
    fb = (out.get("promptFeedback") or {}).get("blockReason") if isinstance(out, dict) else None
    if fb:
        raise SystemExit(f"Gemini declined to answer that ({fb}). Nothing was changed.")
    cand = ((out.get("candidates") or [None])[0] or {}) if isinstance(out, dict) else {}
    why = cand.get("finishReason") or ""
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [] if not p.get("thought"))
    if why in GEMINI_BLOCKED and not text:
        raise SystemExit(f"Gemini declined to answer that ({why}). Nothing was changed.")
    got = _from_text(text, text_key)
    if got is None:
        raise SystemExit("Gemini's answer was cut off. Nothing was changed; try again." if why == "MAX_TOKENS"
                         else "Gemini's answer could not be read. Nothing was changed; try again.")
    return got


def _post(url, body, headers, timeout, retry_400=False):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers}, method="POST")
    try:
        import safenet                                      # a redirect would carry the key to another address: refused
        with urllib.request.build_opener(safenet.NoRedirect()).open(req, timeout=timeout) as r:
            return json.loads(r.read(64 * 1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8", "replace")).get("error", {})
        except (ValueError, AttributeError):
            err = {}
        detail = _redact(err.get("message", "") if isinstance(err, dict) else str(err))
        if e.code in (401, 403):
            raise SystemExit(REFUSED)
        if e.code == 400 and re.search(r"API_KEY_INVALID|API key not valid|API key expired", json.dumps(err)):
            raise SystemExit(REFUSED)                         # Google answers a wrong key with 400
        if e.code == 400 and retry_400:
            raise _Rejected(detail)
        if e.code == 404:
            raise SystemExit(f"SETUP: this model isn't available for your key. Choose another one in API (bottom left). {detail[:200]}")
        if e.code == 429:
            raise SystemExit("The AI is busy or your API credit is used up (429). Try again later or check your account. " + detail[:200])
        raise SystemExit(f"The AI could not answer ({e.code}): {detail[:300]}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SystemExit(_redact(f"Could not reach the AI: {getattr(e, 'reason', e)}. Check the internet connection."))


def _fake(system, content, schema, timeout):
    """Tests: the old Claude-CLI stand-ins (spike/fake_claude*.py) answer exactly as before."""
    cmd = [sys.executable, _fake_script(), "-p", "--output-format",
           "json" if isinstance(content, str) else "stream-json", *([] if isinstance(content, str) else ["--input-format", "stream-json"]),
           "--system-prompt", system, "--json-schema", json.dumps(schema)]
    msg = content if isinstance(content, str) else json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    try:
        p = subprocess.run(cmd, input=msg, capture_output=True, text=True, encoding="utf-8", timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise SystemExit("The AI took too long to answer. Nothing was changed.")
    res = None
    for line in (p.stdout or "").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and (o.get("type") == "result" or "structured_output" in o or "result" in o):
            res = o
    if not res or res.get("is_error"):
        raise SystemExit("The AI could not answer: " + str((res or {}).get("result") or (p.stderr or "")[-300:] or "no answer")[:300])
    out = res.get("structured_output")
    if out is None:
        try:
            out = json.loads(re.sub(r"^```\w*|```$", "", str(res.get("result", "")).strip()))
        except ValueError:
            raise SystemExit("The AI's answer could not be read. Nothing was changed; try again.")
    return out
