"""VinciEdit_Connections (the bridge): runs INSIDE Resolve (Workspace > Scripts > Utility > VinciEdit_Connections).
HTTP server on 127.0.0.1:8765 (this machine only), served from the script's main thread
because Resolve API calls must stay on it.

Read:  GET /status /timeline /mediapool /log /checkpoints
Write: POST /op   body {"op": "...", "args": {...}}   (all edits go through here)
       POST /stop

Safety model (Phase 3):
  * Every edit must belong to a task: op "begin_task" first duplicates the active timeline as a
    checkpoint ("VinciEdit checkpoint ..."). Mutating ops without an open task are refused.
  * Each op: precheck -> execute -> verify by re-reading -> log. A failed verify stops the task.
  * Locked tracks are never touched. Source media is never deleted.
  * "restore" never overwrites: it duplicates the checkpoint and makes the copy current.
"""
import hmac, json, os, re, time
from http.server import BaseHTTPRequestHandler, HTTPServer

HOST, PORT = "127.0.0.1", 8765
# Secret shared with the overlay and CLI. tools/install_bridge.py fills it into the INSTALLED copy only.
TOKEN = "__EDITAI_TOKEN__"
MAX_BODY = 64 * 1024
LOGFILE = os.path.join(os.path.expanduser("~"), "editai_oplog.jsonl")
r = resolve  # noqa: F821  (injected by Resolve)
STOP = False
TASK = None          # {"id", "timeline", "checkpoint", "failed"}
LOG = []
CHECKPOINTS = []     # names of checkpoint timelines
PAUSED = None        # None, or the reason no further edits may start


class OpError(Exception):
    pass


def project():
    if r is None or not callable(getattr(r, "GetProjectManager", None)):
        raise OpError(f"Resolve handle is unusable (type={type(r).__name__}); "
                      "start the bridge from Workspace > Scripts with a project open")
    pm = r.GetProjectManager()
    if pm is None:
        raise OpError("GetProjectManager() returned None; Resolve may still be loading")
    return pm.GetCurrentProject()


def cur_tl():
    p = project()
    tl = p.GetCurrentTimeline() if p else None
    if not tl:
        raise OpError("no active timeline")
    return p, tl


def iter_items(tl):
    for kind in ("video", "audio"):
        for i in range(1, tl.GetTrackCount(kind) + 1):
            for it in tl.GetItemListInTrack(kind, i) or []:
                yield kind, i, it


def find_item(tl, uid):
    for kind, i, it in iter_items(tl):
        if it.GetUniqueId() == uid:
            return kind, i, it
    raise OpError(f"clip {uid} not found")


def media_fps(mpi):
    try:
        f = float(mpi.GetClipProperty("FPS"))
        return f if f > 0 else None
    except Exception:
        return None


def src_ratio(tl, mpi):
    """Source frames per timeline frame. Footage at 29.97 fps on a 24 fps timeline plays at real speed, so one timeline
    frame = 1.249 source frames. GetSourceStartFrame and AppendToTimeline's startFrame/endFrame count SOURCE frames;
    GetStart/GetDuration count TIMELINE frames (verified live 2026-12-08: 10379 source frames = 8312 timeline frames)."""
    try:
        t = float(tl.GetSetting("timelineFrameRate"))
    except Exception:
        return 1.0
    m = media_fps(mpi)
    if not m or not t > 0 or abs(m - t) < 0.001:
        return 1.0
    return m / t


def check_unlocked(tl, kind, idx):
    if tl.GetIsTrackLocked(kind, idx):
        raise OpError(f"{kind}{idx} is locked; refusing to edit it")


