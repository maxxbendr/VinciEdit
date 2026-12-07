"""Music for a video: Claude works out what kind of music fits (from what is said, the pacing and the look), the tool
searches ccMixter (free Creative Commons music, no account or key needed), and Claude picks several different options.

  python -I tools/music.py api scan '{...}'

scan   {source: "timeline" | "video", path?, note?, commercial: true}   READ ONLY for Resolve: reads the open timeline (or a video
       file), sends Claude the words, the pacing numbers and the colour numbers (never the footage), searches ccMixter and returns
       up to 6 options with why each fits. commercial = only music that may be used in monetised videos (CC BY / CC0).
Every option has its ccMixter page (the user listens and downloads there: ccMixter refuses MP3 requests that don't come from
its own pages, and VinciEdit doesn't fake that) and a credit line (CC BY needs it in the video's description).
Claude cannot listen to music: it chooses by the tracks' tags, tempo, length and description. The user listens before using one.
Runs are kept in ~/.editai/music/runs/<id>.json (EDITAI_MUSIC_DIR for tests).

kind "trending" (the default): popular, copyrighted songs instead. Claude writes the brief, names real songs known as background
music for this kind of video and mood/genre playlist searches; the tool gathers Deezer's live top chart, its editors' "Viral
Hits" / "Trending" lists and the editors' mood/genre lists (Deezer's public API, no key), checks Claude's songs exist there,
and Claude picks up to 8 from that pool. Each has Deezer's 30 s preview, its page and its popularity. These songs are NOT free:
on TikTok/Instagram the user adds them from the app's own sound library; on YouTube expect a copyright claim.

kind "mine": the user's OWN music folder (data/music.json {"folder"}, EDITAI_MUSIC_SETTINGS for tests; none until the user
adds one in the Music tab). Every audio/video file there is measured once (length, rough tempo, loudness, energy per
10 s; cached in ~/.editai/music/library.json by path+size+mtime) and Claude, which knows many songs by name, picks up to 8
with why and where to start. Files are only read, never changed or uploaded; only file NAMES and the numbers go to Claude.
settings {} / set_folder {folder} / show {path} (path must be inside the music folder).
"""
import ast, concurrent.futures as cf, contextlib, http.client, json, os, re, statistics, subprocess, sys, time, urllib.parse, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prog  # noqa: E402
import llm  # noqa: E402,F401  FIRST: takes the API key out of reach of every program this tool starts

ROOT = os.environ.get("EDITAI_MUSIC_DIR") or os.path.join(os.path.expanduser("~"), ".editai", "music")
UA = {"User-Agent": "VinciEdit/0.1 (music search for a video editor)"}
API_URL = "https://ccmixter.org/api/query?"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OPTIONS, PER_SEARCH, MAX_JSON = 6, 15, 8 * 1024 * 1024
http.client._MAXLINE = 1 << 22              # ccMixter repeats the whole answer in an X-JSON header (150-250 KB)

# Tags ccMixter's music actually uses (collected from its top tracks), so Claude searches with real words.
TAGS = ("instrumental chill electronic piano guitar acoustic ambient downtempo upbeat uptempo happy positive uplifting hopeful "
        "contemplative peaceful dreamy atmospheric ethereal dark moody sad epic orchestral cinematic music_for_film music_for_video "
        "background hip_hop trip_hop beats funky funk jazz jazzy nu_jazz soul rock electric_guitar folk ukulele pop dance house "
        "techno trance dubstep dnb electro synthesizer drums bass strings violin cello harp brass trumpet saxophone organ rhodes "
        "marimba xylophone bells lounge reggae classical experimental drone fun romantic female_vocals male_vocals vocals").split()

BRIEF = """You choose background music for a video. You get what is said in it (with times), its length, how fast it is cut,
how fast the person talks, and numbers about its colours. Work out the style, content, message and mood of the video and
describe the music that would fit it best (and what to avoid). Then write 5 different searches for a Creative Commons music
library. Each search has 1-2 tags from this list ONLY: %s
and 1-3 plain words for a text search. Make the searches different enough that the results give real choices (for example
one calm, one more driving), all still fitting the video. Background music under speech is usually instrumental: use the
"instrumental" tag unless vocals clearly fit. If the user wrote a wish, follow it."""
BRIEF_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["summary", "mood", "energy", "bpm_min", "bpm_max", "avoid", "searches"], "properties": {
    "summary": {"type": "string"}, "mood": {"type": "string"}, "energy": {"type": "integer", "minimum": 1, "maximum": 5},
    "bpm_min": {"type": "integer"}, "bpm_max": {"type": "integer"}, "avoid": {"type": "string"},
    "searches": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "object", "additionalProperties": False,
                 "required": ["tags", "words", "idea"], "properties": {
                     "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 2}, "words": {"type": "string"},
                     "idea": {"type": "string"}}}}}}
PICK = """You pick background music for a video from search results. You get the music brief for the video and a numbered
list of tracks with their tags, tempo, length, licence and the artist's description. You cannot hear them: judge by those.
Choose up to %d tracks that fit the video best, as DIFFERENT options (not six of the same kind), best first. For each say in
one or two short sentences why it fits this video and how to use it (e.g. under the whole video, the intro, quietly under
speech). Prefer tracks at least as long as the video; a shorter one can be looped or used for part of it - say so."""
PICK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["picks"], "properties": {"picks": {"type": "array",
               "items": {"type": "object", "additionalProperties": False, "required": ["n", "why"], "properties": {
                   "n": {"type": "integer"}, "why": {"type": "string"}}}}}}

