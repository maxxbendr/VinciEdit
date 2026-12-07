"""Advanced Text+ settings for the overlay's Captions tab.

Two sources for the list of settings:
  * "resolve": read from a real Text+ clip by the bridge op textplus_inputs (saved in data/textplus_inputs.json).
    This is the authority: exactly the inputs Resolve's Text+ has, with its own names and current values.
  * "builtin": the usual Fusion Text+ input IDs, used until the list has been read from Resolve. NOT verified
    against Resolve Free: anything Resolve does not accept is reported as "could not set" (read-back), never hidden.

Every item: {id, name, page, kind, def, [min, max, step], [options], [el], [ids]}
  kind = number | bool | choice | color (ids = [RedN, GreenN, BlueN], def "#rrggbb") | point (def [x, y]) | text
Chosen values live in the caption look as look["adv"] = {InputID: value} (only what the user changed).
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE_FILE = os.path.join(ROOT, "data", "textplus_inputs.json")
BASIC = {"StyledText", "Font", "Style", "Size", "Center", "Red1", "Green1", "Blue1"}   # set by the main controls
ELEMENTS = {1: "Text", 2: "Outline", 3: "Shadow", 4: "Border", 5: "Element 5", 6: "Element 6", 7: "Element 7",
            8: "Element 8"}
PAGE_NAMES = {0: "Text", 1: "Layout", 2: "Transform", 3: "Shading", 4: "Image", 5: "Settings"}
ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,60}")


def _num(i, name, page, d, lo, hi, step=0.01, **kw):
    return {"id": i, "name": name, "page": page, "kind": "number", "def": d, "min": lo, "max": hi, "step": step, **kw}


def builtin():
    items = [
        _num("CharacterSpacing", "Tracking", "Text", 1.0, 0.0, 3.0),
        _num("LineSpacing", "Line spacing", "Text", 1.0, 0.0, 3.0),
        _num("HorizontalLeftCenterRight", "Anchor horizontal (−1 left … 1 right)", "Text", 0.0, -1.0, 1.0),
        _num("VerticalTopCenterBottom", "Anchor vertical (−1 top … 1 bottom)", "Text", 0.0, -1.0, 1.0),
        {"id": "Underline", "name": "Underline", "page": "Text", "kind": "bool", "def": 0},
        {"id": "Strikeout", "name": "Strikeout", "page": "Text", "kind": "bool", "def": 0},
        _num("AngleX", "Rotation X", "Layout", 0.0, -360.0, 360.0, 1),
        _num("AngleY", "Rotation Y", "Layout", 0.0, -360.0, 360.0, 1),
        _num("AngleZ", "Rotation Z", "Layout", 0.0, -360.0, 360.0, 1),
    ]
    looks = {1: (1, "#ffffff", 0, (0, 0), 0.0), 2: (0, "#000000", 1, (0, 0), 0.0), 3: (0, "#000000", 0, (0.05, -0.05), 5.0),
             4: (0, "#202020", 2, (0, 0), 0.0)}
    for n in range(1, 9):
        en, color, shape, off, soft = looks.get(n, (0, "#ffffff", 0, (0, 0), 0.0))
        el = {"el": n}; sh = {"page": "Shading", "el": n}
        if n > 1:
            items.append({"id": f"Enabled{n}", "name": "Enabled", "kind": "bool", "def": en, **sh})
        items += [_num(f"Opacity{n}", "Opacity", "Shading", 1.0, 0.0, 1.0, **el)]
        if n > 1:
            items.append({"id": f"Color{n}", "ids": [f"Red{n}", f"Green{n}", f"Blue{n}"], "name": "Color",
                          "kind": "color", "def": color, **sh})
        items += [
            {"id": f"ElementShape{n}", "name": "Shape", "kind": "choice", "def": shape,
             "options": ["Text fill", "Text outline", "Border fill", "Border outline"], **sh},
            {"id": f"Level{n}", "name": "Level", "kind": "choice", "def": 0,
             "options": ["Text", "Line", "Word", "Character"], **sh},
            _num(f"Thickness{n}", "Thickness", "Shading", 0.05 if n == 2 else 0.0, 0.0, 0.5, 0.001, **el),
            {"id": f"OutsideOnly{n}", "name": "Outside only", "kind": "bool", "def": 0, **sh},
            _num(f"SoftnessX{n}", "Softness X", "Shading", soft, 0.0, 20.0, 0.05, **el),
            _num(f"SoftnessY{n}", "Softness Y", "Shading", soft, 0.0, 20.0, 0.05, **el),
            {"id": f"Offset{n}", "name": "Offset", "kind": "point", "def": list(off), "min": -0.2, "max": 0.2,
             "step": 0.001, "page": "Shading", "el": n},
            _num(f"ExtendHorizontal{n}", "Border extend horizontal", "Shading", 0.0, 0.0, 1.0, **el),
            _num(f"ExtendVertical{n}", "Border extend vertical", "Shading", 0.0, 0.0, 1.0, **el),
            _num(f"Round{n}", "Border round", "Shading", 0.0, 0.0, 1.0, **el),
        ]
    return items


def _options(attrs):
    """Choice labels from a Fusion combo/multibutton input, if its attributes carry them."""
    for k, v in attrs.items():
        if "Combo" in k or "MultiButton" in k:
            if isinstance(v, dict):
                vals = [v[x] for x in sorted(v, key=lambda s: float(s) if str(s).replace(".", "", 1).isdigit() else 0)]
            elif isinstance(v, list):
                vals = v
            else:
                continue
            if vals and all(isinstance(s, str) for s in vals):
                return vals
    return None


def from_probe(probe):
    """Bridge textplus_inputs result -> uniform items (defensive: Fusion attribute names vary)."""
    items, colors = [], {}
    for entry in probe.get("inputs", []):
        a, val = entry.get("attrs") or {}, entry.get("value")
        iid = a.get("INPS_ID")
        if not isinstance(iid, str) or not ID_RE.fullmatch(iid) or iid in BASIC:
            continue
        dtype, ctrl = str(a.get("INPS_DataType", "")), str(a.get("INPID_InputControl", ""))
        if dtype not in ("Number", "Point", "Text", "FuID") or a.get("INPB_Passive"):
            continue
        name = a.get("INPS_Name") or iid
        pg = a.get("INPI_IC_ControlPage")
        page = PAGE_NAMES.get(pg, f"Page {pg}") if isinstance(pg, int) else "Other"
        m = re.fullmatch(r"(.*?)([1-8])", iid)
        el = int(m.group(2)) if m and page == "Shading" else None
        base = {"id": iid, "name": name, "page": page, **({"el": el} if el else {})}
        cm = re.fullmatch(r"(Red|Green|Blue)([1-8])", iid)
        if cm and el and isinstance(val, (int, float)):
            colors.setdefault(el, {})[cm.group(1)] = val
            continue
        if dtype == "Point":
            v = list(val.values()) if isinstance(val, dict) else list(val or [0, 0])
            items.append({**base, "kind": "point", "def": [float(v[0]), float(v[1])] if len(v) >= 2 else [0, 0],
                          "min": -1.0, "max": 2.0, "step": 0.001})
        elif dtype in ("Text", "FuID"):
            items.append({**base, "kind": "text", "def": val if isinstance(val, str) else ""})
        elif isinstance(val, (int, float)):
            opts = _options(a)
            if opts:
                items.append({**base, "kind": "choice", "def": int(val), "options": opts})
            elif "Checkbox" in ctrl:
                items.append({**base, "kind": "bool", "def": int(bool(val))})
            else:
                lo = a.get("INPN_MinScale", a.get("INPN_MinAllowed", min(0.0, val)))
                hi = a.get("INPN_MaxScale", a.get("INPN_MaxAllowed", max(1.0, val)))
                lo, hi = (float(lo), float(hi)) if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) else (0.0, 1.0)
                lo, hi = max(lo, -1e5), min(hi, 1e5)
                integer = a.get("INPB_Integer") or "Integer" in ctrl
                items.append({**base, "kind": "number", "def": float(val), "min": min(lo, val), "max": max(hi, val),
                              "step": 1 if integer else round((hi - lo) / 200, 4) or 0.01})
    for el, c in colors.items():
        if el == 1 or len(c) < 3:
            continue
        hexc = "#" + "".join(f"{max(0, min(255, round(c[k] * 255))):02x}" for k in ("Red", "Green", "Blue"))
        items.append({"id": f"Color{el}", "ids": [f"Red{el}", f"Green{el}", f"Blue{el}"], "name": "Color",
                      "page": "Shading", "kind": "color", "def": hexc, "el": el})
    return items


def schema():
    """{"source": "resolve"|"builtin", "items": [...], "elements": {n: name}, "read_from": timeline or None}"""
    try:
        probe = json.load(open(PROBE_FILE, encoding="utf-8"))
        items = from_probe(probe)
        if items:
            return {"source": "resolve", "items": items, "elements": ELEMENTS, "read_from": probe.get("timeline")}
    except (OSError, ValueError):
        pass
    return {"source": "builtin", "items": builtin(), "elements": ELEMENTS, "read_from": None}


def save_probe(result):
    os.makedirs(os.path.dirname(PROBE_FILE), exist_ok=True)
    json.dump(result, open(PROBE_FILE, "w", encoding="utf-8"), indent=1)


def clean_adv(adv):
    """Same rules as the bridge: Fusion input IDs -> number / short text / [x, y]."""
    if adv in (None, {}):
        return {}
    if not isinstance(adv, dict) or len(adv) > 400:
        raise SystemExit("invalid advanced settings")
    out = {}
    for k, v in adv.items():
        if not isinstance(k, str) or not ID_RE.fullmatch(k) or k in BASIC:
            raise SystemExit(f"invalid Text+ setting {k!r}")
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (int, float)) and v == v and abs(v) <= 1e6:
            out[k] = v
        elif isinstance(v, str) and len(v) <= 200:
            out[k] = v
        elif isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v):
            out[k] = [float(v[0]), float(v[1])]
        else:
            raise SystemExit(f"invalid value for {k}")
    return out
