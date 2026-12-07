"""VinciEdit style learning (Phase 5): analyze FINISHED videos -> proposed style profile -> user approval -> local library.

  python tools/style.py analyze <video> [<video>...] --name "Cinematic"   propose a profile (NOT saved)
  python tools/style.py proposals                                         list pending proposals
  python tools/style.py show <name>                                       show proposal or saved style
  python tools/style.py adjust <name> key=value ...                       edit a proposal (e.g. avg_shot_s=2.5)
  python tools/style.py approve <name> [--rename New]                     save proposal to the library
  python tools/style.py reject <name>                                     discard a proposal
  python tools/style.py list                                              saved styles
  python tools/style.py update <name> <video>...                          propose an UPDATE to a saved style (needs approve)
  python tools/style.py delete <name>                                     remove a saved style

Rules: nothing enters the library without `approve`; saved styles are never modified silently (updates go through
a proposal). Everything is local (SQLite at data/styles.db). Videos never leave this machine.
"""
import json, os, sqlite3, subprocess, sys, time
import numpy as np
import cv2
import imageio_ffmpeg

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "data")
PROPOSALS = os.path.join(DATA, "proposals")
DB = os.path.join(DATA, "styles.db")
W, H = 96, 54            # analysis resolution (keeps memory tiny)
MAX_SECONDS = 600        # analyze at most the first 10 minutes of each video


