"""Presets: saved settings for a whole edit (padding, caption style, color), used by the Edit workflow's preset path.

  python -I tools/presets.py api list|save|rename|delete|from_video '{...}'

A preset = {id, name, pad_s, captions: <caption style id> | false | null,
            color: {style: <color style id> | null, match: {q, chroma} | null, made: <color style id> | null} | {off: true} | null, video}
null = not configured: the Edit workflow stops at that step and lets the user set it (or skip); false / off = "none".
color.match = the color of a finished video (measured in the overlay with vinciedit/src/grade.ts stats()); when the preset is used it is
matched to the timeline's own footage, saved as the color style color.made and put on the footage clips.
from_video works the rest out of a finished video: padding (pause kept after speech before a cut; cuts found by tools/style.py),
caption look (tools/caption_video.py). Nothing is saved until the user saves the preset.
Saved in data/presets.json (EDITAI_PRESETS_FILE for tests). The old editing styles (data/styles.db) become presets the first time.
"""
import contextlib, json, os, re, statistics, sys, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prog  # noqa: E402

ROOT = os.path.dirname(HERE)
FILE = os.environ.get("EDITAI_PRESETS_FILE") or os.path.join(ROOT, "data", "presets.json")
COLOR_FILE = os.path.join(os.environ.get("EDITAI_COLOR_DIR") or os.path.join(ROOT, "data"), "color_styles.json")
PAD_S = 0.10
VIDEO = re.compile(r"\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$", re.I)


def _read():
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)["presets"]
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f"the preset file is damaged ({e}); nothing was changed")


def _write(presets):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"presets": presets}, f, indent=1)
    os.replace(FILE + ".tmp", FILE)


def _migrate():
    """First use: start with no presets (the old editing styles only held pacing, which was removed)."""
    _write([])
    return []


def blank(name="", **kw):
    p = {"id": uuid.uuid4().hex[:12], "name": name, "pad_s": PAD_S, "captions": None, "color": None, "video": ""}
    p.update(kw)
    return p


def presets():
    got = _read()
    if got is None:
        return _migrate()
    for p in got:                                            # presets saved while pacing still existed
        p.pop("pacing", None)
    return got


def get(pid):
    hit = next((p for p in presets() if pid in (p["id"], p["name"])), None)
    if not hit:
        raise SystemExit("that preset was deleted")
    return hit


def caption_ids():
    import captions
    return {s["id"] for s in captions.list_styles()}


def color_ids():
    try:
        with open(COLOR_FILE, encoding="utf-8") as f:
            return {s["id"] for s in json.load(f)}
    except (OSError, ValueError):
        return set()


def _num(v, lo, hi, what):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise SystemExit(f"{what} must be a number")
    if not lo <= v <= hi:
        raise SystemExit(f"{what} must be between {lo:g} and {hi:g}")
    return round(v, 3)


def _stats(m):
    if m is None:
        return None
    try:
        q = [[_num(x, 0, 1, "color") for x in ch] for ch in m["q"]]
        if len(q) != 3 or any(len(ch) != 3 for ch in q):
            raise ValueError
        return {"q": q, "chroma": _num(m["chroma"], 0, 1, "color")}
    except (KeyError, TypeError, ValueError):
        raise SystemExit("the measured color of the video is damaged; measure it again")


def save(a):
    """{id?, name, pad_s, captions, color, video} -> the saved preset (an id that exists is replaced)."""
    name = str(a.get("name") or "").strip()
    if not name or len(name) > 60:
        raise SystemExit("give the preset a name (up to 60 letters)")
    ps = presets()
    old = next((p for p in ps if p["id"] == a.get("id")), None) if a.get("id") else None
    if any(p["name"].lower() == name.lower() and p is not old for p in ps):
        raise SystemExit(f'there is already a preset called "{name}"')
    cap = a.get("captions")
    if cap not in (None, False):
        if not isinstance(cap, str) or cap not in caption_ids():
            raise SystemExit("that caption style was deleted; choose another one")
    col = a.get("color")
    if col is None:
        color = None
    elif col.get("off"):
        color = {"off": True}
    else:
        cs, made = col.get("style") or None, col.get("made") or None
        if cs and cs not in color_ids():
            raise SystemExit("that color style was deleted; choose another one")
        match = _stats(col.get("match"))
        if cs and match:
            raise SystemExit("choose either a color style or the video's color, not both")
        color = {"style": cs, "match": match, "made": made if made in color_ids() else None} if cs or match else None
    p = {"id": old["id"] if old else uuid.uuid4().hex[:12], "name": name, "pad_s": _num(a.get("pad_s", PAD_S), 0, 5, "padding"),
         "captions": cap, "color": color, "video": str(a.get("video") or "")[:500]}
    _write([p if x is old else x for x in ps] if old else ps + [p])
    return p


