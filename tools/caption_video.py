"""Recreate caption styles from a finished video. Everything runs on this PC (ffmpeg, Windows' built-in OCR, OpenCV).

  frames -> OCR text lines -> caption blocks -> measure color/size/position -> group into styles -> closest installed
  font, outline, shadow, box -> a caption look (same fields as tools/captions.py) + example pictures from the video.

A group only counts as captions if several DIFFERENT texts share one look and place (a logo is one text; signs in the
footage don't repeat a look). Results are estimates: the font is the closest INSTALLED one.
"""
import base64, difflib, os, re, subprocess, sys, tempfile

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

MAX_FRAMES, LONG_SIDE = 150, 1280
PS_OCR = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
[void][Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Wait-Op($op,$type){$t=$m.MakeGenericMethod($type).Invoke($null,@($op));$t.Wait();$t.Result}
$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
if(-not $e){$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()}
$out=New-Object System.Collections.Generic.List[string]
foreach($f in [IO.Directory]::GetFiles($env:EDITAI_OCR_DIR,'*.png')){
  $s=[IO.File]::OpenRead($f)
  $r=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($s)
  $d=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($r)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $b=Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $o=Wait-Op ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
  $n=0
  foreach($l in $o.Lines){foreach($w in $l.Words){$q=$w.BoundingRect
    $out.Add([IO.Path]::GetFileNameWithoutExtension($f)+"`t$n`t$([int]$q.X)`t$([int]$q.Y)`t$([int]$q.Width)`t$([int]$q.Height)`t"+$w.Text)};$n++}
  $s.Dispose()
}
[IO.File]::WriteAllLines($env:EDITAI_OCR_OUT,$out)
"""


def progress(msg):
    print(f"PROGRESS {msg}", file=sys.stderr, flush=True)


def grab_frames(video, folder):
    cap = cv2.VideoCapture(video)
    fps, n = cap.get(cv2.CAP_PROP_FPS) or 30, cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()
    dur = n / fps
    if dur <= 0:
        raise SystemExit("could not read that video")
    rate = min(3.0, MAX_FRAMES / dur)
    vf = f"fps={rate:.5f},scale='if(gt(iw,ih),min({LONG_SIDE},iw),-2)':'if(gt(iw,ih),-2,min({LONG_SIDE},ih))'"
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", video, "-vf", vf, "-frames:v", str(MAX_FRAMES),
                        os.path.join(folder, "%05d.png")], capture_output=True, text=True)
    files = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
    if not files:
        raise SystemExit("could not read frames from that video: " + (r.stderr.strip().splitlines() or ["?"])[-1])
    return files


def clean_copies(folder, files):
    """Busy footage confuses OCR: add copies that keep only pure white, or only one vivid color range, as black on white."""
    for f in files:
        p = os.path.join(folder, f)
        img = cv2.imread(p)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        vivid, hue = (hsv[..., 1] > 80) & (hsv[..., 2] > 190), hsv[..., 0]
        bands = [("_r", vivid & ((hue < 22) | (hue > 165))), ("_y", vivid & (hue >= 22) & (hue < 40)),    # red/orange, yellow
                 ("_g", vivid & (hue >= 40) & (hue < 85)), ("_b", vivid & (hue >= 85) & (hue <= 165))]   # green, blue/purple
        for tag, m in [("_w", img.min(axis=2) > 225)] + bands:
            if 0.0015 < m.mean() < (0.4 if tag == "_w" else 0.12):
                cv2.imwrite(p[:-4] + tag + ".png", np.where(m, 0, 255).astype(np.uint8)[..., None].repeat(3, axis=2))


def ocr(folder):
    """{image name: [[(text, x, y, w, h), ...words], ...lines]}"""
    out = os.path.join(folder, "ocr.tsv")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_OCR], capture_output=True, text=True,
                       env={**os.environ, "EDITAI_OCR_DIR": folder, "EDITAI_OCR_OUT": out})
    if not os.path.exists(out):
        raise SystemExit("Windows text recognition failed: " + (r.stderr.strip().splitlines() or ["?"])[0])
    res = {}
    for line in open(out, encoding="utf-8"):
        f, n, x, y, w, h, t = line.rstrip("\n").split("\t", 6)
        res.setdefault(f, {}).setdefault(int(n), []).append((t, int(x), int(y), int(w), int(h)))
    return {f: [ls[k] for k in sorted(ls)] for f, ls in res.items()}


def rows(lines):
    """OCR lines of one image -> text rows (OCR sometimes splits one row into several "lines")."""
    ls = []
    for ws in lines:
        x0, y0 = min(w[1] for w in ws), min(w[2] for w in ws)
        x1, y1 = max(w[1] + w[3] for w in ws), max(w[2] + w[4] for w in ws)
        ls.append({"text": " ".join(w[0] for w in ws), "box": (x0, y0, x1, y1)})
    out = []
    for l in sorted(ls, key=lambda b: b["box"][0]):
        x0, y0, x1, y1 = l["box"]
        for r in out:
            rx0, ry0, rx1, ry1 = r["box"]
            if min(y1, ry1) - max(y0, ry0) > 0.5 * min(y1 - y0, ry1 - ry0) and -5 < x0 - rx1 < 0.6 * max(y1 - y0, ry1 - ry0):
                r["text"] += " " + l["text"]
                r["box"] = (rx0, min(y0, ry0), x1, max(y1, ry1))
                break
        else:
            out.append(l)
    return [r for r in out if sum(ch.isalnum() for ch in r["text"]) >= 2]


def stack(ss):
    """Give every measured row the box of its whole caption (rows above each other, same color and size)."""
    ss.sort(key=lambda s: s["box"][1])
    blocks = []
    for s in ss:
        x0, y0, x1, y1 = s["box"]
        for b in blocks:
            px0, py0, px1, py1 = b[-1]["box"]
            h = py1 - py0
            if (-0.5 * h < y0 - py1 < 0.8 * h and 0.75 < s["em"] / b[-1]["em"] < 1.33 and abs((x0 + x1) - (px0 + px1)) / 2 < h
                    and np.linalg.norm(s["lab"] - b[-1]["lab"]) < 30):
                b.append(s)
                break
        else:
            blocks.append([s])
    for b in blocks:
        box = [f(s["box"][i] for s in b) for i, f in enumerate((min, min, max, max))]
        for s in b:
            s["block"] = box


def render(text, font):
    """Tight ink mask of text in a PIL font (or None)."""
    x0, y0, x1, y1 = font.getbbox(text)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    im = Image.new("L", (x1 - x0 + 4, y1 - y0 + 4))
    ImageDraw.Draw(im).text((2 - x0, 2 - y0), text, font=font, fill=255)
    a = np.asarray(im) > 127
    return tight(a)


def spaced(text, font, t):
    """Ink mask with extra letter spacing t (px)."""
    xs = [font.getlength(text[:i]) + i * t for i in range(len(text))]
    size = int(font.size)
    im = Image.new("L", (int(max(xs) + 3 * size), 3 * size))
    d = ImageDraw.Draw(im)
    for ch, cx in zip(text, xs):
        d.text((size // 2 + cx, size // 2), ch, font=font, fill=255)
    return tight(np.asarray(im) > 127)


def fit(ink, text, font):
    """(overlap score, letter spacing in em, mask) of text in this font, spaced to the width seen in the video."""
    m = render(text, font)
    if m is None:
        return None
    t = 0.0
    if len(text) > 2:
        t = (ink.shape[1] / ink.shape[0] * m.shape[0] - m.shape[1]) / (len(text) - 1)
        t = float(np.clip(t, -0.12 * font.size, 0.12 * font.size))
        if abs(t) > 0.5:
            m = spaced(text, font, t)
    return iou(ink, m) - 0.5 * abs(t) / font.size, t / font.size, m


def tight(a):
    ys, xs = np.where(a)
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(ys) else None


def iou(a, b):
    """Overlap of two ink masks stretched to one size, with a penalty for a different width/height ratio."""
    h, w = 48, max(8, round(48 * a.shape[1] / a.shape[0]))
    r = lambda m: cv2.resize(m.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA) > 0.5
    A, B = r(a), r(b)
    u = (A | B).sum()
    ratio = abs(np.log((a.shape[1] / a.shape[0]) / (b.shape[1] / b.shape[0])))
    return float((A & B).sum() / u if u else 0) - 0.5 * ratio


def measure(img, line, ref):
    """Find the letters' fill inside one OCR line: which color cluster looks like this text? -> sample dict or None."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = line["box"]
    p = max(3, (y1 - y0) // 4)
    X0, Y0, X1, Y1 = max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)
    crop = img[Y0:Y1, X0:X1]
    want = render(line["text"], ref)
    if want is None or crop.shape[0] < 10 or crop.shape[1] < 10:
        return None
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    cv2.setRNGSeed(1)
    _, _, centres = cv2.kmeans(lab.reshape(-1, 3), 5, None, (3, 12, 1.0), 2, cv2.KMEANS_PP_CENTERS)
    best = None
    for c in centres:
        m = (np.linalg.norm(lab - c, axis=2) < 32).astype(np.uint8)
        n, lbl, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        keep = np.zeros_like(m, bool)
        for i in range(1, n):                                  # letters: not specks, not touching the crop's border
            x, y, w, h, area = st[i]
            if area >= 6 and x > 0 and y > 0 and x + w < m.shape[1] and y + h < m.shape[0]:
                keep |= lbl == i
        t = tight(keep)
        if t is None or t.shape[0] < 6:
            continue
        s = iou(t, want)
        if best is None or s > best[0]:
            best = (s, keep, t)
    if best is None or best[0] < 0.25:
        return None
    s, keep, t = best
    core = cv2.erode(keep.astype(np.uint8), np.ones((3, 3))) > 0
    px = crop[core if core.sum() > 20 else keep]
    return {"score": s, "mask": keep, "ink": t, "crop": crop, "bgr": np.median(px, axis=0), "text": line["text"],
            "em": t.shape[0] / want.shape[0] * ref.size}


def lab_of(bgr):
    return cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)


