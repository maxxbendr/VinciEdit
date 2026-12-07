"""Pictures from the internet for a video: Claude reads what is said and plans a picture moment about every 3-4 s,
free-licence sources are searched (Wikimedia Commons + Openverse, no keys), Claude LOOKS at the candidates and picks,
and a chosen picture is laid over the timeline for exactly its moment (as a short video clip, see place).

  python -I tools/pictures.py api scan|place|save|credits '{...}'

scan {source: "timeline"} or {source: "video", path}: -> run with items [{id, at_s, end_s, words, concept, picks[...]}].
  Reads only; nothing in Resolve changes. Sent to Claude: the spoken words + times, then small previews of found pictures.
  Sent to the picture sites: the search words.
place {run, item, pick}: timeline runs only. Downloads the full picture, makes a clip of exactly at_s..end_s (picture scaled to fill
  the frame, edges cut off, no effects), and places it on a free video track under one checkpoint (tools/broll.py place). Picture only.
save {run, item, pick}: downloads the full picture + its credit line into ~/.editai/pictures/saved (for video-file runs).
credits {run}: credit lines of every placed/saved picture (most free pictures need one in the video description).
"""
import base64, concurrent.futures as cf, contextlib, hashlib, json, math, os, re, subprocess, sys, time, urllib.parse, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402
import llm  # noqa: E402,F401  FIRST: takes the API key out of reach of every program this tool starts

HOME = os.path.join(os.path.expanduser("~"), ".editai")
ROOT = os.environ.get("EDITAI_PICTURES_DIR") or os.path.join(HOME, "pictures")
OUT = os.path.join(HOME, "broll", "out")                         # the only folder the bridge's place_broll reads from
FFMPEG_DIR = os.path.join(HOME, "ffmpeg")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
UA = {"User-Agent": "VinciEdit/0.1 (picture search for a video editor)"}
EVERY_S, MAX_ITEMS, MIN_SIDE, MAX_BYTES = 3.5, 40, 600, 25_000_000
PER_ITEM, BATCH = 5, 6                                            # candidates Claude looks at per moment; moments per look

PLAN = """You plan pictures from the internet for a talking video. You get every word spoken with its time in seconds.
Choose moments where a real picture would help: a thing, device, place, person, event, animal, food, or a topic that has a
well-known picture (a diagram, a famous image). Aim for about one moment every %g seconds where possible, but skip stretches
where nothing visual is said (greetings, filler) rather than forcing a bad picture. For each moment:
- at_s: when the word that names it starts; end_s: when the picture should go (1.5-4 s later, before the next moment).
- concept: what the picture must show, short; words: the spoken words it belongs to (copied).
- queries: 2-3 searches for Wikimedia Commons / Creative Commons photos, most specific first. Plain English nouns, no
  abbreviations, no words like "image", "picture", "photo". Use the context of the whole video to pick the right meaning.
- kind: photo, diagram, logo, place, person or other.
Answer with the JSON only."""
PLAN_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["moments"], "properties": {"moments": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["at_s", "end_s", "concept", "words", "queries", "kind"],
    "properties": {"at_s": {"type": "number"}, "end_s": {"type": "number"}, "concept": {"type": "string"}, "words": {"type": "string"},
                   "queries": {"type": "array", "items": {"type": "string"}}, "kind": {"type": "string"}}}}}}
PICK = """You choose pictures for moments of a video. For each moment you get what it should show and the spoken words,
then numbered candidate pictures. Keep only candidates that clearly show the concept and would look good full-screen in a
video (no text-heavy scans, no unrelated people, no low-quality or confusing shots). Order them best first. If none fits,
give an empty list. Answer with the JSON only."""
PICK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["moments"], "properties": {"moments": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["id", "order", "reason"],
    "properties": {"id": {"type": "string"}, "order": {"type": "array", "items": {"type": "integer"}}, "reason": {"type": "string"}}}}}}


def progress(msg):
    print("PROGRESS " + msg, file=sys.stderr, flush=True)


# ---------------- the AI (tools/llm.py; no tools; pictures go in as image blocks) ----------------
def claude(system, content, schema, timeout=400):
    import llm
    return llm.ask(system, content, schema, timeout=timeout)


