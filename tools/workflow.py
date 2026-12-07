"""The overlay's video workflow menu: cut deadspace -> the user picks clips -> join -> captions -> b-roll -> color.

  python -I tools/workflow.py api get|abort|start|join|keep_all|captions|place|color|skip_color|footage|answered|reset '{...}'

Two paths: "steps" (each step chosen by hand) and "preset" (tools/presets.py: padding, caption style and color come from
the preset; the user only picks the clips to keep, sets Resolve's destination tracks for the captions and says yes/no to b-roll).
The preset is copied into the state when the edit starts, so changing it later doesn't change an edit halfway.

Every step works on a NEW timeline (or a copy), so the one before it is always still there. Progress is remembered in
data/workflow.json, so closing the overlay while picking clips loses nothing.
Steps: style (= start page), choose (clips to keep moved to V2/A2 by hand), captions, place (destination set), broll (optional), color (optional), done.
"""
import contextlib, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402

FILE = os.environ.get("EDITAI_WORKFLOW_FILE") or os.path.join(os.path.dirname(HERE), "data", "workflow.json")
# "Cut a video" (args {"flow": "cut"}) keeps its OWN progress, so it never shows an Edit-a-video edit and vice versa.
CUT_FILE = os.environ.get("EDITAI_CUT_WORKFLOW_FILE") or os.path.join(os.path.dirname(FILE), "cut_workflow.json")
CUT = False


def progress(msg):
    print("PROGRESS " + msg, file=sys.stderr, flush=True)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_raw():
    s = _read(FILE)
    if not CUT and isinstance(s, dict) and s.get("cut_only"):   # a cut started before the two were separated: move it over
        if _read(CUT_FILE) is None:
            os.makedirs(os.path.dirname(CUT_FILE), exist_ok=True)
            with open(CUT_FILE, "w", encoding="utf-8") as f:
                json.dump(s, f, indent=1)
        s = save(step="style")
    return s if isinstance(s, dict) else {"step": "style"}


def load():
    s = load_raw()
    if s.get("step") == "look":                              # an edit saved before pacing was removed: go on with captions
        s["step"] = "captions"
    if isinstance(s.get("used"), dict):
        s["used"].pop("pacing", None)
    if isinstance(s.get("preset"), dict):
        s["preset"].pop("pacing", None)
    return s


def save(**s):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    return s


def at(*steps):
    s = load()
    if s["step"] not in steps:
        raise SystemExit("that step is already done")
    return s


def timeline(expected=None):
    """The open timeline, once it is safe to work on it."""
    st = cli.get("/status")
    if st.get("paused"):
        raise SystemExit("VinciEdit is paused. Press ▶ first.")
    if st.get("task"):
        raise SystemExit("another editing task is still open")
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("open a timeline in Resolve first")
    if expected and tl["name"] != expected:
        raise SystemExit(f'open the timeline "{expected}" in Resolve first')
    if tl["name"].lower().startswith(("vinciedit checkpoint", "editai checkpoint")):
        raise SystemExit("this is a checkpoint timeline; open your own timeline first")
    return tl


def clips(tl, kind, n):
    return next((t["clips"] for t in tl["tracks"] if t["type"] == kind and t["index"] == n), [])


KEEP = ("path", "preset", "used")                            # carried from step to step


def kept(s):
    return {k: s[k] for k in KEEP if k in s}


def use(s, **settings):
    """Remember a setting this edit used (offered as a new preset / preset update at the end)."""
    return {**s.get("used", {}), **settings}


def build(segments, source, suffix, lead=0):
    told = False
    while cli.get("/status").get("paused"):                  # Pause holds here; play carries on
        if not told:
            prog.hold(True)
            told = True
        time.sleep(1)
    if told:
        prog.hold(False)
    r = cli.post("/op", {"op": "build_tight", "args": {"segments": segments, "source": source, "suffix": suffix, "lead": lead}}, timeout=600)
    if not r.get("ok"):
        raise SystemExit(r.get("error", "could not build the new timeline"))
    return r["result"]["new_timeline"]


