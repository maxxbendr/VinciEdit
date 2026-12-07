"""B-roll: Claude picks the moment in the chosen clips (or follows the user's description) and writes a short motion-graphics
clip as a HyperFrames composition; HyperFrames renders it to MP4 and the bridge lays it over the video, video only.

  python -I tools/broll.py api clips|make|place '{...}'
  python tools/broll.py place <file.mp4> <seconds from timeline start> [--track N]      (CLI, an already rendered file)

make {ids, context?}: ids = video clips the b-roll may go over; context = what it should show / how it should look.
  -> {file, path, at_s, duration_s, title, reason, track}. Nothing in Resolve changes yet.
place {file, at_s, timeline?, track?}: under one checkpoint; track = the lowest free unlocked video track above the clips
  there (a new track on top if none is free). Your clips, captions and audio are not moved.
Claude gets the words spoken in the chosen clips and their timings, never footage. It answers with text only (no tools);
the page it writes may only use GSAP from the CDN, and is checked before HyperFrames renders it locally.
"""
import contextlib, json, math, os, re, subprocess, sys, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402
import llm  # noqa: E402,F401  FIRST: takes the API key out of reach of every program this tool starts

HOME = os.path.join(os.path.expanduser("~"), ".editai")
OUT = os.path.join(HOME, "broll", "out")                     # the only folder the bridge's place_broll reads from
WORK = os.environ.get("EDITAI_BROLL_WORK") or os.path.join(HOME, "hyperframes-broll")
HF_CLI = os.path.join(HOME, "hyperframes-repo", "skills", "hyperframes", "scripts", "plugin-cli.mjs")
FFMPEG_DIR = os.path.join(HOME, "ffmpeg")                     # a full ffmpeg + ffprobe (see CLAUDE.md)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MIN_S, MAX_S = 2.0, 6.0
GSAP = "https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"

SYSTEM = """You make short b-roll clips (motion graphics) that are laid over a talking video in DaVinci Resolve.
You get the words spoken in the parts of the video the user chose, with their times in seconds from the start of the timeline.
Pick the moment where a b-roll helps most (a thing, number, place, plan or idea that is said), or follow the user's wishes if given.
Then write the clip as ONE HyperFrames HTML page (HTML + CSS + GSAP, rendered to video frame by frame). Rules:
- Root: <div id="root" data-composition-id="main" data-start="0" data-duration="D" data-width="W" data-height="H">, D = duration_s.
  Inside it ONE <div id="scene" class="clip" data-start="0" data-duration="D" data-track-index="0"> holding everything.
- The only external script is <script src="%s"></script>. No other scripts, links, images, video, audio, iframes or fonts files.
- One inline script: const tl = gsap.timeline({ paused: true }); ...tweens...; window.__timelines["main"] = tl; tl.seek(0);
- Everything visible is a function of timeline time: no Date.now, Math.random, fetch, timers, requestAnimationFrame, repeat:-1.
- Animate transforms/opacity with GSAP. NEVER write a CSS transform (translate, scale, rotate, translate(-50%%)) on an element that GSAP
  also animates: set its start state with gsap.set() or fromTo() instead, and center with left/top/margins or a flex wrapper.
  Start states that must be hidden may use CSS opacity:0.
- Nothing may cover text: give text a higher z-index than every shape, panel or background that overlaps it; no opaque box over a label.
- Fonts by name only: Inter, Montserrat, Outfit, Oswald, Poppins, Roboto, JetBrains Mono, Space Mono, Playfair Display, Archivo Black.
- Full frame, opaque background (it covers the video). Draw everything with HTML/CSS/SVG. Big, few words: a headline >= 7%% of the width.
- Keep text inside the middle 80%%. For a vertical frame keep the top 12%%, bottom 22%% and right 15%% free of text (app buttons).
- Fade in over ~0.25 s at the start and out over ~0.25 s at the end. Make it lively: things arrive, move, count, draw.
- duration_s between %g and %g. start_s must be inside the chosen parts, ideally where the related words start, and the clip
  should end before the chosen part ends.
Answer with the JSON only.""" % (GSAP, MIN_S, MAX_S)
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["start_s", "duration_s", "title", "reason", "html"],
          "properties": {"start_s": {"type": "number"}, "duration_s": {"type": "number"}, "title": {"type": "string"},
                         "reason": {"type": "string"}, "html": {"type": "string"}}}
BANNED = [r"\bfetch\s*\(", r"XMLHttpRequest", r"WebSocket", r"\bimport\s*\(", r"<\s*(iframe|link|img|video|audio|object|embed|form|base|meta\s+http-equiv)\b",
          r"url\s*\(\s*['\"]?\s*(https?:|file:|//)", r"\beval\s*\(", r"new\s+Function", r"localStorage|sessionStorage|indexedDB|document\.cookie",
          r"window\.open|location\s*=|navigator\.", r"\bsetTimeout|\bsetInterval|requestAnimationFrame", r"Date\.now|Math\.random", r"@import"]