def set_made(a):
    """The color style made by matching this preset's video color to a timeline (kept so the next use replaces it)."""
    ps = presets()
    p = next((x for x in ps if x["id"] == a.get("id")), None)
    if not p:
        raise SystemExit("that preset was deleted")
    if not p.get("color") or p["color"].get("off"):
        raise SystemExit("this preset has no video color to match")
    p["color"]["made"] = a.get("made") if a.get("made") in color_ids() else None
    _write(ps)
    return p


def missing(p):
    """The settings a preset leaves to the edit (not configured)."""
    return [k for k in ("captions", "color") if p.get(k) is None]


def rename(a):
    p = get(a.get("id"))
    return save({**p, "name": a.get("name")})


def delete(a):
    ps = presets()
    keep = [p for p in ps if p["id"] != a.get("id")]
    if len(keep) == len(ps):
        raise SystemExit("that preset doesn't exist")
    _write(keep)
    return {"deleted": a.get("id")}


# ---------------- working a preset out from a finished video ----------------
def padding(cuts, words):
    """How much pause the editor left after the last word before each cut (median), else the default."""
    gaps = []
    for c in cuts:
        before = [e for s, e, _ in words if e <= c + 0.02]
        after = [s for s, e, _ in words if s >= c - 0.02]
        if before and after:
            g = c - max(before)
            if 0 <= g < 1.0 and min(after) - c < 1.5:        # a cut between two spoken bits
                gaps.append(max(0.0, g))
    return (round(min(0.5, statistics.median(gaps)), 2), len(gaps)) if len(gaps) >= 2 else (PAD_S, 0)


def from_video(a):
    import caption_video, find_pauses as fp, style
    path = str(a.get("path") or "")
    if not VIDEO.search(path) or not os.path.isfile(path):
        raise SystemExit("that isn't a video file (mp4, mov, mkv, avi, webm…), or it was moved")
    st = prog.Steps(("presets.watch", 1), ("presets.listen", 1), ("presets.captions", 1))
    st.next("Watching the cuts")
    v = style.analyze_video(path)
    cuts = v["cut_times_s"]
    dur = v["analyzed_seconds"]
    st.next("Listening")
    try:
        words = [(a_, b_, t) for a_, b_, t in fp.spoken_words(path, 0, dur, on=prog.tick) if t]
    except SystemExit:
        words = []
    pad, seen = padding(cuts, words)
    st.next("Looking for captions")
    try:
        found = caption_video.analyze(path)["styles"]
    except SystemExit:
        found = []
    st.end()
    cap = found[0] if found else None                        # (no captions found = left unset: the edit asks)
    return {"name": re.sub(r"\.[^.]+$", "", os.path.basename(path))[:45], "video": path, "pad_s": pad, "pad_from": seen,
            "cuts": len(cuts),
            "caption": {"look": cap["look"], "sample": cap.get("sample", ""), "examples": cap.get("examples", [])[:3]} if cap else None}


API = {"list": lambda a: presets(), "save": save, "rename": rename, "delete": delete, "set_made": set_made,
       "from_video": from_video, "new": lambda a: blank()}


def main(argv):
    if len(argv) < 2 or argv[0] != "api" or argv[1] not in API:
        print(__doc__)
        return
    try:
        args = json.loads(sys.stdin.readline() or "{}") if argv[2:3] == ["@stdin"] else json.loads(argv[2]) if len(argv) > 2 else {}
        with contextlib.redirect_stdout(sys.stderr):
            out = {"ok": True, "result": API[argv[1]](args)}
    except SystemExit as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:
        out = {"ok": False, "error": f"something went wrong ({type(e).__name__}: {e})"}
    print("RESULT:" + json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
