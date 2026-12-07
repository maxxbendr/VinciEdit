"""Color grading styles: still frames to grade on, and putting a saved style on the clips in Resolve.

  python -I tools/color.py api frames '{"path": "C:/clip.mp4"}'     still frames as pictures (nothing is changed)
  python -I tools/color.py api apply  '{"style": "<id>"}'           puts the style on every video clip of the open timeline

"From scratch" happens on Resolve's own Color page: grade_begin opens a clip there on a temporary timeline, grade_read reads the
grade back (a full grade .drx when Resolve's Gallery is open, always its colors as a LUT), grade_end removes the timeline again.

For styles made from a video the overlay turns the settings into a LUT (vinciedit/src/grade.ts) and Electron saves it as data/luts/<id>.cube next to
data/color_styles.json. Here it is copied into Resolve's LUT folder and set on the first node of each clip.
"""
import base64, contextlib, hashlib, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402

DATA = os.environ.get("EDITAI_COLOR_DIR") or os.path.join(os.path.dirname(HERE), "data")
LUT_DIR = os.environ.get("EDITAI_LUT_DIR") or os.path.join(
    os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Blackmagic Design", "DaVinci Resolve", "Support", "LUT")
FRAMES, MAX_SIDE = 8, 960
VIDEO = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".mxf")


