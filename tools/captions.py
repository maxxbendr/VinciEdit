"""Turn the speech on the active timeline into short captions (Text+ text, ~8-10 characters each).

  python tools/captions.py plan        print the caption list (start time, text) and save data/captions_plan.json
  python tools/captions.py build       copy the active timeline and lay the captions over it (original untouched)
  python tools/captions.py prepare     EDITABLE captions, step 1: copy + empty top track (then make it the destination)
  python tools/captions.py reuse       instead of prepare: use the active '... captions' copy (top track empty)
  python tools/captions.py place       step 2: one Text+ clip per caption on that track
  python tools/captions.py api <plan|build|prepare|reuse|place|restyle|fonts|get_look|save_look> '{json}'
                                       for the overlay (RESULT:{json}); the look lives in data/caption_style.json
Rules: words are grouped while the caption stays <= MAX_CHARS characters (spaces count); a single longer word stands
alone; a sentence end (. ? !) closes a caption. A caption APPEARS at the moment its first word starts being said and
STAYS until the next caption appears (the last one holds HOLD_S after its last word). 'plan' reads only.
"""
import contextlib, json, math, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import find_pauses as fp  # noqa: E402
import prog  # noqa: E402
import textplus  # noqa: E402

MAX_CHARS = 10
HOLD_S = 0.3
GAP_BREAK_S = 0.4         # a silence this long between words always starts a new caption
ROOT = os.path.dirname(HERE)
HOP = 0.005               # onset search resolution (seconds)
LOOK_BACK_S, LOOK_AHEAD_S = 0.30, 0.10
MAX_EARLIER_S = 0.15


WX_PY = os.path.join(os.path.expanduser("~"), ".editai", "whisperx", "Scripts", "python.exe")


def wx_align(last):
    """Precise word times from WhisperX (separate environment). None if it isn't installed or fails."""
    import subprocess, tempfile
    if not os.path.exists(WX_PY) or not last.get("segments"):
        return None
    with tempfile.TemporaryDirectory() as d:
        raw, job = os.path.join(d, "a.f32"), os.path.join(d, "job.json")
        last["audio"].astype("float32").tofile(raw)
        json.dump({"audio": raw, "segments": last["segments"], "language": fp.LANGUAGE}, open(job, "w"))
        p = subprocess.run([WX_PY, "-I", os.path.join(HERE, "wx_align.py"), job], capture_output=True, text=True)
    line = next((l for l in p.stdout.splitlines()[::-1] if l.startswith("RESULT:")), None)
    res = json.loads(line[7:]) if line else {"ok": False, "error": p.stderr[-300:]}
    if not res["ok"]:
        print("WhisperX alignment unavailable:", res["error"], file=sys.stderr)
        return None
    return [(w["start"], w["end"], w["word"].strip()) for w in res["words"] if w["word"].strip()]