def log(entry):
    entry["t"] = time.strftime("%Y-%m-%d %H:%M:%S")
    LOG.append(entry)
    try:
        with open(LOGFILE, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


# ---------------- read ----------------
def status():
    p = project()
    tl = p.GetCurrentTimeline() if p else None
    return {"connected": True, "version": r.GetVersionString(),
            "project": p.GetName() if p else None, "timeline": tl.GetName() if tl else None,
            "task": {k: v for k, v in TASK.items() if k != "snap"} if TASK else None, "paused": PAUSED}


def timeline():
    _, tl = cur_tl()
    out = {"name": tl.GetName(), "fps": tl.GetSetting("timelineFrameRate"),
           "start": tl.GetStartFrame(), "end": tl.GetEndFrame(), "tracks": []}
    for kind in ("video", "audio"):
        for i in range(1, tl.GetTrackCount(kind) + 1):
            clips = [{"id": it.GetUniqueId(), "name": it.GetName(), "start": it.GetStart(),
                      "end": it.GetEnd(), "duration": it.GetDuration()}
                     for it in tl.GetItemListInTrack(kind, i) or []]
            out["tracks"].append({"type": kind, "index": i, "name": tl.GetTrackName(kind, i),
                                  "locked": bool(tl.GetIsTrackLocked(kind, i)), "clips": clips})
    return out


def mediapool():
    p = project()
    if not p:
        return {"error": "no project"}

    def walk(folder):
        return {"name": folder.GetName(),
                "clips": [c.GetName() for c in folder.GetClipList() or []],
                "folders": [walk(f) for f in folder.GetSubFolderList() or []]}
    return walk(p.GetMediaPool().GetRootFolder())


# ---------------- timelines / checkpoints ----------------
def timelines_by_name(p):
    return {p.GetTimelineByIndex(i).GetName(): p.GetTimelineByIndex(i)
            for i in range(1, p.GetTimelineCount() + 1)}


def snapshot(tl):
    """Comparable summary of a timeline for verification."""
    return sorted((k, i, it.GetStart(), it.GetEnd(), it.GetName())
                  for k, i, it in iter_items(tl))


def op_begin_task(a):
    global TASK
    if TASK:
        raise OpError(f"task {TASK['id']} is still open; end_task first")
    p, tl = cur_tl()
    orig = tl.GetName()
    before = snapshot(tl)
    name = f"VinciEdit checkpoint {time.strftime('%H%M%S')} - {a.get('label', 'task')}"[:80]
    cp = tl.DuplicateTimeline(name)
    if not cp:
        raise OpError("could not create checkpoint; no edits were made")
    p.SetCurrentTimeline(timelines_by_name(p)[orig])   # duplicate may become current
    _, tl2 = cur_tl()
    if tl2.GetName() != orig or snapshot(tl2) != before:
        raise OpError("checkpoint verification failed; no edits were made")
    CHECKPOINTS.append(name)
    TASK = {"id": int(time.time()), "timeline": orig, "checkpoint": name, "failed": False}
    result = {"task": dict(TASK)}
    TASK["snap"] = before          # what the timeline should look like before our next step
    return result


def op_end_task(a):
    global TASK
    t, TASK = TASK, None
    return {"ended": {k: v for k, v in t.items() if k != "snap"} if t else None}


def op_restore(a):
    """Open a COPY of a checkpoint. The checkpoint itself must never be left as the active timeline."""
    p, tl = cur_tl()
    was = tl.GetName()
    name = a.get("checkpoint") or (CHECKPOINTS[-1] if CHECKPOINTS else None)
    names = timelines_by_name(p)
    src = names.get(name)
    if not src:
        raise OpError("checkpoint not found")
    base = name.replace("checkpoint", "restored")
    new, n = base, 2
    while new in names:                       # a second Undo needs its own name
        new, n = f"{base} ({n})", n + 1
    p.SetCurrentTimeline(src)
    copy = src.DuplicateTimeline(new)
    if not copy:
        p.SetCurrentTimeline(names[was])      # never strand the user on the checkpoint
        raise OpError("could not create restored copy; your timeline is unchanged")
    p.SetCurrentTimeline(timelines_by_name(p)[copy.GetName()])
    return {"restored_as": copy.GetName()}


# ---------------- edit ops ----------------
def op_disable_clip(a):
    _, tl = cur_tl()
    kind, idx, it = find_item(tl, a["id"])
    check_unlocked(tl, kind, idx)
    enabled = bool(a.get("enabled", False))
    if not it.SetClipEnabled(enabled):
        raise OpError("SetClipEnabled returned False")
    _, _, it2 = find_item(tl, a["id"])
    if bool(it2.GetClipEnabled()) != enabled:
        raise OpError("verify failed: clip enabled state did not change")
    return {"id": a["id"], "enabled": enabled}


def op_delete_clip(a):
    _, tl = cur_tl()
    kind, idx, it = find_item(tl, a["id"])
    check_unlocked(tl, kind, idx)
    n = sum(1 for _ in iter_items(tl))
    if not tl.DeleteClips([it], bool(a.get("ripple", False))):
        raise OpError("DeleteClips returned False")
    if sum(1 for _ in iter_items(tl)) != n - 1:
        raise OpError("verify failed: clip count did not drop by 1")
    return {"deleted": a["id"], "ripple": bool(a.get("ripple", False))}


def op_add_marker(a):
    _, tl = cur_tl()
    frame = int(a["frame"])
    if not tl.AddMarker(frame, a.get("color", "Blue"), a.get("name", "VinciEdit"), a.get("note", ""), 1):
        raise OpError("AddMarker returned False")
    if frame not in (tl.GetMarkers() or {}):
        raise OpError("verify failed: marker not found")
    return {"marker": frame}


def op_add_track(a):
    _, tl = cur_tl()
    kind = a.get("type", "video")
    n = tl.GetTrackCount(kind)
    if not tl.AddTrack(kind):
        raise OpError("AddTrack returned False")
    if tl.GetTrackCount(kind) != n + 1:
        raise OpError("verify failed: track count unchanged")
    return {"type": kind, "index": n + 1}


# ---------------- re-placing clips (trim / move / split), video + linked audio ----------------
def linked_audio(tl, it):
    """Audio items linked to a video clip. Refuses anything we can't keep in sync, BEFORE any change."""
    out = []
    for other in it.GetLinkedItems() or []:
        if other.GetUniqueId() == it.GetUniqueId():
            continue
        kind, idx = other.GetTrackTypeAndIndex()
        if kind != "audio":
            raise OpError("clip is linked to another non-audio item; unlink it in Resolve first")
        check_unlocked(tl, kind, idx)
        if other.GetStart() != it.GetStart() or other.GetDuration() != it.GetDuration():
            raise OpError("linked audio doesn't line up with the video (J/L cut?); not editing it automatically")
        if not other.GetMediaPoolItem():
            raise OpError("linked audio has no media pool item; cannot re-place it")
        out.append((idx, other))
    return out


def replace_clip(uid, plan_fn, what, audio_mode):
    """Re-place the same source ranges. plan_fn(start, dur) -> [(offset_into_clip, length, new_timeline_start)]."""
    _, tl = cur_tl()
    p = project()
    kind, idx, it = find_item(tl, uid)
    check_unlocked(tl, kind, idx)
    if kind != "video":
        raise OpError(f"{what} only works on video clips (their linked audio follows)")
    if not it.GetMediaPoolItem():
        raise OpError(f"clip has no media pool item (title/generator); cannot {what} it")
    start, dur = it.GetStart(), it.GetDuration()
    segments = plan_fn(start, dur)
    # Re-placing AUDIO resets its volume/fades/effects, which scripting can neither read nor restore (a boosted
    # clip can come back near-silent). So audio is only ever re-placed when the caller explicitly accepts that.
    #   "keep"    never touch audio          "consent"  re-place it (caller accepted the reset)
    #   "require" refuse if linked audio exists (changing video alone would break sync)
    audio = [] if audio_mode == "keep" else linked_audio(tl, it)
    if audio and audio_mode == "require":
        raise OpError(f"{what} would have to re-place this clip's linked audio, which RESETS its volume, fades and "
                      "effects. Nothing was changed. Pass allow_audio_reset=true to accept that, or do it by hand.")
    members = [("video", idx, it)] + [("audio", i, a) for i, a in audio]
    # capture everything before removing anything
    src = [(k, i, m.GetMediaPoolItem(), m.GetSourceStartFrame()) for k, i, m in members]
    r = src_ratio(tl, it.GetMediaPoolItem())                  # other frame rate than the timeline: Resolve may round by 1
    tol = 0 if r == 1.0 else 1
    props = read_props(it)
    own = {m.GetUniqueId() for _, _, m in members}
    for k, i, _ in members:                                   # destination must be free on every track used
        for k2, i2, other in iter_items(tl):
            if (k2, i2) != (k, i) or other.GetUniqueId() in own:
                continue
            for _o, length, rec in segments:
                if rec < other.GetEnd() and rec + length + tol > other.GetStart():
                    raise OpError(f"{what} would overlap another clip on {k}{i}")
    if any(rec < tl.GetStartFrame() for _o, _l, rec in segments):
        raise OpError(f"{what} would go before the start of the timeline")

    count = sum(1 for _ in iter_items(tl))
    if not tl.DeleteClips([m for _, _, m in members], False):
        raise OpError(f"{what} failed at remove step (nothing re-added)")
    if sum(1 for _ in iter_items(tl)) != count - len(members):
        raise OpError(f"{what}: unexpected clip count after remove; restore the checkpoint")
    parts = []
    for offset, length, rec in segments:
        new_items = []
        for k, i, mpi, s0 in src:
            s = s0 + round(offset * r)                                   # source frames (see src_ratio)
            res = p.GetMediaPool().AppendToTimeline([{                  # endFrame is exclusive (verified, video)
                "mediaPoolItem": mpi, "startFrame": s, "endFrame": s0 + round((offset + length) * r), "recordFrame": rec,
                "trackIndex": i, "mediaType": 1 if k == "video" else 2}])
            if not res:
                raise OpError(f"{what.upper()} FAILED AFTER REMOVE: {k}{i} is missing; restore the checkpoint")
            new = res[0]
            got = (new.GetStart(), new.GetDuration(), new.GetSourceStartFrame())
            if got[0] != rec or abs(got[1] - length) > tol or abs(got[2] - s) > tol:
                raise OpError(f"verify failed on {k}{i} after {what}: got (start, dur, source)={got}, "
                              f"wanted {(rec, length, s)}; restore the checkpoint")
            new_items.append(new)
        apply_props(new_items[0], props)
        if len(new_items) > 1:
            if not tl.SetClipsLinked(new_items, True) or len(new_items[0].GetLinkedItems() or []) < len(new_items) - 1:
                raise OpError(f"{what}: could not relink video and audio; restore the checkpoint")
        parts.append({"id": new_items[0].GetUniqueId(), "start": rec, "duration": new_items[0].GetDuration()})
    return parts, len(audio)


def _result(extra, n_audio):
    extra["linked_audio_replaced"] = n_audio
    extra["note"] = RESET_NOTE + ("; audio volume/fade/effect settings WERE reset" if n_audio
                                  else "; audio was not touched")
    return extra


def op_trim_clip(a):
    """Trim `head`/`tail` frames off a video clip and its linked audio."""
    head, tail = int(a.get("head", 0)), int(a.get("tail", 0))

    def plan(start, dur):
        if head < 0 or tail < 0 or dur - head - tail <= 0:
            raise OpError("trim must leave at least one frame")
        return [(head, dur - head - tail, start + head)]
    parts, n = replace_clip(a["id"], plan, "trim", "consent" if a.get("allow_audio_reset") is True else "require")
    return _result(dict(parts[0]), n)


def op_move_clip(a):
    """Move a video clip and its linked audio by `by` frames (negative = earlier), on their own tracks."""
    by = int(a["by"])
    parts, n = replace_clip(a["id"], lambda start, dur: [(0, dur, start + by)], "move",
                            "consent" if a.get("allow_audio_reset") is True else "require")
    return _result(dict(parts[0]), n)


def op_split_clip(a):
    """Split a video clip `at` frames after its start. Audio is left untouched (it stays continuous and in sync)."""
    at = int(a["at"])

    def plan(start, dur):
        if not 0 < at < dur:
            raise OpError(f"split point must be inside the clip (1..{dur - 1})")
        return [(0, at, start), (at, dur - at, start + at)]
    parts, n = replace_clip(a["id"], plan, "split", "keep")
    return _result({"parts": parts}, n)


def _video_clip(a):
    _, tl = cur_tl()
    kind, idx, it = find_item(tl, a["id"])
    check_unlocked(tl, kind, idx)
    if kind != "video":
        raise OpError("this tool only works on video clips")
    return tl, it


def op_set_cdl(a):
    """Color: apply a CDL (slope/offset/power per channel + saturation) to a node of a video clip.
    NOTE: the scripting API has no CDL read-back, so success = Resolve's return value only."""
    _, it = _video_clip(a)
    node = int(a.get("node", 1))
    g = it.GetNodeGraph()
    if not g or node < 1 or node > g.GetNumNodes():
        raise OpError(f"node {node} does not exist on this clip")

    def tri(v, lo, hi, nm):
        vals = list(v) if isinstance(v, (list, tuple)) else [v, v, v]
        if len(vals) != 3 or any(not (lo <= float(x) <= hi) for x in vals):
            raise OpError(f"{nm} must be 3 numbers within {lo}..{hi}")
        return " ".join(str(round(float(x), 4)) for x in vals)
    sat = float(a.get("saturation", 1.0))
    if not 0.0 <= sat <= 2.0:
        raise OpError("saturation must be within 0..2")
    cdl = {"NodeIndex": str(node), "Slope": tri(a.get("slope", 1.0), 0.4, 2.5, "slope"),
           "Offset": tri(a.get("offset", 0.0), -0.25, 0.25, "offset"),
           "Power": tri(a.get("power", 1.0), 0.4, 2.5, "power"), "Saturation": str(round(sat, 4))}
    if not it.SetCDL(cdl):
        raise OpError("SetCDL returned False")
    return {"cdl": cdl, "verified": "Resolve accepted it; scripting offers no CDL read-back"}


def op_refresh_luts(a):
    """Resolve only accepts LUT files it has already found: make it look again. Changes nothing on the timeline."""
    p = project()
    if not p:
        raise OpError("no project open")
    return {"refreshed": bool(p.RefreshLUTList())}


def op_set_lut(a):
    _, it = _video_clip(a)
    node = int(a.get("node", 1))
    path = str(a["path"])
    if not os.path.isfile(path) or not path.lower().endswith((".cube", ".3dl", ".dat")):
        raise OpError("LUT must be an existing .cube/.3dl file")
    g = it.GetNodeGraph()
    if not g or node < 1 or node > g.GetNumNodes():
        raise OpError(f"node {node} does not exist on this clip")
    if not g.SetLUT(node, path):
        raise OpError("SetLUT returned False")
    if not g.GetLUT(node):
        raise OpError("verify failed: LUT not set on node")
    return {"node": node, "lut": g.GetLUT(node)}


TRANSFORM_LIMITS = {"Pan": (-4000, 4000), "Tilt": (-4000, 4000), "ZoomX": (0.1, 10.0), "ZoomY": (0.1, 10.0),
                    "RotationAngle": (-360, 360), "Opacity": (0, 100), "CropLeft": (0, 4000),
                    "CropRight": (0, 4000), "CropTop": (0, 4000), "CropBottom": (0, 4000),
                    "FlipX": (0, 1), "FlipY": (0, 1)}


def op_set_transform(a):
    """Reframe/zoom/rotate/crop/opacity (static values; the API exposes no keyframes). Read back and verified."""
    _, it = _video_clip(a)
    props = {k: v for k, v in a.items() if k != "id"}
    if not props:
        raise OpError("no properties given")
    for k, v in props.items():
        if k not in TRANSFORM_LIMITS:
            raise OpError(f"unsupported property {k}; allowed: {', '.join(TRANSFORM_LIMITS)}")
        lo, hi = TRANSFORM_LIMITS[k]
        if not lo <= float(v) <= hi:
            raise OpError(f"{k} must be within {lo}..{hi}")
    if "ZoomX" in props and "ZoomY" not in props:
        props["ZoomY"] = props["ZoomX"]                       # keep aspect ratio unless told otherwise
    before = {k: it.GetProperty(k) for k in props}
    for k, v in props.items():
        val = bool(v) if k in ("FlipX", "FlipY") else float(v)
        if not it.SetProperty(k, val):
            raise OpError(f"SetProperty({k}) returned False")
    for k, v in props.items():
        got = it.GetProperty(k)
        if got is None or abs(float(got) - float(v)) > 1e-3:
            raise OpError(f"verify failed: {k} is {got}, wanted {v}")
    return {"set": props, "was": before}


def clipinfo(q):
    _, tl = cur_tl()
    kind, idx, it = find_item(tl, q["id"][0])
    mpi = it.GetMediaPoolItem()
    info = {"id": q["id"][0], "track": f"{kind}{idx}", "name": it.GetName(), "start": it.GetStart(),
            "duration": it.GetDuration(), "src_start": it.GetSourceStartFrame(), "src_end": it.GetSourceEndFrame(),
            "has_media": bool(mpi), "nodes": (it.GetNodeGraph().GetNumNodes() if it.GetNodeGraph() else 0),
            "transform": {k: it.GetProperty(k) for k in ("Pan", "Tilt", "ZoomX", "ZoomY", "RotationAngle", "Opacity")}}
    if mpi:
        info["path"] = mpi.GetClipProperty("File Path")
        info["fps"] = mpi.GetClipProperty("FPS")
        m = media_fps(mpi)                                    # source position in SECONDS: src_start counts the
        info["src_start_s"] = it.GetSourceStartFrame() / (m or float(tl.GetSetting("timelineFrameRate") or 24))  # media's frames
    return info


KEEP_PROPS = ("Pan", "Tilt", "ZoomX", "ZoomY", "RotationAngle", "Opacity", "CropLeft", "CropRight",
              "CropTop", "CropBottom", "FlipX", "FlipY")
RESET_NOTE = "re-placed clip: zoom/position carried over; color grade and effects are NOT (grade after pacing)"


def read_props(it):
    return {k: it.GetProperty(k) for k in KEEP_PROPS}


def apply_props(it, props):
    for k, v in props.items():
        if v is not None and it.GetProperty(k) != v:
            it.SetProperty(k, v)


def op_pause(a):
    """Stop starting new edits. The step in progress has already finished: requests run one at a time."""
    global PAUSED
    PAUSED = "paused by you"
    return {"paused": PAUSED}


def op_resume(a):
    global PAUSED
    PAUSED = None
    if TASK:                       # accept the timeline as it is now, including manual changes
        TASK["snap"] = snapshot(cur_tl()[1])
    return {"paused": None}


def op_build_tight(a):
    """Create a NEW timeline from pieces of the current one's clips (video + audio together). Source is untouched.
    It starts as a duplicate (keeps resolution/frame rate), which is then emptied and refilled."""
    if PAUSED:
        raise OpError(f"PAUSED: {PAUSED}")
    if TASK:
        raise OpError("another editing task is still open")
    p, src = cur_tl()
    name = src.GetName()
    if a.get("source") != name:
        raise OpError("the active timeline changed since the plan")
    before = snapshot(src)
    pieces = []                                           # resolve everything BEFORE creating anything
    for uid, offset, length in a["segments"]:             # offset/length in TIMELINE frames
        kind, _, it = find_item(src, uid)
        mpi = it.GetMediaPoolItem()
        if kind != "video" or not mpi or offset < 0 or length < 1 or offset + length > it.GetDuration():
            raise OpError("invalid segment")
        r, s0 = src_ratio(src, mpi), it.GetSourceStartFrame()
        # (media, source start, source end (exclusive), timeline length, ratio)
        pieces.append((mpi, s0 + round(offset * r), s0 + round((offset + length) * r), int(length), r))
    if not pieces:
        raise OpError("nothing to build")
    lead = a.get("lead", 0)                               # the first piece starts this many frames before its sound
    if not isinstance(lead, int) or not 0 <= lead <= 10:
        raise OpError("invalid lead")
    mpi, s, e, n, r = pieces[0]
    back = min(round(lead * r), max(0, s))                # from the media just before it, never before the file starts
    pieces[0] = (mpi, s - back, e, n + round(back / r), r)
    names = timelines_by_name(p)
    new_name = unique_name(names, f"{name} {'picked' if a.get('suffix') == 'picked' else 'tight'}")
    new = src.DuplicateTimeline(new_name)
    if not new:
        p.SetCurrentTimeline(src)
        raise OpError("could not create the new timeline")
    try:
        p.SetCurrentTimeline(new)
        if p.GetCurrentTimeline().GetName() != new_name:
            raise OpError("could not switch to the new timeline; nothing was removed")
        items = [it for _, _, it in iter_items(new)]
        if not new.DeleteClips(items, False) or list(iter_items(new)):
            raise OpError("could not empty the new timeline")
        new.DeleteMarkersByColor("All")
        at, want = new.GetStartFrame(), []
        for mpi, s, e, length, r in pieces:
            res = p.GetMediaPool().AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": s, "endFrame": e,
                                                      "recordFrame": at, "trackIndex": 1}])
            if not res:
                raise OpError("Resolve refused to add a piece")
            placed = next((x for x in new.GetItemListInTrack("video", 1) or [] if x.GetStart() == at), None)
            if placed is None:
                raise OpError("a piece did not land where it was placed")
            d = placed.GetDuration()                      # other frame rate: Resolve rounds the length its own way
            want.append((at, length, s, 0 if r == 1.0 else 1))
            at += d                                       # next piece right after it, no gap or overlap
        got = {k: [(it.GetStart(), it.GetDuration(), it.GetSourceStartFrame())
                   for it in new.GetItemListInTrack(k, 1) or []] for k in ("video", "audio")}

        def ok(g, w, prev_end):
            (gs, gd, gsrc), (ws, wd, wsrc, tol) = g, w
            return gs == ws == prev_end and abs(gd - wd) <= tol and abs(gsrc - wsrc) <= tol
        for k in ("video", "audio"):
            bad, end = None if len(got[k]) == len(want) else min(len(got[k]), len(want)), new.GetStartFrame()
            for i, (g, w) in enumerate(zip(got[k], want)):
                if not ok(g, w, end):
                    bad = i
                    break
                end = g[0] + g[1]
            if bad is None and k == "audio" and [g[:2] for g in got["audio"]] != [g[:2] for g in got["video"]]:
                bad = next((i for i, (x, y) in enumerate(zip(got["audio"], got["video"])) if x[:2] != y[:2]), 0)
            if bad is not None:
                raise OpError(f"verify failed on {k}: {len(got[k])} of {len(want)} pieces; first mismatch "
                              f"{(got[k][bad] if bad < len(got[k]) else None, want[bad][:3] if bad < len(want) else None)}")
    except Exception as e:
        p.SetCurrentTimeline(src)
        raise OpError(f"{e}. Your original is unchanged; '{new_name}' is incomplete and can be deleted.")
    if snapshot(src) != before:
        raise OpError("the original timeline changed unexpectedly; check it")
    return {"new_timeline": new_name, "pieces": len(pieces)}