NOISE = {"media", "remix", "trackback", "in_web", "in_video", "in_remix", "in_podcast", "in_game", "in_other", "audio", "mp3", "44k",
         "48k", "22k", "stereo", "mono", "cbr", "vbr", "attribution", "non_commercial", "noncommercial", "sampling_plus", "editorial_pick",
         "original", "sample", "acappella", "zip", "archive", "flac", "ogg", "wav", "secret_mixter", "featured", "ccplus", "preview",
         "tubed_by_you", "alternate", "song_gift", "album", "remix_album", "stems", "midi"}


def progress(msg):
    print("PROGRESS " + msg, file=sys.stderr, flush=True)


# ---------------- what the video is like ----------------
def footage_look(paths_at):
    """Brightness / saturation / warmth (0..1, warmth = red minus blue) from one small frame of each footage clip (up to 4)."""
    import cv2, imageio_ffmpeg, numpy as np
    exe, vals = imageio_ffmpeg.get_ffmpeg_exe(), []
    for p, at in paths_at[:4]:
        png = subprocess.run([exe, "-v", "error", "-ss", f"{at:.2f}", "-i", p, "-frames:v", "1", "-vf", "scale=160:-2", "-f", "image2pipe",
                              "-c:v", "png", "-"], capture_output=True, creationflags=NO_WINDOW).stdout
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
        if img is None:
            continue
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        b, g, r = (img[..., i].mean() / 255 for i in range(3))
        vals.append((hsv[..., 2].mean() / 255, hsv[..., 1].mean() / 255, r - b))
    if not vals:
        return {}
    return {k: round(float(statistics.mean(v[i] for v in vals)), 3) for i, k in enumerate(("brightness", "saturation", "warmth"))}


def from_timeline():
    import broll, vinciedit_cli as cli
    tl = broll.timeline()
    fps = float(tl["fps"])
    dur = (tl["end"] - tl["start"]) / fps
    words = broll.words_in(tl, [[0, tl["end"] - tl["start"]]])
    made = os.path.normcase(os.path.realpath(os.path.join(os.path.expanduser("~"), ".editai", "broll", "out")))
    shots, look_at = [], []
    for t in tl["tracks"]:
        if t["type"] != "video":
            continue
        for c in t["clips"]:
            if c["name"] == "Text+":
                continue
            info = cli.get(f"/clipinfo?id={c['id']}")
            p = info.get("path")
            if not p or os.path.normcase(os.path.realpath(p)).startswith(made + os.sep):
                continue
            shots.append(c["duration"] / fps)
            if os.path.isfile(p):
                look_at.append((p, (float(info.get("src_start") or 0) + c["duration"] / 2) / fps))
    return {"timeline": tl["name"], "duration": dur, "shots": len(shots),
            "avg_shot_s": round(statistics.mean(shots), 2) if shots else None, "look": footage_look(look_at)}, words


def from_video(path):
    import find_pauses as fp, style
    if not re.search(r"\.(mp4|mov|mkv|avi|webm|m4v|mts|mxf)$", str(path), re.I) or not os.path.isfile(path):
        raise SystemExit("that isn't a video file (mp4, mov, mkv, avi, webm…), or it was moved")
    v = style.analyze_video(path)
    dur = v.get("duration_s") or v["analyzed_seconds"]          # (the picture analysis may stop early on long videos)
    words = [(round(a, 2), round(b, 2), t) for a, b, t in fp.spoken_words(path, 0, dur, on=prog.tick) if t]
    return {"video": path, "duration": dur, "shots": len(v["cut_times_s"]) + 1, "avg_shot_s": v["avg_shot_s"],
            "look": {"brightness": v.get("brightness"), "saturation": v.get("saturation"), "warmth": v.get("warmth_r_minus_b")},
            "loudness_db": v.get("loudness_db")}, words


def describe(info, words, note):
    dur = info["duration"]
    wpm = round(len(words) / dur * 60) if dur else 0
    lines, cur = [], []
    for w in words:                                          # a line per phrase (a pause, a sentence end or 14 words)
        if cur and (w[0] - cur[-1][1] > 0.6 or len(cur) >= 14 or cur[-1][2].endswith((".", "?", "!"))):
            lines.append(cur)
            cur = []
        cur.append(w)
    lines += [cur] if cur else []
    said = "\n".join(f"{ln[0][0]:.1f}s {' '.join(t for _, _, t in ln)}" for ln in lines) or "(nothing is said)"
    look = ", ".join(f"{k} {v}" for k, v in (info.get("look") or {}).items() if v is not None) or "unknown"
    return (f"Video length {dur:.1f} s. {info.get('shots') or '?'} shots, average shot {info.get('avg_shot_s') or '?'} s. "
            f"Speech: {wpm} words per minute. Colours (0..1): {look}.\n"
            + (f"The user's wish: {note}\n" if note else "") + f"What is said:\n{said}")


# ---------------- ccMixter ----------------
def get(url):
    if not url.startswith(API_URL):
        raise ValueError("not ccMixter's API")
    import safenet
    return json.loads(safenet.get(url, UA, timeout=60, limit=MAX_JSON))