def audio_db(path, start_s, dur_s):
    """dB per 5 ms for a stretch of media (16 kHz mono)."""
    import subprocess
    import imageio_ffmpeg, numpy as np
    p = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-ss", f"{start_s:.4f}", "-t", f"{dur_s:.4f}",
                        "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(p.stdout, dtype=np.float32)
    h = int(16000 * HOP)
    m = x[: len(x) // h * h].reshape(-1, h)
    return 20 * np.log10(np.sqrt((m ** 2).mean(axis=1)) + 1e-6)


def onset(db, t, floor_t):
    """Time (s, relative to the clip's audio) where the word really starts: first clear rise in level near Whisper's t.
    Never earlier than floor_t (the end of the previous word)."""
    import numpy as np
    lo = max(int(max(floor_t, t - LOOK_BACK_S) / HOP), 0)
    hi = min(int((t + LOOK_AHEAD_S) / HOP) + 1, len(db))
    win = db[lo:hi]
    if len(win) < 4:
        return t
    quiet, loud = np.percentile(win, 10), np.percentile(win, 95)
    if loud - quiet < 12:                                    # nothing stands out: keep Whisper's time
        return t
    thr = quiet + 0.35 * (loud - quiet)
    hit = np.nonzero(win >= thr)[0]
    found = (lo + hit[0]) * HOP if hit.size else t
    return found if t - found <= MAX_EARLIER_S else t        # a jump this far back is probably breath/noise, not the word


def split_phrase(words, max_chars):
    """Fewest chunks that fit max_chars (a single longer word stands alone); ties -> shortest longest chunk."""
    n = len(words)
    size = lambda a, b: len(" ".join(w[2] for w in words[a:b]))
    best = [None] * (n + 1)
    best[0] = (0, 0, [])
    for b in range(1, n + 1):
        for a in range(b):
            if best[a] is None or (b - a > 1 and size(a, b) > max_chars):
                continue
            cand = (best[a][0] + 1, max(best[a][1], size(a, b)), best[a][2] + [(a, b)])
            if best[b] is None or cand[:2] < best[b][:2]:
                best[b] = cand
    return [words[a:b] for a, b in best[n][2]]


# ---------------- caption text options (Edit workflow: lower case / punctuation / abbreviations) ----------------
TEXT_DEFAULTS = {"lower": False, "punctuation": True, "abbreviations": False}
# Spoken phrase -> short form. Multi-word ones only join words said together (no pause, not the end of a sentence),
# so "who you are." stays as it is.
ABBREVIATIONS = [
    (("i", "am"), "I'm"), (("i", "will"), "I'll"), (("you", "are"), "you're"), (("we", "are"), "we're"),
    (("they", "are"), "they're"), (("it", "is"), "it's"), (("that", "is"), "that's"), (("there", "is"), "there's"),
    (("what", "is"), "what's"), (("do", "not"), "don't"), (("does", "not"), "doesn't"), (("did", "not"), "didn't"),
    (("is", "not"), "isn't"), (("are", "not"), "aren't"), (("was", "not"), "wasn't"), (("can", "not"), "can't"),
    (("cannot",), "can't"), (("will", "not"), "won't"), (("would", "not"), "wouldn't"), (("could", "not"), "couldn't"),
    (("should", "not"), "shouldn't"), (("have", "not"), "haven't"), (("let", "us"), "let's"),
    (("kind", "of"), "kinda"), (("sort", "of"), "sorta"), (("want", "to"), "wanna"),
    (("without",), "w/o"), (("with",), "w/"), (("okay",), "OK"),
]
_PUNCT_END = re.compile(r"[.,!?;:…]+$")


def text_options(a):
    """{lower, punctuation, abbreviations} with the defaults filled in (anything else is refused)."""
    out = dict(TEXT_DEFAULTS)
    for k, v in (a or {}).items():
        if k not in out or not isinstance(v, bool):
            raise SystemExit(f"unknown caption text option {k}")
        out[k] = v
    return out


def _bare(t):
    return re.sub(r"[^\w']", "", t.lower())


def keep_i(text):
    """Lower case, but the pronoun I (and I'm, I'll, I've, I'd) stays a capital."""
    return re.sub(r"(?<![\w'])i(?=$|[^\w]|')", "I", text.lower())


def abbreviate(words, gap=GAP_BREAK_S):
    out, i = [], 0
    while i < len(words):
        for phrase, short in ABBREVIATIONS:
            n = len(phrase)
            got = words[i:i + n]
            if len(got) < n or tuple(_bare(w[2]) for w in got) != phrase:
                continue
            inner = got[:-1]
            if any(_PUNCT_END.search(w[2]) for w in inner) or any(b[0] - a[1] > gap for a, b in zip(got, got[1:])):
                continue
            if n > 1:                                        # a contraction needs a word after it in the same breath
                nxt = words[i + n] if i + n < len(words) else None
                if _PUNCT_END.search(got[-1][2]) or not nxt or nxt[0] - got[-1][1] > gap:
                    continue
            first = got[0][2].lstrip("\"'“(")
            word = short[0].upper() + short[1:] if first[:1].isupper() and short[0].islower() else short
            out.append((got[0][0], got[-1][1], word + (_PUNCT_END.search(got[-1][2]) or [""])[0]))
            i += n
            break
        else:
            out.append(words[i]); i += 1
    return out


def no_punctuation(text):
    """No full stops, commas, ?, !, :, ;, … or quotes (decimal points like 3.5 and apostrophes stay)."""
    text = re.sub(r"(?<!\d)[.,]|[.,](?!\d)", "", text)
    text = re.sub(r"[!?;:…\"“”«»]|(?<!\w)[-–—]+(?!\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def group(words, max_chars=MAX_CHARS, hold=HOLD_S, gap=GAP_BREAK_S, text=None):
    """words = [(start_s, end_s, text)] in time order -> [{"start","end","text"}] (seconds).
    text = caption text options (see text_options); sentence ends still break captions with punctuation off."""
    opt = text_options(text)
    if opt["abbreviations"]:
        words = abbreviate(words, gap)
    phrases, cur = [], []
    for w in words:
        if cur and w[0] - cur[-1][1] > gap:
            phrases.append(cur); cur = []
        cur.append(w)
        if w[2].endswith((".", "?", "!")):
            phrases.append(cur); cur = []
    if cur:
        phrases.append(cur)
    tidy = lambda t: no_punctuation(t) if not opt["punctuation"] else t
    low = lambda t: keep_i(t) if opt["lower"] else t
    phrases = [p for p in ([(a, b, low(tidy(t))) for a, b, t in ph if tidy(t)] for ph in phrases) if p]
    caps = [{"start": ch[0][0], "last_end": ch[-1][1], "text": " ".join(w[2] for w in ch)}
            for ph in phrases for ch in split_phrase(ph, max_chars)]
    for i, c in enumerate(caps):
        c["end"] = caps[i + 1]["start"] if i + 1 < len(caps) else c["last_end"] + hold
        del c["last_end"]
    return caps


def plan(max_chars=MAX_CHARS, text=None):
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("no active timeline")
    fps, start = float(tl["fps"]), tl["start"]
    clips = next((t["clips"] for t in tl["tracks"] if t["type"] == "audio" and t["index"] == 1), [])
    if not clips:
        raise SystemExit("audio track 1 is empty; there's nothing to caption")
    words, shifts, aligned = [], [], 0
    st = prog.Steps(("captions.listen", len(clips)))
    st.next("Transcribing")
    for n, c in enumerate(sorted(clips, key=lambda c: c["start"]), 1):
        prog.tick((n - 1) / len(clips))
        info = cli.get(f"/clipinfo?id={c['id']}")
        if not info.get("path"):
            raise SystemExit("a clip has no source media to listen to")
        at = (c["start"] - start) / fps
        got = [w for w in fp.spoken_words(info["path"], info["src_start"] / fps, c["duration"] / fps) if w[2]]
        wx = wx_align(fp.LAST)
        if wx is not None:
            aligned += 1
            got = wx
        db = audio_db(info["path"], info["src_start"] / fps, c["duration"] / fps)
        prev_end = 0.0
        for a, b, t in got:
            a2 = onset(db, a, prev_end)
            shifts.append(round(a2 - a, 3))
            words.append((at + a2, at + b, t))
            prev_end = b
    st.end()
    if not words:
        raise SystemExit("no speech found")
    caps = group(words, max_chars, text=text)
    for c in caps:
        c["frame"] = int(c["start"] * fps + 1e-6)        # the frame the first word begins in
    out = {"timeline": tl["name"], "fps": fps, "captions": caps, "onset_shifts_s": shifts,
           "aligned_clips": f"{aligned}/{len(clips)}"}
    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    json.dump(out, open(os.path.join(ROOT, "data", "captions_plan.json"), "w", encoding="utf-8"), indent=1)
    return out


def frames_for(plan_out):
    """[[frame_from_start, text]] strictly increasing, plus the end frame of the last caption."""
    fps, caps, prev = plan_out["fps"], [], -1
    for c in plan_out["captions"]:
        f = max(int(c["start"] * fps + 1e-6), prev + 1)    # the frame the first word begins in
        caps.append([f, c["text"]])
        prev = f
    end = max(int(math.ceil(plan_out["captions"][-1]["end"] * fps)), prev + 1)
    return caps, end


def build():
    st = cli.get("/status")
    if st.get("paused"):
        raise SystemExit("VinciEdit is paused. Press play first.")
    if st.get("task"):
        raise SystemExit("another editing task is still open")
    if (st.get("timeline") or "").lower().startswith(("vinciedit checkpoint", "editai checkpoint")):
        raise SystemExit("this is a checkpoint timeline; open your own timeline first")
    out = plan()
    if out["timeline"] != st["timeline"]:
        raise SystemExit("the active timeline changed while listening")
    caps, end = frames_for(out)
    print(f"PROGRESS placing {len(caps)} captions", file=sys.stderr)
    r = cli.post("/op", {"op": "build_captions", "args": {"source": out["timeline"], "captions": caps, "end": end}},
                 timeout=900)
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not build the captions"))
    return {**r["result"], "source": out["timeline"], "aligned_clips": out["aligned_clips"]}


def prepare(reuse=False, track=None):
    """track: an empty video track to put the captions on (None = a new track on top)."""
    r = cli.post("/op", {"op": "prepare_captions", "args": {"reuse": reuse, **({"track": int(track)} if track else {})}})
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not prepare a copy"))
    return r["result"]


def with_case(text, case):
    return text.upper() if case == "upper" else keep_i(text) if case == "lower" else text


def adjusted(look, adjust):
    """The style's look with this edit's own position / size (x, y, size); the saved style isn't changed."""
    out = dict(look)
    for k, lo, hi in (("x", 0.0, 1.0), ("y", 0.0, 1.0), ("size", 0.01, 0.5)):
        if (adjust or {}).get(k) is not None:
            try:
                v = float(adjust[k])
            except (TypeError, ValueError):
                raise SystemExit(f"{k} must be a number")
            if not lo <= v <= hi:
                raise SystemExit(f"{k} must be between {lo:g} and {hi:g}")
            out[k] = round(v, 4)
    return out


def place(style_id=None, adjust=None, text=None):
    """Editable captions: one Text+ clip per caption on the prepared copy's empty top track, in a saved style
    (adjust = {x, y, size}, text = {lower, punctuation, abbreviations}: for this edit only; text None = the style's saved text options)."""
    look = adjusted(style_look(style_id), adjust)
    opt = text_options(look.get("text") if text is None else text)      # this edit's choice, else the style's own
    st = cli.get("/status")
    if st.get("paused"):
        raise SystemExit("VinciEdit is paused. Press play first.")
    tl = cli.get("/timeline")
    steps = prog.Steps(("captions.listen", max(1, sum(len(t["clips"]) for t in tl.get("tracks", []) if (t["type"], t["index"]) == ("audio", 1)))),
                       ("captions.place", 0.9 * fp.audio_seconds()))
    steps.next("Transcribing")
    out = plan(look.get("max_chars", MAX_CHARS), text=opt)
    if out["timeline"] != st["timeline"]:
        raise SystemExit("the active timeline changed while listening")
    caps, end = frames_for(out)
    caps = [[f, keep_i(t) if opt["lower"] else with_case(t, look.get("case", "normal"))] for f, t in caps]
    steps.next(f"Placing {len(caps)} captions", units=len(caps))
    r = cli.post("/op", {"op": "place_captions", "args": {"captions": caps, "end": end,
                                                          "style": bridge_style(look)}}, timeout=900)
    steps.end()
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not place the captions"))
    return {**r["result"], "aligned_clips": out["aligned_clips"]}


# ---------------- caption look (font / style / size / position / color) ----------------
STYLE_FILE = os.path.join(ROOT, "data", "caption_style.json")
DEFAULT_LOOK = {"font": "Arial", "style": "Bold", "size": 0.08, "x": 0.5, "y": 0.15, "color": "#ffffff",
               "aspect": "horizontal", "platform": "none", "adv": {}, "case": "normal", "max_chars": MAX_CHARS,
               "text": dict(TEXT_DEFAULTS)}      # text = lower case / punctuation / short forms used when placing; aspect only frames the preview; Resolve uses the timeline's own size
STYLE_WORDS = {"regular", "bold", "italic", "oblique", "light", "semilight", "semibold", "demibold", "black", "heavy",
               "medium", "thin", "extralight", "ultralight", "extrabold", "ultrabold", "condensed", "narrow", "book"}


def font_names(path):
    """[(family, style, index in file)] from a .ttf/.otf/.ttc 'name' table: English family (ID 1) + style (ID 2), the names
    Windows apps list (the registry's display names can be translated, e.g. 'Gill Sans MT Fett')."""
    import struct
    out = []
    with open(path, "rb") as f:
        def at(off, n):
            f.seek(off)
            b = f.read(n)
            if len(b) < n:
                raise ValueError("short font file")
            return b
        head = at(0, 12)
        offs = [0]
        if head[:4] == b"ttcf":
            n = struct.unpack(">I", head[8:12])[0]
            offs = list(struct.unpack(f">{n}I", at(12, 4 * n)))
        for index, base in enumerate(offs):
            ntab = struct.unpack(">H", at(base + 4, 2))[0]
            recs = at(base + 12, 16 * ntab)
            name_off = next((struct.unpack(">I", recs[i + 8:i + 12])[0] for i in range(0, len(recs), 16)
                             if recs[i:i + 4] == b"name"), None)
            if name_off is None:
                continue
            _, count, sto = struct.unpack(">HHH", at(name_off, 6))
            got = {}
            for i in range(count):
                pid, eid, lang, nid, ln, so = struct.unpack(">6H", at(name_off + 6 + 12 * i, 12))
                if nid not in (1, 2):
                    continue
                rank = 0 if (pid == 3 and lang == 0x409) else 1 if pid == 3 else 2 if (pid == 1 and lang == 0) else None
                if rank is None or (nid in got and got[nid][0] <= rank):
                    continue
                raw = at(name_off + sto + so, ln)
                txt = raw.decode("utf-16-be", "replace") if pid == 3 else raw.decode("latin-1")
                got[nid] = (rank, txt.strip("\x00 ").strip())
            if got.get(1, (0, ""))[1]:
                out.append((got[1][1], got.get(2, (0, "Regular"))[1] or "Regular", index))
    return out


def fonts(files=None):
    """Installed font families and their styles (machine + this user). Names come from the font files themselves;
    the registry's display name is only a fallback when a file can't be read."""
    import re, winreg
    fam = {}
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(key)[1]):
            name, file = winreg.EnumValue(key, i)[:2]
            if isinstance(file, str) and file.lower().endswith((".ttf", ".otf", ".ttc")):
                try:
                    full = file if os.path.isabs(file) else os.path.join(win_fonts, file)
                    pairs = font_names(full)
                except Exception:
                    pairs = []
                if pairs:
                    for family, style, index in pairs:
                        fam.setdefault(family, set()).add(style)
                        if files is not None:                       # {(family, style): (file, index)} for caption_video.py
                            files.setdefault((family, style), (full, index))
                    continue
            name = re.sub(r"\s*\((TrueType|OpenType|All res)\)$", "", name).split(" & ")[0].strip()
            words = name.split()
            k = len(words)
            while k > 1 and words[k - 1].lower() in STYLE_WORDS:
                k -= 1
            family, style = " ".join(words[:k]), " ".join(words[k:]) or "Regular"
            if family and not re.search(r"\d+(,\d+)*$", family):          # skip bitmap sizes like "Courier 10,12,15"
                fam.setdefault(family, set()).add(style)
    order = lambda st: (st != "Regular", st != "Bold", st)
    return [{"family": k, "styles": sorted(v, key=order)} for k, v in sorted(fam.items(), key=lambda kv: kv[0].lower())]


def load_look():
    try:
        return {**DEFAULT_LOOK, **json.load(open(STYLE_FILE, encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULT_LOOK)


def clean_look(look):
    import re
    out = {}
    for k in ("font", "style"):
        v = look.get(k)
        if not isinstance(v, str) or not v.strip() or len(v) > 100:
            raise SystemExit(f"choose a {k}")
        out[k] = v.strip()
    for k, lo, hi in (("size", 0.01, 0.5), ("x", 0.0, 1.0), ("y", 0.0, 1.0)):
        v = look.get(k)
        if not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise SystemExit(f"{k} must be between {lo} and {hi}")
        out[k] = round(float(v), 4)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(look.get("color", ""))):
        raise SystemExit("color must look like #ffffff")
    out["color"] = look["color"].lower()
    out["aspect"] = look.get("aspect", "horizontal")
    if out["aspect"] not in ("horizontal", "vertical"):
        raise SystemExit("frame must be horizontal or vertical")
    out["platform"] = look.get("platform", "none")         # preview only: which app's buttons to draw on top
    if out["platform"] not in ("none", "instagram", "tiktok", "youtube"):
        raise SystemExit("unknown app")
    out["adv"] = textplus.clean_adv(look.get("adv"))      # advanced Text+ settings {InputID: value}
    out["case"] = look.get("case", "normal")               # capitals: as spoken / ALL CAPS / all lower
    if out["case"] not in ("normal", "upper", "lower"):
        raise SystemExit("unknown capitalization")
    mc = look.get("max_chars", MAX_CHARS)                  # letters per caption (the phrase is split to fit)
    if not isinstance(mc, int) or isinstance(mc, bool) or not 4 <= mc <= 40:
        raise SystemExit("letters per caption must be 4 to 40")
    out["max_chars"] = mc
    out["text"] = text_options(look.get("text"))         # caption text: lower case / punctuation / short forms
    return out


# ---------------- saved caption styles (data/caption_styles.json) ----------------
STYLES_FILE = os.environ.get("EDITAI_CAPTION_STYLES_FILE") or os.path.join(ROOT, "data", "caption_styles.json")


def load_styles():
    """[{id, name, look}]. The first time, the old single look (if any) becomes 'My captions'."""
    try:
        with open(STYLES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("styles"), list):
            return [s for s in data["styles"] if isinstance(s, dict) and s.get("id") and isinstance(s.get("look"), dict)]
        raise ValueError("no style list")
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        # Damaged file: keep it (never overwrite the user's styles), start a fresh list beside it.
        keep = os.path.splitext(STYLES_FILE)[0] + time.strftime(".damaged-%Y%m%d-%H%M%S.json")
        try:
            os.replace(STYLES_FILE, keep)
        except OSError:
            raise SystemExit(f"the caption styles file can't be read: {STYLES_FILE}")
        print(f"the caption styles file was damaged; it was kept as {os.path.basename(keep)}", file=sys.stderr)
        return []
    if os.path.exists(STYLE_FILE):
        return [{"id": "s1", "name": "My captions", "look": load_look()}]
    return []


def _write_styles(styles):
    os.makedirs(os.path.dirname(STYLES_FILE), exist_ok=True)
    tmp = STYLES_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"styles": styles}, f, indent=1)
    os.replace(tmp, STYLES_FILE)