def frame_tc(frame, fps):
    n = int(round(fps))
    f = int(frame)
    return "%02d:%02d:%02d:%02d" % (f // (n * 3600), f // (n * 60) % 60, f // n % 60, f % n)


def find_pool_item(pool, name):
    def walk(fo):
        for c in fo.GetClipList() or []:
            if c.GetName() == name:
                return c
        for sf in fo.GetSubFolderList() or []:
            hit = walk(sf)
            if hit:
                return hit
    return walk(pool.GetRootFolder())


def unique_name(names, base):
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    return name


def check_caption_args(a):
    caps, end = a.get("captions") or [], a.get("end")
    if not caps or len(caps) > 2000 or not isinstance(end, int):
        raise OpError("invalid caption list")
    prev = -1
    for fr, text in caps:
        if not isinstance(fr, int) or fr <= prev or not isinstance(text, str) or not text.strip() or len(text) > 200:
            raise OpError("invalid caption list")
        prev = fr
    if end <= prev:
        raise OpError("invalid caption end")
    return caps, end


def check_text_style(st):
    """{font, style, size, x, y, r, g, b} -> cleaned dict (only known keys, sane ranges); None/{} = leave defaults."""
    if not st:
        return {}
    out = {}
    for k in ("font", "style"):
        if st.get(k) is not None:
            if not isinstance(st[k], str) or not st[k].strip() or len(st[k]) > 100:
                raise OpError(f"invalid caption {k}")
            out[k] = st[k]
    for k, lo, hi in (("size", 0.005, 1.0), ("x", -0.5, 1.5), ("y", -0.5, 1.5), ("r", 0, 1), ("g", 0, 1), ("b", 0, 1)):
        if st.get(k) is not None:
            if not isinstance(st[k], (int, float)) or not lo <= st[k] <= hi:
                raise OpError(f"invalid caption {k}")
            out[k] = float(st[k])
    # "extra": any other Text+ input by its Fusion ID (advanced settings), e.g. {"Enabled3": 1, "Softness3": 0.2}
    ex = st.get("extra")
    if ex:
        if not isinstance(ex, dict) or len(ex) > 400:
            raise OpError("invalid caption extra settings")
        clean = {}
        for k, v in ex.items():
            if not isinstance(k, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,60}", k) or k == "StyledText":
                raise OpError(f"invalid Text+ input {k!r}")
            if isinstance(v, bool):
                v = int(v)
            if isinstance(v, (int, float)):
                if v != v or abs(v) > 1e6:
                    raise OpError(f"invalid value for {k}")
            elif isinstance(v, str):
                if len(v) > 200:
                    raise OpError(f"invalid value for {k}")
            elif isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v):
                v = {1: float(v[0]), 2: float(v[1])}
            else:
                raise OpError(f"invalid value for {k}")
            clean[k] = v
        out["extra"] = clean
    return out


