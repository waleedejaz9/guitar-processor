"""The patch editor for the Zoom G1 On / G1X On and the Line 6 POD Go (patch_api.py does the Ampero).

Same shape as patch_api: describe(data) -> breakdown, apply(data, edits) -> (data, changes, by_hand).
Each device only offers its own models: a Zoom patch swaps between Zoom effects, a POD Go preset
between POD Go models that fit that block (amps in the Amp block, cabs or an IR in the Cab block...).

Files:
  Zoom   - the .zoom.json this site saves ({"patch": {name, effects[{model, on, values}], level, device}}).
           The G1 On / G1X On have no patch file of their own: patches go to the pedal over USB MIDI.
  POD Go - a .pgp preset (POD Go Edit's export).

Edits: {"name", "slots": {slot: {"model", "on", "knobs": {index: display value}}}, "bpm", "fix"}.
Option knobs take the option's index. Model "(none)" empties a slot (Zoom effects, POD Go free blocks).
"""
from __future__ import annotations

import copy
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("recipe",):
    sys.path.insert(0, str(ROOT / d))
sys.path.insert(0, str(ROOT))
from fix import TYPE_CLASS, known_words, merge_changes, parse  # noqa: E402
from tempo import check_bpm, delay_ms, nearest_division  # noqa: E402

# The words the quick fix knows, for its "doesn't understand" message (as in make_api.FIX_WORDS).
FIX_WORDS = known_words()

def _bpm_number(v) -> float:
    """The tempo as a number, with a plain message for text like 'abc' (not Python's own)."""
    try:
        bpm = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"the tempo must be a number of beats per minute (40-250), not {str(v)[:20]!r}") from None
    if bpm != bpm:                       # NaN
        raise ValueError("the tempo must be a number of beats per minute (40-250)")
    return bpm


from podgo import pgp  # noqa: E402
from podgo import write as podgo_write  # noqa: E402
from podgo.read import unconvert  # noqa: E402
from zoom import write as zw  # noqa: E402

NONE = "(none)"
MAX_FILE = 512 * 1024
GAIN_WORDS = ["clean", "edge-of-breakup", "crunch", "high-gain", "extreme high-gain"]


def detect(data: bytes) -> str:
    """ampero / zoom / podgo, from the file's content."""
    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not head.startswith(b"{"):
        return "ampero"
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        try:
            pgp.load(data)
            return "podgo"
        except ValueError:
            raise ValueError("that file isn't a patch this site can read (.prst, .pgp or .zoom.json)") from None
    if isinstance(doc, dict) and doc.get("schema") == "L6Preset":
        from podgo import helix
        if helix.is_helix(doc):
            raise ValueError("that's a Line 6 Helix preset (.hlx): the site can't edit or write Helix presets, "
                             "but Translate can put it on your Ampero, Zoom or POD Go")
        return "podgo"
    p = doc.get("patch", doc) if isinstance(doc, dict) else None
    if isinstance(p, dict) and isinstance(p.get("effects"), list):
        return "zoom"
    raise ValueError("that file isn't a patch this site can read (.prst, .pgp or .zoom.json)")