def list_styles():
    return [{**s, "look": {**DEFAULT_LOOK, **s["look"]}} for s in load_styles()]


def save_style(a):
    """{id?, name, look} -> saved style. With a known id it replaces that style; otherwise a new one is added."""
    name = a.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise SystemExit("give the style a name (up to 60 letters)")
    name = name.strip()
    look = clean_look({**DEFAULT_LOOK, **(a.get("look") or {})})
    styles = load_styles()
    sid = a.get("id")
    if any(s["name"].lower() == name.lower() and s["id"] != sid for s in styles):
        raise SystemExit(f'there is already a style called "{name}"')
    hit = next((s for s in styles if s["id"] == sid), None) if sid else None
    if hit:
        hit.update(name=name, look=look)
    else:
        n = 1 + max([int(s["id"][1:]) for s in styles if re.fullmatch(r"s\d+", s["id"])] + [0])
        hit = {"id": f"s{n}", "name": name, "look": look}
        styles.append(hit)
    _write_styles(styles)
    return hit


def delete_style(a):
    styles = load_styles()
    keep = [s for s in styles if s["id"] != a.get("id")]
    if len(keep) == len(styles):
        raise SystemExit("that style doesn't exist")
    _write_styles(keep)
    return {"deleted": a.get("id")}