# ---------------- steps ----------------
def start(a, cut=True):
    import presets, tighten
    at("style")
    only = CUT or bool(a.get("only_cut"))                           # main menu > Cut a video: cut, choose, done
    preset = None if only or not a.get("preset") else presets.get(a["preset"])
    pad = preset["pad_s"] if preset else None
    if cut and not preset and a.get("pad_s") is not None:    # padding chosen on the start page, kept for next time
        tighten.set_pad(a["pad_s"])
    tl = timeline()
    fps = float(tl["fps"])
    st = prog.Steps(("listen", (tl["end"] - tl["start"]) / fps if cut else 0), ("build", 15))
    st.next("Transcribing")
    plan = None
    try:
        plan = tighten.plan(pad) if cut else None
    except SystemExit as e:
        if "no pauses found" not in str(e):
            raise
    if plan:
        segments, note = plan["segments"], f"Deadspace cut: {plan['before_s']}s → {plan['after_s']}s"
    else:                                                    # still work on a copy, so the original stays as it is
        segments = [[c["id"], 0, c["duration"]] for c in clips(tl, "video", 1)]
        note = "There was no deadspace to cut" if cut else "Deadspace not cut"
    st.next("Cutting", units=len(segments))
    new = build(segments, tl["name"], "tight", plan["lead"] if plan else 0)
    st.end()
    used = {"pad_s": pad if preset else tighten.pad_s()}
    extra = {"cut_only": True} if only else {"path": "preset", "preset": preset, "used": used} if preset else {"path": "steps", "used": used}
    return save(step="choose", timeline=new, note=note, **extra)


def picks(tl):
    """The V2 clips in order, after checking that picture and sound belong together."""
    fps, start_f = float(tl["fps"]), tl["start"]
    when = lambda c: f"{(c['start'] - start_f) / fps:.1f}s"
    if any(t["clips"] for t in tl["tracks"] if t["index"] > 2):
        raise SystemExit("there are clips on tracks above 2. Put the ones to keep on V2 and A2.")
    v2, a1, a2 = (sorted(clips(tl, k, n), key=lambda c: c["start"]) for k, n in (("video", 2), ("audio", 1), ("audio", 2)))
    if not v2:
        raise SystemExit("nothing is on V2 yet. Move the clips you want to keep up to V2.")
    span = lambda c: (c["start"], c["end"])
    sound, picture = {span(c) for c in a1 + a2}, {span(c) for c in v2}
    for c in v2:
        if span(c) not in sound:
            raise SystemExit(f"the clip at {when(c)} on V2 doesn't line up with its sound. Line them up or put it back on V1.")
    for c in a2:
        if span(c) not in picture:
            raise SystemExit(f"the sound at {when(c)} on A2 has no matching clip on V2. Move its picture up too, or put it back on A1.")
    return v2


def join(a):
    s = at("choose")
    tl = timeline(s["timeline"])
    keep = picks(tl)
    st = prog.Steps(("build", len(keep)))
    st.next(f"Joining {len(keep)} clips")
    import tighten
    first = min(c["start"] for c in clips(tl, "video", 1) + clips(tl, "video", 2))
    lead = 0 if keep[0]["start"] == first else tighten.lead_frames(float(tl["fps"]))   # the cut's first clip has its lead-in already
    new = build([[c["id"], 0, c["duration"]] for c in keep], tl["name"], "picked", lead)
    st.end()
    note = f"{len(keep)} clip{'s' if len(keep) != 1 else ''} joined"
    if s.get("cut_only"):
        return save(step="done", timeline=new, note=note, cut_only=True)
    return save(**{**s, "step": "captions", "timeline": new, "note": note})


def keep_all(a):
    """Keep every clip of the cut timeline (it already has no deadspace): nothing to move by hand."""
    s = at("choose")
    timeline(s["timeline"])                                  # it must still be open, unchanged by name
    if s.get("cut_only"):
        return save(step="done", timeline=s["timeline"], note=f"{s['note']}, all clips kept", cut_only=True)
    return save(**{**s, "step": "captions", "note": f"{s['note']}, all clips kept"})