def frames(a):
    import cv2
    import imageio_ffmpeg
    import numpy as np
    path = str(a.get("path") or "")
    if not path.lower().endswith(VIDEO):
        raise SystemExit("that isn't a video file (mp4, mov, mkv, avi, webm…)")
    if not os.path.isfile(path):
        raise SystemExit("that video was moved or deleted")
    exe, hide = imageio_ffmpeg.get_ffmpeg_exe(), getattr(subprocess, "CREATE_NO_WINDOW", 0)
    info = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True, errors="replace", creationflags=hide).stderr
    stream = next((line for line in info.splitlines() if " Video: " in line and "attached pic" not in line), None)
    if not stream:
        raise SystemExit("there is no picture in that file")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    length = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
    # Files that don't say which color matrix they use are HD in practice; ffmpeg would guess the old TV one.
    matrix = "" if re.search(r"smpte170m|bt470bg|bt2020", stream) else ":in_color_matrix=bt709"
    fit = f"scale=w='if(gt(iw,ih),min({MAX_SIDE},iw),-2)':h='if(gt(iw,ih),-2,min({MAX_SIDE},ih))'{matrix}"
    st = prog.Steps(("frames", FRAMES))
    st.next("Reading the video")
    out = []
    for i in range(FRAMES):
        prog.tick(i / FRAMES)
        at = length * (i + 0.5) / FRAMES
        png = subprocess.run([exe, "-v", "error", "-ss", f"{at:.3f}", "-i", path, "-frames:v", "1", "-vf", fit, "-pix_fmt", "rgb24",
                              "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, creationflags=hide).stdout
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
        if img is not None:
            jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1]
            out.append("data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode())
        if not length:
            break
    st.end()
    if not out:
        raise SystemExit("could not read pictures from that video")
    return {"path": path, "name": os.path.basename(path), "frames": out, "hdr": bool(re.search(r"smpte2084|arib-std-b67", stream))}


def style(sid):
    try:
        with open(os.path.join(DATA, "color_styles.json"), encoding="utf-8") as f:
            s = next((s for s in json.load(f) if s["id"] == sid), None)
    except (OSError, ValueError):
        s = None
    if not s:
        raise SystemExit("choose a color style")
    return s


def install_look(s):
    """The saved grade, copied to where Resolve can read it: the full grade (.drx) if there is one, else the LUT."""
    src = next((f for f in (os.path.join(DATA, "luts", s["id"] + e) for e in (".drx", ".cube")) if os.path.isfile(f)), None)
    if not src:
        raise SystemExit(f'the saved look of "{s["name"]}" is missing. Open it with Edit and save it again.')
    with open(src, "rb") as f:
        code = hashlib.sha256(f.read()).hexdigest()[:12]
    folder = os.path.join(LUT_DIR, "VinciEdit")                 # a new name per version: timelines keep the look they were given
    dest = os.path.join(folder, code + src[src.rindex("."):])
    try:
        os.makedirs(folder, exist_ok=True)
        if not os.path.isfile(dest):
            shutil.copyfile(src, dest)
    except OSError as e:
        raise SystemExit(f"could not write into Resolve's LUT folder ({e.strerror})")
    return dest


def apply(a):
    import apply_style as ap
    s = style(a.get("style"))
    status = cli.get("/status")
    if status.get("paused"):
        raise SystemExit("VinciEdit is paused. Press ▶ first.")
    if status.get("task"):
        raise SystemExit("another editing task is still open")
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("open a timeline in Resolve first")
    if tl["name"].lower().startswith(("vinciedit checkpoint", "editai checkpoint")):
        raise SystemExit("this is a checkpoint timeline; open your own timeline first")
    ids = [c["id"] for t in tl["tracks"] if t["type"] == "video" and not t.get("locked") for c in t["clips"] if c["name"] != "Text+"]
    if a.get("ids") is not None:                             # the clips the user ticked
        chosen = set(map(str, a["ids"]))
        ids = [i for i in ids if i in chosen]
        if not ids:
            raise SystemExit("choose at least one clip to color")
    ids = [i for i in ids if cli.get(f"/clipinfo?id={i}").get("path")]      # captions and titles have no footage to color
    if not ids:
        raise SystemExit("there are no video clips to color")
    look = install_look(s)
    full = look.endswith(".drx")
    found = cli.post("/op", {"op": "refresh_luts", "args": {}})
    if not found.get("ok"):
        raise SystemExit("restart VinciEdit_Connections in Resolve first (Workspace → Scripts → Utility)" if "unknown op" in str(found.get("error"))
                         else str(found.get("error")))
    st = prog.Steps(("lut", len(ids)))
    st.next(f'Adding "{s["name"]}"')
    begun = cli.post("/op", {"op": "begin_task", "args": {"label": "color " + s["name"]}})
    if not begun.get("ok"):
        raise SystemExit("could not save a checkpoint, nothing changed: " + str(begun.get("error")))
    done = []
    try:
        for n, i in enumerate(ids):
            prog.tick(n / len(ids))
            if full:
                ap.step("apply_grade", {"id": i, "path": look}, done)
                continue
            ap.step("set_lut", {"id": i, "path": look}, done)            # first: if Resolve refuses, nothing has changed yet
            ap.step("set_cdl", {"id": i, "slope": 1.0, "power": 1.0, "offset": 0.0, "saturation": 1.0}, done)   # no older VinciEdit color underneath
    except (ap.Stop, SystemExit) as e:
        n = done.count("apply_grade" if full else "set_lut")
        why = "Resolve didn't accept the color" if any(w in str(e) for w in ("SetLUT", "LUT not set", "ApplyGrade")) else f"stopped: {e}"
        raise SystemExit(f"{why}. " + (f"{n} of {len(ids)} clips were colored; Undo (↶) goes back." if n else "No clip was changed."))
    finally:
        cli.post("/op", {"op": "end_task", "args": {}})
    st.end()
    return {"style": s["name"], "graded": len(ids), "timeline": tl["name"]}


def ask(op, **args):
    r = cli.post("/op", {"op": op, "args": args})
    if not r.get("ok"):
        e = str(r.get("error") or "Resolve didn't answer")
        raise SystemExit("restart VinciEdit_Connections in Resolve first (Workspace → Scripts → Utility)" if "unknown op" in e else e)
    return r["result"]


OPEN = os.path.join(DATA, "luts", "_open")                      # which style is being graded in Resolve (survives closing the app)


def grade_begin(a):
    sid = a.get("style") or "new"
    s = style(sid) if sid != "new" else None
    look = install_look(s) if s else None
    unfinished = None
    if os.path.isfile(OPEN):
        with open(OPEN, encoding="utf-8") as f:
            unfinished = f.read()
    if unfinished and unfinished != sid:
        try:
            other = "From scratch" if unfinished == "new" else f'Edit on "{style(unfinished)["name"]}"'
        except SystemExit:
            other = None                                          # that style was deleted since
        if other:
            raise SystemExit(f"You have an unfinished grade open in Resolve. Choose {other} to save or discard it first.")
    if look:
        ask("refresh_luts")                                   # Resolve refuses a LUT file it hasn't seen yet
    if unfinished == sid and look:                                # carry on with it, unless its timeline is gone
        r = ask("grade_begin")
        if not any(ask("grade_read").get("tools") or []):
            r = ask("grade_begin", path=look)
    else:
        try:
            r = ask("grade_begin", **({"path": look} if look else {}))
        except SystemExit:
            if look:
                cli.post("/op", {"op": "grade_end", "args": {}})  # don't leave the temporary timeline open
            raise
    os.makedirs(os.path.dirname(OPEN), exist_ok=True)
    with open(OPEN, "w", encoding="utf-8") as f:
        f.write(sid)
    return r


def grade_read(a):
    """-> data/luts/_read.cube (+ .drx); colors.cjs turns them into a style when it is saved."""
    r = ask("grade_read")
    if not any(r.get("tools") or []):
        raise SystemExit("There is no grade on the selected clip yet. Grade it on Resolve's Color page first.")
    return keep(r)


def keep(r):
    import cv2
    import numpy as np
    names = list(r["files"])
    cube = next((f for f in names if f.endswith(".cube")), None)
    if not cube:
        raise SystemExit("Resolve didn't give out the grade. Select the clip on the Color page and try again.")
    os.makedirs(os.path.join(DATA, "luts"), exist_ok=True)
    drx = next((f for f in names if f.endswith(".drx")), None)
    for f, ext in ((cube, ".cube"), (drx, ".drx")):
        dest = os.path.join(DATA, "luts", "_read" + ext)
        if f:
            shutil.copyfile(os.path.join(r["folder"], f), dest)
        elif os.path.exists(dest):
            os.remove(dest)
    thumb = ""
    img = cv2.imread(os.path.join(r["folder"], "picture.jpg")) if "picture.jpg" in names else None
    if img is not None:
        lit = img.max(axis=2) > 12                                # without the black bars around an upright video
        rows, cols = np.where(lit.mean(axis=1) > .02)[0], np.where(lit.mean(axis=0) > .02)[0]
        if len(rows) > 20 and len(cols) > 20:
            img = img[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        k = 320 / max(img.shape[:2])
        jpg = cv2.imencode(".jpg", cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])[1]
        thumb = "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode()
    return {"full": bool(drx), "thumb": thumb, "clip": r.get("clip"), "selected": r.get("selected", True)}


def grade_end(a):
    r = ask("grade_end")
    if os.path.exists(OPEN):
        os.remove(OPEN)
    return r


def source_read(a):
    """The grade of a clip the user chose on one of their timelines (adjustment clips too)."""
    r = ask("source_read", timeline=a.get("timeline"), id=a.get("id"))
    if not any(r.get("tools") or []):
        raise SystemExit(f'"{r.get("clip")}" has no color grade.')
    return keep(r)


def source_projects(a):
    """Resolve's projects, with when each was last saved (Resolve keeps every local project in its own folder)."""
    r = ask("source_projects")
    lib = os.path.join(os.environ.get("APPDATA", ""), "Blackmagic Design", "DaVinci Resolve", "Support", "Resolve Project Library",
                       "Resolve Projects", "Users", "guest", "Projects")
    r["updated"] = {}
    for n in r.get("projects") or []:
        try:
            r["updated"][n] = os.path.getmtime(os.path.join(lib, n, "Project.db"))
        except (OSError, ValueError):
            pass                                                  # not in the local library: sorts last
    return r


def timeline_clips(a):
    """The open timeline's video tracks for choosing what to color: footage clips can be ticked, others are shown greyed."""
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("open a timeline in Resolve first")
    out = []
    for t in tl["tracks"]:
        if t["type"] != "video":
            continue
        cl = [{**c, "footage": c["name"] != "Text+" and bool(cli.get(f"/clipinfo?id={c['id']}").get("path"))} for c in t["clips"]]
        out.append({"index": t["index"], "locked": t.get("locked", False), "clips": cl})
    return {"name": tl["name"], "start": tl["start"], "end": tl["end"], "fps": tl.get("fps"), "tracks": out}


API = {"frames": frames, "clips": timeline_clips, "source_projects": source_projects, "source_read": source_read,
       "source_open": lambda a: ask("source_open", project=a.get("project"), confirm=bool(a.get("confirm"))),
       "source_close": lambda a: ask("source_close"), "apply": apply, "grade_begin": grade_begin, "grade_read": grade_read, "grade_end": grade_end}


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