def from_video(a):
    """Caption styles recreated from a finished video (tools/caption_video.py)."""
    import caption_video
    return caption_video.analyze(a.get("path"))


def style_look(style_id):
    """The look of a saved style (by id or name). Without an id: the only saved style, or the old single look."""
    styles = load_styles()
    if style_id:
        hit = next((s for s in styles if style_id in (s["id"], s["name"])), None)
        if not hit:
            raise SystemExit("that caption style doesn't exist any more")
        return {**DEFAULT_LOOK, **hit["look"]}
    if len(styles) > 1:
        raise SystemExit("choose which caption style to use: " + ", ".join(s["name"] for s in styles))
    return {**DEFAULT_LOOK, **styles[0]["look"]} if styles else load_look()


def save_look(look):
    look = clean_look(look)
    os.makedirs(os.path.dirname(STYLE_FILE), exist_ok=True)
    json.dump(look, open(STYLE_FILE, "w", encoding="utf-8"), indent=1)
    return look


def bridge_style(look):
    """Overlay look -> the bridge's Text+ inputs (color as 0..1 floats)."""
    c = look["color"]
    st = {"font": look["font"], "style": look["style"], "size": look["size"], "x": look["x"], "y": look["y"],
          "r": int(c[1:3], 16) / 255, "g": int(c[3:5], 16) / 255, "b": int(c[5:7], 16) / 255}
    if look.get("adv"):
        st["extra"] = look["adv"]
    return st