# ---------------- what is said in the chosen clips ----------------
def progress(msg):
    print("PROGRESS " + msg, file=sys.stderr, flush=True)


def timeline():
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("open a timeline in Resolve first")
    if tl["name"].lower().startswith(("vinciedit checkpoint", "editai checkpoint")):
        raise SystemExit("this is a checkpoint timeline; open your own timeline first")
    return tl


def video_clips(tl):
    return {c["id"]: {**c, "track": t["index"]} for t in tl["tracks"] if t["type"] == "video" for c in t["clips"]}


def sections(tl, ids):
    """The chosen clips as time ranges (frames from the timeline start), touching ones merged."""
    vc = video_clips(tl)
    rs = sorted((vc[i]["start"] - tl["start"], vc[i]["end"] - tl["start"]) for i in ids if i in vc)
    if not rs:
        raise SystemExit("pick at least one clip")
    out = [list(rs[0])]
    for a, b in rs[1:]:
        if a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def words_in(tl, secs):
    """[(start_s, end_s, word)] spoken in the sections, from the audio on A1 under them."""
    import find_pauses as fp
    fps, t0 = float(tl["fps"]), tl["start"]
    a1 = next((t["clips"] for t in tl["tracks"] if t["type"] == "audio" and t["index"] == 1), [])
    parts = [(au, max(a, au["start"] - t0), min(b, au["end"] - t0)) for a, b in secs for au in a1]
    parts = [p for p in parts if p[2] > p[1]]
    st = prog.Steps(("broll.listen", max(1, len(parts))))
    st.next("Listening to the clips")
    out = []
    for n, (au, a, b) in enumerate(parts):
        prog.tick(n / len(parts))
        info = cli.get(f"/clipinfo?id={au['id']}")
        if not info.get("path"):
            continue
        src = info["src_start"] + (a - (au["start"] - t0))
        for w0, w1, w in fp.spoken_words(info["path"], src / fps, (b - a) / fps):
            if w:
                out.append((round(a / fps + w0, 2), round(a / fps + w1, 2), w))
    st.end()
    return sorted(out)


def frame_size(tl, ids):
    """The b-roll's size: the footage's shape as a standard frame (Resolve fits it to the timeline)."""
    import cv2
    vc = video_clips(tl)
    for i in ids:
        info = cli.get(f"/clipinfo?id={i}") if i in vc else {}
        if info.get("path"):
            v = cv2.VideoCapture(info["path"])
            w, h = v.get(3), v.get(4)
            v.release()
            if w and h:
                return (1080, 1920) if h > w * 1.2 else (1920, 1080) if w > h * 1.2 else (1080, 1080)
    return 1920, 1080


def fps_arg(fps):
    for nominal, rational in ((23.976, "24000/1001"), (29.97, "30000/1001"), (59.94, "60000/1001")):
        if abs(fps - nominal) < 0.01:
            return rational
    return str(int(round(fps)))


# ---------------- the AI (tools/llm.py: the user's own OpenAI or Anthropic API key) ----------------
def ask(message):
    import llm
    return llm.ask(SYSTEM, message, SCHEMA, timeout=400)


# The browser itself blocks every network request of the AI's page (the word list above is only a first filter: a
# page could build "fetch" from pieces). Only GSAP from its fixed address and HyperFrames' own local files may load.
# Verified 2026-12-07: a page sneaking fetch/img/script to 127.0.0.1 got nothing through, and the clip still animates.
PAGE_CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline' " + GSAP + "; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; connect-src 'self'; "
            "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")


def with_csp(html):
    meta = f'<meta http-equiv="Content-Security-Policy" content="{PAGE_CSP}">'
    m = re.search(r"<head\b[^>]*>", html, re.I)
    if m:
        return html[:m.end()] + meta + html[m.end():]
    m = re.search(r"<html\b[^>]*>", html, re.I)
    return (html[:m.end()] + "<head>" + meta + "</head>" + html[m.end():]) if m else meta + html