def style_text(tool, st):
    """Apply a caption look to one Text+ tool and read it back. Returns the names of inputs that did not stick."""
    bad = []

    def put(name, value, same):
        tool.SetInput(name, value)
        try:
            if not same(tool.GetInput(name)):
                bad.append(name)
        except Exception:
            bad.append(name)
    near = lambda v: (lambda got: isinstance(got, (int, float)) and abs(got - v) < 1e-3)
    if "font" in st:
        put("Font", st["font"], lambda got: got == st["font"])
    if "style" in st:
        put("Style", st["style"], lambda got: got == st["style"])
    if "size" in st:
        put("Size", st["size"], near(st["size"]))
    if "x" in st or "y" in st:
        x, y = st.get("x", 0.5), st.get("y", 0.5)

        def same_pt(got):
            vals = list(got.values()) if isinstance(got, dict) else list(got or [])
            return len(vals) >= 2 and abs(vals[0] - x) < 1e-3 and abs(vals[1] - y) < 1e-3
        put("Center", {1: x, 2: y}, same_pt)
    for k, name in (("r", "Red1"), ("g", "Green1"), ("b", "Blue1")):
        if k in st:
            put(name, st[k], near(st[k]))
    for name, v in (st.get("extra") or {}).items():
        if isinstance(v, dict):
            def same_xy(got, v=v):
                vals = list(got.values()) if isinstance(got, dict) else list(got or [])
                return len(vals) >= 2 and abs(vals[0] - v[1]) < 1e-3 and abs(vals[1] - v[2]) < 1e-3
            put(name, v, same_xy)
        elif isinstance(v, str):
            put(name, v, lambda got, v=v: got == v)
        else:
            put(name, v, near(v))
    return bad


def _plain(v, depth=0):
    """Fusion attribute values -> JSON-safe (dicts/lists/numbers/strings; anything else as text)."""
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if depth < 3 and isinstance(v, dict):
        return {str(k): _plain(x, depth + 1) for k, x in v.items()}
    if depth < 3 and isinstance(v, (list, tuple)):
        return [_plain(x, depth + 1) for x in v]
    return str(v)


def op_textplus_inputs(a):
    """READ ONLY: list every input of the first Text+ clip on the active timeline (ID, attributes, current value),
    so the overlay can offer exactly the settings Resolve's Text+ really has."""
    _, tl = cur_tl()
    for idx in range(tl.GetTrackCount("video"), 0, -1):
        for it in tl.GetItemListInTrack("video", idx) or []:
            comp = it.GetFusionCompByIndex(1) if it.GetFusionCompCount() else None
            tool = comp.FindToolByID("TextPlus") if comp else None
            if not tool:
                continue
            out = []
            for inp in (tool.GetInputList() or {}).values():
                try:
                    attrs = inp.GetAttrs() or {}
                    iid = attrs.get("INPS_ID")
                    try:
                        val = tool.GetInput(iid)
                    except Exception:
                        val = None
                    out.append({"attrs": _plain(attrs), "value": _plain(val)})
                except Exception as e:
                    out.append({"error": str(e)})
            return {"timeline": tl.GetName(), "track": idx, "clip": it.GetName(), "inputs": out}
    raise OpError("no Text+ clip on this timeline (open a captions timeline first)")