def read_textplus():
    """Ask the bridge for the real Text+ inputs (read only; needs a Text+ clip on the open timeline)."""
    r = cli.post("/op", {"op": "textplus_inputs", "args": {}}, timeout=60)
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not read the Text+ settings"))
    textplus.save_probe(r["result"])
    return textplus.schema()


def caption_track(tl):
    """Highest video track whose clips are all Text+ (the captions)."""
    for t in sorted((t for t in tl["tracks"] if t["type"] == "video"), key=lambda t: -t["index"]):
        if t["clips"] and all(c["name"] == "Text+" for c in t["clips"]):
            return t["index"]
    raise SystemExit("no caption track (a video track holding only Text+ clips) on this timeline")


def frame(a=None):
    """A still of the open timeline's footage (middle of its first footage clip) for the caption preview, and the
    picture's shape (ffmpeg turns phone videos upright, so a vertical phone clip comes out vertical). Read only."""
    import base64, subprocess, cv2, imageio_ffmpeg, numpy as np
    tl = cli.get("/timeline")
    if tl.get("error") or not tl.get("tracks"):
        raise SystemExit("open a timeline in Resolve first")
    made = os.path.normcase(os.path.realpath(os.path.expanduser("~/.editai/broll/out")))
    fps = float(tl.get("fps") or 24)
    for t in sorted((t for t in tl["tracks"] if t["type"] == "video"), key=lambda t: t["index"]):
        for c in t["clips"]:
            if c["name"] == "Text+":
                continue
            info = cli.get(f"/clipinfo?id={c['id']}")
            p = info.get("path")
            if not p or not os.path.isfile(p) or os.path.normcase(os.path.realpath(p)).startswith(made + os.sep):
                continue
            at = (float(info.get("src_start") or 0) + float(info.get("duration") or c.get("duration") or 0) / 2) / fps
            exe, hide = imageio_ffmpeg.get_ffmpeg_exe(), getattr(subprocess, "CREATE_NO_WINDOW", 0)
            fit = "scale=w='if(gt(iw,ih),min(960,iw),-2)':h='if(gt(iw,ih),-2,min(960,ih))'"
            png = subprocess.run([exe, "-v", "error", "-ss", f"{at:.3f}", "-i", p, "-frames:v", "1", "-vf", fit, "-f", "image2pipe",
                                  "-c:v", "png", "-"], capture_output=True, creationflags=hide).stdout
            img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
            if img is None:
                continue
            h, w = img.shape[:2]
            jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1]
            return {"image": "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode(), "width": w, "height": h,
                    "aspect": "vertical" if h > w * 1.2 else "horizontal", "timeline": tl.get("name", ""), "clip": os.path.basename(p)}
    raise SystemExit("no footage on this timeline to show behind the captions")