def check_html(html, dur, w, h):
    """Refuse anything but a self-contained page; pin the root's length and size to what was asked."""
    if not isinstance(html, str) or len(html) > 60000 or 'data-composition-id="main"' not in html:
        raise ValueError("the page has no HyperFrames root")
    for pat in BANNED:
        if re.search(pat, html, re.I):
            raise ValueError(f"the page uses something that isn't allowed ({pat})")
    srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*['\"]([^'\"]*)", html, re.I)
    if any(s != GSAP for s in srcs):
        raise ValueError("the page loads a script that isn't allowed")
    root = re.search(r"<div\b[^>]*data-composition-id=\"main\"[^>]*>", html)

    def pin(tag, k, v):
        return re.sub(rf'{k}="[^"]*"', f'{k}="{v}"', tag) if re.search(rf'{k}="', tag) else tag.replace("<div", f'<div {k}="{v}"', 1)
    tag = root.group(0)
    for k, v in (("data-duration", f"{dur:g}"), ("data-width", w), ("data-height", h), ("data-start", 0)):
        tag = pin(tag, k, v)
    return with_csp(html.replace(root.group(0), tag, 1))


# ---------------- HyperFrames ----------------
def hf(args, cwd, timeout=600):
    env = {**os.environ, "PATH": FFMPEG_DIR + os.pathsep + os.environ.get("PATH", ""), "DO_NOT_TRACK": "1"}
    if not os.path.isfile(HF_CLI):
        raise SystemExit("Motion graphics need HyperFrames, which isn't installed on this PC (see the README: optional extras)")
    return subprocess.run(["node", HF_CLI] + args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env, creationflags=NO_WINDOW)


def lint_errors(cwd):
    p = hf(["check", "--json"], cwd)
    try:
        rep = json.loads(p.stdout[p.stdout.index("{"):p.stdout.rindex("}") + 1])
    except ValueError:
        return [] if p.returncode == 0 else [(p.stderr or p.stdout).strip()[-300:]]
    errs = []

    def walk(o):
        if isinstance(o, dict):
            if o.get("severity") == "error" and o.get("code"):
                errs.append(f"{o['code']}: {str(o.get('message', ''))[:200]}")
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(rep)
    return errs if errs or rep.get("ok", True) else ["the check failed"]


def probe(path):
    p = subprocess.run([os.path.join(FFMPEG_DIR, "ffprobe.exe"), "-v", "error", "-select_streams", "v:0", "-count_frames",
                        "-show_entries", "stream=width,height,nb_read_frames", "-of", "json", path],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    s = (json.loads(p.stdout or "{}").get("streams") or [{}])[0]
    return int(s.get("width", 0)), int(s.get("height", 0)), int(s.get("nb_read_frames", 0))


# ---------------- the API ----------------
def clips(a):
    import color
    return color.timeline_clips(a)


def make(a):
    tl = timeline()
    fps = float(tl["fps"])
    ids = [str(i) for i in a.get("ids") or []]
    context = str(a.get("context") or "").strip()[:1500]
    secs = sections(tl, ids)
    st = prog.Steps(("broll.listen_all", 1), ("broll.claude", 1), ("broll.render", 1))
    st.next("Listening to the clips")
    words = words_in(tl, secs)
    w, h = frame_size(tl, ids)
    st.next("The AI is designing the b-roll")
    chosen = "; ".join(f"{a_ / fps:.2f}-{b / fps:.2f} s" for a_, b in secs)
    said = "\n".join(f"{s:.2f}-{e:.2f} {t}" for s, e, t in words) or "(no speech found in these parts)"
    msg = (f"Frame: {w}x{h} ({'vertical' if h > w else 'horizontal'}), {fps:g} fps.\nChosen parts: {chosen}\n"
           f"Words spoken there (seconds from the timeline start):\n{said}\n\n"
           + (f"The user's wishes for this b-roll: {context}\n" if context else
              "No wishes given: find the most relevant moment yourself and choose what to show.\n"))
    job = uuid.uuid4().hex[:8]
    cwd = os.path.join(WORK, job)
    os.makedirs(cwd, exist_ok=True)
    with open(os.path.join(cwd, "hyperframes.json"), "w", encoding="utf-8") as f:
        json.dump({"paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"}}, f)
    problem, soft = "", ""
    for attempt in range(3):                                  # later tries get told what was wrong
        ans = ask(msg + (f"\nYour last page was refused: {problem}\nFix that and answer again." if problem else ""))
        try:
            dur = min(MAX_S, max(MIN_S, float(ans["duration_s"])))
            start = float(ans["start_s"])
            lo, hi = secs[0][0] / fps, secs[-1][1] / fps
            if not any(sa / fps - 0.05 <= start < sb / fps for sa, sb in secs):
                start = min(max(start, lo), max(lo, hi - dur))
            html = check_html(ans["html"], dur, w, h)
            with open(os.path.join(cwd, "index.html"), "w", encoding="utf-8") as f:
                f.write(html)
            errs = lint_errors(cwd)
            if errs:
                soft = "; ".join(errs[:4])
                raise ValueError(soft)
            soft = ""
            break
        except (ValueError, KeyError, TypeError) as e:
            problem = str(e)
    else:
        if not soft:                                          # the page itself was refused: nothing to render
            raise SystemExit(f"The AI's b-roll didn't pass the checks ({problem}). Nothing was changed; try again.")
        progress("HyperFrames still has style complaints; rendering it anyway so you can judge it")
    st.next("Rendering the clip")
    os.makedirs(OUT, exist_ok=True)
    name = f"broll_{time.strftime('%m%d_%H%M%S')}_{job}.mp4"
    path = os.path.join(OUT, name)
    p = hf(["render", "--quality", "delivery", "--fps", fps_arg(fps), "-o", path], cwd)
    if p.returncode or not os.path.isfile(path):
        raise SystemExit("HyperFrames could not render the clip: " + ((p.stderr or p.stdout).strip().splitlines() or ["?"])[-1][:300])
    pw, ph, n = probe(path)
    if (pw, ph) != (w, h) or abs(n - round(dur * fps)) > 1:
        raise SystemExit(f"the rendered clip came out wrong ({pw}x{ph}, {n} frames); nothing was changed")
    st.end()
    at = int(round(start * fps))
    return {"file": name, "path": path, "at_s": round(at / fps, 3), "duration_s": round(n / fps, 3), "frames": n,
            "title": str(ans.get("title", ""))[:80], "reason": str(ans.get("reason", ""))[:400],
            "track": free_track(tl, at, n), "timeline": tl["name"], **({"warning": soft[:300]} if soft else {})}


