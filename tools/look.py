"""Apply a saved style's COLOR LOOK to timeline clips (Phase 6, step 1).

  python tools/look.py plan  <clip_id|all> <style[,style2]> [--strength 0.6]   measure + show the grade, change nothing
  python tools/look.py apply <clip_id|all> <style[,style2]> [--strength 0.6] [--live]
  python tools/look.py reset <clip_id|all> [--live]                             back to a neutral CDL

How it works: it measures the clip's real footage (brightness, contrast, saturation, warmth via OpenCV), compares
that with the style's measured look, and sets a CDL on node 1 that moves the clip toward the style. `--strength`
(0..1) controls how far; several styles are averaged. It is a heuristic starting grade, not a colorist: footage shot
in log/raw will measure oddly, so check the result in the Color page.
Safety: edits go through the bridge's checkpointed task; the active timeline must be named like a test/copy
unless you pass --live. Tools used: bridge ops set_cdl (+ clipinfo).
"""
import json, os, sqlite3, sys
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402

DB = os.path.join(os.path.dirname(HERE), "data", "styles.db")


def style_targets(names):
    rows = []
    c = sqlite3.connect(DB)
    for n in names:
        r = c.execute("select profile from styles where name=?", (n,)).fetchone()
        if not r:
            raise SystemExit(f"no saved style named '{n}' (proposals must be approved first)")
        rows.append(json.loads(r[0])["color"])
    return {k: float(np.mean([r[k] for r in rows])) for k in ("brightness", "contrast", "saturation", "warmth_r_minus_b")}


def clip_stats(path, src_start, src_end, samples=24):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SystemExit(f"can't open the clip's media to measure it: {path}")
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    lo, hi = (src_start, src_end) if 0 <= src_start < src_end <= max(n, 1) else (0, max(n, 1))
    idx = np.linspace(lo, max(lo, hi - 1), samples).astype(int)
    b, c, s, w = [], [], [], []
    for i in idx:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, fr = cap.read()
        if not ok:
            continue
        fr = cv2.resize(fr, (96, 54), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV)
        b.append(g.mean() / 255.0); c.append(g.std() / 255.0)
        s.append(hsv[..., 1].mean() / 255.0); w.append((fr[..., 2].mean() - fr[..., 0].mean()) / 255.0)
    cap.release()
    if len(b) < 3:
        raise SystemExit("couldn't read enough frames from the clip's media to measure it")
    return {"brightness": float(np.mean(b)), "contrast": float(np.mean(c)),
            "saturation": float(np.mean(s)), "warmth_r_minus_b": float(np.mean(w))}


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def compute_cdl(now, target, strength):
    """Move `now` toward `target`. Each correction is damped by `strength` and clamped to a sane range."""
    eps = 1e-3
    gain = clamp((target["brightness"] / max(now["brightness"], eps)) ** strength, 0.6, 1.6)
    c_after = now["contrast"] * gain                       # gain scales contrast too
    power = clamp((target["contrast"] / max(c_after, eps)) ** (0.6 * strength), 0.75, 1.35)
    sat = clamp((target["saturation"] / max(now["saturation"], eps)) ** strength, 0.5, 1.6)
    d = clamp((target["warmth_r_minus_b"] - now["warmth_r_minus_b"]) * strength, -0.12, 0.12)
    slope = [gain * (1 + d), gain, gain * (1 - d)]          # warmer = more red, less blue
    return {"slope": [round(x, 4) for x in slope], "power": round(power, 4), "saturation": round(sat, 4)}


def video_clips():
    out = []
    for t in cli.get("/timeline")["tracks"]:
        if t["type"] == "video" and not t["locked"]:
            out += [c["id"] for c in t["clips"]]
    return out


def targets_for(which):
    ids = video_clips() if which == "all" else [which]
    infos = []
    for i in ids:
        info = cli.get(f"/clipinfo?id={i}")
        if info.get("has_media") and info.get("path"):
            infos.append(info)
        else:
            print(f"skip {info.get('name')} ({info.get('track')}): no media file (title/generator)")
    if not infos:
        raise SystemExit("no gradeable clips")
    return infos


def main(a):
    if len(a) < 2:
        print(__doc__); return
    mode, which = a[0], a[1]
    strength = float(a[a.index("--strength") + 1]) if "--strength" in a else 0.6
    live = "--live" in a
    if not 0 <= strength <= 1:
        raise SystemExit("--strength must be between 0 and 1")
    if mode in ("apply", "reset"):
        tl = cli.get("/status")["timeline"] or ""
        if not live and not any(w in tl.lower() for w in ("test", "copy")):
            raise SystemExit(f"active timeline '{tl}' isn't named like a test/copy. Open a test copy, or add --live "
                             "if you really want to grade this timeline (a checkpoint is saved first).")
    if mode == "reset":
        infos = targets_for(which)
        steps = [("set_cdl", {"id": i["id"], "slope": 1.0, "power": 1.0, "offset": 0.0, "saturation": 1.0}) for i in infos]
    else:
        names = [n.strip() for n in a[2].split(",")]
        target = style_targets(names)
        print("style look:", {k: round(v, 3) for k, v in target.items()})
        steps = []
        for info in targets_for(which):
            now = clip_stats(info["path"], info["src_start"], info["src_end"])
            cdl = compute_cdl(now, target, strength)
            print(f"{info['name'][:26]:26} {info['track']}  now b={now['brightness']:.2f} c={now['contrast']:.2f} "
                  f"s={now['saturation']:.2f} w={now['warmth_r_minus_b']:+.3f}  ->  slope {cdl['slope']} power {cdl['power']} sat {cdl['saturation']}")
            steps.append(("set_cdl", {"id": info["id"], **cdl}))
    if mode == "plan":
        print("(plan only: nothing changed)")
        return
    if not cli.run("begin_task", {"label": f"look {a[2] if mode == 'apply' else 'reset'}"}):
        raise SystemExit(1)
    try:
        for name, args in steps:
            if not cli.run(name, args):
                print("Stopped. Checkpoint available; use `vinciedit_cli.py op restore`.")
                break
    finally:
        cli.run("end_task", {})


if __name__ == "__main__":
    main(sys.argv[1:])