def hexc(bgr):
    return "#" + "".join(f"{int(round(float(v))):02x}" for v in bgr[::-1])


def match_font(samples, files):
    """Closest installed font: mean overlap of its rendering with the letters in the video. -> (family, style, score, em)"""
    rank = []
    for (family, style), (path, index) in files.items():
        try:
            font = ImageFont.truetype(path, 64, index=index)
            got = [(s, fit(s["ink"], s["text"], font)) for s in samples]
        except Exception:
            continue
        if any(m is None for _, m in got):
            continue
        rank.append((float(np.mean([m[0] for _, m in got])), family, style,
                     float(np.median([s["ink"].shape[0] / m[2].shape[0] * 64 for s, m in got])),
                     float(np.median([m[1] for s, m in got if len(s["text"]) > 2] or [0]))))
    rank.sort(reverse=True)
    return rank


def around(samples, em):
    """Outline / box / shadow from the colors at growing distance from the letters. What belongs to the caption stays
    the same from frame to frame; the footage behind it doesn't."""
    far = max(4, int(em * 0.3))
    rings = []
    for d in range(1, far + 1):
        meds, spread = [], []
        for s in samples:
            dist = cv2.distanceTransform((~s["mask"]).astype(np.uint8), cv2.DIST_L2, 5)
            px = s["crop"][(dist > d - 0.5) & (dist <= d + 0.5)].astype(float)
            if len(px) > 20:
                meds.append(np.median(px, axis=0))
                spread.append(np.median(np.abs(px - np.median(px, axis=0))))
        if len(meds) < 2:
            break
        mid = np.median(meds, axis=0)
        rings.append((mid, float(np.median(spread)), float(np.median(np.linalg.norm(np.array(meds) - mid, axis=1)))))
    steady = lambda r: r[1] < 10 and r[2] < 18
    fill = np.median([s["bgr"] for s in samples], axis=0)
    start = next((i for i, r in enumerate(rings[:4]) if steady(r) and np.linalg.norm(r[0] - fill) > 60), None)
    if start is None:
        return None, 0
    end = start
    while end + 1 < len(rings) and steady(rings[end + 1]) and np.linalg.norm(rings[end + 1][0] - rings[start][0]) < 30:
        end += 1
    return ("box" if end >= len(rings) - 1 else "outline"), (end + 1, rings[(start + end) // 2][0])


def shadow(samples, em):
    """Drop shadow: the letters' own shape, shifted, is darker than the same shape shifted the opposite way."""
    r = max(2, int(em * 0.12))
    dark = {}
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            if max(abs(dx), abs(dy)) < 2:
                continue
            v = []
            for s in samples:
                g = cv2.cvtColor(s["crop"], cv2.COLOR_BGR2GRAY)
                m = s["mask"].astype(np.uint8)
                near = cv2.dilate(m, np.ones((3, 3), np.uint8))
                sh = cv2.warpAffine(m, np.float32([[1, 0, dx], [0, 1, dy]]), (m.shape[1], m.shape[0]))
                px = g[(sh > 0) & (near == 0)]
                if len(px) > 15:
                    v.append(float(np.median(px)))
            if len(v) >= min(2, len(samples)):
                dark[(dx, dy)] = float(np.median(v))
    if not dark:
        return None
    good = [o for o, v in dark.items() if v < 80 and dark.get((-o[0], -o[1]), 0) - v > 30]
    if not good:
        return None
    low = min(dark[o] for o in good)
    return max((o for o in good if dark[o] <= low + 12), key=lambda o: o[0] ** 2 + o[1] ** 2)


def analyze(video):
    if not isinstance(video, str) or not os.path.isfile(video):
        raise SystemExit("video not found")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import captions, prog
    st = prog.Steps(("video.frames", 1), ("video.read", 1), ("video.match", 1))
    files = {}
    captions.fonts(files)
    ref_path, ref_i = files.get(("Arial", "Bold")) or next(iter(files.values()))
    ref = ImageFont.truetype(ref_path, 64, index=ref_i)
    with tempfile.TemporaryDirectory(prefix="editai_cap_") as tmp:
        st.next("Opening the video")
        frames = grab_frames(video, tmp)
        st.next("Reading the captions")
        clean_copies(tmp, frames)
        found = {}
        for name, lines in ocr(tmp).items():
            found.setdefault(name.split("_")[0], []).extend(rows(lines))
        norm = lambda t: re.sub(r"\W", "", t).lower()

        def different(texts):
            kept = []
            for t in set(texts):
                if t and all(difflib.SequenceMatcher(None, t, k).ratio() < 0.6 for k in kept):
                    kept.append(t)
            return len(kept)

        samples, seen = [], {}
        for f, ls in found.items():
            img = cv2.imread(os.path.join(tmp, f + ".png"))
            H, W = img.shape[:2]
            got = []
            for l in ls:
                s = measure(img, l, ref)
                if s and s["em"] >= 0.02 * min(W, H):
                    got.append({**s, "frame": f, "box": l["box"], "lab": lab_of(s["bgr"])})
            best = []
            for s in sorted(got, key=lambda s: -s["score"] * len(s["text"]) ** 0.3):    # the same text read in several copies
                a = s["box"]
                if all(min(a[2], o["box"][2]) - max(a[0], o["box"][0]) < 5 or min(a[3], o["box"][3]) - max(a[1], o["box"][1]) < 5
                       for o in best):
                    best.append(s)
            stack(best)
            for s in best:
                x0, y0, x1, y1 = s["block"]
                s.update(x=(x0 + x1) / 2 / W, y=1 - (y0 + y1) / 2 / H, top=y0, bottom=y1, full=s["text"],
                         key=(norm(s["text"]), round(s["box"][1] / 25)))
                seen.setdefault(s["key"], set()).add(f)
            samples += best
        samples = [s for s in samples if len(seen[s["key"]]) <= max(6, 0.3 * len(frames))]      # always there = logo / watermark
        groups = []
        for s in sorted(samples, key=lambda s: -s["score"]):
            for g in groups:
                if np.linalg.norm(s["lab"] - g[0]["lab"]) < 30 and 0.75 < s["em"] / g[0]["em"] < 1.33:
                    g.append(s)
                    break
            else:
                groups.append([s])
        groups.sort(key=lambda g: -len(g))
        many = [different([norm(s["text"]) for s in g]) >= 3 for g in groups]
        top = max((len(g) for g, m in zip(groups, many) if m), default=0)
        # main caption styles first; one-off texts are only kept if they use a main style's font (accent words)
        main = [g for g, m in zip(groups, many) if m and len(g) >= 0.08 * top][:5]
        rest = [g for g in groups if not any(g is m for m in main) and max(s["score"] for s in g) > 0.45][:10] if main else []
        groups, main_fonts = main + rest, set()
        st.next("Matching the fonts")
        out = []
        for i, g in enumerate(groups, 1):
            prog.tick((i - 1) / len(groups))
            pick, used = [], set()
            for s in g:                                                  # clearest samples, all different texts
                if norm(s["text"]) not in used and len(pick) < 6:
                    used.add(norm(s["text"]))
                    pick.append(s)
            fonts = match_font(pick, files)
            if not fonts:
                continue
            if i <= len(main):
                main_fonts.add(fonts[0][1:3])
            else:
                fonts = [f for f in fonts if f[1:3] in main_fonts and f[0] > max(0.5, fonts[0][0] - 0.06)]
                if not fonts:
                    continue
            score, family, style, em, track = fonts[0]
            adv = {}
            if abs(track) > 0.012:
                adv["CharacterSpacing"] = round(1 + track / 0.5, 3)                     # same scale as the overlay preview
            kind, info = around(pick, em)
            if kind:
                width, col = info
                r, gr, b = (round(float(v) / 255, 4) for v in col[::-1])
                n = 2 if kind == "outline" else 4
                adv.update({f"Enabled{n}": 1, f"ElementShape{n}": 1 if n == 2 else 2, f"Red{n}": r, f"Green{n}": gr, f"Blue{n}": b})
                if n == 2:
                    adv["Thickness2"] = round(min(0.5, 2 * width / (0.6 * em)), 3)     # same scale as the overlay preview
            H, W = cv2.imread(os.path.join(tmp, g[0]["frame"] + ".png")).shape[:2]
            off = None if kind else shadow(pick if len(pick) > 1 else g[:6], em)
            if off:
                adv.update({"Enabled3": 1, "ElementShape3": 0, "Red3": 0.0, "Green3": 0.0, "Blue3": 0.0, "SoftnessX3": 5.0,
                            "SoftnessY3": 5.0, "Offset3": [0.05, -0.05]})      # Resolve's own default shadow (what the user expects)
            texts = [s["full"] for s in g if any(c.isalpha() for c in s["full"])]
            up, low = (np.mean([getattr(t, k)() for t in texts]) for k in ("isupper", "islower"))
            spots = [round(s["y"] * 12) for s in g]                                     # captions can move: take the usual place
            usual = [s for s in g if round(s["y"] * 12) == max(set(spots), key=spots.count)]
            x = float(np.median([s["x"] for s in usual]))
            look = captions.clean_look({**captions.DEFAULT_LOOK, "font": family, "style": style,
                "size": float(np.clip(em / W, 0.01, 0.5)), "x": 0.5 if abs(x - 0.5) < 0.03 else float(np.clip(x, 0, 1)),
                "y": float(np.clip(np.median([s["y"] for s in usual]), 0, 1)), "color": hexc(np.median([s["bgr"] for s in pick], axis=0)),
                "aspect": "vertical" if H > W else "horizontal", "adv": adv,
                "case": "upper" if up > 0.7 else "lower" if low == 1 and len(set(texts)) >= 10 else "normal",
                "max_chars": int(np.clip(np.percentile([len(s["text"]) for s in g], 90), 4, 40))})
            pics = []
            for s in pick[:3]:
                img, pad = cv2.imread(os.path.join(tmp, s["frame"] + ".png")), int(1.2 * em)
                c = img[max(0, s["top"] - pad):min(H, s["bottom"] + pad)]
                c = cv2.resize(c, (480, max(1, round(480 * c.shape[0] / c.shape[1]))), interpolation=cv2.INTER_AREA)
                pics.append("data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", c, [1, 82])[1]).decode())
            out.append({"look": look, "seen": len(g), "examples": pics, "sample": pick[0]["full"][:40],
                        "font_match": round(score, 2), "other_fonts": [f"{f[1]} {f[2]}" for f in fonts[1:3]]})
    return {"video": os.path.basename(video), "styles": out}


if __name__ == "__main__":
    import json
    res = analyze(sys.argv[1])
    for s in res["styles"]:
        s["examples"] = len(s["examples"])
    print(json.dumps(res, indent=1))
