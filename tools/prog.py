"""Progress with time left, for everything slow. Prints 'PROGRESS {json}' lines that the overlay turns into a bar.

  st = prog.Steps(("listen", seconds_of_audio), ("build", pieces))     what will happen, and how much of it
  st.next("Listening"); prog.tick(0.4); ...; st.next("Building"); ...; st.end()

How long one unit of each step takes is learned on this PC (data/timings.json). Steps started inside another step fill
just that step's part of the bar.
"""
import json, os, sys, time

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "timings.json")
DEFAULT = {"listen": 0.6, "captions.listen": 13, "captions.place": 4.7, "build": 0.4, "split": 0.6, "measure": 1.5, "grade": 0.3,
           "learn": 0.4, "video.frames": 4, "video.read": 22, "video.match": 8, "think": 12, "edit": 1.0, "mark": 0.2, "restyle": 10, "frames": 0.5, "lut": 0.4}
_cur = None            # the step running now
_held = None           # when a pause began


def _rates():
    try:
        with open(FILE, encoding="utf-8") as f:
            return {**DEFAULT, **json.load(f)}
    except (OSError, ValueError):
        return dict(DEFAULT)


def _learn(key, per_unit):
    if sys.argv[1:2] != ["api"] or os.environ.get("EDITAI_PORT") or os.environ.get("EDITAI_FAKE_CLAUDE"):
        return                                               # tests must not teach it wrong times
    r = _rates()
    r[key] = round(0.5 * r.get(key, per_unit) + 0.5 * per_unit, 4)
    try:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1)
    except OSError:
        pass


def _say(**m):
    print("PROGRESS " + json.dumps(m), file=sys.stderr, flush=True)


class Steps:
    def __init__(self, *steps):
        rates = _rates()
        self.parent, self.i = _cur, -1
        self.keys = [(k, max(u, 0)) for k, u in steps]
        self.est = [max(rates.get(k, 1.0) * u, 0.05) for k, u in self.keys]

    def next(self, text, units=None):
        global _cur
        self._close()
        self.i += 1
        key, u = self.keys[self.i]
        if units is not None:                                # the real amount is only known now
            self.est[self.i] = max(_rates().get(key, 1.0) * units, 0.05)
            u = units
        lo, hi, later = (self.parent["lo"], self.parent["hi"], self.parent["later"]) if self.parent else (0.0, 1.0, 0.0)
        total, before = sum(self.est), sum(self.est[:self.i])
        _cur = {"lo": lo + (hi - lo) * before / total, "hi": lo + (hi - lo) * (before + self.est[self.i]) / total, "key": key, "units": u,
                "est": self.est[self.i], "later": later + sum(self.est[self.i + 1:]), "t0": time.time(), "f": 0.0, "text": text}
        tick(0.0, first=self.i == 0 and not self.parent)

    def _close(self):
        if self.i >= 0 and _cur and _cur["units"]:
            _learn(_cur["key"], (time.time() - _cur["t0"]) / _cur["units"])

    def end(self):
        global _cur
        self._close()
        self.i, _cur = -1, self.parent
        if _cur:
            tick(1.0)


def tick(f, text=None, first=False):
    """This step is `f` (0..1) done."""
    c = _cur
    if not c:
        return
    f = min(max(f, 0.0), 1.0)
    spent = time.time() - c["t0"]
    left = c["est"] * (1 - f)
    if f > 0.1:                                              # the more is done, the more the real speed counts
        left = (1 - f) * left + f * (spent / f * (1 - f))
    c.update(f=f, text=text or c["text"])
    _say(text=c["text"], at=round(c["lo"] + (c["hi"] - c["lo"]) * f, 4), to=round(c["hi"], 4), secs=round(left, 1),
         left=round(left + c["later"], 1), new=first)


def hold(on):
    """Paused time doesn't count."""
    global _held
    if on:
        _held = time.time()
        print("PROGRESS paused", file=sys.stderr, flush=True)
    elif _held:
        if _cur:
            _cur["t0"] += time.time() - _held
        _held = None
        print("PROGRESS resumed", file=sys.stderr, flush=True)
        if _cur:
            tick(_cur["f"])