# ---------------------------------------------------------------- video
def analyze_video(path, max_seconds=MAX_SECONDS):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SystemExit(f"cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    limit = int(max_seconds * fps)
    hists, grays, bright, contrast, sat, warm = [], [], [], [], [], []
    prev_gray = None
    shifts = []
    i = 0
    while i < limit:
        ok, fr = cap.read()
        if not ok:
            break
        small = cv2.resize(fr, (W, H), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
        hists.append(cv2.normalize(h, h, 1, 0, cv2.NORM_L1).flatten().astype(np.float32))
        bright.append(g.mean() / 255.0)
        contrast.append(g.std() / 255.0)
        sat.append(hsv[..., 1].mean() / 255.0)
        warm.append((small[..., 2].mean() - small[..., 0].mean()) / 255.0)   # R - B
        gf = g.astype(np.float32)
        if prev_gray is not None:
            (dx, dy), _ = cv2.phaseCorrelate(prev_gray, gf)
            shifts.append(float(np.hypot(dx, dy)))
        else:
            shifts.append(0.0)
        prev_gray = gf
        i += 1
    cap.release()
    n = len(hists)
    if n < 10:
        raise SystemExit(f"video too short to analyze: {path}")

    # histogram distance between consecutive frames (Bhattacharyya on L1-normalized hists)
    d = np.zeros(n, dtype=np.float32)
    for k in range(1, n):
        d[k] = float(np.sqrt(max(0.0, 1.0 - np.sum(np.sqrt(hists[k - 1] * hists[k])))))
    cuts = []
    for k in range(1, n):
        local = d[max(1, k - 6):k].mean() if k > 1 else 0.0
        if d[k] > 0.30 and d[k] > 3.0 * max(local, 0.02) and (not cuts or k - cuts[-1] >= 3):
            cuts.append(k)
    # gradual transitions: sustained moderate change with no hard cut in the window
    def bhat(x, y):
        return float(np.sqrt(max(0.0, 1.0 - np.sum(np.sqrt(x * y)))))

    # a dissolve = stable look -> smooth change over ~8 frames -> different stable look (animated footage fails
    # the "stable ends" test, so it is not mistaken for a dissolve)
    dissolves, k = 0, 7
    while k < n - 16:
        win = d[k:k + 8]
        if (win.max() < 0.30 and win.sum() > 0.5 and not any(k <= c < k + 8 for c in cuts)
                and d[k - 6:k].mean() < 0.03 and d[k + 9:k + 15].mean() < 0.03
                and bhat(hists[k], hists[k + 8]) > 0.35):
            dissolves += 1
            k += 16
        else:
            k += 1
    # fades through black at the very start / end
    bsec = max(1, int(fps))
    fade_in = bool(np.mean(bright[:bsec]) < 0.06)
    fade_out = bool(np.mean(bright[-bsec:]) < 0.06)

    edges = [0] + cuts + [n]
    shots = [(edges[j + 1] - edges[j]) / fps for j in range(len(edges) - 1)]
    shots = [s for s in shots if s > 0]
    dur = n / fps
    arr = np.array(shots)
    seg = 5
    pace_curve = []
    for s in range(seg):
        lo, hi = int(n * s / seg), int(n * (s + 1) / seg)
        pace_curve.append(round(sum(lo <= c < hi for c in cuts) / max((hi - lo) / fps / 60.0, 1e-6), 1))
    shifts_arr = np.array(shifts)
    shifts_arr[[c for c in cuts if c < len(shifts_arr)]] = 0.0
    return {
        "file": os.path.basename(path), "duration_s": round(dur, 1), "fps": round(fps, 2),
        "total_frames": total, "cuts": cuts, "cut_times_s": [c / fps for c in cuts],
        "cuts_per_min": round(len(cuts) / (dur / 60.0), 1),
        "avg_shot_s": round(float(arr.mean()), 2), "median_shot_s": round(float(np.median(arr)), 2),
        "shortest_shot_s": round(float(arr.min()), 2), "longest_shot_s": round(float(arr.max()), 2),
        "intro_avg_shot_s": round(float(arr[:3].mean()), 2), "outro_last_shot_s": round(float(arr[-1]), 2),
        "pace_curve_cuts_per_min": pace_curve,
        "hard_cuts": len(cuts), "dissolves": dissolves, "fade_in": fade_in, "fade_out": fade_out,
        "brightness": round(float(np.mean(bright)), 3), "contrast": round(float(np.mean(contrast)), 3),
        "saturation": round(float(np.mean(sat)), 3), "warmth_r_minus_b": round(float(np.mean(warm)), 3),
        "camera_motion_px": round(float(shifts_arr.mean()), 3),
        "analyzed_seconds": round(dur, 1),
    }


# ---------------------------------------------------------------- audio
def analyze_audio(path, cut_times, max_seconds=MAX_SECONDS):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    sr = 16000
    p = subprocess.run([ff, "-v", "error", "-t", str(max_seconds), "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(p.stdout, dtype=np.float32)
    if x.size < sr:
        return {"has_audio": False}
    hop = int(sr * 0.02)                                    # 20 ms frames
    m = x[: len(x) // hop * hop].reshape(-1, hop)
    rms = np.sqrt((m ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    voiced = db[db > -70]
    silence = float((db < -45).mean())
    # silence runs (>= 0.5 s)
    runs, cur = 0, 0
    for v in db < -45:
        cur = cur + 1 if v else 0
        if cur == 25:
            runs += 1
    env = np.maximum(np.diff(rms, prepend=rms[0]), 0)       # onset strength
    env = env / (env.max() + 1e-9)
    # tempo via autocorrelation of onset envelope, 60-180 BPM
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    lag_lo, lag_hi = int(60 / 180 / 0.02), int(60 / 60 / 0.02)
    lag = lag_lo + int(np.argmax(ac[lag_lo:lag_hi])) if len(ac) > lag_hi else lag_lo
    bpm = 60.0 / (lag * 0.02)
    # onset peaks and cut/beat alignment
    thr = env.mean() + 1.5 * env.std()
    peaks = [k for k in range(1, len(env) - 1) if env[k] > thr and env[k] >= env[k - 1] and env[k] > env[k + 1]]
    pk_t = np.array(peaks) * 0.02
    sync = None
    if len(pk_t) and cut_times:
        near = [float(np.min(np.abs(pk_t - t))) <= 0.10 for t in cut_times]
        chance = min(1.0, len(pk_t) / (len(env) * 0.02) * 0.2)     # expected hit rate at random
        sync = round(float(np.mean(near)) - chance, 2)
    return {
        "has_audio": True, "loudness_db": round(float(voiced.mean()), 1) if voiced.size else None,
        "dynamic_range_db": round(float(np.percentile(db, 95) - np.percentile(db, 10)), 1),
        "silence_fraction": round(silence, 3), "pauses_over_0_5s": runs,
        "tempo_bpm_estimate": round(float(bpm), 0), "beat_sync_score": sync,
    }


# ---------------------------------------------------------------- profile
def build_profile(paths, name):
    vids, auds = [], []
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import prog
    size = [max(os.path.getsize(p), 1) / 1e6 for p in paths]
    st = prog.Steps(("learn", sum(size)))
    st.next("Watching")
    for i, p in enumerate(paths, 1):
        prog.tick(sum(size[:i - 1]) / sum(size), f"Watching video {i} of {len(paths)}")
        v = analyze_video(p)
        a = analyze_audio(p, v["cut_times_s"])
        vids.append(v); auds.append(a)
    st.end()
    mean = lambda xs: round(float(np.mean(xs)), 3) if xs else None
    A = [a for a in auds if a.get("has_audio")]
    syncs = [a["beat_sync_score"] for a in A if a.get("beat_sync_score") is not None]
    prof = {
        "name": name, "created": time.strftime("%Y-%m-%d %H:%M"), "sources": [v["file"] for v in vids],
        "total_analyzed_s": round(sum(v["analyzed_seconds"] for v in vids), 1),
        "pacing": {"avg_shot_s": mean([v["avg_shot_s"] for v in vids]),
                   "median_shot_s": mean([v["median_shot_s"] for v in vids]),
                   "cuts_per_min": mean([v["cuts_per_min"] for v in vids]),
                   "shortest_shot_s": min(v["shortest_shot_s"] for v in vids),
                   "longest_shot_s": max(v["longest_shot_s"] for v in vids),
                   "intro_avg_shot_s": mean([v["intro_avg_shot_s"] for v in vids]),
                   "outro_last_shot_s": mean([v["outro_last_shot_s"] for v in vids]),
                   "pace_curve_cuts_per_min": [mean([v["pace_curve_cuts_per_min"][i] for v in vids]) for i in range(5)]},
        "transitions": {"hard_cuts": sum(v["hard_cuts"] for v in vids), "dissolves": sum(v["dissolves"] for v in vids),
                        "fade_in": any(v["fade_in"] for v in vids), "fade_out": any(v["fade_out"] for v in vids)},
        "color": {"brightness": mean([v["brightness"] for v in vids]), "contrast": mean([v["contrast"] for v in vids]),
                  "saturation": mean([v["saturation"] for v in vids]),
                  "warmth_r_minus_b": mean([v["warmth_r_minus_b"] for v in vids])},
        "motion": {"camera_motion_px": mean([v["camera_motion_px"] for v in vids])},
        "audio": {"loudness_db": mean([a["loudness_db"] for a in A if a.get("loudness_db") is not None]),
                  "dynamic_range_db": mean([a["dynamic_range_db"] for a in A]),
                  "silence_fraction": mean([a["silence_fraction"] for a in A]),
                  "pauses_over_0_5s": sum(a["pauses_over_0_5s"] for a in A),
                  "tempo_bpm_estimate": mean([a["tempo_bpm_estimate"] for a in A]),
                  "beat_sync_score": mean(syncs)} if A else {"has_audio": False},
        "not_measured_yet": ["zoom patterns", "titles/captions appearance", "sound design", "storytelling structure"],
        "notes": "", "source_paths": [os.path.abspath(p) for p in paths],
    }
    prof["summary"] = describe(prof)
    return prof


def describe(p):
    pc, c, t, au = p["pacing"], p["color"], p["transitions"], p["audio"]
    speed = "very fast" if pc["avg_shot_s"] < 1.5 else "fast" if pc["avg_shot_s"] < 3 else "moderate" if pc["avg_shot_s"] < 6 else "slow"
    tone = ("warm" if c["warmth_r_minus_b"] > 0.04 else "cool" if c["warmth_r_minus_b"] < -0.04 else "neutral")
    look = ("bright" if c["brightness"] > 0.5 else "dark" if c["brightness"] < 0.3 else "mid-toned")
    s = (f"{speed} pacing (~{pc['avg_shot_s']}s per shot, {pc['cuts_per_min']} cuts/min); {look}, {tone} look "
         f"(contrast {c['contrast']}, saturation {c['saturation']}); {t['hard_cuts']} hard cuts vs {t['dissolves']} dissolves.")
    if au.get("has_audio", True) and au.get("beat_sync_score") is not None:
        s += f" Cut/beat sync {au['beat_sync_score']:+.2f} (>0.1 suggests cuts follow the music)."
    return s


# ---------------------------------------------------------------- library
def db():
    os.makedirs(DATA, exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("create table if not exists styles(name text primary key, profile text, updated text)")
    return c


def pfile(name):
    os.makedirs(PROPOSALS, exist_ok=True)
    return os.path.join(PROPOSALS, name.replace("/", "_") + ".json")


def load_any(name):
    if os.path.exists(pfile(name)):
        return "proposal", json.load(open(pfile(name), encoding="utf-8"))
    row = db().execute("select profile from styles where name=?", (name,)).fetchone()
    if row:
        return "saved", json.loads(row[0])
    raise SystemExit(f"no proposal or saved style named '{name}'")


def show(kind, prof):
    print(f"[{kind}] {prof['name']}  (from {', '.join(prof['sources'])})")
    print(prof["summary"])
    print(json.dumps({k: prof[k] for k in ("pacing", "transitions", "color", "motion", "audio")}, indent=1))
    print("Not measured yet:", ", ".join(prof["not_measured_yet"]))


def set_path(d, dotted, v):
    ks = dotted.split(".")
    for k in ks[:-1]:
        d = d[k]
    if ks[-1] not in d:
        raise SystemExit(f"unknown field {dotted}")
    d[ks[-1]] = v


def conv(v):
    for f in (int, float):
        try:
            return f(v)
        except ValueError:
            pass
    return {"true": True, "false": False}.get(v.lower(), v)


def main(a):
    cmd = a[0] if a else ""
    if cmd in ("analyze", "update"):
        if cmd == "analyze":
            if "--name" not in a:
                raise SystemExit('give it a name: --name "Cinematic"')
            name = a[a.index("--name") + 1]
            vids = [x for x in a[1:] if x != "--name" and x != name]
        else:
            name, vids = a[1], a[2:]
            kind, old = load_any(name)
            if kind != "saved":
                raise SystemExit("update works on saved styles; use analyze for new ones")
            vids = list(vids)
        prof = build_profile(vids, name)
        if cmd == "update":
            prof["sources"] = old["sources"] + prof["sources"]
            prof["notes"] = "UPDATE PROPOSAL: replaces the saved profile only if approved"
        json.dump(prof, open(pfile(name), "w", encoding="utf-8"), indent=1)
        show("proposal (not saved)", prof)
        print(f"\nNothing saved yet. Approve with: python tools/style.py approve \"{name}\"")
    elif cmd == "proposals":
        os.makedirs(PROPOSALS, exist_ok=True)
        for f in os.listdir(PROPOSALS):
            print(f[:-5])
    elif cmd == "show":
        show(*load_any(a[1]))
    elif cmd == "adjust":
        if not os.path.exists(pfile(a[1])):
            kind, prof = load_any(a[1])          # saved style -> becomes an update proposal, not an edit
            prof["notes"] = "ADJUSTMENT PROPOSAL: replaces the saved profile only if approved"
        else:
            prof = json.load(open(pfile(a[1]), encoding="utf-8"))
        for kv in a[2:]:
            k, v = kv.split("=", 1)
            tgt = prof
            for sect in ("pacing", "transitions", "color", "motion", "audio"):
                if k.startswith(sect + ".") or k in prof[sect]:
                    k = k if "." in k else f"{sect}.{k}"
                    break
            set_path(prof, k, conv(v))
        prof["summary"] = describe(prof)
        json.dump(prof, open(pfile(a[1]), "w", encoding="utf-8"), indent=1)
        show("proposal (not saved)", prof)
    elif cmd == "approve":
        name = a[1]
        if not os.path.exists(pfile(name)):
            raise SystemExit("no pending proposal with that name")
        prof = json.load(open(pfile(name), encoding="utf-8"))
        if "--rename" in a:
            prof["name"] = a[a.index("--rename") + 1]
        c = db()
        c.execute("insert or replace into styles values(?,?,?)", (prof["name"], json.dumps(prof), time.strftime("%Y-%m-%d %H:%M")))
        c.commit()
        os.remove(pfile(name))
        print(f"Saved style '{prof['name']}' to the library.")
    elif cmd == "reject":
        if os.path.exists(pfile(a[1])):
            os.remove(pfile(a[1]))
            print("proposal discarded")
    elif cmd == "list":
        for n, u in db().execute("select name, updated from styles order by name"):
            print(f"{n}  (updated {u})")
    elif cmd == "delete":
        c = db(); c.execute("delete from styles where name=?", (a[1],)); c.commit(); print("deleted")
    else:
        print(__doc__)


# ---------------------------------------------------------------- JSON API (used by the overlay)
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".mxf")


def saved_names():
    return {r[0] for r in db().execute("select name from styles")}


def unique_name(name):
    taken = saved_names() | {f[:-5] for f in os.listdir(PROPOSALS)} if os.path.isdir(PROPOSALS) else saved_names()
    n, k = name, 2
    while n in taken:
        n, k = f"{name} ({k})", k + 1
    return n


def write_proposal(prof):
    json.dump(prof, open(pfile(prof["name"]), "w", encoding="utf-8"), indent=1)
    return prof


def check_paths(paths):
    out = []
    for p in paths:
        if not os.path.isfile(p):
            raise SystemExit(f"not a file: {p}")
        if not p.lower().endswith(VIDEO_EXT):
            raise SystemExit(f"not a video file: {os.path.basename(p)}")
        out.append(p)
    if not out:
        raise SystemExit("no video files given")
    return out


def api(cmd, args):
    os.makedirs(PROPOSALS, exist_ok=True)
    if cmd == "list":
        saved = []
        for n, u, pj in db().execute("select name, updated, profile from styles order by name"):
            pr = json.loads(pj)
            saved.append({"name": n, "updated": u, "summary": pr["summary"], "sources": pr["sources"],
                          "profile": pr})
        props = [json.load(open(os.path.join(PROPOSALS, f), encoding="utf-8"))
                 for f in sorted(os.listdir(PROPOSALS)) if f.endswith(".json")]
        return {"saved": saved, "proposals": props}
    if cmd == "analyze":                                   # new proposal from dropped videos
        paths = check_paths(args["paths"])
        name = unique_name(args.get("name") or os.path.splitext(os.path.basename(paths[0]))[0])
        return write_proposal(build_profile(paths, name))
    if cmd == "add_videos":                                # add reference videos to a proposal OR saved style
        paths = check_paths(args["paths"])
        name = args["name"]
        kind, old = load_any(name)
        if not old.get("source_paths"):
            # Made before source paths were recorded: rebuilding from only the new videos would silently
            # throw the old analysis away, so refuse instead.
            raise SystemExit(f"'{name}' doesn't remember its original video files, so new videos can't be merged "
                             "into it. Reject it and drop all of its videos together to rebuild it.")
        missing = [os.path.basename(p) for p in old["source_paths"] if not os.path.isfile(p)]
        if missing:
            raise SystemExit("can't retrain: these earlier videos moved or were deleted: " + ", ".join(missing))
        allp = list(old["source_paths"]) + [p for p in paths if p not in old["source_paths"]]
        prof = build_profile(allp, name)
        prof["notes"] = ("UPDATE PROPOSAL: replaces the saved style only if approved" if kind == "saved"
                         else old.get("notes", ""))
        return write_proposal(prof)
    if cmd == "remove_video":                              # drop one training video; result is a proposal to approve
        name = args["name"]
        kind, old = load_any(name)
        remaining = [p for p in old.get("source_paths", []) if p != args["path"]]
        if not old.get("source_paths"):
            raise SystemExit(f"'{name}' doesn't remember its video files, so one can't be removed from it.")
        if len(remaining) == len(old["source_paths"]):
            raise SystemExit("that video isn't part of this style")
        if not remaining:
            raise SystemExit("a style needs at least one video. Reject or delete it instead.")
        missing = [os.path.basename(p) for p in remaining if not os.path.isfile(p)]
        if missing:
            raise SystemExit("can't rebuild: these videos moved or were deleted: " + ", ".join(missing))
        prof = build_profile(remaining, name)
        prof["notes"] = ("UPDATE PROPOSAL: replaces the saved style only if approved" if kind == "saved"
                         else old.get("notes", ""))
        return write_proposal(prof)
    if cmd == "adjust":                                    # edit fields of a proposal (saved styles become proposals)
        name = args["name"]
        kind, prof = load_any(name)
        if kind == "saved":
            prof["notes"] = "ADJUSTMENT PROPOSAL: replaces the saved style only if approved"
        for k, v in args["fields"].items():
            set_path(prof, k, v)
        prof["summary"] = describe(prof)
        return write_proposal(prof)
    if cmd == "approve":
        name = args["name"]
        if not os.path.exists(pfile(name)):
            raise SystemExit("no pending proposal with that name")
        prof = json.load(open(pfile(name), encoding="utf-8"))
        new = (args.get("rename") or "").strip()
        if new and new != name:
            if new in saved_names():
                raise SystemExit(f"a saved style called '{new}' already exists")
            prof["name"] = new
        c = db()
        c.execute("insert or replace into styles values(?,?,?)", (prof["name"], json.dumps(prof), time.strftime("%Y-%m-%d %H:%M")))
        c.commit()
        os.remove(pfile(name))
        return {"saved": prof["name"]}
    if cmd == "reject":
        if os.path.exists(pfile(args["name"])):
            os.remove(pfile(args["name"]))
        return {"rejected": args["name"]}
    if cmd == "delete":
        c = db(); c.execute("delete from styles where name=?", (args["name"],)); c.commit()
        return {"deleted": args["name"]}
    raise SystemExit(f"unknown api command {cmd}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "api":
        try:
            res = api(sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else {})
            print("RESULT:" + json.dumps({"ok": True, "result": res}))
        except SystemExit as e:
            print("RESULT:" + json.dumps({"ok": False, "error": str(e)}))
        except Exception as e:
            print("RESULT:" + json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
    else:
        main(sys.argv[1:])
