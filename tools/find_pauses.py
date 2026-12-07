"""Find silent stretches on the timeline's main audio track and mark them. Only ever adds markers.

  python tools/find_pauses.py api find '{}'    report only
  python tools/find_pauses.py api mark '{}'    add a yellow marker at the start of each pause (checkpoint first)
It listens to the SOURCE media of audio track 1 (music/effects on other tracks are ignored). Clip volume and effects
set in Resolve can't be read, so "quiet" is judged relative to the track's own loud parts.
"""
import contextlib, json, os, subprocess, sys

import imageio_ffmpeg
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import apply_style as ap  # noqa: E402  (progress, pause-aware step)
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402

SR, HOP_S = 8000, 0.02
MODEL = "small"          # speech-to-text model (downloaded once into %LOCALAPPDATA%\EditAI\models, runs on this PC)
MIN_WORD_PROB = 0.35     # words Whisper is unsure about (often breath/noise) don't count as speech
WORD_PAD_S = 0.05
TAIL_DB = 18.0           # a word keeps going while it is within this much of the loudest speech
LANGUAGE = "en"           # forced: auto-detect guessed Danish/Norwegian on short clips
_model = None
def src_s(info, fps):
    """Where a clip starts in its media file, in seconds. src_start counts the MEDIA's frames (29.97 fps footage on a
    24 fps timeline), so dividing by the timeline's fps is wrong; older bridges don't send src_start_s."""
    if info.get("src_start_s") is not None:
        return float(info["src_start_s"])
    try:
        m = float(info.get("fps") or 0)
    except (TypeError, ValueError):
        m = 0
    return float(info.get("src_start") or 0) / (m if m > 0 else fps)


LAST = {}                 # audio + sentence text of the last transcription (for WhisperX alignment)
MIN_PAUSE_S = 0.4
DROP_DB = 25.0          # this far below the track's loud parts counts as a pause


