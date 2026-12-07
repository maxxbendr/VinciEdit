"""Make a NEW, tighter timeline with the pauses cut out. The original timeline is never changed.

  python tools/tighten.py api plan '{}'     show what would be kept
  python tools/tighten.py api build '{}'    build "<name> tight"
Works on simple timelines: clips on video track 1 with their audio on track 1, nothing on other tracks.
New clips start at default volume/zoom/grade (scripting can't copy them).
"""
import contextlib, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import find_pauses  # noqa: E402
import prog  # noqa: E402

PAD_S = 0.10            # default padding: seconds of the cut deadspace kept after each clip (the user sets it)
LEAD_IN_S = 0.004       # the first clip of a cut timeline starts this long before its sound (rounded up to whole frames)
MIN_KEEP = 3            # frames; slivers shorter than this are dropped
SETTINGS = os.environ.get("EDITAI_CUT_FILE") or os.path.join(os.path.dirname(HERE), "data", "cut.json")


def pad_s():
    """The padding the user chose (seconds), else the default."""
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return min(5.0, max(0.0, float(json.load(f)["pad_s"])))
    except (OSError, ValueError, KeyError, TypeError):
        return PAD_S


def set_pad(v):
    v = round(min(5.0, max(0.0, float(v))), 3)
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump({"pad_s": v}, f)
    return v


def lead_frames(fps):
    """A clip can only start on a whole frame, so 4 ms becomes one frame."""
    return max(1, math.ceil(LEAD_IN_S * fps - 1e-9))


def keep_segments(clips, start, pauses, fps, pad=None):
    """[[clip_id, offset_into_clip, length]] = what remains of the clips after removing the pauses.
    Each clip starts right where its sound starts; `pad` seconds of the pause after it are kept."""
    keep = round((pad_s() if pad is None else pad) * fps)
    end = max(c["end"] for c in clips) - start
    cuts = []
    for p in pauses:
        a, b = p["frame"], p["frame"] + round(p["seconds"] * fps)
        a2 = a if a <= 0 else a + keep                   # nothing to keep before the very beginning
        b2 = b
        if b2 > a2:
            cuts.append((a2, b2))
    out = []
    for c in sorted(clips, key=lambda c: c["start"]):
        lo, hi = c["start"] - start, c["end"] - start
        pos = lo
        for a, b in cuts + [(hi, hi)]:
            if b <= pos or a > hi:
                continue
            if min(a, hi) - pos >= MIN_KEEP:
                out.append([c["id"], pos - lo, min(a, hi) - pos])
            pos = max(pos, b)
        if pos < hi and not any(a <= hi <= b or a >= hi for a, b in cuts + [(hi, hi)]):
            out.append([c["id"], pos - lo, hi - pos])
    return out


def plan(pad=None):
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("no active timeline")
    video = [t for t in tl["tracks"] if t["type"] == "video"]
    audio = [t for t in tl["tracks"] if t["type"] == "audio"]
    if any(t["clips"] for t in video[1:] + audio[1:]):
        raise SystemExit("this only works on a simple timeline: nothing on tracks other than video 1 and audio 1")
    v, a = video[0]["clips"] if video else [], audio[0]["clips"] if audio else []
    if not v or sorted((c["start"], c["end"], c["name"]) for c in v) != sorted((c["start"], c["end"], c["name"]) for c in a):
        raise SystemExit("audio track 1 must match video track 1 clip for clip")
    found = find_pauses.find()
    if not found["pauses"]:
        raise SystemExit("no pauses found, so there's nothing to cut")
    if found["clips_without_media"]:
        raise SystemExit("some clips have no source media to listen to")
    fps = float(tl["fps"])
    pad = pad_s() if pad is None else round(min(5.0, max(0.0, float(pad))), 3)
    segments = keep_segments(v, tl["start"], found["pauses"], fps, pad)
    if not segments:
        raise SystemExit("that would remove everything")
    before = sum(c["duration"] for c in v)
    return {"timeline": tl["name"], "segments": segments, "pauses": len(found["pauses"]), "pad_s": pad, "lead": lead_frames(fps),
            "before_s": round(before / fps, 1), "after_s": round(sum(s[2] for s in segments) / fps, 1)}


def build():
    st = prog.Steps(("listen", find_pauses.audio_seconds()), ("build", 15))
    st.next("Transcribing")
    p = plan()
    st.next("Cutting", units=len(p["segments"]))
    out = cli.post("/op", {"op": "build_tight", "args": {"segments": p["segments"], "source": p["timeline"], "lead": p["lead"]}}, timeout=600)
    st.end()
    if not out.get("ok"):
        raise SystemExit(out.get("error", "could not build the new timeline"))
    return {**p, **out["result"]}


def main(argv):
    if len(argv) < 2 or argv[0] != "api" or argv[1] not in ("plan", "build"):
        print(__doc__)
        return
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = plan() if argv[1] == "plan" else build()
        out = {"ok": True, "result": result}
    except SystemExit as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:
        out = {"ok": False, "error": f"could not reach Resolve or read media ({type(e).__name__}: {e})"}
    print("RESULT:" + json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