def lay_titles(tl, idx, caps, end, start, fps, guard=None, look=None):
    """Insert one Text+ per caption onto video track idx, in time order. Each insert is a ripple insert at the
    playhead that splits the previous title; its leftover tail is deleted, so every caption lasts until the next one
    (at most Resolve's default title length). A throwaway title trims the last one. guard() runs after every insert
    and must raise if anything outside track idx changed. Returns how many captions were shortened."""
    def items():
        return list(tl.GetItemListInTrack("video", idx) or [])

    def put(frame):
        tc = frame_tc(start + frame, fps)
        for wait in (0.4, 1.0):
            tl.SetCurrentTimecode(tc)
            time.sleep(wait)
            if tl.GetCurrentTimecode() == tc:
                break
        else:
            raise OpError(f"the playhead would not move to {tc}")
        if tl.InsertFusionTitleIntoTimeline("Text+") is None:
            raise OpError(f"Resolve refused to insert a title at {tc} (is V{idx} the video destination, and the "
                          f"audio destination an EMPTY audio track? Tracks with clips are locked meanwhile)")
        if guard:
            guard()
        mine = [x for x in items() if x.GetStart() == start + frame]
        if not mine:
            raise OpError(f"the title did not land at {tc} on V{idx}")
        tails = [x for x in items() if x.GetStart() >= mine[0].GetEnd()]
        if tails and not tl.DeleteClips(tails, False):
            raise OpError("could not remove a leftover title piece")
        return mine[0]

    want, capped = [], 0
    for k, (fr, text) in enumerate(caps):
        it = put(fr)
        tool = it.GetFusionCompByIndex(1).FindToolByID("TextPlus")
        tool.SetInput("StyledText", text)
        if tool.GetInput("StyledText") != text:
            raise OpError(f"the text of caption {k + 1} did not stick")
        if look:
            for name in style_text(tool, look):
                STYLE_ISSUES.add(name)
        nxt = caps[k + 1][0] if k + 1 < len(caps) else end
        stop = min(nxt, fr + it.GetDuration())              # a title can't outlast Resolve's default length
        capped += stop < nxt
        want.append((fr, stop, text))
    put(end)                                                 # a throwaway title trims the last caption...
    tl.DeleteClips([x for x in items() if x.GetStart() >= start + end], False)   # ...and is removed
    got = [(x.GetStart() - start, x.GetEnd() - start,
            x.GetFusionCompByIndex(1).FindToolByID("TextPlus").GetInput("StyledText")) for x in items()]
    if got != want:
        bad = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), None)
        raise OpError(f"caption check failed: {len(got)} of {len(want)}; first mismatch "
                      f"{None if bad is None else (got[bad], want[bad])}")
    return capped


STYLE_ISSUES = set()   # Text+ inputs whose value did not read back (reported, not fatal)
PREPARED = {}   # copy made by prepare_captions: {"timeline", "track"}; place_captions only works on it


def op_prepare_captions(a):
    """Step 1 of editable captions: copy the active timeline, add an EMPTY top video track, switch to the copy.
    The user then makes that track the destination in Resolve (titles always go to the destination track)."""
    if PAUSED:
        raise OpError(f"PAUSED: {PAUSED}")
    if TASK:
        raise OpError("another editing task is still open")
    p, src = cur_tl()
    name = src.GetName()
    want = int(a["track"]) if a.get("track") else None       # an EMPTY video track the user chose; none = a new one on top
    if want and not (1 <= want <= src.GetTrackCount("video")):
        raise OpError(f"there is no V{want}")
    if want and src.GetItemListInTrack("video", want):
        raise OpError(f"V{want} isn't empty; choose an empty track or a new one")
    if a.get("reuse"):                                       # keep using a copy made earlier (destination already set)
        n = want or src.GetTrackCount("video")
        if not re.search(r" captions( \d+)?$", name) or src.GetItemListInTrack("video", n):
            raise OpError("reuse only works on a '... captions' copy whose caption track is empty")
        PREPARED.clear()
        PREPARED.update(timeline=name, track=n)
        return dict(PREPARED, source=name, reused=True)
    copy_name = unique_name(timelines_by_name(p), f"{name} captions")
    new = src.DuplicateTimeline(copy_name)
    if not new:
        raise OpError("could not create the copy timeline")
    p.SetCurrentTimeline(new)
    if p.GetCurrentTimeline().GetName() != copy_name or not (want or new.AddTrack("video")):
        p.SetCurrentTimeline(src)
        raise OpError(f"could not set up '{copy_name}'; your original is unchanged and the copy can be deleted")
    PREPARED.clear()
    PREPARED.update(timeline=copy_name, track=want or new.GetTrackCount("video"))
    return dict(PREPARED, source=name)


def op_place_captions(a):
    """Step 2: one editable Text+ clip per caption on the prepared copy's empty top track. Stops at the first title
    that lands anywhere else (then the destination track isn't set) - the copy is then throwaway."""
    if PAUSED:
        raise OpError(f"PAUSED: {PAUSED}")
    if TASK:
        raise OpError("another editing task is still open")
    p, tl = cur_tl()
    if not PREPARED or tl.GetName() != PREPARED["timeline"]:
        raise OpError("open the copy made by 'prepare' first (or prepare again)")
    caps, end = check_caption_args(a)
    look = check_text_style(a.get("style"))
    STYLE_ISSUES.clear()
    idx = PREPARED["track"]
    if idx > tl.GetTrackCount("video") or tl.GetItemListInTrack("video", idx):
        raise OpError(f"V{idx} must be empty")
    fps, start = float(tl.GetSetting("timelineFrameRate")), tl.GetStartFrame()
    others = lambda: [x for x in snapshot(tl) if not (x[0] == "video" and x[1] == idx)]
    before = others()

    def guard():
        if others() != before:
            raise OpError(f"a title went onto another track or moved your clips. Make V{idx} the destination track "
                          f"and try again on a NEW copy (this one can be deleted)")
    # An insert ripples every unlocked track, so lock all of them except the caption track (restored afterwards).
    locks = {(k, i): bool(tl.GetIsTrackLocked(k, i)) for k in ("video", "audio")
             for i in range(1, tl.GetTrackCount(k) + 1)}
    try:
        for (k, i) in locks:                             # empty tracks stay unlocked: nothing on them can move,
            if (k, i) != ("video", idx) and tl.GetItemListInTrack(k, i)                     and not tl.SetTrackLock(k, i, True):     # and Resolve refuses inserts if a destination is locked
                raise OpError(f"could not lock {k} {i}")
        capped = lay_titles(tl, idx, caps, end, start, fps, guard, look)
    finally:
        PREPARED.clear()                                     # a failed copy is never reused
        for (k, i), was in locks.items():
            tl.SetTrackLock(k, i, was)
    return {"timeline": tl.GetName(), "track": idx, "captions": len(caps), "shortened_to_5s": capped,
            "style_not_applied": sorted(STYLE_ISSUES)}


def op_style_captions(a):
    """Restyle every Text+ clip on one video track (font, style, size, position, color). Clip layout is untouched."""
    _, tl = cur_tl()
    idx, look = a.get("track"), check_text_style(a.get("style"))
    if not isinstance(idx, int) or not 1 <= idx <= tl.GetTrackCount("video") or not look:
        raise OpError("give a video track and a style")
    check_unlocked(tl, "video", idx)
    done, issues = 0, set()
    for it in tl.GetItemListInTrack("video", idx) or []:
        comp = it.GetFusionCompByIndex(1) if it.GetFusionCompCount() else None
        tool = comp.FindToolByID("TextPlus") if comp else None
        if tool:
            issues.update(style_text(tool, look))
            done += 1
    if not done:
        raise OpError(f"no Text+ clips on V{idx}")
    return {"track": idx, "restyled": done, "style_not_applied": sorted(issues)}