def licence(name):
    """(short name, may be used in monetised videos, needs credit) or None for licences that forbid putting it in a video."""
    n = (name or "").lower()
    if "noderiv" in n.replace(" ", "") or "no deriv" in n:
        return None                                         # a soundtrack is a derivative: not allowed
    if "public domain" in n or "cc0" in n or "zero" in n:
        return "Public domain (CC0)", True, False
    v = (re.search(r"\(([\d.]+)\)", n) or [None, ""])[1]
    nc, sa = "noncommercial" in n.replace(" ", "") or "non-commercial" in n, "share" in n
    if "sampling" in n:
        return f"Sampling{' Plus' if 'plus' in n else ''}{' NC' if nc else ''}", False, True
    short = "CC BY" + (" NC" if nc else "") + (" SA" if sa else "") + (f" {v}" if v else "")
    return short, not nc, True


def _extra(r):
    ex = r.get("upload_extra") or {}
    if isinstance(ex, str) and len(ex) < 20000:             # a web answer: only short literals are parsed
        with contextlib.suppress(Exception):
            ex = ast.literal_eval(ex)
    return ex if isinstance(ex, dict) else {}


def _files(r):
    fs = r.get("files") or []
    if isinstance(fs, str) and len(fs) < 20000:
        with contextlib.suppress(Exception):
            fs = ast.literal_eval(fs)
    return fs if isinstance(fs, list) else []


def seconds(ps):
    try:
        parts = [float(x) for x in str(ps).split(":")]
    except ValueError:
        return 0.0
    s = 0.0
    for x in parts:
        s = s * 60 + x
    return s


def track(r):
    """A ccMixter upload -> a track with a playable MP3, or None (no MP3, NSFW, a licence that forbids video use)."""
    ex = _extra(r)
    if ex.get("nsfw"):
        return None
    lic = licence(r.get("license_name"))
    mp3 = next((f for f in _files(r) if (f.get("file_format_info") or {}).get("default-ext") == "mp3"), None)
    page = str(r.get("file_page_url") or "")
    if not lic or not mp3 or not re.fullmatch(r"https://ccmixter\.org/files/[\w.-]+/\d+", page):
        return None
    tags = [t for t in str(r.get("upload_tags", "")).split(",") if t and t.lower() not in NOISE and not re.search(r"\d", t)]
    bpm = ex.get("bpm") or (re.search(r"bpm_(\d+)", str(r.get("upload_tags", ""))) or [None, None])[1]
    desc = re.sub(r"\s+", " ", str(r.get("upload_description_plain") or "")).strip()
    return {"id": str(r["upload_id"]), "title": str(r.get("upload_name") or "untitled")[:100],
            "artist": str(r.get("user_real_name") or r.get("user_name") or "unknown")[:80], "page": page,
            "licence": lic[0], "licence_url": r.get("license_url", ""), "commercial": lic[1], "needs_credit": lic[2],
            "featuring": str(ex.get("featuring") or "")[:80], "bpm": int(bpm) if str(bpm or "").isdigit() else None,
            "length_s": round(seconds((mp3.get("file_format_info") or {}).get("ps")), 1), "tags": tags[:14], "desc": desc[:220],
            "vocals": any("vocal" in t or t in ("rap", "singing") for t in tags),
            "instrumental": "instrumental" in tags}


def search(s, commercial):
    base = {"f": "json", "limit": PER_SEARCH, "sort": "rank"}
    if commercial:
        base["lic"] = "by"                                   # ccMixter: attribution-only (commercial use allowed)
    tags = [t for t in (s.get("tags") or []) if t in TAGS][:2]
    out = []
    for q in ([{**base, "tags": ",".join(tags)}] if tags else []) + ([{**base, "search": s["words"], "search_type": "all"}] if s.get("words") else []):
        with contextlib.suppress(Exception):
            out += [t for t in (track(r) for r in get(API_URL + urllib.parse.urlencode(q))) if t and (t["commercial"] or not commercial)]
    return out


def credit(t):
    feat = f" (feat. {t['featuring']})" if t.get("featuring") else ""
    return f"\"{t['title']}\" by {t['artist']}{feat} ({t['page']}) is licensed under {t['licence']} ({t['licence_url']})."


# ---------------- trending songs (Deezer) ----------------
DZ = "https://api.deezer.com/"
TREND_OPTIONS = 8
TREND_BRIEF = """You choose music for a video. You get what is said in it (with times), its length, how fast it is cut, how fast
the person talks, and numbers about its colours. Work out the style, content, message and mood of the video and describe the
music that would fit it best (and what to avoid). Then:
1. Write 3-5 short searches for music-streaming editors' playlists by mood, genre or activity that would hold fitting songs
   (like "chill lofi", "cinematic", "feel good", "acoustic", "workout", "study beats", "summer hits", "indie", "phonk").
2. Name up to 12 REAL songs (artist + title) that are popular or went viral as music for this kind of video - songs people
   really use in TikTok, Reels, Shorts or YouTube videos of this style and mood - different from each other. Only songs you
   are sure exist. If the user wrote a wish, follow it."""
TREND_BRIEF_SCHEMA = {"type": "object", "additionalProperties": False,
                      "required": ["summary", "mood", "energy", "bpm_min", "bpm_max", "avoid", "playlists", "songs"], "properties": {
    "summary": {"type": "string"}, "mood": {"type": "string"}, "energy": {"type": "integer", "minimum": 1, "maximum": 5},
    "bpm_min": {"type": "integer"}, "bpm_max": {"type": "integer"}, "avoid": {"type": "string"},
    "playlists": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "songs": {"type": "array", "maxItems": 12, "items": {"type": "object", "additionalProperties": False,
              "required": ["artist", "title"], "properties": {"artist": {"type": "string"}, "title": {"type": "string"}}}}}}