def restyle(style_id=None):
    """Apply a saved style to every caption on the active timeline, under a checkpoint."""
    look = style_look(style_id)
    st = cli.get("/status")
    if st.get("paused"):
        raise SystemExit("VinciEdit is paused. Press play first.")
    if st.get("task"):
        raise SystemExit("another editing task is still open")
    idx = caption_track(cli.get("/timeline"))
    steps = prog.Steps(("restyle", 1))
    steps.next("Changing the captions")
    begun = cli.post("/op", {"op": "begin_task", "args": {"label": "restyle captions"}})
    if not begun.get("ok"):
        raise SystemExit("could not save a checkpoint, nothing changed: " + str(begun.get("error")))
    try:
        r = cli.post("/op", {"op": "style_captions", "args": {"track": idx, "style": bridge_style(look)}}, timeout=300)
        steps.end()
    finally:
        cli.post("/op", {"op": "end_task", "args": {}})
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not restyle the captions"))
    return r["result"]


COMMANDS = {"plan": lambda: plan(), "build": lambda: build(), "prepare": lambda: prepare(), "place": lambda: place(),
            "reuse": lambda: prepare(reuse=True)}


API = {"frame": frame, "plan": lambda a: plan(), "build": lambda a: build(), "prepare": lambda a: prepare(track=a.get("track")),
       "reuse": lambda a: prepare(reuse=True, track=a.get("track")), "place": lambda a: place(a.get("style"), a.get("adjust"), a.get("text")),
       "restyle": lambda a: restyle(a.get("style")),
       "from_video": lambda a: from_video(a), "new_look": lambda a: dict(DEFAULT_LOOK),
       "styles": lambda a: list_styles(), "save_style": save_style, "delete_style": delete_style,
       "fonts": lambda a: fonts(), "get_look": lambda a: load_look(), "save_look": lambda a: save_look(a),
       "adv_schema": lambda a: textplus.schema(), "read_textplus": lambda a: read_textplus()}