def op_build_captions(a):
    """Copy the active timeline and lay Text+ captions over it, leaving the original untouched.
    Resolve Free can only insert titles onto V1 as a ripple insert, so the captions are built in their own empty
    timeline (each insert splits the previous title; the leftover tail is deleted, so a caption lasts until the next
    one), and that timeline is placed as one clip on a NEW top video track of the copy.
    args: source (timeline name), captions [[frame_from_start, text]], end (frame where the last caption ends)."""
    if PAUSED:
        raise OpError(f"PAUSED: {PAUSED}")
    if TASK:
        raise OpError("another editing task is still open")
    p, src = cur_tl()
    name = src.GetName()
    if a.get("source") != name:
        raise OpError("the active timeline changed since the plan")
    caps, end = check_caption_args(a)
    before = snapshot(src)
    fps, start = float(src.GetSetting("timelineFrameRate")), src.GetStartFrame()
    names = timelines_by_name(p)
    copy_name = unique_name(names, f"{name} captions")
    track_name = unique_name(names, f"{copy_name} (caption track)")
    new = src.DuplicateTimeline(copy_name)
    if not new:
        p.SetCurrentTimeline(src)
        raise OpError("could not create the copy timeline")
    pool = p.GetMediaPool()
    try:
        cap = pool.CreateEmptyTimeline(track_name)
        if not cap:
            raise OpError("could not create the caption timeline")
        p.SetCurrentTimeline(cap)
        if p.GetCurrentTimeline().GetName() != track_name:
            raise OpError("could not switch to the caption timeline")
        if float(cap.GetSetting("timelineFrameRate")) != fps or cap.GetStartFrame() != start:
            raise OpError("the caption timeline's frame rate or start differs from yours")

        capped = lay_titles(cap, 1, caps, end, start, fps)
        p.SetCurrentTimeline(new)
        if p.GetCurrentTimeline().GetName() != copy_name:
            raise OpError("could not switch to the copy")
        if not new.AddTrack("video"):
            raise OpError("could not add a video track for the captions")
        idx = new.GetTrackCount("video")
        mpi = find_pool_item(pool, track_name)
        if not mpi:
            raise OpError("could not find the caption timeline in the media pool")
        if not pool.AppendToTimeline([{"mediaPoolItem": mpi, "trackIndex": idx, "recordFrame": start}]):
            raise OpError("Resolve refused to place the captions")
        placed = [(x.GetStart(), x.GetEnd()) for x in new.GetItemListInTrack("video", idx) or []]
        if placed != [(start, start + end)]:
            raise OpError(f"the captions landed in the wrong place: {placed}")
        if [x for x in snapshot(new) if not (x[0] == "video" and x[1] == idx)] != before:
            raise OpError("the copy's own clips changed")
    except Exception as e:
        p.SetCurrentTimeline(src)
        raise OpError(f"{e}. Your original is unchanged; '{copy_name}' and '{track_name}' are incomplete and can be deleted.")
    if snapshot(src) != before:
        raise OpError("the original timeline changed unexpectedly; check it")
    return {"timeline": copy_name, "caption_timeline": track_name, "captions": len(caps), "track": idx,
            "shortened_to_5s": capped}


# ---------------- grading in Resolve: a temporary timeline to grade on, and reading the grade back ----------------
GRADE = "VinciEdit grade - "                                  # + the name of the timeline it was opened from
EXCHANGE = os.path.join(os.path.expanduser("~"), ".editai", "grade")


def _grade_file(path):
    if not os.path.isfile(path) or not path.lower().endswith((".drx", ".cube")):
        raise OpError("the saved grade is missing")
    return path


def _put_grade(it, path):
    g = it.GetNodeGraph()
    if not g:
        raise OpError("this clip can't be graded")
    if path.lower().endswith(".cube"):
        if not g.SetLUT(1, path):
            raise OpError("SetLUT returned False")
    elif not g.ApplyGradeFromDRX(path, 0):
        raise OpError("ApplyGradeFromDRX returned False")
    return {"nodes": g.GetNumNodes(), "tools": [g.GetToolsInNode(i) for i in range(1, g.GetNumNodes() + 1)]}


def op_apply_grade(a):
    """Put a grade saved from Resolve on a video clip (replaces the clip's whole grade)."""
    _, it = _video_clip(a)
    return _put_grade(it, _grade_file(str(a["path"])))


def op_grade_begin(a):
    """Open the footage of the current timeline on the Color page, on a temporary timeline. The user's own is not touched."""
    if PAUSED:
        raise OpError(f"PAUSED: {PAUSED}")
    if TASK:
        raise OpError("another editing task is still open")
    path = _grade_file(str(a["path"])) if a.get("path") else None
    p, src = cur_tl()
    name, names = src.GetName(), timelines_by_name(p)
    open_one = name if name.startswith(GRADE) else next((n for n in names if n.startswith(GRADE)), None)
    if open_one:                                              # still there from last time: continue on it
        p.SetCurrentTimeline(names[open_one])
        new = p.GetCurrentTimeline()
    else:
        before, pieces, seen = snapshot(src), [], set()
        for kind, _, it in iter_items(src):                   # one clip of each video, the longest
            mpi = it.GetMediaPoolItem() if kind == "video" else None
            f = mpi.GetClipProperty("File Path") if mpi else None
            if f:
                pieces.append((it.GetDuration(), f, mpi, it.GetSourceStartFrame(), src_ratio(src, mpi)))
        pieces = [x for x in sorted(pieces, key=lambda x: -x[0]) if not (x[1] in seen or seen.add(x[1]))][:12]
        if not pieces:
            raise OpError("there is no video on this timeline to grade")
        new = src.DuplicateTimeline(GRADE + name)
        if not new:
            p.SetCurrentTimeline(src)
            raise OpError("could not create the timeline to grade on")
        try:
            p.SetCurrentTimeline(new)
            if p.GetCurrentTimeline().GetName() != GRADE + name:
                raise OpError("could not switch to the new timeline; nothing was removed")
            items = [it for _, _, it in iter_items(new)]
            if not new.DeleteClips(items, False) or list(iter_items(new)):
                raise OpError("could not empty the new timeline")
            new.DeleteMarkersByColor("All")
            at = new.GetStartFrame()
            for length, _, mpi, start, ratio in pieces:
                if not p.GetMediaPool().AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": start,
                                                           "endFrame": start + round(length * ratio),
                                                           "recordFrame": at, "trackIndex": 1, "mediaType": 1}]):
                    raise OpError("Resolve refused to add the clip")
                at += length + (0 if ratio == 1.0 else 1)  # other frame rate: Resolve may round the length up
        except Exception as e:
            _leave_grade(p, name)
            raise OpError(f"{e}. Your timeline is unchanged.")
        if snapshot(src) != before:
            raise OpError("the original timeline changed unexpectedly; check it")
    r.OpenPage("color")
    time.sleep(1)
    clips = new.GetItemListInTrack("video", 1) or []
    if path:
        for it in clips:
            _put_grade(it, path)
    return {"timeline": new.GetName(), "clips": len(clips), "page": r.GetCurrentPage()}


def op_grade_read(a):
    """Read the grade of the clip selected on the temporary timeline into files: the full grade, a LUT and a picture."""
    p, tl = cur_tl()
    if not tl.GetName().startswith(GRADE):
        raise OpError("open the timeline you were grading on in Resolve first")
    r.OpenPage("color")
    time.sleep(0.8)
    it = tl.GetCurrentVideoItem()
    if not it:
        raise OpError("select the clip you graded on Resolve's Color page")
    os.makedirs(EXCHANGE, exist_ok=True)
    for f in os.listdir(EXCHANGE):
        os.remove(os.path.join(EXCHANGE, f))
    out, notes, g = {"clip": it.GetName()}, [], it.GetNodeGraph()
    out["tools"] = [g.GetToolsInNode(i) for i in range(1, g.GetNumNodes() + 1)] if g else []

    def attempt(what, fn):
        try:
            return fn()
        except Exception as e:
            notes.append(f"{what}: {e}")

    def still():
        album = p.GetGallery().GetCurrentStillAlbum()
        shot = tl.GrabStill()
        if not shot:
            raise OpError("GrabStill returned nothing")
        try:
            notes.append(f"ExportStills: {album.ExportStills([shot], EXCHANGE, 'grade', 'drx')}")
        finally:
            album.DeleteStills([shot])                        # leave the user's gallery as it was
    attempt("still", still)
    attempt("lut", lambda: notes.append(f"ExportLUT: {it.ExportLUT(r.EXPORT_LUT_33PTCUBE, os.path.join(EXCHANGE, 'grade.cube'))}"))
    attempt("picture", lambda: notes.append(f"picture: {p.ExportCurrentFrameAsStill(os.path.join(EXCHANGE, 'picture.jpg'))}"))
    files = {f: os.path.getsize(os.path.join(EXCHANGE, f)) for f in os.listdir(EXCHANGE)}
    return dict(out, folder=EXCHANGE, files=files, notes=notes)


HOME = None    # where the user was before source_open opened another project: {"project", "timeline", "page"}


def _pm():
    project()
    return r.GetProjectManager()


def op_source_projects(a):
    """READ ONLY: the projects in Resolve's current project folder."""
    pm, p = _pm(), project()
    return {"projects": sorted(pm.GetProjectListInCurrentFolder() or []), "current": p.GetName() if p else None,
            "home": HOME and HOME["project"]}


ALONE = ("Resolve crashes on its Color page when an adjustment clip has no video under it. "
         "Move it to a track above the video (V3 for example), then choose it again.")


def _alone(tl, idx, it):
    """An adjustment clip (or title) with no footage below it: showing it on the Color page aborts Resolve 20.0.1 (seen twice)."""
    mpi = it.GetMediaPoolItem()
    if mpi and mpi.GetClipProperty("File Path"):
        return False
    a, b = it.GetStart(), it.GetEnd()
    for i in range(1, idx):
        for o in tl.GetItemListInTrack("video", i) or []:
            m = o.GetMediaPoolItem()
            if o.GetStart() < b and o.GetEnd() > a and m and m.GetClipProperty("File Path"):
                return False
    return True


