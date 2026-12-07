r"""Runs in the SEPARATE WhisperX environment (~/.editai/whisperx), never the main Python.
Forced alignment: given audio + Whisper's sentence text, finds where each word really starts and ends.

  <wx python> tools/wx_align.py job.json      job = {"audio": "<16 kHz mono float32 raw file>", "segments": [{"start","end","text"}]}
Prints RESULT:{"ok": true, "words": [{"word","start","end","score"}]}
"""
import json, sys

import numpy as np


def main(job_path):
    job = json.load(open(job_path, encoding="utf-8"))
    import whisperx
    audio = np.fromfile(job["audio"], dtype=np.float32)
    model, meta = whisperx.load_align_model(language_code=job.get("language", "en"), device="cpu")
    res = whisperx.align(job["segments"], model, meta, audio, "cpu", return_char_alignments=False)
    words = [{"word": w["word"], "start": w["start"], "end": w["end"], "score": w.get("score")}
             for w in res.get("word_segments", []) if "start" in w and "end" in w]
    return words


if __name__ == "__main__":
    try:
        out = {"ok": True, "words": main(sys.argv[1])}
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print("RESULT:" + json.dumps(out))