def main(argv):
    if argv[:1] in (["prepare"], ["place"], ["reuse"]):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                res = place(argv[1]) if argv[0] == "place" and len(argv) > 1 else COMMANDS[argv[0]]()
        except SystemExit as e:
            print("ERROR:", e)
            return
        print(json.dumps(res, indent=1))
        return
    if argv[:1] == ["api"] and len(argv) >= 2 and argv[1] in API:
        try:
            args = json.loads(sys.stdin.readline() or "{}") if argv[2:3] == ["@stdin"] else json.loads(argv[2]) if len(argv) > 2 else {}
            with contextlib.redirect_stdout(sys.stderr):
                res = API[argv[1]](args if isinstance(args, dict) else {})
            out = {"ok": True, "result": res}
        except SystemExit as e:
            out = {"ok": False, "error": str(e)}
        except Exception as e:
            out = {"ok": False, "error": f"could not reach Resolve or read media ({type(e).__name__}: {e})"}
        print("RESULT:" + json.dumps(out))
        return
    if argv[:1] == ["build"]:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                res = build()
        except SystemExit as e:
            print("ERROR:", e)
            return
        print(json.dumps(res, indent=1))
        return
    if argv[:1] != ["plan"]:
        print(__doc__)
        return
    try:
        with contextlib.redirect_stdout(sys.stderr):
            out = plan()
    except SystemExit as e:
        print("ERROR:", e)
        return
    sh = sorted(out["onset_shifts_s"])
    print(f"WhisperX-aligned clips: {out['aligned_clips']}")
    print(f"{out['timeline']}: {len(out['captions'])} captions; start moved vs Whisper: min {sh[0]}s, median {sh[len(sh)//2]}s, max {sh[-1]}s")
    for c in out["captions"]:
        print(f"{c['start']:7.2f}s  ->{c['end']:7.2f}s  {c['text']}")


if __name__ == "__main__":
    main(sys.argv[1:])