def _clips(tl, fps):
    out = []
    for i in range(1, tl.GetTrackCount("video") + 1):
        for it in tl.GetItemListInTrack("video", i) or []:
            mpi = it.GetMediaPoolItem()
            g = it.GetNodeGraph()
            try:
                graded = bool(g) and any(any(t for t in (g.GetToolsInNode(n) or []) if t) for n in range(1, g.GetNumNodes() + 1))
            except Exception:
                graded = None
            out.append({"id": it.GetUniqueId(), "name": it.GetName(), "track": i, "start": it.GetStart(), "end": it.GetEnd(),
                        "kind": "footage" if mpi and mpi.GetClipProperty("File Path") else "other", "graded": graded,
                        "alone": _alone(tl, i, it)})
            if len(out) >= 400:
                return out
    return out


def op_source_open(a):
    """Open a project (saving the current one first, only with confirm=true) and list its timelines and video clips."""
    global HOME
    if TASK:
        raise OpError("another editing task is still open")
    pm, p = _pm(), project()
    want = str(a.get("project") or (p.GetName() if p else ""))
    if not p or p.GetName() != want:
        if want not in (pm.GetProjectListInCurrentFolder() or []):
            raise OpError(f'there is no project "{want}" here')
        if not a.get("confirm"):
            raise OpError("CONFIRM: opening another project saves this one first")
        if p:
            if HOME is None:
                tl = p.GetCurrentTimeline()
                HOME = {"project": p.GetName(), "timeline": tl.GetName() if tl else None, "page": r.GetCurrentPage()}
            if not pm.SaveProject():
                raise OpError(f'Resolve could not save "{p.GetName()}"; nothing was changed')
        if not pm.LoadProject(want):
            raise OpError(f'Resolve could not open "{want}"')
        p = project()
    out = []
    for i in range(1, p.GetTimelineCount() + 1):
        tl = p.GetTimelineByIndex(i)
        name = tl.GetName()
        if name.startswith((GRADE, "VinciEdit checkpoint", "EditAI checkpoint")):
            continue
        fps = tl.GetSetting("timelineFrameRate")
        out.append({"name": name, "fps": fps, "start": tl.GetStartFrame(), "clips": _clips(tl, fps)})
    cur = p.GetCurrentTimeline()
    return {"project": p.GetName(), "current": cur.GetName() if cur else None, "timelines": out, "home": HOME and HOME["project"]}


def op_source_read(a):
    """Read the grade of one clip on one of the open project's timelines (files like grade_read). Puts the timeline,
    playhead and page back as they were; changes no clip."""
    if TASK:
        raise OpError("another editing task is still open")
    p = project()
    names = timelines_by_name(p)
    if a.get("timeline") not in names:
        raise OpError("that timeline is gone; choose again")
    was_tl, was_page = p.GetCurrentTimeline(), r.GetCurrentPage()
    tl = names[a["timeline"]]
    p.SetCurrentTimeline(tl)
    was_tc = tl.GetCurrentTimecode()
    try:
        kind, idx, it = find_item(tl, str(a.get("id")))
        if kind != "video":
            raise OpError("choose a video clip")
        if _alone(tl, idx, it):
            raise OpError(ALONE)
        fps = float(tl.GetSetting("timelineFrameRate") or 24)
        tl.SetCurrentTimecode(frame_tc((it.GetStart() + it.GetEnd()) // 2, fps))
        r.OpenPage("color")
        time.sleep(1.0)
        g = it.GetNodeGraph()
        tools = [g.GetToolsInNode(i) for i in range(1, g.GetNumNodes() + 1)] if g else []
        os.makedirs(EXCHANGE, exist_ok=True)
        for f in os.listdir(EXCHANGE):
            os.remove(os.path.join(EXCHANGE, f))
        notes = []
        cur = tl.GetCurrentVideoItem()
        same = bool(cur) and cur.GetUniqueId() == it.GetUniqueId()
        notes.append(f"current: {cur.GetName() if cur else None} same={same}")
        if same:
            album = p.GetGallery().GetCurrentStillAlbum()
            shot = tl.GrabStill()
            if shot:
                try:
                    notes.append(f"ExportStills: {album.ExportStills([shot], EXCHANGE, 'grade', 'drx')}")
                finally:
                    album.DeleteStills([shot])
            else:
                notes.append("GrabStill returned nothing")
        try:
            notes.append(f"ExportLUT: {it.ExportLUT(r.EXPORT_LUT_33PTCUBE, os.path.join(EXCHANGE, 'grade.cube'))}")
        except Exception as e:
            notes.append(f"lut: {e}")
        try:
            notes.append(f"picture: {p.ExportCurrentFrameAsStill(os.path.join(EXCHANGE, 'picture.jpg'))}")
        except Exception as e:
            notes.append(f"picture: {e}")
        files = {f: os.path.getsize(os.path.join(EXCHANGE, f)) for f in os.listdir(EXCHANGE)}
        return {"clip": it.GetName(), "tools": tools, "selected": same, "folder": EXCHANGE, "files": files, "notes": notes}
    finally:
        if was_tc:
            tl.SetCurrentTimecode(was_tc)
        if was_tl:
            p.SetCurrentTimeline(was_tl)
        r.OpenPage(was_page or "edit")


def op_source_close(a):
    """Back to the project the user was in before source_open (this one is saved first: only the playhead moved)."""
    global HOME
    if not HOME:
        return {"project": project().GetName()}
    pm, home = _pm(), HOME
    if project().GetName() != home["project"]:
        pm.SaveProject()
        if not pm.LoadProject(home["project"]):
            raise OpError(f'Resolve could not open "{home["project"]}" again; open it yourself')
    HOME = None
    p = project()
    names = timelines_by_name(p)
    if home["timeline"] in names:
        p.SetCurrentTimeline(names[home["timeline"]])
    r.OpenPage(home["page"] or "edit")
    return {"project": p.GetName()}


def _leave_grade(p, back):
    """Go back to the user's timeline and remove the temporary one(s). Only ever deletes timelines made by grade_begin."""
    names = timelines_by_name(p)
    if back in names:
        p.SetCurrentTimeline(names[back])
    elif p.GetCurrentTimeline().GetName().startswith(GRADE):
        raise OpError(f'"{back}" is gone; open another timeline in Resolve')
    mine = [t for n, t in names.items() if n.startswith(GRADE) and n != p.GetCurrentTimeline().GetName()]
    return bool(p.GetMediaPool().DeleteTimelines(mine)) if mine else True


def op_grade_end(a):
    p, tl = cur_tl()
    name = tl.GetName()
    back = name[len(GRADE):] if name.startswith(GRADE) else name
    removed = _leave_grade(p, back)
    r.OpenPage("edit")
    return {"timeline": p.GetCurrentTimeline().GetName(), "removed": removed}


# ---------------- b-roll: import a rendered clip and lay it on a free stretch of a video track ----------------
BROLL_DIR = os.path.join(os.path.expanduser("~"), ".editai", "broll", "out")
BROLL_BIN = "VinciEdit b-roll"


def op_place_broll(a):
    """args: file (name inside ~/.editai/broll/out), at (frame from timeline start), track (video index).
    Imports the file into the media pool bin "VinciEdit b-roll" (reused if already there) and places it video-only.
    Refuses if that stretch of the track has a clip or the track is locked; checks nothing else changed."""
    p, tl = cur_tl()
    name = str(a.get("file", ""))
    if not re.fullmatch(r"[\w .()-]{1,80}\.(mp4|mov)", name, re.I):
        raise OpError("invalid b-roll file name")
    path = os.path.join(BROLL_DIR, name)
    if not os.path.isfile(path):
        raise OpError("b-roll file not found")
    at, idx = a.get("at"), a.get("track")
    if not isinstance(at, int) or at < 0 or not isinstance(idx, int) or not 1 <= idx <= tl.GetTrackCount("video"):
        raise OpError("invalid at/track")
    check_unlocked(tl, "video", idx)
    pool = p.GetMediaPool()
    root, was = pool.GetRootFolder(), pool.GetCurrentFolder()
    norm = lambda f: os.path.normcase(os.path.abspath(f or ""))
    folder = next((f for f in root.GetSubFolderList() or [] if f.GetName() == BROLL_BIN), None) or pool.AddSubFolder(root, BROLL_BIN)
    if not folder:
        raise OpError("could not make the media pool bin")
    mpi = next((c for c in folder.GetClipList() or [] if norm(c.GetClipProperty("File Path")) == norm(path)), None)
    imported = False
    if not mpi:
        pool.SetCurrentFolder(folder)
        got = pool.ImportMedia([path]) or []
        if was:
            pool.SetCurrentFolder(was)
        if len(got) != 1:
            raise OpError("Resolve could not import the b-roll file")
        mpi, imported = got[0], True
    n = int(mpi.GetClipProperty("Frames") or 0)
    if n <= 0:
        raise OpError("the b-roll clip has no frames")
    start = tl.GetStartFrame() + at
    if any(x.GetStart() < start + n and x.GetEnd() > start for x in tl.GetItemListInTrack("video", idx) or []):
        raise OpError(f"V{idx} already has a clip between those frames; pick an empty spot or track")
    before = [x for x in snapshot(tl) if not (x[0] == "video" and x[1] == idx)]
    res = pool.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": 0, "endFrame": n, "recordFrame": start,
                                  "trackIndex": idx, "mediaType": 1}])
    if not res:
        raise OpError("Resolve refused to place the b-roll")
    placed = [x for x in tl.GetItemListInTrack("video", idx) or [] if x.GetStart() == start]
    if len(placed) != 1 or [x for x in snapshot(tl) if not (x[0] == "video" and x[1] == idx)] != before:
        raise OpError("the b-roll did not land where expected, or other clips changed; undo this task")
    it = placed[0]
    return {"id": it.GetUniqueId(), "track": idx, "start": it.GetStart(), "end": it.GetEnd(), "frames": n,
            "imported": imported}