def make_copy(a):
    import captions
    s = at("captions")
    cid = a.get("caption_style") or (s.get("preset") or {}).get("captions") or None
    style = next((c["name"] for c in captions.list_styles() if c["id"] == cid), None)
    if not style:
        raise SystemExit("choose a caption style")
    tl = cli.get("/timeline")
    undone = str(tl.get("name", "")).startswith(("VinciEdit restored", "EditAI restored"))      # the user pressed Undo on the editing style
    timeline(None if undone else s["timeline"])
    progress("Making a copy for the captions")
    adjust = captions.adjusted({}, a.get("adjust")) or None          # position / size for this video only (checked now)
    text = captions.text_options(a.get("text"))                     # lower case / punctuation / abbreviations
    r = captions.prepare(track=a.get("track"))
    return save(step="place", timeline=r["timeline"], track=r["track"], caption_style=cid, caption_adjust=adjust, caption_text=text, before=s["timeline"],
                caption_name=style, audio=empty_audio(cli.get("/timeline")), **{**kept(s), "used": use(s, captions=cid)})


def empty_audio(tl):
    return next((t["index"] for t in tl["tracks"] if t["type"] == "audio" and not t["clips"]), None)


def place(a):
    import captions
    s = at("place")
    tl = timeline(s["timeline"])
    layout = lambda t: [[x["type"], x["index"], [[c["name"], c["start"], c["end"]] for c in x["clips"]]] for x in t["tracks"]]
    before = layout(tl)
    if s.get("retry"):                                       # the last try was refused without moving anything
        captions.prepare(reuse=True, track=s["track"])
    try:
        r = captions.place(s["caption_style"], s.get("caption_adjust"), s.get("caption_text"))
    except SystemExit as e:
        now = cli.get("/timeline")
        if now.get("name") == tl["name"] and layout(now) == before:
            save(**{**s, "retry": True, "audio": empty_audio(now)})
            raise SystemExit(f"{e}. Nothing was changed: check the two destination tracks and press Place captions again.")
        source = s["timeline"].rsplit(" captions", 1)[0]
        save(step="captions", timeline=source, note="", **{**kept(s), "used": {k: v for k, v in s.get("used", {}).items() if k != "captions"}})
        raise SystemExit(f'{e}. That copy can be deleted. Open "{source}" in Resolve and create the captions again.')
    bad = r.get("style_not_applied")
    return save(step="broll", timeline=r["timeline"], **kept(s), note=f"{r['captions']} captions added" +
                (f". Resolve didn't accept: {', '.join(map(str, bad))}" if bad else ""))


def broll_done(a):
    """The b-roll screen placed a clip (tools/broll.py, its own checkpoint) on this edit's timeline: go on to color."""
    s = at("broll")
    tl = timeline(s["timeline"])
    what = str(a.get("note") or "b-roll added")[:200]
    return save(**{**s, "step": "color", "timeline": tl["name"], "note": f"{s['note']}, {what}" if s.get("note") else what})


def add_color(a):
    import color
    s = at("color")
    tl = cli.get("/timeline")
    undone = str(tl.get("name", "")).startswith(("VinciEdit restored", "EditAI restored"))      # the user pressed Undo on a color style
    tl = timeline(None if undone else s["timeline"])
    ids = a.get("ids")
    if ids is None and s.get("path") == "preset":            # the preset path colors the footage, never the b-roll or pictures
        ids = footage(tl)["ids"]
    r = color.apply({"style": a.get("color_style"), "ids": ids})
    return save(step="done", timeline=tl["name"], **{**kept(s), "used": use(s, color={"style": a.get("color_style")})}, note=f"{s['note']}, \"{r['style']}\" color on {r['graded']} clip{'s' if r['graded'] != 1 else ''}")


def footage(tl=None):
    """Footage clips of the open timeline (not captions/titles, not b-roll or pictures VinciEdit made) and their files."""
    tl = tl or timeline()
    out = os.path.normcase(os.path.realpath(os.path.expanduser("~/.editai/broll/out")))
    ids, paths = [], []
    for t in tl["tracks"]:
        if t["type"] != "video" or t.get("locked"):
            continue
        for c in t["clips"]:
            if c["name"] == "Text+":
                continue
            p = cli.get(f"/clipinfo?id={c['id']}").get("path")
            if p and not os.path.normcase(os.path.realpath(p)).startswith(out + os.sep):
                ids.append(c["id"])
                if p not in paths:
                    paths.append(p)
    return {"ids": ids, "paths": paths}