TREND_PICK = """You pick music for a video. You get the music brief for the video and a numbered list of real songs: title,
artist, length, popularity on Deezer (0-1,000,000), explicit lyrics, and where each was found: Deezer's live top chart, its
editors' viral / trending lists, its editors' mood or genre lists, or "known for this kind of video". You know many of these
songs: use what you know about how they sound and how they are used in videos. Choose up to %d that fit the video's style,
mood, message and content AND are popular now - prefer songs on the chart or viral/trending lists when they fit, but never a
song that doesn't fit just because it is trending. Give DIFFERENT options, best first. For each say in one or two short
sentences why it fits this video and how to use it (which part, e.g. the intro or the instrumental bit, and whether its
lyrics would clash with the speech). The song's language should suit the video's language and audience region. Avoid explicit
songs unless they clearly fit."""

PREVIEW_RE = re.compile(r"https://cdn[\w-]*preview[\w-]*\.dzcdn\.net/[\w/.\-?=&~%*,]+")
COVER_RE = re.compile(r"https://[\w-]*images\.dzcdn\.net/[\w/.\-]+")


def dz_get(path):
    import safenet
    d = json.loads(safenet.get(DZ + path, UA, timeout=30, limit=MAX_JSON))
    if isinstance(d, dict) and d.get("error"):
        raise ValueError(str(d["error"])[:200])
    return d


def dz_track(t, src):
    """A Deezer track -> a song with a playable 30 s preview, or None."""
    try:
        tid = int(t["id"])
    except (KeyError, TypeError, ValueError):
        return None
    prev = str(t.get("preview") or "")
    if tid <= 0 or not t.get("readable", True) or not PREVIEW_RE.fullmatch(prev):
        return None
    cover = str((t.get("album") or {}).get("cover_medium") or "")
    return {"id": str(tid), "title": str(t.get("title") or "")[:120], "artist": str((t.get("artist") or {}).get("name") or "")[:100],
            "link": f"https://www.deezer.com/track/{tid}", "preview": prev, "cover": cover if COVER_RE.fullmatch(cover) else "",
            "length_s": int(t.get("duration") or 0), "rank": int(t.get("rank") or 0), "explicit": bool(t.get("explicit_lyrics")),
            "sources": [src]}


REGIONS = ("Worldwide", "USA", "UK", "Canada", "Australia", "Germany", "Austria", "Switzerland", "France", "Spain", "Italy",
           "Netherlands", "Belgium", "Sweden", "Poland", "Brazil", "Mexico")
POOL_MAX = 260


def editors_lists(query, n, owner="deezer"):
    """Deezer's own editors' playlists for a search (users like '... Deezer ... Editor', 'Deezer Charts', 'Deezer Trending')."""
    got = dz_get("search/playlist?" + urllib.parse.urlencode({"q": query, "limit": 50})).get("data", [])
    return [p for p in got if owner in str((p.get("user") or {}).get("name", "")).lower() and p.get("nb_tracks")][:n]


def named_list(title, owner):
    """The one current list with exactly this title by this Deezer account (e.g. 'Top Germany' by Deezer Charts)."""
    return [p for p in editors_lists(title, 10, owner) if str(p.get("title", "")).strip().casefold() == title.casefold()][:1]


def playlist_tracks(p, limit=60):
    return [x for x in (dz_track(t, str(p.get("title", "")).strip()[:60]) for t in
                        dz_get(f"playlist/{int(p['id'])}/tracks?limit={limit}").get("data", [])) if x]


def find_song(song):
    """Claude's named song -> the Deezer track (artist must match), or None."""
    artist, title = str(song.get("artist", "")).strip(), str(song.get("title", "")).strip()
    if not artist or not title:
        return None
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.casefold())
    for t in dz_get("search?" + urllib.parse.urlencode({"q": f'artist:"{artist}" track:"{title}"', "limit": 5})).get("data", []):
        a = norm((t.get("artist") or {}).get("name", ""))
        if a and (a in norm(artist) or norm(artist) in a) and norm(title)[:12] in norm(t.get("title", "")):
            return dz_track(t, "known for this kind of video")
    return None


def region_viral(region):
    """Editors' TikTok / viral lists for this country (e.g. 'TikTok Hits Germany'); none for Worldwide."""
    if region == "Worldwide":
        return []
    return [p for p in editors_lists(f"tiktok hits {region}", 20) + editors_lists(f"viral hits {region}", 20)
            if region.casefold() in str(p.get("title", "")).casefold() and re.search(r"tiktok|viral", str(p.get("title", "")), re.I)][:2]