MUTATING = {"disable_clip": op_disable_clip, "delete_clip": op_delete_clip, "add_marker": op_add_marker,
            "add_track": op_add_track, "trim_clip": op_trim_clip, "move_clip": op_move_clip,
            "split_clip": op_split_clip, "set_cdl": op_set_cdl, "set_lut": op_set_lut, "set_transform": op_set_transform,
            "style_captions": op_style_captions, "apply_grade": op_apply_grade, "place_broll": op_place_broll}
OTHER = {"begin_task": op_begin_task, "end_task": op_end_task, "restore": op_restore,
         "pause": op_pause, "resume": op_resume, "build_tight": op_build_tight, "build_captions": op_build_captions,
         "prepare_captions": op_prepare_captions, "place_captions": op_place_captions,
         "textplus_inputs": op_textplus_inputs, "refresh_luts": op_refresh_luts,
         "grade_begin": op_grade_begin, "grade_read": op_grade_read, "grade_end": op_grade_end,
         "source_projects": op_source_projects, "source_open": op_source_open, "source_read": op_source_read,
         "source_close": op_source_close}


def run_op(body):
    global PAUSED
    op, args = body.get("op"), body.get("args", {})
    entry = {"op": op, "args": args}
    try:
        if op in MUTATING:
            if TASK and not PAUSED:                  # did the user change anything since our last step?
                _, now = cur_tl()
                if now.GetName() != TASK["timeline"]:
                    PAUSED = "you switched to another timeline"
                elif snapshot(now) != TASK.get("snap", snapshot(now)):
                    PAUSED = "the timeline changed since my last step (are you editing?)"
            if PAUSED:                               # a pause is not a failure: resume continues the task
                msg = f"PAUSED: {PAUSED}"
                entry.update(ok=False, error=msg)
                log(entry)
                return {"ok": False, "paused": True, "error": msg + ". Resume to continue."}
            if not TASK:
                raise OpError("no open task; call begin_task first (it creates a checkpoint)")
            if TASK["failed"]:
                raise OpError("task already failed; restore the checkpoint or end_task")
            result = MUTATING[op](args)
            TASK["snap"] = snapshot(cur_tl()[1])
        elif op in OTHER:
            result = OTHER[op](args)
        else:
            raise OpError(f"unknown op {op}")
        entry.update(ok=True, result=result)
        log(entry)
        return {"ok": True, "result": result}
    except Exception as e:
        if TASK and op in MUTATING:
            TASK["failed"] = True
        entry.update(ok=False, error=str(e))
        log(entry)
        return {"ok": False, "error": str(e)}


INBOX = []   # prompts typed in the overlay, waiting for Claude Code ("brain") to act on


def add_inbox(body):
    text = str(body.get("text", "")).strip()[:2000]
    if not text:
        raise OpError("empty message")
    INBOX.append({"id": len(INBOX) + 1, "text": text, "t": time.strftime("%H:%M:%S"), "done": False})
    return {"queued": INBOX[-1]}


def mark_inbox(body):
    for m in INBOX:
        if m["id"] == body.get("id"):
            m["done"] = True
            return {"done": m}
    raise OpError("message not found")


ROUTES = {"/status": status, "/timeline": timeline, "/mediapool": mediapool,
          "/log": lambda: LOG[-50:], "/checkpoints": lambda: CHECKPOINTS, "/inbox": lambda: INBOX}


class BadRequest(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class H(BaseHTTPRequestHandler):
    timeout = 10                     # a stalled client must not freeze the single-threaded bridge

    def _allowed(self):
        """Only our own local tools may talk to the bridge. Web pages are refused three ways."""
        if self.headers.get("Origin") is not None:            # browsers send Origin; our tools never do
            return False
        if self.headers.get("Host") not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):   # DNS rebinding
            return False
        given = (self.headers.get("X-EditAI-Token") or "").encode("utf-8", "replace")
        return hmac.compare_digest(given, TOKEN.encode())

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise BadRequest(400, "bad Content-Length")
        if not 0 <= n <= MAX_BODY:
            self.close_connection = True                     # never read a huge body; just hang up after answering
            raise BadRequest(413, "request body too large")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise BadRequest(400, "the request is not JSON")
        if not isinstance(body, dict):
            raise BadRequest(400, "the request must be a JSON object")
        return body

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return self._send(403, {"error": "forbidden"})
        from urllib.parse import urlsplit, parse_qs
        u = urlsplit(self.path)
        if u.path == "/clipinfo":
            try:
                return self._send(200, clipinfo(parse_qs(u.query)))
            except Exception as e:
                return self._send(500, {"error": str(e)})
        fn = ROUTES.get(u.path)
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            self._send(200, fn())
        except Exception as e:
            self._send(500, {"error": str(e)})

    def do_POST(self):
        global STOP
        if not self._allowed():
            return self._send(403, {"ok": False, "error": "forbidden"})
        if self.path == "/stop":
            STOP = True
            return self._send(200, {"stopping": True})
        if self.path in ("/inbox", "/inbox/done"):
            try:
                body = self._body()
                fn = add_inbox if self.path == "/inbox" else mark_inbox
                return self._send(200, {"ok": True, "result": fn(body)})
            except BadRequest as e:
                return self._send(e.code, {"ok": False, "error": str(e)})
            except Exception as e:
                return self._send(400, {"ok": False, "error": str(e)})
        if self.path == "/op":
            try:
                return self._send(200, run_op(self._body()))
            except BadRequest as e:
                return self._send(e.code, {"ok": False, "error": str(e)})
            except Exception as e:
                return self._send(400, {"ok": False, "error": str(e)})
        self._send(404, {"error": "not found"})

    def log_message(self, *a):
        pass


class Srv(HTTPServer):
    allow_reuse_address = False      # Windows would otherwise let a stale and a new bridge share the port


def take_over():
    """Ask any older bridge (possibly running outdated code) to quit, then bind the port."""
    import urllib.request
    for _ in range(3):               # more than one stale copy may be sharing the port
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{PORT}/stop", data=b"", method="POST",
                                                          headers={"X-EditAI-Token": TOKEN}),
                                   timeout=2)
            time.sleep(1.2)
        except Exception:
            break
    for attempt in range(10):
        try:
            return Srv((HOST, PORT), H)
        except OSError:
            time.sleep(0.5)
    raise OSError(f"port {PORT} is still in use; run: Get-Process fuscript | Stop-Process -Force")


if TOKEN.startswith("__"):          # fail closed: never serve without a real secret
    raise SystemExit("VinciEdit_Connections not installed correctly: run  python tools/install_bridge.py")
srv = take_over()
srv.timeout = 0.5
print(f"VinciEdit_Connections listening on http://{HOST}:{PORT}")
while not STOP:
    srv.handle_request()
srv.server_close()
print("VinciEdit_Connections stopped")