def _an(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _versioned(name: str, limit: int) -> str:
    base = re.sub(r" v\d+$", "", name)
    num = int(m.group(1)) + 1 if (m := re.search(r" v(\d+)$", name)) else 2
    tag = f" v{num}"
    return base[:limit - len(tag)].rstrip() + tag


def _check_name(name, limit: int) -> str:
    name = str(name).strip()
    if not name or len(name) > limit or not re.fullmatch(r"[ -~]+", name):
        raise ValueError(f"the patch name can have 1-{limit} characters: English letters, numbers, spaces and simple symbols (the unit's screen can't show accents, emoji or other alphabets)")
    return name


# =============================================================================================
# Zoom G1 On / G1X On
# =============================================================================================
ZOOM_SLOTS = [f"FX{i}" for i in range(1, zw.SLOTS + 1)]
CAB_NAMES = [c["name"] for c in zw.CATALOG["tables"]["cab"]]
OUT_NAMES = [o["name"] if isinstance(o, dict) else str(o) for o in zw.OUTS]
ZOOM_KEYS = {"gain": ["Gain", "Drive", "GAIN", "DRIVE", "Dist", "Fuzz", "Boost"], "treble": ["Trebl", "TREBL"],
             "mid": ["Middl", "MIDDL"], "bass": ["Bass", "BASS"], "presence": ["Prese"],
             "tone": ["Tone", "TONE", "EQ"], "mix": ["Mix", "MIX"], "decay": ["Decay", "DWELL"],
             "feedback": ["F. B", "REGEN", "Feedback"], "sustain": ["Sense", "Sustn", "SUSTN"],
             "threshold": ["THRSH"], "depth": ["Depth", "DEPTH"], "rate": ["Rate", "RATE"]}


def _zoom_load(data: bytes) -> tuple[dict, dict]:
    if len(data) > MAX_FILE:
        raise ValueError("file is too big to be a Zoom patch")
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("not a readable Zoom patch (.zoom.json)") from None
    if not isinstance(doc, dict):
        raise ValueError("not a Zoom patch")
    patch = doc.get("patch", doc)
    if not isinstance(patch, dict) or not isinstance(patch.get("effects"), list):
        raise ValueError("a Zoom patch needs an effects list")
    if len(patch["effects"]) > zw.SLOTS:
        raise ValueError(f"a Zoom patch has at most {zw.SLOTS} effects")
    for e in patch["effects"]:
        if not isinstance(e, dict) or not isinstance(e.get("values", {}), dict):
            raise ValueError("each effect must be {model, on, values}")
        e.setdefault("values", {})
        e.setdefault("on", True)
    patch.setdefault("name", "Patch")
    patch.setdefault("level", 100)
    if patch.get("device") not in ("g1on", "g1xon"):
        patch["device"] = "g1xon"
    return doc, patch


def _zoom_bpm(doc: dict) -> float | None:
    """The tempo the patch was made at. The pedal stores none; the site's file keeps it beside the patch."""
    v = doc.get("tempo")
    if v is None and isinstance(doc.get("recipe"), dict):
        v = (doc["recipe"].get("tempo") or {}).get("bpm") if isinstance(doc["recipe"].get("tempo"), dict) else None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 40 <= v <= 250 else None


def _zoom_dump(doc: dict, patch: dict, bpm: float | None = None) -> bytes:
    out = {"patch": patch}
    g = (doc.get("recipe") or {}).get("guitar") if isinstance(doc.get("recipe"), dict) else None
    if g:
        out["recipe"] = {"guitar": g}           # which guitar it was made for (Translate reads it)
    bpm = bpm if bpm is not None else _zoom_bpm(doc)
    if bpm is not None:
        out["tempo"] = bpm                      # not on the pedal: so the editor can move delays later
    return (json.dumps(out, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def _zoom_param(p: dict) -> dict:
    """How a Zoom parameter is shown and edited."""
    rng = p["range"]
    if p["name"] == "CAB" or rng == "See Table 1":
        opts = ["OFF"] + [n for n in CAB_NAMES if n != "OFF"]
        return {"options": opts, "unit": "", "min": None, "max": None, "step": 1}
    if p["name"] == "OUT" or rng == "See Table 2":
        return {"options": OUT_NAMES, "unit": "", "min": None, "max": None, "step": 1}
    m = re.fullmatch(r"(\d+)Hz~(\d+)kHz", rng.replace(" ", ""))
    if m:
        return {"options": None, "unit": "Hz", "min": float(m.group(1)), "max": float(m.group(2)) * 1000, "step": 1}
    nr = zw.numeric_range(rng)
    if nr:
        return {"options": None, "unit": "ms" if p["name"] in ("Time", "TimeL", "TimeR", "DELAY") else "",
                "min": nr[0], "max": nr[1], "step": 0.1 if "." in rng else 1}
    return {"options": zw.options(rng), "unit": "", "min": None, "max": None, "step": 1}


def _zoom_models(device: str) -> list[dict]:
    out = [{"name": m["name"], "category": m["category"], "type": m.get("tags", {}).get("type"), "confidence": "confirmed",
            "based_on": m.get("based_on")}
           for m in zw.CATALOG["models"]
           if m["name"] in zw.SENDABLE and not (device == "g1on" and m["name"] in zw.PEDAL_ONLY)]
    return out


def _zoom_sentence(model: dict, values: dict) -> str:
    t = model.get("tags", {}).get("type", "")
    based = f", based on the {model['based_on']}" if model.get("based_on") else ""
    if model["category"] == "Amp":
        g = model.get("tags", {}).get("gain")
        char = _an(f"{GAIN_WORDS[g]} amp") if isinstance(g, int) and g < len(GAIN_WORDS) else "an amp"
        bits = [f"{model['name']} is {char}{based}."]
        if isinstance(values.get("Gain"), (int, float)):
            bits.append(f"Gain {values['Gain']}.")
        cab = values.get("CAB")
        bits.append("No cab simulation (CAB OFF): for an amp or IR loader." if str(cab).upper() == "OFF"
                    else f"Cab: {cab}." if cab else "")
        if values.get("OUT"):
            bits.append(f"Output voiced for {values['OUT']}.")
        return " ".join(b for b in bits if b)
    kind = t.replace("-", " ") if t else model["category"].lower()
    return f"{model['name']}, {_an(kind)}{based}."


def zoom_describe(data: bytes) -> dict:
    doc, patch = _zoom_load(data)
    device = patch["device"]
    models = _zoom_models(device)
    blocks, findings = [], []
    effects = patch["effects"]
    for i, slot in enumerate(ZOOM_SLOTS):
        b = {"slot": slot, "role": "Effect", "on": False, "number": None, "confidence": "confirmed",
             "model": None, "based_on": None, "type": None, "category": None, "knobs": [], "sentence": "",
             "ctrl": False, "models": models + ([{"name": NONE, "category": "Remove", "confidence": "confirmed"}]
                                               if i < len(effects) else []), "empty": i >= len(effects)}
        if i >= len(effects):
            b["sentence"] = "Empty slot: pick an effect to add it here."
            b["models"] = models
            blocks.append(b)
            continue
        e = effects[i]
        m = zw.MODELS.get(e.get("model"))
        b["on"] = bool(e.get("on", True))
        if m is None:
            b["sentence"] = f"Effect '{e.get('model')}' isn't known to this site, so it can't be described or edited."
            b["model"] = str(e.get("model") or "?")
            findings.append({"level": "error", "where": slot, "text": f"unknown effect {e.get('model')!r}"})
            blocks.append(b)
            continue
        b.update(model=m["name"], based_on=m.get("based_on"), type=m.get("tags", {}).get("type"),
                 category=m["category"], role=m["category"])
        for k, p in enumerate(m["params"]):
            sc = _zoom_param(p)
            v = e["values"].get(p["name"])
            knob = {"index": k, "name": p["name"], "stored": v, "unit": sc["unit"], "min": sc["min"],
                    "max": sc["max"], "step": sc["step"], "options": sc["options"], "editable": True,
                    "confidence": "confirmed", "note": None}
            if sc["options"]:
                knob["value"] = sc["options"].index(v) if v in sc["options"] else -1
                knob["display"] = str(v) if v is not None else "not set"
            else:
                knob["value"] = v if isinstance(v, (int, float)) else sc["min"]
                knob["display"] = (f"{v:g}{(' ' + sc['unit']) if sc['unit'] else ''}" if isinstance(v, (int, float))
                                   else "not set")
                if isinstance(v, (int, float)) and not sc["min"] <= v <= sc["max"]:
                    findings.append({"level": "warning", "where": slot,
                                     "text": f"{p['name']} {v} is outside {sc['min']:g}-{sc['max']:g}"})
            if p.get("pedal"):
                knob["note"] = "the pedal can move this"
            b["knobs"].append(knob)
        b["sentence"] = _zoom_sentence(m, e["values"])
        if m["name"] not in zw.SENDABLE:
            b["fit_warning"] = "This effect's ID on the pedal isn't known yet, so the patch can't be sent with it."
            findings.append({"level": "error", "where": slot, "text": f"{m['name']} can't be sent to the pedal yet"})
        if device == "g1on" and m["name"] in zw.PEDAL_ONLY:
            findings.append({"level": "error", "where": slot, "text": f"{m['name']} needs the G1X On's pedal"})
        if not b["on"]:
            b["sentence"] += " Off in this patch."
        blocks.append(b)
    if len(patch["name"]) > zw.NAME_MAX:
        findings.append({"level": "warning", "where": "name", "text": f"longer than {zw.NAME_MAX} characters"})
    on = [x for x in blocks if x["on"] and x["model"]]
    amp = next((x for x in on if x["category"] == "Amp"), None)
    parts = []
    if amp:
        parts.append(f"{amp['model']}" + (f" ({amp['based_on']})" if amp["based_on"] else "") + " amp")
    others = [x["model"] for x in on if x is not amp]
    if others:
        parts.append("with " + ", ".join(others))
    name = "Zoom G1 On" if device == "g1on" else "Zoom G1X On"
    return {
        "device": "zoom", "device_id": "zoom-g1-on" if device == "g1on" else "zoom-g1x-on", "device_name": name,
        "name": patch["name"], "name_max": zw.NAME_MAX, "firmware": None, "tempo": _zoom_bpm(doc), "ext": "zoom.json",
        "made_for": (doc.get("recipe") or {}).get("guitar") if isinstance(doc.get("recipe"), dict) else None,
        "format": {"version": "Zoom patch (.zoom.json)",
                   "note": f"the {name} has no patch file of its own; this one is sent to the pedal over USB MIDI "
                           f"(Send to pedal)"},
        "summary": (" ".join(parts) or "No effects on") + f". {len(effects)} of {zw.SLOTS} effect slots used; "
                   f"patch level {patch.get('level', 100)}.",
        "blocks": blocks,
        "controls": {"lines": ["G1 On / G1X On patches don't store footswitch assignments: switch effects on "
                               "the pedal, or save a second patch."],
                     "note": "Knobs marked EXP are the ones the G1X On's expression pedal can control."},
        "findings": findings, "user_ir": None,
    }


def _zoom_set_model(patch: dict, i: int, want: str, changes: list[str]) -> None:
    device = patch["device"]
    effects = patch["effects"]
    slot = ZOOM_SLOTS[i]
    if want == NONE:
        if i < len(effects):
            changes.append(f"{slot}: removed {effects[i]['model']}")
            del effects[i]
        return
    m = zw.MODELS.get(want)
    if m is None or m["name"] not in zw.SENDABLE or (device == "g1on" and m["name"] in zw.PEDAL_ONLY):
        raise ValueError(f"{slot}: {want!r} isn't an effect this pedal can take")
    values = zw.default_values(m)
    if i < len(effects):
        old = effects[i]
        if old["model"] == want:
            return
        for keep in ("CAB", "OUT"):                  # amp to amp: keep the cab and output
            if keep in values and keep in old.get("values", {}):
                values[keep] = old["values"][keep]
        effects[i] = {"model": want, "on": old.get("on", True), "values": values}
        changes.append(f"{slot}: {old['model']} -> {want} (knobs reset to defaults)")
    else:
        effects.append({"model": want, "on": True, "values": values})
        changes.append(f"{slot if len(effects) - 1 == i else ZOOM_SLOTS[len(effects) - 1]}: added {want}")


def zoom_apply(data: bytes, edits: dict) -> tuple[bytes, list[str], list[str]]:
    if not isinstance(edits, dict):
        raise ValueError("edits must be an object")
    doc, patch = _zoom_load(data)
    changes: list[str] = []
    by_hand: list[str] = []
    if "name" in edits:
        name = _check_name(edits["name"], zw.NAME_MAX)
        if name != patch["name"]:
            changes.append(f"name '{patch['name']}' -> '{name}'")
            patch["name"] = name
    if edits.get("order") is not None:
        used = ZOOM_SLOTS[:len(patch["effects"])]
        order = edits["order"]
        if not isinstance(order, list) or sorted(map(str, order)) != sorted(used):
            raise ValueError("order must list each used slot once: " + ", ".join(used))
        new = [patch["effects"][ZOOM_SLOTS.index(n)] for n in order]
        if new != patch["effects"]:
            patch["effects"] = new
            changes.append("signal order: " + " > ".join(e["model"] or "?" for e in new))
    for slot, e in (edits.get("slots") or {}).items():
        if slot not in ZOOM_SLOTS or not isinstance(e, dict):
            raise ValueError(f"unknown slot {slot!r}")
        i = ZOOM_SLOTS.index(slot)
        if "model" in e:
            _zoom_set_model(patch, i, str(e["model"]), changes)
        if i >= len(patch["effects"]):
            if "on" in e or e.get("knobs"):
                raise ValueError(f"{slot} is empty: pick an effect first")
            continue
        eff = patch["effects"][i]
        if "on" in e and bool(e["on"]) != bool(eff.get("on", True)):
            eff["on"] = bool(e["on"])
            changes.append(f"{slot} {eff['model']}: {'on' if eff['on'] else 'off'}")
        if e.get("knobs"):
            m = zw.MODELS.get(eff["model"])
            if m is None:
                raise ValueError(f"{slot}: unknown effect, its knobs can't be edited")
            for key, val in e["knobs"].items():
                k = int(key)
                if not 0 <= k < len(m["params"]):
                    raise ValueError(f"{slot}: no knob {k}")
                p = m["params"][k]
                sc = _zoom_param(p)
                old = eff["values"].get(p["name"])
                if sc["options"]:
                    idx = int(val)
                    if not 0 <= idx < len(sc["options"]):
                        raise ValueError(f"{slot} {p['name']}: no option {idx}")
                    new = sc["options"][idx]
                else:
                    x = max(sc["min"], min(sc["max"], float(val)))
                    new = round(x, 1) if sc["step"] < 1 else int(round(x))
                if new != old:
                    eff["values"][p["name"]] = new
                    changes.append(f"{slot} {eff['model']} {p['name']}: {old} -> {new}")
    bpm = None
    if edits.get("bpm") is not None:
        bpm = _bpm_number(edits["bpm"])
        check_bpm(bpm)
        changes += _zoom_tempo(patch, bpm, _zoom_bpm(doc))
    if edits.get("fix"):
        ch, hand = zoom_fix(patch, str(edits["fix"]))
        changes += [f"fix: {c}" for c in ch]
        by_hand += hand
    return _zoom_dump(doc, patch, bpm), changes, by_hand


def _zoom_tempo(patch: dict, bpm: float, old_bpm: float | None = None) -> list[str]:
    """Zoom patches have no tempo: set each delay's Time to the note value it's nearest to, at the new BPM.
    The note value is read at the tempo the site's file remembers, else at 120 BPM."""
    was = old_bpm or 120
    out = []
    for i, e in enumerate(patch["effects"]):
        m = zw.MODELS.get(e["model"])
        if not m or m.get("tags", {}).get("type") != "delay":
            continue
        for p in m["params"]:
            if p["name"] in ("Time", "TimeL", "TimeR") and isinstance(e["values"].get(p["name"]), (int, float)):
                old = e["values"][p["name"]]
                div = nearest_division(old, was) or "1/4"
                lo, hi = zw.numeric_range(p["range"])
                new = int(round(max(lo, min(hi, delay_ms(div, bpm)))))
                if new != old:
                    e["values"][p["name"]] = new
                    out.append(f"{ZOOM_SLOTS[i]} {e['model']} {p['name']}: {old} -> {new} ms ({div} at {bpm:g} BPM"
                               + (")" if old_bpm else "; read as if it was set at 120 BPM: the Zoom stores no tempo)"))
    if not out:
        out.append(f"no delay with a time to move (Zoom patches store no tempo; {bpm:g} BPM noted)")
    return out


def _zoom_role(m: dict) -> str | None:
    if m["category"] == "Amp":
        return "amp"
    t = m.get("tags", {}).get("type", "")
    if TYPE_CLASS.get(t) == "drive" or t == "boost":
        return "drive"
    if TYPE_CLASS.get(t) == "modulation":
        return "mod"
    return {"compressor": "comp", "noise-gate": "gate", "delay": "delay", "reverb": "reverb"}.get(t)


def zoom_fix(patch: dict, complaint: str) -> tuple[list[str], list[str]]:
    fixes, scale = parse(complaint)
    if not fixes:
        raise ValueError(f"The quick fix doesn't understand '{complaint}'. It knows: {FIX_WORDS} (add 'a bit' or 'very').")
    effects = patch["effects"]
    changes, by_hand = [], []

    def nudge(e, m, key, delta) -> bool:
        for pname in ZOOM_KEYS.get(key, []):
            p = next((q for q in m["params"] if q["name"] == pname), None)
            if p is None:
                continue
            nr = zw.numeric_range(p["range"])
            v = e["values"].get(pname)
            if not nr or not isinstance(v, (int, float)):
                continue
            lo, hi = nr
            new = max(lo, min(hi, v + delta * (hi - lo) / 100))
            new = round(new, 1) if "." in p["range"] else int(round(new))
            if new != v:
                e["values"][pname] = new
                changes.append(f"{e['model']} {pname} {v} -> {new}")
            return True
        return False

    def add(model: str, at: int) -> dict | None:
        if len(effects) >= zw.SLOTS:
            return None
        e = {"model": model, "on": True, "values": zw.default_values(zw.MODELS[model])}
        effects.insert(at, e)
        changes.append(f"added {model} (slot {at + 1})")
        return e

    for f in fixes:
        for a in f.actions:
            kind = a[0]
            if kind == "knob":
                _, target, key, delta = a
                if key == "master":
                    key = "level"
                for e in effects:
                    m = zw.MODELS.get(e["model"])
                    if m and _zoom_role(m) == target and (e.get("on", True) or target == "amp"):
                        if key == "level":
                            continue                      # patch level below
                        if not nudge(e, m, key, delta * scale) and key in ("presence", "mid", "bass", "treble"):
                            by_hand.append(f"{e['model']} has no {key} knob")
            elif kind == "eq":
                _, freq, db = a
                db = math.copysign(math.floor(abs(db * scale) * 2 + 0.5) / 2, db)
                e = next((x for x in effects if x["model"] == "GraphicEQ" and x.get("on", True)), None)
                if e is None:
                    amp = next((i for i, x in enumerate(effects) if zw.MODELS.get(x["model"], {}).get("category") == "Amp"),
                               len(effects) - 1)
                    e = add("GraphicEQ", amp + 1)
                    if e is None:
                        by_hand.append(f"no free slot for an EQ: {freq:g} Hz {db:+g} dB by hand")
                        continue
                bands = [(p["name"], zw._freq(p["name"])) for p in zw.MODELS["GraphicEQ"]["params"] if zw._freq(p["name"])]
                name, _ = min(bands, key=lambda b: abs(math.log(b[1] / freq)))
                old = e["values"].get(name, 0) or 0
                new = int(max(-12, min(12, round(old + db))))
                if new != old:
                    e["values"][name] = new
                    changes.append(f"GraphicEQ {name} {old:+d} -> {new:+d} dB")
            elif kind == "cab":
                by_hand.append(f"cab {a[1].replace('_hz', '').replace('_', ' ')} {'+' if a[2] > 0 else ''}"
                               f"{round(a[2] * scale, -1):g} Hz: the Zoom's cabs have no cut knobs; use the GraphicEQ")
            elif kind == "level":
                old = patch.get("level", 100)
                new = int(max(0, min(120, round(old + a[1] * scale * 1.5))))
                if new != old:
                    patch["level"] = new
                    changes.append(f"patch level {old} -> {new}")
            elif kind == "gate":
                g = next((x for x in effects if _zoom_role(zw.MODELS.get(x["model"], {"category": ""})) == "gate"), None)
                if g and not g.get("on", True):
                    g["on"] = True
                    changes.append(f"{g['model']} switched on")
                elif not g and add("ZNR", 0) is None:
                    by_hand.append("no free slot for a noise gate (ZNR)")
    patch["name"] = _versioned(patch["name"], zw.NAME_MAX)
    return merge_changes(changes), sorted(set(by_hand))


# =============================================================================================
# Line 6 POD Go
# =============================================================================================
PODGO_ROLES = {"volume": "Volume pedal (built-in)", "wah": "Wah (built-in, EXP 1)", "fxloop": "FX Loop (built-in)",
               "amp": "Amp", "cab": "Cab", "ir": "Cab (IR)", "eq": "Preset EQ (built-in)", "looper": "Looper",
               "free": "Effect", "empty": "Free block"}
KNOB_10 = ("generic_knob", "raw_knob", "blend", "tilt", "amp_boost")
PERCENT = ("percent", "pan", "CabMicIr_Position")
MIC_NAMES = ["57 Dynamic", "409 Dynamic", "421 Dynamic", "30 Dynamic", "20 Dynamic", "121 Ribbon", "160 Ribbon",
             "4038 Ribbon", "414 Cond", "84 Cond", "67 Cond", "87 Cond", "47 Cond", "112 Dynamic", "12 Dynamic",
             "7 Dynamic"]
NEW_MICS = ["57 Dynamic", "421 Dynamic", "7 Dynamic", "906 Dynamic", "30 Dynamic", "121 Ribbon", "160 Ribbon",
            "4038 Ribbon", "84 Cond", "414 Cond", "47 FET", "67 Cond"]


def _slot_name(i: int) -> str:
    return f"Block {i + 1}"


def _pg_slot_index(slot: str) -> int:
    m = re.fullmatch(r"Block (\d+)", slot)
    if not m or not 1 <= int(m.group(1)) <= pgp.SLOTS:
        raise ValueError(f"unknown slot {slot!r}")
    return int(m.group(1)) - 1


def _pg_load(data: bytes) -> dict:
    if len(data) > MAX_FILE:
        raise ValueError("file is too big to be a POD Go preset")
    doc = pgp.load(data)
    keys = [k for k, _ in pgp.chain(doc)]
    if len(keys) != pgp.SLOTS:
        raise ValueError(f"a POD Go preset has {pgp.SLOTS} blocks; this one has {len(keys)}")
    return doc


def _pg_label(m: dict, src: dict) -> str:
    """Model names repeat between legacy and current models: tell them apart."""
    return m["name"] + (" (legacy)" if src.get(m["id"], {}).get("legacy") or m.get("legacy") else "")


def _pg_model_of(mid: str) -> dict | None:
    m = pgp.catalog().get(mid)
    if m:
        return m
    s = pgp.source_catalog().get(mid)
    if not s:
        return None
    return {"id": mid, "name": s["name"], "category": s.get("category", ""), "legacy": s.get("legacy", False),
            "based_on": None, "tags": {},
            "params": [{k: p.get(k) for k in ("symbolicID", "name", "min", "max", "default", "valueType", "displayType")}
                       for p in s["params"]]}


def _pg_choices(role: str) -> list[dict]:
    src = pgp.source_catalog()
    cat = pgp.catalog().values()
    if role == "wah":
        ms = [m for m in cat if m["category"] == "wah"]
    elif role == "amp":
        ms = [m for m in cat if m["category"] == "amp"]
    elif role in ("cab", "ir"):
        ms = [m for m in cat if m["category"] in ("cabmicirs", "cab")]
        ir = _pg_model_of("HD2_ImpulseResponse1024Mono")
        if ir:
            ms.append({**ir, "category": "IR"})
    elif role == "eq":
        ms = [m for m in cat if m["id"].startswith("HD2_EQ_STATIC")]
    elif role in ("free", "empty"):
        ms = [m for m in cat if m["category"] in podgo_write.FREE_CATEGORIES and not m["id"].startswith("HD2_EQ_STATIC")]
    else:
        return []
    names = {"cabmicirs": "Cab (with mic)", "cab": "Cab (legacy)", "pitch-synth": "Pitch",
             "distortion": "Drive"}
    return sorted(({"name": _pg_label(m, src), "category": names.get(m["category"], m["category"].title()),
                    "type": m.get("tags", {}).get("type"), "confidence": "confirmed", "id": m["id"],
                    "based_on": m.get("based_on")} for m in ms),
                  key=lambda x: (x["category"], x["name"]))


def _pg_knob(p: dict, raw, mid: str) -> dict:
    dt, vt = p.get("displayType") or "", p["valueType"]
    k = {"name": p["name"], "stored": raw, "unit": "", "options": None, "editable": True, "confidence": "confirmed",
         "note": None, "step": 1, "min": None, "max": None}
    if raw is None:
        raw = p["default"]
    if vt == 2 or isinstance(p["min"], bool):
        k.update(options=["Off", "On"], value=1 if raw else 0, display="On" if raw else "Off")
        return k
    if dt in ("cabMICir", "cabMICirBass"):
        names = NEW_MICS if p["max"] <= 11 else MIC_NAMES
        k.update(options=names[: int(p["max"]) + 1], value=int(raw), display=names[int(raw)] if int(raw) < len(names) else str(raw),
                 note="mic order from the manual's table (to confirm on a POD Go)")
        return k
    if vt == 0:
        k.update(min=p["min"], max=p["max"], value=int(raw), display=str(int(raw)), step=1,
                 note=f"choice {int(raw) - int(p['min']) + 1} of {int(p['max']) - int(p['min']) + 1} in its list")
        return k
    lo, hi = float(p["min"]), float(p["max"])
    if dt in KNOB_10:
        f, unit, step, dec = 10, "", 0.1, 1
    elif dt in PERCENT:
        f, unit, step, dec = 100, "%", 1, 0
    elif dt.startswith("time_ms") or dt == "time_ms":
        f, unit, step, dec = 1000, "ms", 1, 0
    elif dt.startswith("time_sec"):
        f, unit, step, dec = 1, "s", 0.1, 1
    elif dt in ("volume",):
        f, unit, step, dec = 1, "dB", 0.1, 1
    elif dt == "cents":
        f, unit, step, dec = 1, "cents", 1, 0
    elif "cut" in dt or dt == "frequency":
        f, unit, step, dec = 1, "Hz", 1, 0
    elif "Distance" in dt or dt == "cab_mic_distance":
        f, unit, step, dec = 1, "in", 0.5, 1
    elif "Angle" in dt:
        f, unit, step, dec = 1, "°", 1, 0
    else:
        f, unit, step, dec = 1, "", 0.01 if hi <= 1 else 0.1, 2
    v = round(float(raw) * f, dec)
    k.update(min=round(lo * f, dec), max=round(hi * f, dec), value=v, step=step, unit=unit, factor=f)
    shown = f"{v:g}{(' ' + unit) if unit and unit != '%' else unit}"
    if "cut" in dt and ((dt.endswith("low_cut") and float(raw) <= lo + 0.5) or (dt.endswith("high_cut") and float(raw) >= hi - 0.5)):
        shown += " (off)"
    k["display"] = shown
    return k


def _pg_params(model: dict) -> list[dict]:
    return [p for p in model["params"] if not p["symbolicID"].startswith("@")]


def podgo_describe(data: bytes) -> dict:
    doc = _pg_load(data)
    tone = doc["data"]["tone"]
    fs = tone.get("footswitch", {}).get("dsp0", {})
    ctl = tone.get("controller", {}).get("dsp0", {})
    src = pgp.source_catalog()
    blocks, findings = [], []
    free_used = 0
    dsp_total = 0.0
    for i, (key, b) in enumerate(pgp.chain(doc)):
        slot = _slot_name(i)
        mid = b.get("@model")
        role = pgp.role(mid) if mid else "empty"
        blk = {"slot": slot, "key": key, "role": PODGO_ROLES.get(role, "Block"), "on": bool(b.get("@enabled", True)) if mid else False,
               "number": None, "confidence": "confirmed", "model": None, "based_on": None, "type": None,
               "category": None, "knobs": [], "sentence": "", "ctrl": False, "empty": not mid,
               "models": _pg_choices(role) + ([{"name": NONE, "category": "Remove", "confidence": "confirmed"}]
                                              if role == "free" else [])}
        if not mid:
            blk["sentence"] = "Free block: pick an effect to put it here (POD Go has four free blocks)."
            blocks.append(blk)
            continue
        m = _pg_model_of(mid)
        dsp_total += src.get(mid, {}).get("dsp_load") or 0
        if role == "free":
            free_used += 1
        if m is None:
            blk.update(model=mid, sentence=f"Model {mid} isn't in POD Go Edit's 2.50 list; it's kept as it is.")
            findings.append({"level": "warning", "where": slot, "text": f"unknown model {mid}"})
            blocks.append(blk)
            continue
        blk.update(model=_pg_label(m, src), based_on=m.get("based_on"), type=m.get("tags", {}).get("type"),
                   category=m.get("category"), id=mid)
        f = fs.get(key, {})
        if f.get("@fs_index"):
            blk["ctrl"] = True
            blk["switch"] = "toe switch" if f["@fs_index"] == pgp.TOE_SWITCH else f"FS{f['@fs_index']}"
        for k, p in enumerate(_pg_params(m)):
            knob = _pg_knob(p, b.get(p["symbolicID"]), mid)
            knob["index"] = k
            if p["symbolicID"] in ctl.get(key, {}):
                c = ctl[key][p["symbolicID"]].get("@controller")
                who = {pgp.EXP1: "EXP 1", pgp.EXP2: "EXP 2", pgp.SNAPSHOT_CONTROLLER: "snapshots"}.get(c, f"controller {c}")
                knob["note"] = f"moved by {who}" + (f"; {knob['note']}" if knob["note"] else "")
            blk["knobs"].append(knob)
        blk["sentence"] = _pg_sentence(m, blk, role)
        if not blk["on"]:
            blk["sentence"] += (f" Off when the preset loads; {blk['switch']} turns it on." if blk.get("switch")
                                else " Off in this preset.")
        blocks.append(blk)
    d = pgp.describe(doc)
    if dsp_total > podgo_write.DSP_WARN:
        findings.append({"level": "warning", "where": "DSP", "text": f"blocks add up to about {dsp_total:.0f} on POD Go "
                         f"Edit's scale; the fullest stock presets reach ~79"})
    if free_used > pgp.FREE_SLOTS:
        findings.append({"level": "info", "where": "layout", "text": f"{free_used} effect blocks (stock presets have "
                         f"{pgp.FREE_SLOTS} free blocks plus the built-ins)"})
    if len(d["name"]) > pgp.NAME_MAX:
        findings.append({"level": "warning", "where": "name", "text": f"longer than {pgp.NAME_MAX} characters"})
    lines = []
    for b in blocks:
        if b.get("switch"):
            lines.append(f"{b['switch']}: {b['model']} on/off")
        for kn in b["knobs"]:
            if kn["note"] and kn["note"].startswith("moved by"):
                lines.append(f"{kn['note'].split(';')[0][9:]} moves {b['model']} {kn['name']}")
    on = [b for b in blocks if b["on"] and b["model"] and not b["role"].startswith(("Volume", "FX Loop"))]
    amp = next((b for b in on if b["role"] == "Amp"), None)
    parts = []
    if amp:
        parts.append(f"{amp['model']}" + (f" ({amp['based_on']})" if amp["based_on"] else "") + " amp")
    others = [b["model"] for b in on if b is not amp]
    if others:
        parts.append("with " + ", ".join(others))
    ir = next((b for b in blocks if b.get("id", "").startswith("HD2_ImpulseResponse")), None)
    ir_slot = None
    if ir:
        idx = next((k["value"] for k in ir["knobs"] if k["name"] in ("IR Select", "Index") or "Index" in k["name"]), None)
        ir_slot = {"slot": idx, "name": f"IR slot {idx}" if idx is not None else "an IR"}
    return {
        "device": "podgo", "device_id": "podgo", "device_name": "Line 6 POD Go", "name": d["name"],
        "name_max": pgp.NAME_MAX, "firmware": d["firmware"], "tempo": d["tempo"], "ext": "pgp",
        "format": {"version": f"POD Go Edit preset (.pgp), firmware {d['firmware']}",
                   "note": "import it with POD Go Edit"},
        "summary": (" ".join(parts) or "No blocks on") + f". {free_used} of {pgp.FREE_SLOTS} free blocks used; "
                   f"DSP about {dsp_total:.0f}; {d['tempo']:g} BPM.",
        "blocks": blocks,
        "controls": {"lines": lines or ["No footswitch or pedal assignments."],
                     "note": "Footswitches and pedals as stored in the preset; snapshots are kept as they are."},
        "findings": findings, "user_ir": ir_slot,
    }


def _pg_sentence(m: dict, blk: dict, role: str) -> str:
    based = f", based on the {m['based_on']}" if m.get("based_on") and m["based_on"] != "Line 6 Original" else \
        ", a Line 6 original" if m.get("based_on") == "Line 6 Original" else ""
    t = m.get("tags", {}).get("type", "")
    if role == "volume":
        return "The volume pedal (EXP 2). The toe switch turns the wah on and off."
    if role == "fxloop":
        return "The effects loop, for outboard gear; off unless something is plugged into Send/Return."
    if m.get("category") == "amp":
        g = m.get("tags", {}).get("gain")
        char = _an(f"{GAIN_WORDS[g]} amp") if isinstance(g, int) and g < len(GAIN_WORDS) else "an amp"
        drive = next((k for k in blk["knobs"] if k["name"] in ("Drive", "Gain")), None)
        return f"{m['name']} is {char}{based}." + (f" Drive {drive['display']}." if drive else "")
    if m["id"].startswith("HD2_ImpulseResponse"):
        return "An impulse response: the IR loaded in that slot with POD Go Edit is the cab."
    if role in ("cab",):
        return f"{m['name']} cabinet{based}."
    kind = t.replace("-", " ") if t else (m.get("category") or "effect")
    return f"{m['name']}, {_an(kind)}{based}."


def _pg_raw(p: dict, knob: dict, val) -> object:
    """A display value from the editor -> the stored value."""
    if knob["options"]:
        idx = int(val)
        if not 0 <= idx < len(knob["options"]):
            raise ValueError(f"{p['name']}: no option {idx}")
        return bool(idx) if p["valueType"] == 2 or isinstance(p["min"], bool) else idx
    x = float(val)
    if p["valueType"] == 0:
        return int(max(p["min"], min(p["max"], round(x))))
    f = knob.get("factor", 1)
    return round(max(float(p["min"]), min(float(p["max"]), x / f)), 6)


def _pg_new_block(mid: str, on: bool) -> dict:
    m = _pg_model_of(mid)
    vals = podgo_write.defaults(m)
    return {"@model": mid, "@type": podgo_write.block_type(m), "@enabled": on, "@no_snapshot_bypass": False, **vals}


def _pg_set_state(tone: dict, key: str, on: bool | None, remove: bool = False) -> None:
    """Keep footswitches and snapshots in step with a block's on/off (or its removal)."""
    fs = tone.get("footswitch", {}).get("dsp0", {})
    if remove:
        fs.pop(key, None)
        tone.get("controller", {}).get("dsp0", {}).pop(key, None)
    elif key in fs and on is not None:
        fs[key]["@fs_enabled"] = on
    cur = tone.get("global", {}).get("@current_snapshot", 0)
    for i in range(4):
        snap = tone.get(f"snapshot{i}")
        if not isinstance(snap, dict):
            continue
        blocks = snap.setdefault("blocks", {}).setdefault("dsp0", {})
        if remove:
            blocks[key] = True
            for c in snap.get("controllers", {}).values():
                if isinstance(c, dict):
                    c.pop(key, None)
        elif i == cur and on is not None:
            blocks[key] = on
        elif key not in blocks:
            blocks[key] = True


def _pg_reorder(doc: dict, order) -> list[str]:
    """Move blocks: order lists "Block 1".."Block 10" (current names) in the new signal order.
    Keys are renumbered to match positions, and every place that names a block (footswitches,
    pedal and snapshot assignments, the editor cursor) follows its block."""
    names = [_slot_name(i) for i in range(pgp.SLOTS)]
    if not isinstance(order, list) or sorted(map(str, order)) != sorted(names):
        raise ValueError(f"order must list each of the {pgp.SLOTS} blocks once")
    chain = pgp.chain(doc)
    seq = [chain[_pg_slot_index(n)] for n in order]
    if [k for k, _ in seq] == [k for k, _ in chain]:
        return []
    rename = {old: f"block{i}" for i, (old, _) in enumerate(seq)}
    tone = doc["data"]["tone"]

    def remap(d: dict) -> dict:
        return {rename.get(k, k): v for k, v in d.items()}

    def walk(node):
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if k == "dsp0" and isinstance(v, dict):
                    node[k] = remap(v)
                walk(node[k])
    dsp = tone["dsp0"]
    others = {k: v for k, v in dsp.items() if k not in rename}
    tone["dsp0"] = {**others, **{rename[old]: {**b, "@position": i} for i, (old, b) in enumerate(seq)}}
    for k, v in tone.items():
        if k != "dsp0":
            walk(v)
    g = tone.get("global", {})
    if g.get("@cursor_group") in rename:
        g["@cursor_group"] = rename[g["@cursor_group"]]
    return ["signal order: " + " > ".join(pgp.model_name(b["@model"]) for _, b in seq if b.get("@model"))]


def podgo_apply(data: bytes, edits: dict) -> tuple[bytes, list[str], list[str]]:
    if not isinstance(edits, dict):
        raise ValueError("edits must be an object")
    doc = _pg_load(data)
    tone = doc["data"]["tone"]
    dsp = tone["dsp0"]
    src = pgp.source_catalog()
    changes: list[str] = []
    by_hand: list[str] = []
    if "name" in edits:
        name = _check_name(edits["name"], pgp.NAME_MAX)
        if name != doc["data"]["meta"].get("name"):
            changes.append(f"name '{doc['data']['meta'].get('name')}' -> '{name}'")
            doc["data"]["meta"]["name"] = name
    if edits.get("order") is not None:
        changes += _pg_reorder(doc, edits["order"])
    chain = pgp.chain(doc)
    for slot, e in (edits.get("slots") or {}).items():
        if not isinstance(e, dict):
            raise ValueError(f"unknown slot {slot!r}")
        i = _pg_slot_index(slot)
        key, b = chain[i]
        mid = b.get("@model")
        role = pgp.role(mid) if mid else "empty"
        if "model" in e:
            want = str(e["model"])
            if want == NONE:
                if role != "free":
                    raise ValueError(f"{slot}: only effect blocks can be removed (this is the {PODGO_ROLES[role]})")
                dsp[key] = pgp.empty(b["@position"])
                _pg_set_state(tone, key, None, remove=True)
                changes.append(f"{slot}: removed {pgp.model_name(mid)}")
                chain = pgp.chain(doc)
                key, b = chain[i]
                mid, role = None, "empty"
            else:
                choice = next((c for c in _pg_choices(role) if c["name"] == want), None)
                if choice is None:
                    raise ValueError(f"{slot}: {want!r} doesn't fit the {PODGO_ROLES.get(role, role)} on a POD Go")
                if role == "empty":
                    used = sum(1 for _, x in chain if x.get("@model") and pgp.role(x["@model"]) == "free")
                    if used >= pgp.FREE_SLOTS:
                        raise ValueError(f"all {pgp.FREE_SLOTS} free blocks are used: remove an effect first")
                if choice["id"] != mid:
                    new = _pg_new_block(choice["id"], bool(b.get("@enabled", True)) if mid else True)
                    new["@position"] = b.get("@position", i)
                    dsp[key] = new
                    fsd = tone.setdefault("footswitch", {}).setdefault("dsp0", {})
                    if key in fsd:
                        fsd[key]["@fs_label"] = choice["name"][:16]
                    old_ctl = tone.get("controller", {}).get("dsp0", {}).get(key, {})
                    if old_ctl and role not in ("wah", "volume"):
                        tone["controller"]["dsp0"].pop(key, None)
                        changes.append(f"{slot}: pedal/snapshot knob assignments removed (they were for the old model)")
                    _pg_set_state(tone, key, new["@enabled"])
                    changes.append(f"{slot}: {pgp.model_name(mid) if mid else 'empty'} -> {choice['name']} "
                                   f"(knobs at defaults)")
                    chain = pgp.chain(doc)
                    key, b = chain[i]
                    mid, role = b["@model"], pgp.role(b["@model"])
        if not mid:
            if "on" in e or e.get("knobs"):
                raise ValueError(f"{slot} is empty: pick an effect first")
            continue
        if "on" in e and bool(e["on"]) != bool(b.get("@enabled", True)):
            b["@enabled"] = bool(e["on"])
            _pg_set_state(tone, key, b["@enabled"])
            changes.append(f"{slot} {pgp.model_name(mid)}: {'on' if b['@enabled'] else 'off'}")
        if e.get("knobs"):
            m = _pg_model_of(mid)
            if m is None:
                raise ValueError(f"{slot}: unknown model, its knobs can't be edited")
            params = _pg_params(m)
            for kk, val in e["knobs"].items():
                k = int(kk)
                if not 0 <= k < len(params):
                    raise ValueError(f"{slot}: no knob {k}")
                p = params[k]
                knob = _pg_knob(p, b.get(p["symbolicID"]), mid)
                new = _pg_raw(p, knob, val)
                old = b.get(p["symbolicID"], p["default"])
                if new != old:
                    b[p["symbolicID"]] = new
                    after = _pg_knob(p, new, mid)["display"]
                    changes.append(f"{slot} {pgp.model_name(mid)} {p['name']}: {knob['display']} -> {after}")
    if edits.get("bpm") is not None:
        bpm = _bpm_number(edits["bpm"])
        check_bpm(bpm)
        changes += _pg_tempo(doc, bpm)
    if edits.get("fix"):
        ch, hand = podgo_fix(doc, str(edits["fix"]))
        changes += [f"fix: {c}" for c in ch]
        by_hand += hand
    doc["data"]["meta"]["modifieddate"] = doc["data"]["meta"].get("modifieddate", 0)
    return pgp.dumps(doc), changes, by_hand


def _pg_tempo(doc: dict, bpm: float) -> list[str]:
    tone = doc["data"]["tone"]
    old = float(tone["global"].get("@tempo") or 120)
    out = []
    if round(bpm, 1) == round(old, 1):
        return out
    tone["global"]["@tempo"] = bpm
    for i in range(4):
        if isinstance(tone.get(f"snapshot{i}"), dict) and "@tempo" in tone[f"snapshot{i}"]:
            tone[f"snapshot{i}"]["@tempo"] = bpm
    out.append(f"tempo {old:g} -> {bpm:g} BPM")
    for i, (key, b) in enumerate(pgp.chain(doc)):
        m = _pg_model_of(b.get("@model", "")) if b.get("@model") else None
        if not m or "Time" not in b or m.get("tags", {}).get("type") != "delay" or b.get("TempoSync1"):
            continue
        p = next(p for p in m["params"] if p["symbolicID"] == "Time")
        sec = p["max"] <= 10
        ms = b["Time"] * 1000 if sec else b["Time"]
        div = nearest_division(ms, old)
        if not div:
            continue
        new_ms = delay_ms(div, bpm)
        new = round(max(p["min"], min(p["max"], new_ms / 1000 if sec else new_ms)), 3)
        b["Time"] = new
        out.append(f"{_slot_name(i)} {m['name']} Time: {ms:.0f} -> {new_ms:.0f} ms ({div} note)")
    return out


def podgo_fix(doc: dict, complaint: str) -> tuple[list[str], list[str]]:
    fixes, scale = parse(complaint)
    if not fixes:
        raise ValueError(f"The quick fix doesn't understand '{complaint}'. It knows: {FIX_WORDS} (add 'a bit' or 'very').")
    tone = doc["data"]["tone"]
    fs = tone.get("footswitch", {}).get("dsp0", {})
    changes, by_hand = [], []

    def blocks():
        for i, (key, b) in enumerate(pgp.chain(doc)):
            m = _pg_model_of(b["@model"]) if b.get("@model") else None
            if m:
                yield i, key, b, m

    def role_of(m) -> str | None:
        if m.get("category") == "amp":
            return "amp"
        t = m.get("tags", {}).get("type", "")
        if TYPE_CLASS.get(t) == "drive" or t == "boost":
            return "drive"
        if TYPE_CLASS.get(t) == "modulation":
            return "mod"
        return {"compressor": "comp", "noise-gate": "gate", "delay": "delay", "reverb": "reverb"}.get(t)

    def nudge(i, b, m, key, delta) -> bool:
        kind = "amp" if m.get("category") == "amp" else podgo_write.kind_of(m.get("tags", {}).get("type", ""))
        params = {p["symbolicID"]: p for p in m["params"]}
        for pid in podgo_write.KEYS.get(kind, {}).get(key, []) + (["Master"] if key == "master" else []):
            if pid not in params:
                continue
            p = params[pid]
            if p["valueType"] != 1 or isinstance(p["min"], bool):
                continue
            raw = b.get(pid, p["default"])
            neutral = unconvert(key if key != "master" else "gain", raw, p)
            if neutral is None or isinstance(neutral, bool):
                continue
            new = podgo_write.convert(key if key != "master" else "gain", max(0, min(100, neutral + delta)), p)
            if new is None or isinstance(new, bool):
                continue
            if new != raw:
                b[pid] = new
                before, after = _pg_knob(p, raw, m["id"])["display"], _pg_knob(p, new, m["id"])["display"]
                changes.append(f"{_slot_name(i)} {m['name']} {p['name']} {before} -> {after}")
            return True
        return False

    for f in fixes:
        for a in f.actions:
            kind = a[0]
            if kind == "knob":
                _, target, key, delta = a
                for i, k, b, m in list(blocks()):
                    if role_of(m) == target and (b.get("@enabled", True) or target == "amp"):
                        if not nudge(i, b, m, key, delta * scale) and key in ("presence", "mid", "bass", "treble"):
                            by_hand.append(f"{m['name']} has no {key} knob")
            elif kind == "eq":
                _, freq, db = a
                db = math.copysign(math.floor(abs(db * scale) * 2 + 0.5) / 2, db)
                eqs = [(i, k, b, m) for i, k, b, m in blocks() if m["id"].startswith(("HD2_EQ", "HD2_EQ_STATIC"))
                       or m.get("category") == "eq"]
                on = [x for x in eqs if x[2].get("@enabled", True)]
                target = next((x for x in on if "1kHz" in x[2]), None)
                if target is None:
                    static = next((x for x in eqs if x[3]["id"].startswith("HD2_EQ_STATIC")), None)
                    if static and not static[2].get("@enabled", True) and not fs.get(static[1], {}).get("@fs_index") \
                            or static and static[2].get("@enabled", True) and _flat(static[2]):
                        i, k, b, m = static
                        gid = next(c["id"] for c in _pg_choices("eq") if c["name"].startswith("10 Band Graphic"))
                        if b["@model"] != gid:
                            new = _pg_new_block(gid, True)
                            new["@position"] = b["@position"]
                            tone["dsp0"][k] = new
                            changes.append(f"{_slot_name(i)}: Preset EQ set to a flat 10 Band Graphic")
                        else:
                            tone["dsp0"][k]["@enabled"] = True
                        _pg_set_state(tone, k, True)
                        target = (i, k, tone["dsp0"][k], _pg_model_of(gid))
                if target is None:
                    by_hand.append(f"EQ: {freq:g} Hz {db:+g} dB by hand (the Preset EQ is in use or switched)")
                    continue
                i, k, b, m = target
                n, _f = min(podgo_write.GRAPHIC_BANDS, key=lambda x: abs(math.log(x[1] / freq)))
                old = float(b.get(n, 0))
                new = round(max(-12.0, min(12.0, old + db)), 1)
                if new != old:
                    b[n] = new
                    changes.append(f"{_slot_name(i)} 10 Band Graphic {n.replace('p', '.')}: {old:+g} -> {new:+g} dB")
            elif kind == "cab":
                _, key, delta, default = a
                pid = "LowCut" if key == "low_cut_hz" else "HighCut"
                hit = False
                for i, k, b, m in blocks():
                    if m.get("category") not in ("cab", "cabmicirs") and not m["id"].startswith("HD2_ImpulseResponse"):
                        continue
                    p = next((x for x in m["params"] if x["symbolicID"] == pid), None)
                    if not p:
                        continue
                    hit = True
                    old = float(b.get(pid, p["default"]))
                    base = default if (pid == "HighCut" and old >= 19999) or (pid == "LowCut" and old <= 20.5) else old
                    new = round(max(p["min"], min(p["max"], base + delta * scale)), 1)
                    if new != old:
                        b[pid] = new
                        changes.append(f"{_slot_name(i)} {m['name']} {p['name']} {old:g} -> {new:g} Hz")
                if not hit:
                    by_hand.append(f"no cab block to set the {pid} on")
            elif kind == "level":
                out = tone["dsp0"].setdefault("output", {})
                old = float(out.get("gain", 0))
                new = round(max(-60.0, min(12.0, old + a[1] * scale * 0.15)), 1)
                if new != old:
                    out["gain"] = new
                    changes.append(f"preset output {old:+g} -> {new:+g} dB")
            elif kind == "gate":
                inp = tone["dsp0"].setdefault("input", {})
                if not inp.get("noiseGate"):
                    inp["noiseGate"] = True
                    inp.setdefault("threshold", -48.0)
                    changes.append(f"input noise gate on (threshold {inp['threshold']:g} dB)")
    meta = doc["data"]["meta"]
    meta["name"] = _versioned(meta.get("name", "Preset"), pgp.NAME_MAX)
    return merge_changes(changes), sorted(set(by_hand))


def _flat(b: dict) -> bool:
    gains = [v for k, v in b.items() if not k.startswith("@") and ("Gain" in k or k.endswith("Hz"))]
    return all(abs(float(v)) < 0.05 for v in gains if isinstance(v, (int, float)) and not isinstance(v, bool))


# =============================================================================================
def describe(data: bytes, device: str) -> dict:
    return zoom_describe(data) if device == "zoom" else podgo_describe(data)


def apply(data: bytes, edits: dict, device: str) -> tuple[bytes, list[str], list[str]]:
    return zoom_apply(data, edits) if device == "zoom" else podgo_apply(data, edits)