# ---------------- what is said ----------------
def timeline_words():
    import broll
    tl = broll.timeline()
    fps = float(tl["fps"])
    words = broll.words_in(tl, [[0, tl["end"] - tl["start"]]])
    a1 = next((t["clips"] for t in tl["tracks"] if t["type"] == "audio" and t["index"] == 1), [])
    cuts = sorted({round((c[k] - tl["start"]) / fps, 3) for c in a1 for k in ("start", "end")})
    v1 = [c["id"] for t in tl["tracks"] if t["type"] == "video" for c in t["clips"]]
    w, h = broll.frame_size(tl, v1)
    return {"timeline": tl["name"], "fps": fps, "duration": (tl["end"] - tl["start"]) / fps, "cuts": cuts, "w": w, "h": h}, words


def video_words(path):
    import cv2, find_pauses as fp
    if not re.search(r"\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$", str(path), re.I) or not os.path.isfile(path):
        raise SystemExit("that isn't a video file")
    v = cv2.VideoCapture(path)
    fps, n, w, h = v.get(5) or 24.0, v.get(7) or 0, v.get(3), v.get(4)
    v.release()
    dur = n / fps if fps else 0
    if dur <= 0:
        raise SystemExit("could not read the video")
    st = prog.Steps(("pictures.listen", max(1, dur)))
    st.next("Listening to the video")
    words = [(round(a, 2), round(b, 2), t) for a, b, t in fp.spoken_words(path, 0, dur, on=prog.tick) if t]
    st.end()
    return {"video": path, "fps": fps, "duration": dur, "cuts": [], "w": int(w), "h": int(h)}, words


# ---------------- searching ----------------
def get(url, raw=False, limit=MAX_BYTES):
    import safenet                                          # https only, never this PC or the local network, size limit
    data = safenet.get(url, UA, timeout=30, limit=limit)
    return data if raw else json.loads(data)


def commons(q, n=12):
    u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search",
        "gsrsearch": q + " filetype:bitmap", "gsrnamespace": 6, "gsrlimit": n, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 480})
    for p in sorted(get(u).get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        i, m = p["imageinfo"][0], p["imageinfo"][0].get("extmetadata", {})
        if i.get("mime") not in ("image/jpeg", "image/png"):
            continue
        clean = lambda k: re.sub(r"<[^>]+>", "", m.get(k, {}).get("value", "")).strip()
        yield {"src": "Wikimedia Commons", "title": re.sub(r"\.\w+$", "", p["title"][5:]), "w": i["width"], "h": i["height"],
               "thumb_url": i.get("thumburl"), "url": i["url"], "page": i["descriptionurl"], "license": clean("LicenseShortName") or "see page",
               "author": clean("Artist")[:80] or "unknown", "needs_credit": not re.search(r"public domain|cc0", clean("LicenseShortName"), re.I)}


def openverse(q, n=12):
    u = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": q, "page_size": n, "license_type": "commercial", "mature": "false",
                                                                          "extension": "jpg,png"})
    for r in get(u).get("results", []):
        lic = f"CC {r['license'].upper()} {r.get('license_version') or ''}".strip() if r.get("license") not in ("cc0", "pdm") else "Public domain"
        yield {"src": f"Openverse ({r.get('provider') or r.get('source')})", "title": r.get("title") or "untitled", "w": r.get("width") or 0,
               "h": r.get("height") or 0, "thumb_url": r.get("thumbnail") or r["url"], "url": r["url"], "page": r.get("foreign_landing_url") or r["url"],
               "license": lic, "author": (r.get("creator") or "unknown")[:80], "needs_credit": lic != "Public domain"}


def candidates(m):
    seen, out = set(), []
    for q in m["queries"][:3]:
        for fn in (commons, openverse):
            with contextlib.suppress(Exception):
                for c in fn(q):
                    key = c["title"].lower()
                    if key in seen or min(c["w"], c["h"]) < MIN_SIDE or max(c["w"], c["h"]) > 4 * min(c["w"], c["h"]):
                        continue
                    seen.add(key)
                    out.append(c)
        if len(out) >= 2 * PER_ITEM:
            break
    return out


def fetch_thumb(c, folder, name):
    try:
        data = get(c["thumb_url"], raw=True, limit=3_000_000)
    except Exception:
        return None
    if data[:3] != b"\xff\xd8\xff" and data[:4] != b"\x89PNG":
        return None
    f = os.path.join(folder, name + (".png" if data[:4] == b"\x89PNG" else ".jpg"))
    with open(f, "wb") as fh:
        fh.write(data)
    return f


def small_b64(path):
    import cv2
    im = cv2.imread(path)
    if im is None:
        return None
    s = 320 / max(im.shape[:2])
    if s < 1:
        im = cv2.resize(im, (int(im.shape[1] * s), int(im.shape[0] * s)))
    return base64.b64encode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()).decode()