def song_pool(brief, region):
    """Songs from: Claude's named songs, Deezer's Top + Trending + TikTok/viral lists for the region, and editors' mood lists.
    Taken in turns from every source so no one source crowds out the others (at most POOL_MAX)."""
    jobs = [lambda song=song: [x for x in [find_song(song)] if x] for song in (brief.get("songs") or [])[:12]]
    jobs += [lambda: [t for p in named_list(f"Top {region}", "deezer charts") for t in playlist_tracks(p, 80)],
             lambda: [t for p in named_list(f"Trending {region}", "deezer trending") for t in playlist_tracks(p)],
             lambda: [t for p in region_viral(region) for t in playlist_tracks(p)]]
    if region == "Worldwide":
        jobs.append(lambda: [x for x in (dz_track(t, "Deezer top chart") for t in dz_get("chart/0/tracks?limit=100").get("data", [])) if x])
    jobs += [lambda q=q: [t for p in editors_lists(q, 1) for t in playlist_tracks(p, 40)] for q in (brief.get("playlists") or [])[:5]]
    groups = []
    with cf.ThreadPoolExecutor(6) as ex:
        futs = [ex.submit(f) for f in jobs]
        for n, fut in enumerate(futs):
            prog.tick(n / len(futs))
            try:
                groups.append(fut.result())
            except Exception:
                groups.append([])
    pool, by_id, by_name = [], {}, {}
    for i in range(max((len(g) for g in groups), default=0)):
        for g in groups:
            if i >= len(g):
                continue
            t = g[i]
            key = (re.sub(r"\s*[(\[].*$", "", t["title"]).casefold().strip(), t["artist"].casefold())
            old = by_id.get(t["id"]) or by_name.get(key)
            if old:
                old["sources"] += [s for s in t["sources"] if s not in old["sources"]]
            elif len(pool) < POOL_MAX:
                by_id[t["id"]] = by_name[key] = t
                pool.append(t)
    return pool


def is_trending(t):
    return any(s == "Deezer top chart" or re.match(r"(top|trending) ", s, re.I) or re.search(r"tiktok|viral", s, re.I) for s in t["sources"])


def trending(info, words, note, region, st):
    import pictures
    st.next("The AI is working out what music fits")
    brief = pictures.claude(TREND_BRIEF, [{"type": "text", "text": describe(info, words, note)}], TREND_BRIEF_SCHEMA)
    st.next("Looking at what is trending", 1)
    pool = song_pool(brief, region)
    if not pool:
        raise SystemExit("could not reach Deezer to look up songs; check the internet connection")
    st.next("The AI is choosing", 1)
    listing = "\n".join(f"{n}. \"{t['title']}\" by {t['artist']} | {t['length_s']} s | popularity {t['rank']}"
                        f"{' | explicit' if t['explicit'] else ''} | found in: {'; '.join(t['sources'][:4])}" for n, t in enumerate(pool))
    ask = (f"Video: {info['duration']:.0f} s long.\nBrief: {brief['summary']} Mood: {brief['mood']}. Energy {brief['energy']}/5. "
           f"Tempo {brief['bpm_min']}-{brief['bpm_max']} bpm. Avoid: {brief['avoid']}.\nAudience region: {region}.\n"
           + (f"The user's wish: {note}\n" if note else "") + f"Songs:\n{listing}")
    try:
        picks = pictures.claude(TREND_PICK % TREND_OPTIONS, [{"type": "text", "text": ask}], PICK_SCHEMA).get("picks", [])
    except SystemExit as e:
        if str(e).startswith("SETUP"):
            raise
        picks = []
    options, used = [], set()
    for p in picks:
        n = p.get("n")
        if isinstance(n, int) and 0 <= n < len(pool) and n not in used and len(options) < TREND_OPTIONS:
            used.add(n)
            options.append({**pool[n], "why": str(p.get("why", ""))[:400], "trending": is_trending(pool[n])})
    if not options:
        options = [{**t, "why": "Not checked by the AI (most popular first).", "trending": is_trending(t)}
                   for t in sorted(pool, key=lambda t: (not is_trending(t), -t["rank"]))[:TREND_OPTIONS]]
    return brief, options, len(pool)


# ---------------- the user's own music folder ----------------
SETTINGS = os.environ.get("EDITAI_MUSIC_SETTINGS") or os.path.join(HERE, "..", "data", "music.json")
SONG_EXT = re.compile(r"\.(mp3|wav|m4a|aac|flac|ogg|opus|wma|aif|aiff|mp4|mov|m4v|mkv|webm|avi)$", re.I)
MINE_OPTIONS, MINE_MAX = 8, 400
MOOD = """You sort a video into the user's OWN music folders. You get what is said in the video (with times), its length, how
fast it is cut, how fast the person talks and numbers about its colours, then the user's music folders: each with how many
songs it holds and some of their names. The user named the folders (by mood, or by the kind of video they are for).
Work out the style, content, message and mood of the video, and what music would fit it (and what to avoid). If the mood
CHANGES during the video (e.g. calm start, tense middle, happy end), list each part with its times; otherwise one part for
the whole video. Then choose the folders to look in: the ones whose songs fit the mood(s) and this kind of video. Choose
SEVERAL when you are not sure or when the mood changes (a folder for each part); never more than needed. A folder includes its
subfolders, so choose the most fitting level. If the user wrote a wish, follow it."""
MOOD_SCHEMA = {"type": "object", "additionalProperties": False,
               "required": ["summary", "mood", "energy", "bpm_min", "bpm_max", "avoid", "parts", "folders"], "properties": {
    "summary": {"type": "string"}, "mood": {"type": "string"}, "energy": {"type": "integer", "minimum": 1, "maximum": 5},
    "bpm_min": {"type": "integer"}, "bpm_max": {"type": "integer"}, "avoid": {"type": "string"},
    "parts": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "object", "additionalProperties": False,
              "required": ["from_s", "to_s", "mood"], "properties": {"from_s": {"type": "number"}, "to_s": {"type": "number"},
                                                                    "mood": {"type": "string"}}}},
    "folders": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "object", "additionalProperties": False,
                "required": ["path", "why"], "properties": {"path": {"type": "string"}, "why": {"type": "string"}}}}}}