def free_track(tl, at, n):
    """Lowest unlocked video track above the clips there that is empty from at to at+n; None = a new one on top."""
    t0, vt = tl["start"], [t for t in tl["tracks"] if t["type"] == "video"]
    busy = lambda t: any(c["start"] - t0 < at + n and c["end"] - t0 > at for c in t["clips"])
    under = max([t["index"] for t in vt if busy(t) and any(c["name"] not in ("Text+", "Adjustment Clip") for c in t["clips"]
                                                            if c["start"] - t0 < at + n and c["end"] - t0 > at)] or [1])
    return next((t["index"] for t in sorted(vt, key=lambda t: t["index"]) if t["index"] > under and not t.get("locked") and not busy(t)), None)


def place(a):
    if not re.fullmatch(r"[\w .()-]{1,80}\.(mp4|mov)", str(a.get("file", "")), re.I):
        raise SystemExit("invalid b-roll file")
    st = cli.get("/status")
    if st.get("paused"):
        raise SystemExit("VinciEdit is paused. Press ▶ first.")
    if st.get("task"):
        raise SystemExit("another editing task is still open")
    tl = timeline()
    if a.get("timeline") and tl["name"] != a["timeline"]:
        raise SystemExit(f'open the timeline "{a["timeline"]}" in Resolve first')
    fps = float(tl["fps"])
    at = int(round(float(a["at_s"]) * fps))
    w, h, n = probe(os.path.join(OUT, a["file"]))
    track = a.get("track")
    if track is not None and not isinstance(track, int):
        raise SystemExit("invalid track")
    if track is None:
        track = free_track(tl, at, n)
    op = lambda o, args=None: cli.post("/op", {"op": o, "args": args or {}})
    r = op("begin_task", {"label": "b-roll"})
    if not r.get("ok"):
        raise SystemExit(r.get("error"))
    try:
        if track is None:
            r = op("add_track", {"type": "video"})
            if not r.get("ok"):
                raise SystemExit(r.get("error"))
            track = r["result"]["index"]
        r = op("place_broll", {"file": a["file"], "at": at, "track": track})
    finally:
        op("end_task")
    if not r.get("ok"):
        raise SystemExit(r.get("error"))
    return {**r["result"], "timeline": tl["name"], "at_s": round(at / fps, 3)}


API = {"clips": clips, "make": make, "place": place}


def main(argv):
    if len(argv) >= 2 and argv[0] == "api" and argv[1] in API:
        try:
            args = json.loads(sys.stdin.readline() or "{}") if argv[2:3] == ["@stdin"] else json.loads(argv[2]) if len(argv) > 2 else {}
            with contextlib.redirect_stdout(sys.stderr):
                out = {"ok": True, "result": API[argv[1]](args)}
        except SystemExit as e:
            out = {"ok": False, "error": str(e)}
        except Exception as e:
            out = {"ok": False, "error": f"something went wrong ({type(e).__name__}: {e})"}
        print("RESULT:" + json.dumps(out))
        return
    if len(argv) >= 3 and argv[0] == "place":
        tr = int(argv[argv.index("--track") + 1]) if "--track" in argv else None
        print(place({"file": argv[1], "at_s": float(argv[2]), "track": tr}))
        return
    print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