# ---------------- scan ----------------
def run_dir(run):
    if not re.fullmatch(r"[0-9a-f]{12}", str(run)):
        raise SystemExit("invalid run")
    return os.path.join(ROOT, "runs", run)


def snap(at, end, cuts, lo=0.0):
    """Keep a picture inside one shot: it ends at the next cut. If that cut comes too soon after the word (<1.2 s),
    the picture starts earlier instead (never before lo, the end of the previous picture), so it doesn't flash by."""
    cut = next((c for c in cuts if at + 0.05 < c < end), None)
    if cut is None:
        return at, end
    if cut - at >= 1.2:
        return at, cut
    return max(lo, cut - 2.0, 0.0), cut


def scan(a):
    st = prog.Steps(("pictures.words", 1), ("pictures.plan", 1), ("pictures.search", 1), ("pictures.pick", 1))
    st.next("Listening")
    info, words = (video_words(a.get("path")) if a.get("source") == "video" else timeline_words())
    if not words:
        raise SystemExit("no speech found to find pictures for")
    st.next("The AI is planning the pictures")
    dur = info["duration"]
    said = "\n".join(f"{s:.2f}-{e:.2f} {t}" for s, e, t in words)
    want = min(MAX_ITEMS, max(1, math.ceil(dur / EVERY_S)))
    plan = claude(PLAN % EVERY_S, [{"type": "text", "text": f"Video length {dur:.1f} s. At most {want} moments.\nWords:\n{said}"}], PLAN_SCHEMA)
    moments, last, last_end = [], -1.0, 0.0
    for m in sorted(plan.get("moments", []), key=lambda m: m.get("at_s", 0))[:want]:
        at = max(0.0, min(float(m["at_s"]), dur - 0.5))
        if at < last + 1.0 or not m.get("queries"):
            continue
        at, end = snap(at, min(max(at + 1.5, float(m["end_s"])), at + 4.0, dur), info["cuts"], max(0.0, last_end))
        if end - at < 0.75:
            continue
        moments.append({"id": f"m{len(moments) + 1}", "at_s": round(at, 2), "end_s": round(end, 2), "concept": str(m["concept"])[:120],
                        "words": str(m["words"])[:200], "kind": m.get("kind", ""), "queries": [str(q)[:80] for q in m["queries"][:3]]})
        last, last_end = at, end
    run = uuid.uuid4().hex[:12]
    folder = run_dir(run)
    os.makedirs(folder, exist_ok=True)
    st.next("Searching for pictures", len(moments))
    with cf.ThreadPoolExecutor(6) as ex:
        found = list(ex.map(candidates, moments))
        for m, cs in zip(moments, found):
            m["cands"] = cs[:2 * PER_ITEM]
        jobs = {ex.submit(fetch_thumb, c, folder, f"{m['id']}_{k}"): c for m in moments for k, c in enumerate(m["cands"])}
        for n, j in enumerate(cf.as_completed(jobs)):
            jobs[j]["thumb"] = j.result()
            prog.tick(n / max(1, len(jobs)))
    for m in moments:
        m["cands"] = [c for c in m["cands"] if c.get("thumb")][:PER_ITEM]
    st.next("The AI is looking at the pictures", len(moments))
    looked = [m for m in moments if m["cands"]]
    for b in range(0, len(looked), BATCH):
        prog.tick(b / max(1, len(looked)))
        part, content = looked[b:b + BATCH], []
        for m in part:
            content.append({"type": "text", "text": f"Moment {m['id']} ({m['at_s']:.1f} s): should show \"{m['concept']}\". Said: \"{m['words']}\". Candidates:"})
            for k, c in enumerate(m["cands"]):
                data = small_b64(c["thumb"])
                if data:
                    content += [{"type": "text", "text": f"{m['id']} candidate {k}: \"{c['title'][:80]}\""},
                                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}]
        try:
            got = {x["id"]: x for x in claude(PICK, content, PICK_SCHEMA).get("moments", [])}
        except SystemExit as e:
            if str(e).startswith("SETUP"):
                raise
            got = {}                                             # keep search order for this batch
        for m in part:
            g = got.get(m["id"])
            if g is not None:
                order = [k for k in g.get("order", []) if isinstance(k, int) and 0 <= k < len(m["cands"])]
                m["picks"], m["reason"] = [m["cands"][k] for k in dict.fromkeys(order)], str(g.get("reason", ""))[:300]
            else:
                m["picks"], m["reason"] = m["cands"], "not checked by the AI"
    for m in moments:
        m.setdefault("picks", [])
        m.setdefault("reason", "nothing usable found")
        m.pop("cands", None)
    st.end()
    data = {"run": run, "source": "video" if info.get("video") else "timeline", **{k: v for k, v in info.items() if k != "cuts"},
            "created": time.time(), "items": moments}
    with open(os.path.join(folder, "run.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


def load(run):
    with open(os.path.join(run_dir(run), "run.json"), encoding="utf-8") as f:
        return json.load(f)


def chosen(a):
    data = load(a.get("run"))
    m = next((x for x in data["items"] if x["id"] == a.get("item")), None)
    k = a.get("pick", 0)
    if not m or not isinstance(k, int) or not 0 <= k < len(m["picks"]):
        raise SystemExit("that picture is gone; scan again")
    return data, m, m["picks"][k]


def full_picture(p, folder):
    """The full-size picture, checked to be a real JPEG/PNG of the size the site said."""
    data = get(p["url"], raw=True)
    if data[:3] != b"\xff\xd8\xff" and data[:4] != b"\x89PNG":
        raise SystemExit("the site didn't send a picture; try another one")
    name = re.sub(r"[^\w.-]+", "_", p["title"])[:60] + "_" + hashlib.sha1(data).hexdigest()[:8] + (".png" if data[:4] == b"\x89PNG" else ".jpg")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


def credit(p):
    return f"\"{p['title']}\" by {p['author']}, {p['license']}, {p['page']}"


def remember(data, m, p, how, extra=None):
    m.setdefault("done", {})[how] = {"pick": p["title"], "credit": credit(p), "needs_credit": p.get("needs_credit", True), **(extra or {})}
    with open(os.path.join(run_dir(data["run"]), "run.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def picture_clip(src, out, frames, fps, w, h):
    # plain: the picture scaled to fill the frame, edges that don't fit cut off; no blur, zoom, darkening or other effect
    vf = f"[0]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps:g},format=yuv420p"
    p = subprocess.run([os.path.join(FFMPEG_DIR, "ffmpeg.exe"), "-v", "error", "-y", "-loop", "1", "-framerate", f"{fps:g}", "-i", src,
                        "-filter_complex", vf, "-frames:v", str(frames), "-c:v", "libx264", "-crf", "16", "-g", str(max(1, round(fps))), out],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    if p.returncode or not os.path.isfile(out):
        raise SystemExit("could not make the picture clip: " + (p.stderr.strip().splitlines() or ["?"])[-1][:200])


def place(a):
    import broll
    data, m, p = chosen(a)
    if data["source"] != "timeline":
        raise SystemExit("these pictures were found for a video file; save them instead")
    tl = broll.timeline()
    if tl["name"] != data["timeline"]:
        raise SystemExit(f'open the timeline "{data["timeline"]}" in Resolve first')
    fps = float(tl["fps"])
    at, end = round(m["at_s"] * fps), round(m["end_s"] * fps)
    st = prog.Steps(("pictures.download", 1), ("pictures.clip", max(1, end - at)), ("pictures.place", 1))
    st.next("Downloading the picture")
    pic = full_picture(p, os.path.join(ROOT, "placed"))
    st.next("Making the picture clip")
    os.makedirs(OUT, exist_ok=True)
    name = f"picture_{data['run'][:6]}_{m['id']}_{hashlib.sha1(pic.encode()).hexdigest()[:6]}.mp4"
    picture_clip(pic, os.path.join(OUT, name), end - at, fps, data["w"], data["h"])
    st.next("Placing it")
    r = broll.place({"file": name, "at_s": at / fps, "timeline": data["timeline"]})
    st.end()
    remember(data, m, p, "placed", {"track": r["track"]})
    return {**r, "item": m["id"], "credit": credit(p), "needs_credit": p.get("needs_credit", True)}


def save(a):
    data, m, p = chosen(a)
    folder = os.path.join(ROOT, "saved")
    os.makedirs(folder, exist_ok=True)
    progress("Downloading the picture")
    path = full_picture(p, folder)
    with open(os.path.splitext(path)[0] + ".txt", "w", encoding="utf-8") as f:
        f.write(f"Use at {m['at_s']:.2f}-{m['end_s']:.2f} s ({m['words']})\nCredit: {credit(p)}\n")
    remember(data, m, p, "saved", {"path": path})
    return {"path": path, "folder": folder, "credit": credit(p), "needs_credit": p.get("needs_credit", True)}


def credits(a):
    data = load(a.get("run"))
    lines = [d["credit"] for m in data["items"] for d in m.get("done", {}).values() if d.get("needs_credit")]
    return {"credits": list(dict.fromkeys(lines))}


API = {"scan": scan, "place": place, "save": save, "credits": credits}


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