MINE = """You pick music for a video from the user's OWN music folders. You get the music brief for the video (its mood, and
the parts where the mood changes), then a numbered list of songs: from the folders chosen for this video and the songs that
are in no folder. Each has its folder, file name (usually the song title, sometimes the artist and the version, like slowed,
reverb, sped up, instrumental, remix), length, a rough tempo estimate, loudness and the energy every 10 seconds (0 quiet - 9
loudest part of that song). Choose up to %d DIFFERENT songs that fit best, best first. You know many of these songs: use what
you know about how they sound, their mood and their lyrics; the numbers help with which part to use. If the video has
several parts with different moods, give each part fitting songs and say which part (from_s / to_s in the VIDEO); a song for
the whole video has from_s 0 and to_s = the video length. For each also give: why it fits (one or two short sentences),
start_s = the second in the SONG where the part to use starts (e.g. where it builds or drops, or 0), and whether its vocals
would clash with the speech (under talking prefer instrumental or quiet versions). Never pick a song whose lyrics or mood
work against the video's message. If the user wrote a wish, follow it."""
MINE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["picks"], "properties": {
    "picks": {"type": "array", "items": {"type": "object", "additionalProperties": False,
              "required": ["n", "why", "start_s", "from_s", "to_s"], "properties": {
                  "n": {"type": "integer"}, "why": {"type": "string"}, "start_s": {"type": "number"},
                  "from_s": {"type": "number"}, "to_s": {"type": "number"}}}}}}


def settings(a=None):
    """The saved music folder ("" until the user adds one), whether it is there, its songs and how many subfolders hold songs."""
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            folder = str(json.load(f).get("folder") or "")
    except (OSError, ValueError):
        folder = ""
    ok = bool(folder) and os.path.isdir(folder)
    files = song_files(folder) if ok else []
    subs = {os.path.relpath(os.path.dirname(p), folder) for p in files} - {"."}
    return {"folder": folder, "exists": ok, "songs": len(files), "folders": len(subs),
            "loose": sum(1 for p in files if os.path.dirname(p) == os.path.normpath(folder))}


def set_folder(a):
    if not str(a.get("folder") or "").strip():
        raise SystemExit("no folder given")
    folder = os.path.abspath(str(a["folder"]))
    if not os.path.isdir(folder):
        raise SystemExit("that folder doesn't exist")
    os.makedirs(os.path.dirname(os.path.abspath(SETTINGS)), exist_ok=True)
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump({"folder": folder}, f, indent=1)
    return settings()


def song_files(folder):
    out = []
    for dirpath, _, files in os.walk(folder):
        out += [os.path.join(dirpath, f) for f in files if SONG_EXT.search(f) and not f.startswith((".", "~$"))]
        if len(out) >= MINE_MAX:
            break
    return sorted(out, key=str.casefold)[:MINE_MAX]