def levels(path, start_s, dur_s):
    """dB per 20 ms hop for one stretch of a media file."""
    p = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-ss", f"{start_s:.4f}", "-t", f"{dur_s:.4f}",
                        "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True)
    if p.returncode != 0:
        raise SystemExit(f"couldn't read audio from {os.path.basename(path)}")
    x = np.frombuffer(p.stdout, dtype=np.float32)
    hop = int(SR * HOP_S)
    m = x[: len(x) // hop * hop].reshape(-1, hop)
    return 20 * np.log10(np.sqrt((m ** 2).mean(axis=1)) + 1e-6)


def speech_words(path, start_s, dur_s):
    """[(start, end)] seconds of each spoken word, relative to start_s. Breathing and noise produce no words."""
    return [(a, b) for a, b, _ in spoken_words(path, start_s, dur_s)]


def spoken_words(path, start_s, dur_s, on=lambda f: None):
    """[(start, end, text)] for each spoken word, seconds relative to start_s. on(0..1) reports progress.
    Each stretch of speech is transcribed ON ITS OWN with fixed settings: in raw footage the same line is said many times,
    which Whisper otherwise takes for a glitch and answers with random retries that lose or invent words."""
    global _model
    from faster_whisper import WhisperModel
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    if _model is None:
        _model = WhisperModel(MODEL, device="cpu", compute_type="int8",
                              download_root=os.path.join(os.environ.get("LOCALAPPDATA", HERE), "EditAI", "models"))
    p = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-ss", f"{start_s:.4f}", "-t", f"{dur_s:.4f}",
                        "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True)
    if p.returncode != 0:
        raise SystemExit(f"couldn't read audio from {os.path.basename(path)}")
    x = np.frombuffer(p.stdout, dtype=np.float32)
    parts = get_speech_timestamps(x, VadOptions(min_silence_duration_ms=400, speech_pad_ms=100))
    LAST["audio"], LAST["segments"], out = x, [], []
    for n, v in enumerate(parts):
        on(n / len(parts))
        t = v["start"] / 16000
        segs, _ = _model.transcribe(x[v["start"]:v["end"]], word_timestamps=True, vad_filter=False, temperature=0, language=LANGUAGE,
                                    condition_on_previous_text=False, compression_ratio_threshold=None)
        for sg in segs:
            words = [(t + float(w.start), t + float(w.end), w.word.strip()) for w in (sg.words or []) if w.probability >= MIN_WORD_PROB]
            if words:
                LAST["segments"].append({"start": t + sg.start, "end": min(t + sg.end, v["end"] / 16000), "text": sg.text})
                out += words
    return out


def finish_words(mask, db):
    """A word's detected end can come early: keep going while the voice is still loud (up to half a second)."""
    if not mask.any():
        return mask
    loud, m, i = np.percentile(db[~np.isnan(db)], 98) - TAIL_DB, mask.copy(), 1
    while i < len(m):
        if m[i - 1] and not m[i]:
            end, soft = i, 0
            for k in range(i, min(i + int(0.5 / HOP_S), len(m))):
                soft = 0 if db[k] > loud else soft + 1
                if soft >= 3 or mask[k]:
                    break
                if not soft:
                    end = k + 1
            m[i:end] = True
            i = end
        i += 1
    return m


def speech_mask(words, n, offset_s=0.0):
    """Boolean per hop: True where a spoken word is."""
    m = np.zeros(n, dtype=bool)
    for a, b in words:
        i, j = int((offset_s + a - WORD_PAD_S) / HOP_S), int((offset_s + b + WORD_PAD_S) / HOP_S) + 1
        m[max(i, 0):max(j, 0)] = True
    return m


def pauses(db, min_s=MIN_PAUSE_S, hop_s=HOP_S, below=None):
    """[(start_seconds, length_seconds)] for quiet runs. NaN marks "no clip here", which counts as quiet."""
    heard = db[~np.isnan(db)]
    if not heard.size:
        return []
    quiet = np.isnan(db) | (db < (np.percentile(heard, 95) - DROP_DB if below is None else below))
    out, begin = [], None
    for i, q in enumerate(list(quiet) + [False]):
        if q and begin is None:
            begin = i
        elif not q and begin is not None:
            if (i - begin) * hop_s >= min_s - 1e-9:
                out.append((round(begin * hop_s, 2), round((i - begin) * hop_s, 2)))
            begin = None
    return out


def find(use_speech=True):
    tl = cli.get("/timeline")
    if "tracks" not in tl:
        raise SystemExit("no active timeline")
    fps, start = float(tl["fps"]), tl["start"]
    clips = next((t["clips"] for t in tl["tracks"] if t["type"] == "audio" and t["index"] == 1), [])
    if not clips:
        raise SystemExit("audio track 1 is empty; there's nothing to listen to")
    total = max(c["end"] for c in clips) - start
    db = np.full(int(total / fps / HOP_S) + 1, np.nan)
    unreadable = 0
    spoken = np.zeros(len(db), dtype=bool)
    used_speech, n_words = use_speech, 0
    st, heard, length_f = prog.Steps(("listen", total / fps)), 0, sum(c["duration"] for c in clips)
    st.next("Transcribing" if use_speech else "Listening")
    for n, c in enumerate(clips, 1):
        share = lambda f, a=heard, d=c["duration"]: prog.tick((a + f * d) / length_f)
        share(0)
        heard += c["duration"]
        info = cli.get(f"/clipinfo?id={c['id']}")
        at, length = int((c["start"] - start) / fps / HOP_S), int(c["duration"] / fps / HOP_S)
        if not info.get("path"):
            unreadable += 1
            db[at:at + length] = 0.0                       # unknown sound: never call it a pause
            spoken[at:at + length] = True
            continue
        seg = levels(info["path"], src_s(info, fps), c["duration"] / fps)[: max(0, len(db) - at)]
        db[at:at + len(seg)] = seg
        if used_speech:
            try:
                words = [(a, b) for a, b, _ in spoken_words(info["path"], src_s(info, fps), c["duration"] / fps, share)]
                n_words += len(words)
                m = speech_mask(words, len(seg), 0.0)
                m = finish_words(m, seg)
                spoken[at:at + len(m)] |= m[: len(db) - at]
            except Exception as e:                           # no model/package: fall back to loudness only
                print(f"speech detection unavailable ({type(e).__name__}: {e}); using loudness", file=sys.stderr)
                used_speech = False
    st.end()
    if used_speech and n_words == 0:
        print("no words found; using loudness", file=sys.stderr)
        used_speech = False
    if used_speech:
        db = np.where(np.isnan(db) | spoken, np.where(np.isnan(db), np.nan, 0.0), -100.0)   # not speech = quiet
        db[np.isnan(db)] = np.nan
    found = [{"frame": int(round(s * fps)), "at_s": s, "seconds": d} for s, d in pauses(db, below=-50.0 if used_speech else None)]
    return {"timeline": tl["name"], "pauses": found, "clips_without_media": unreadable,
            "method": "speech" if used_speech else "loudness"}


def audio_seconds():
    tl = cli.get("/timeline")
    return (tl["end"] - tl["start"]) / float(tl["fps"]) if "end" in tl else 60


def mark():
    status = cli.get("/status")
    if status.get("paused"):
        raise SystemExit("VinciEdit is paused. Press ▶ first.")
    if status.get("task"):
        raise SystemExit("another editing task is still open")
    if (status.get("timeline") or "").lower().startswith(("vinciedit checkpoint", "editai checkpoint")):
        raise SystemExit("this is a checkpoint timeline; open your own timeline first")
    st = prog.Steps(("listen", audio_seconds()), ("mark", 15))
    st.next("Transcribing")
    result = find()
    if not result["pauses"]:
        return {**result, "marked": 0, "stopped": None}
    begun = cli.post("/op", {"op": "begin_task", "args": {"label": "mark pauses"}})
    if not begun.get("ok"):
        raise SystemExit("could not save a checkpoint, nothing changed: " + str(begun.get("error")))
    done, skipped, failure = [], 0, None
    try:
        st.next("Adding markers", units=len(result["pauses"]))
        for n, p in enumerate(result["pauses"]):
            prog.tick(n / len(result["pauses"]))
            try:                                            # marker frames count from the timeline's start
                ap.step("add_marker", {"frame": p["frame"], "color": "Yellow", "name": f"Pause {p['seconds']}s",
                                       "note": "found by VinciEdit"}, done)
            except ap.Stop as e:
                if "AddMarker returned False" not in str(e):
                    raise
                skipped += 1                                # a marker already sits on that frame
                cli.post("/op", {"op": "end_task", "args": {}})
                cli.post("/op", {"op": "begin_task", "args": {"label": "mark pauses (continued)"}})
    except (ap.Stop, SystemExit, Exception) as e:
        failure = str(e)
    finally:
        cli.post("/op", {"op": "end_task", "args": {}})
    return {**result, "marked": len(done), "skipped": skipped, "stopped": failure}


def main(argv):
    if len(argv) < 2 or argv[0] != "api" or argv[1] not in ("find", "mark"):
        print(__doc__)
        return
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = find() if argv[1] == "find" else mark()
        out = {"ok": True, "result": result}
    except SystemExit as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:
        out = {"ok": False, "error": f"could not reach Resolve or read media ({type(e).__name__}: {e})"}
    print("RESULT:" + json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