def skip_color(a):
    return save(**{**at("color"), "step": "done"})


def skip(a):
    """Leave out the step the edit is at and go on with the next one."""
    s = load()
    step = s["step"]
    if step == "style":                                      # a copy to work on, without cutting
        return start({**a, "preset": None}, cut=False)
    if step == "choose":
        return keep_all(a)
    if step == "captions":
        return save(**{**s, "step": "broll"})
    if step == "place":                                      # back to the timeline from before the captions copy
        return save(**{k: v for k, v in s.items() if k not in ("step", "timeline", "track", "audio", "caption_style", "caption_name", "caption_adjust", "caption_text", "retry", "before")},
                    step="broll", timeline=s.get("before", s["timeline"]), used={k: v for k, v in s.get("used", {}).items() if k != "captions"})
    if step == "broll":
        return save(**{**s, "step": "color"})
    if step == "color":
        return save(**{**s, "step": "done"})
    raise SystemExit("there is no step to skip")


def finish(a):
    """Stop here: the edit ends with what the steps so far did (their timelines stay in Resolve)."""
    s = load()
    if s["step"] in ("style", "done"):
        raise SystemExit("nothing has been done yet" if s["step"] == "style" else "this edit is already finished")
    timeline = s.get("before", s["timeline"]) if s["step"] == "place" else s["timeline"]
    used = {k: v for k, v in s.get("used", {}).items() if not (s["step"] == "place" and k == "captions")}
    return save(step="done", timeline=timeline, note=s.get("note") or "Stopped early", stopped=True, **({"cut_only": True} if s.get("cut_only") else {**kept(s), "used": used}))


def abort(a):
    """Forget this edit. After a step was stopped halfway, wait for Resolve to finish what it was doing and close the task."""
    progress("Stopping")
    with contextlib.suppress(OSError):                       # Resolve closed: there is nothing to tidy up
        if a.get("running"):
            cli.post("/op", {"op": "end_task", "args": {}}, timeout=900)
        if cli.get("/status").get("paused"):
            cli.post("/op", {"op": "resume", "args": {}})
    return save(step="style")


def answered(a):
    """The end-of-edit question (save as a preset / update the preset) was answered: don't ask again for this edit."""
    s = at("done")
    return save(**{**s, "answered": True})


def cut_settings(a):
    import tighten
    return {"pad_s": tighten.set_pad(a["pad_s"]) if a.get("pad_s") is not None else tighten.pad_s()}


API = {"answered": answered, "footage": lambda a: footage(), "cut_settings": cut_settings, "abort": abort, "get": lambda a: load(), "start": start, "join": join, "keep_all": keep_all,
       "captions": make_copy, "place": place, "broll_done": broll_done,
       "color": add_color, "skip_color": skip_color, "skip": skip, "finish": finish, "reset": lambda a: save(step="style")}


def main(argv):
    if len(argv) < 2 or argv[0] != "api" or argv[1] not in API:
        print(__doc__)
        return
    try:
        args = json.loads(sys.stdin.readline() or "{}") if argv[2:3] == ["@stdin"] else json.loads(argv[2]) if len(argv) > 2 else {}
        if isinstance(args, dict) and args.pop("flow", None) == "cut":
            global FILE, CUT
            FILE, CUT = CUT_FILE, True
            if argv[1] not in ("get", "start", "join", "keep_all", "skip", "finish", "abort", "reset", "cut_settings"):
                raise SystemExit("Cut a video only cuts and joins clips")
        with contextlib.redirect_stdout(sys.stderr):
            out = {"ok": True, "result": API[argv[1]](args)}
    except SystemExit as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:
        out = {"ok": False, "error": f"something went wrong ({type(e).__name__}: {e})"}
    print("RESULT:" + json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