def song_features(path):
    """Length, rough tempo, loudness and energy per 10 s of one song file (audio only is decoded; the file isn't changed)."""
    import imageio_ffmpeg, numpy as np
    sr = 11025
    x = np.frombuffer(subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-t", "900", "-i", path, "-vn", "-ac", "1",
                                      "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW).stdout, dtype=np.float32)
    if x.size < sr:
        return {"length_s": 0}
    hop = int(sr * 0.01)
    m = x[: len(x) // hop * hop].reshape(-1, hop)
    rms = np.sqrt((m ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    loud = np.log(rms + 1e-6)
    env = np.maximum(np.diff(loud, prepend=loud[0]), 0)
    e = (env - env.mean())[:60 * 100]                     # the first minute is enough for a tempo guess
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, 2 * len(e))) ** 2)[: len(e)]
    lags = np.arange(int(100 * 60 / 180), int(100 * 60 / 60) + 1)
    bpm = None
    if len(ac) > lags[-1] and ac[0] > 0:
        lag = int(lags[np.argmax(ac[lags])])
        if lags[0] < lag < lags[-1]:
            bpm = 6000 / lag
            while bpm < 70:
                bpm *= 2
            while bpm > 160:
                bpm /= 2
    per = 1000                                           # 10 s chunks
    chunks = [float(rms[i:i + per].mean()) for i in range(0, len(rms), per)]
    top = max(chunks) or 1
    voiced = db[db > -70]
    return {"length_s": round(len(x) / sr, 1), "bpm": round(bpm) if bpm else None,
            "loudness_db": round(float(voiced.mean()), 1) if voiced.size else None,
            "energy": "".join(str(min(9, int(c / top * 9.99))) for c in chunks)}


def library(folder):
    """Every song in the folder with its numbers (measured once per file version; cached)."""
    cache_file = os.path.join(ROOT, "library.json")
    try:
        with open(cache_file, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    files = song_files(folder)
    todo, songs = [], []
    for p in files:
        st_ = os.stat(p)
        key = f"{os.path.normcase(p)}|{st_.st_size}|{int(st_.st_mtime)}"
        (songs.append({**cache[key], "path": p}) if key in cache else todo.append((key, p)))
    if todo:
        progress(f"Listening to {len(todo)} new song{'s' if len(todo) != 1 else ''} in your folder (only once)")
        with cf.ThreadPoolExecutor(4) as ex:
            for n, ((key, p), feat) in enumerate(zip(todo, ex.map(lambda kp: _safe_features(kp[1]), todo))):
                prog.tick(n / len(todo))
                cache[key] = feat
                songs.append({**feat, "path": p})
        os.makedirs(ROOT, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    songs.sort(key=lambda t: t["path"].casefold())
    return [t for t in songs if t.get("length_s")]


def _safe_features(p):
    try:
        return song_features(p)
    except Exception:
        return {"length_s": 0}


def folder_of(t, root):
    d = os.path.relpath(os.path.dirname(t["path"]), root)
    return "" if d == "." else d.replace(os.sep, "/")


def folder_list(songs, root):
    """Every subfolder (also ones holding only subfolders) -> songs in it and below, for Claude to choose from."""
    tree = {}
    for t in songs:
        f = folder_of(t, root)
        while f:
            tree.setdefault(f, []).append(t)
            f = f.rpartition("/")[0]
    return dict(sorted(tree.items(), key=lambda kv: kv[0].casefold()))


def mine(info, words, note, st):
    import pictures
    folder = settings()["folder"]
    if not folder:
        raise SystemExit("add your music folder first")
    if not os.path.isdir(folder):
        raise SystemExit(f"the music folder isn't there any more: {folder}")
    st.next("Listening to your music folder", 1)
    songs = library(folder)
    if not songs:
        raise SystemExit("no songs found in your music folder (mp3, wav, m4a, flac, mp4, mov…)")
    tree = folder_list(songs, folder)
    loose = [t for t in songs if not folder_of(t, folder)]
    st.next("The AI is working out the mood and your folders to look in", 1)
    shown = "\n".join(f"- {f} ({len(ts)} song{'s' if len(ts) != 1 else ''}): "
                       + ", ".join(os.path.splitext(os.path.basename(t["path"]))[0] for t in ts[:8]) + (", …" if len(ts) > 8 else "")
                       for f, ts in tree.items()) or "(no folders)"
    brief = pictures.claude(MOOD, [{"type": "text", "text": describe(info, words, note)
                                    + f"\n\nThe music folders:\n{shown}\n({len(loose)} more songs are in no folder; they are always considered.)"}],
                            MOOD_SCHEMA)
    by_name = {f.casefold(): f for f in tree}
    chosen = []
    for c in brief.get("folders") or []:
        f = by_name.get(str(c.get("path", "")).strip().strip("/\\").replace("\\", "/").casefold())
        if f and f not in [x["path"] for x in chosen]:
            chosen.append({"path": f, "why": str(c.get("why", ""))[:300], "songs": len(tree[f])})
    if tree and not chosen:                                   # Claude named no real folder: look everywhere, said so
        chosen = [{"path": f, "why": "The AI's folder choice didn't match your folders, so all were searched.", "songs": len(ts)}
                  for f, ts in tree.items() if "/" not in f]
    cands, seen = [], set()
    for t in [t for c in chosen for t in tree[c["path"]]] + loose:
        if t["path"] not in seen:
            seen.add(t["path"])
            cands.append(t)
    dur = info["duration"]
    parts = [{"from_s": round(max(0.0, float(p.get("from_s", 0))), 1), "to_s": round(min(dur, float(p.get("to_s", dur))), 1),
              "mood": str(p.get("mood", ""))[:80]} for p in (brief.get("parts") or []) if isinstance(p, dict)] or \
        [{"from_s": 0.0, "to_s": round(dur, 1), "mood": str(brief.get("mood", ""))}]
    st.next("The AI is choosing from those songs", 1)
    listing = "\n".join(f"{n}. [{folder_of(t, folder) or 'no folder'}] {os.path.splitext(os.path.basename(t['path']))[0]} | "
                        f"{t['length_s']:.0f} s | tempo ~{t.get('bpm') or '?'} bpm | loudness {t.get('loudness_db')} dB | "
                        f"energy per 10 s: {t.get('energy')}" for n, t in enumerate(cands))
    ask = (f"Video: {dur:.0f} s long.\nBrief: {brief.get('summary')} Mood: {brief.get('mood')}. Energy {brief.get('energy')}/5. "
           f"Tempo {brief.get('bpm_min')}-{brief.get('bpm_max')} bpm. Avoid: {brief.get('avoid')}.\nParts of the video: "
           + "; ".join(f"{p['from_s']:.0f}-{p['to_s']:.0f} s {p['mood']}" for p in parts) + "\n"
           + (f"The user's wish: {note}\n" if note else "") + f"\nThe songs:\n{listing}")
    picks = pictures.claude(MINE % MINE_OPTIONS, [{"type": "text", "text": ask}], MINE_SCHEMA).get("picks", [])
    options, used = [], set()
    num = lambda v, d: float(v) if isinstance(v, (int, float)) else d
    for p in picks:
        n = p.get("n")
        if isinstance(n, int) and 0 <= n < len(cands) and n not in used and len(options) < MINE_OPTIONS:
            used.add(n)
            t = cands[n]
            a = min(max(0.0, num(p.get("from_s"), 0.0)), dur)
            b = min(max(a, num(p.get("to_s"), dur)), dur)
            options.append({"id": str(n), "title": os.path.splitext(os.path.basename(t["path"]))[0], "path": t["path"],
                            "folder": folder_of(t, folder), "length_s": t["length_s"], "bpm": t.get("bpm"), "energy": t.get("energy"),
                            "start_s": round(min(max(0.0, num(p.get("start_s"), 0.0)), max(0.0, t["length_s"] - 5)), 1),
                            "part": None if (a <= 0.5 and b >= dur - 0.5) else {"from_s": round(a, 1), "to_s": round(b, 1)},
                            "why": str(p.get("why", ""))[:400]})
    if not options:
        raise SystemExit("The AI didn't pick any songs from your folders; try again or write a wish")
    return brief, options, {"songs": len(songs), "considered": len(cands), "loose": len(loose), "folders": chosen, "parts": parts}, folder


def show(a):
    """Show a song in Explorer - only a file inside the music folder."""
    folder = os.path.normcase(os.path.realpath(settings()["folder"]))
    p = os.path.realpath(str(a.get("path") or ""))
    if not os.path.isfile(p) or not os.path.normcase(p).startswith(folder + os.sep):
        raise SystemExit("not a song in your music folder")
    return {"path": p}


# ---------------- the commands ----------------


def scan(a):
    import pictures
    note = str(a.get("note") or "").strip()[:300]
    commercial = a.get("commercial", True) is not False
    kind = a.get("kind") if a.get("kind") in ("free", "mine") else "trending"
    st = prog.Steps(("music.listen", 1), ("music.brief", 1), ("music.search", 1), ("music.pick", 1))
    st.next("Listening to the video")
    info, words = from_video(a.get("path")) if a.get("source") == "video" else from_timeline()
    if info["duration"] <= 0:
        raise SystemExit("the timeline is empty")
    if kind == "mine":
        brief, options, looked, folder = mine(info, words, note, st)
        st.end()
        return save({"kind": kind, "source": "video" if info.get("video") else "timeline", "timeline": info.get("timeline"),
                     "video": info.get("video"), "duration": round(info["duration"], 2), "note": note, "folder": folder,
                     "songs": looked["songs"], "looked": looked, "created": time.time(),
                     "brief": {k: brief.get(k) for k in ("summary", "mood", "energy", "bpm_min", "bpm_max", "avoid")}, "options": options})
    if kind == "trending":
        region = a.get("region") if a.get("region") in REGIONS else "Worldwide"
        brief, options, pooled = trending(info, words, note, region, st)
        st.end()
        return save({"kind": kind, "source": "video" if info.get("video") else "timeline", "timeline": info.get("timeline"),
                     "video": info.get("video"), "duration": round(info["duration"], 2), "note": note, "region": region,
                     "created": time.time(), "brief": {k: brief.get(k) for k in ("summary", "mood", "energy", "bpm_min", "bpm_max", "avoid")},
                     "searched": {"playlists": brief.get("playlists", []), "songs": brief.get("songs", []), "pool": pooled},
                     "options": options})
    st.next("The AI is working out what music fits")
    brief = pictures.claude(BRIEF % ", ".join(TAGS), [{"type": "text", "text": describe(info, words, note)}], BRIEF_SCHEMA)
    st.next("Searching for music", len(brief.get("searches", [])))
    found, seen = [], set()
    with cf.ThreadPoolExecutor(4) as ex:
        for n, got in enumerate(ex.map(lambda s: search(s, commercial), brief.get("searches", [])[:6])):
            prog.tick(n / max(1, len(brief["searches"])))
            for t in got:
                key = (t["title"].lower(), t["artist"].lower())
                if t["id"] not in seen and key not in seen:
                    seen |= {t["id"], key}
                    found.append(t)
    if not found:
        raise SystemExit("no music found for this video" + (" that may be used in monetised videos; try allowing non-commercial music" if commercial else ""))
    found = found[:60]
    st.next("The AI is choosing", 1)
    listing = "\n".join(f"{n}. \"{t['title']}\" by {t['artist']} | tags: {', '.join(t['tags'])} | tempo: {t['bpm'] or '?'} bpm | "
                        f"length {t['length_s']:.0f} s | {t['licence']} | {t['desc'][:160]}" for n, t in enumerate(found))
    ask = (f"Video: {info['duration']:.0f} s long.\nBrief: {brief['summary']} Mood: {brief['mood']}. Energy {brief['energy']}/5. "
           f"Tempo {brief['bpm_min']}-{brief['bpm_max']} bpm. Avoid: {brief['avoid']}.\n" + (f"The user's wish: {note}\n" if note else "")
           + f"Tracks:\n{listing}")
    try:
        picks = pictures.claude(PICK % OPTIONS, [{"type": "text", "text": ask}], PICK_SCHEMA).get("picks", [])
    except SystemExit as e:
        if str(e).startswith("SETUP"):
            raise
        picks = []
    options, used = [], set()
    for p in picks:
        n = p.get("n")
        if isinstance(n, int) and 0 <= n < len(found) and n not in used and len(options) < OPTIONS:
            used.add(n)
            options.append({**found[n], "why": str(p.get("why", ""))[:400], "credit": credit(found[n])})
    if not options:                                          # Claude's choice failed: the search order, said so
        options = [{**t, "why": "Not checked by the AI (search order).", "credit": credit(t)} for t in found[:OPTIONS]]
    st.end()
    return save({"kind": kind, "source": "video" if info.get("video") else "timeline", "timeline": info.get("timeline"), "video": info.get("video"),
            "duration": round(info["duration"], 2), "commercial": commercial, "note": note, "created": time.time(),
            "brief": {k: brief.get(k) for k in ("summary", "mood", "energy", "bpm_min", "bpm_max", "avoid")},
            "searches": [s.get("idea", "") for s in brief.get("searches", [])], "options": options})


def save(data):
    run = data["run"] = uuid.uuid4().hex[:12]
    os.makedirs(os.path.join(ROOT, "runs"), exist_ok=True)
    with open(os.path.join(ROOT, "runs", run + ".json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


API = {"scan": scan, "regions": lambda a: list(REGIONS), "settings": settings, "set_folder": set_folder, "show": show}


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
