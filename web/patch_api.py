"""Website logic for #15: an uploaded Ampero patch -> plain-English breakdown -> tweaks -> new file.

Plain functions over bytes and dicts, so the HTTP layer (web/server.py) stays thin.
  describe(data, firmware)        -> breakdown dict (JSON-ready)
  apply(data, edits, firmware)    -> (new bytes, changes, to do by hand)
  meta()                          -> firmwares, quick-fix list

Edits (all optional, applied in this order):
  {"name": "WP Rhythm",
   "slots": {"DLY": {"model": "Pure Eko", "on": true, "knobs": {"0": 35}}},
   "order": ["FX1", "FX2", "AMP", ...],  # the new signal order: each of the 9 slots once
   "bpm": 72,                     # moves delays that sit on a note value (ampero/retempo.py)
   "fix": "a bit harsh"}          # quick fix (recipe/fix.py)
Knob values are display values (what the device shows: 0-100, ms, dB...), not stored ones.
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("ampero", "recipe", "guitars"):
    sys.path.insert(0, str(ROOT / d))
from check import check, stored_range  # noqa: E402
from fix import FIXES, fix_patch  # noqa: E402
from prst import (CURVES, FIRMWARES, IDS, NAME_MAX, OLDER_FORMATS, SLOT_NAMES, Patch,  # noqa: E402
                  identify, load_catalog)
from retempo import SYNC_FOR, retempo_patch  # noqa: E402
from tempo import check_bpm, delay_ms, nearest_division  # noqa: E402

def _bpm_number(v) -> float:
    """The tempo as a number, with a plain message for text like 'abc' (not Python's own)."""
    try:
        bpm = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"the tempo must be a number of beats per minute (40-250), not {str(v)[:20]!r}") from None
    if bpm != bpm:                       # NaN
        raise ValueError("the tempo must be a number of beats per minute (40-250)")
    return bpm

from validate import TAXONOMY  # noqa: E402
from write import _opts, default_value, number_index  # noqa: E402

# What the editor needs to know about the device, next to every Ampero breakdown.
DEVICE_INFO = {"device": "ampero", "device_id": "ampero", "device_name": "Hotone Ampero MP-100",
               "name_max": NAME_MAX, "ext": "prst"}

FIX_EXAMPLES = {"harsh": "too harsh", "fizzy": "fizzy", "dark": "too dark", "boomy": "too boomy",
                "muddy": "muddy", "thin": "too thin", "honky": "honky", "scooped": "lost in the mix",
                "gain_down": "too much gain", "gain_up": "more gain", "reverb_down": "too much reverb",
                "reverb_up": "more reverb", "delay_down": "too much delay", "delay_up": "more delay",
                "noisy": "too noisy", "squashed": "too squashed", "loud": "too loud", "quiet": "too quiet"}
VERSION_OFF = 0x0C
TEMPO_OFF = 0x1B8
MAX_FILE = 64 * 1024
SYNC_STEP = 398
TAP_DIVIDE = ["1/1", "1/2", "1/2D", "1/2T", "1/4", "1/4D", "1/4T", "1/8", "1/8D", "1/8T", "1/16"]
TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
SLOT_ROLE = {"FX1": "Effect 1", "FX2": "Effect 2", "AMP": "Amp", "NR": "Noise gate", "CAB": "Cabinet",
             "EQ": "EQ", "FX3": "Effect 3", "DLY": "Delay", "RVB": "Reverb"}
GAIN_WORDS = ["clean", "edge-of-breakup", "crunch", "high-gain", "extreme high-gain"]
EDITABLE = ("confirmed", "likely")


@lru_cache(maxsize=None)
def _catalog(firmware: str):
    return load_catalog(firmware)


@lru_cache(maxsize=None)
def _ids():
    return json.loads(IDS.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _numbers(firmware: str):
    return number_index(_catalog(firmware), _ids())


def _firmware(firmware: str) -> str:
    if firmware not in FIRMWARES:
        raise ValueError(f"unknown firmware {firmware!r}; known: {', '.join(FIRMWARES)}")
    return firmware


def _decode(data: bytes) -> Patch:
    if len(data) > MAX_FILE:
        raise ValueError("file is too big to be an Ampero patch")
    if not data:
        raise ValueError("that file is empty (0 bytes): download or export the patch again")
    try:
        return Patch.decode(data)
    except Exception as e:  # struct.error, bad names, short files...
        why = str(e)
        if "shorter" in why or isinstance(e, (EOFError, IndexError)) or "unpack" in why:
            raise ValueError("that .prst file is cut short (maybe a download or copy didn't finish): "
                             "get the patch again from Ampero Editor or the person who sent it") from None
        raise ValueError("that file isn't an Ampero patch (.prst): export the patch from Ampero Editor and open that file") from None


# --- knobs --------------------------------------------------------------------
def knob_scale(param: dict) -> dict:
    """How a knob is stored: min/max stored values, display offset and unit, options, editability."""
    rng = (param.get("range") or "").replace(" ", "")
    sr = stored_range(param.get("range"))
    info = {"unit": "", "offset": 0, "options": None, "min": None, "max": None,
            "confidence": sr[2] if sr else "unknown"}
    if sr:
        info["min"], info["max"] = sr[0], sr[1]
    opts = _opts(rng)
    if opts:
        info["options"] = opts
    elif "ms" in rng:
        info["unit"] = "ms"
    elif rng in ("-12dB~+12dB", "±12dB"):
        info["unit"], info["offset"] = "dB", -12
    else:
        m = re.fullmatch(r"-(\d+)(Cents)?~(?:0~)?\+\d+(?:Cents)?", rng)
        if m:
            info["offset"], info["unit"] = -int(m.group(1)), "cents" if m.group(2) else ""
    info["editable"] = sr is not None and info["confidence"] in EDITABLE
    return info


def show(value: int, scale: dict) -> str:
    if scale["options"]:
        return scale["options"][value] if 0 <= value < len(scale["options"]) else f"option {value}?"
    v = value + scale["offset"]
    sign = "+" if scale["offset"] and v > 0 else ""
    return f"{sign}{v}{(' ' + scale['unit']) if scale['unit'] else ''}"


def an(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def level_word(v: int) -> str:
    return ("very low", "low", "medium", "high", "very high")[min(4, max(0, (v - 1) // 20))] if v else "zero"


# --- breakdown ----------------------------------------------------------------
def _knobs(slot_name: str, s, model: dict, tempo: int) -> list[dict]:
    names = [q["name"] for q in model["params"]]
    values = s.knobs(len(names))
    sync_on = set()
    for t, syncs in SYNC_FOR.items():
        for n in syncs:
            if t in names and n in names and names.index(n) < len(values) and values[names.index(n)]:
                sync_on.add(t)
    out = []
    for i, (q, v) in enumerate(zip(model["params"], values)):
        sc = knob_scale(q)
        k = {"index": i, "name": q["name"], "stored": v, "value": v + sc["offset"], "display": show(v, sc),
             "min": None if sc["min"] is None else sc["min"] + sc["offset"],
             "max": None if sc["max"] is None else sc["max"] + sc["offset"],
             "unit": sc["unit"], "options": sc["options"], "editable": sc["editable"],
             "confidence": sc["confidence"], "note": None}
        if q["name"] in sync_on:
            k["editable"] = False
            idx = v // SYNC_STEP if v % SYNC_STEP == 0 else None
            k["display"] = (f"probably {TAP_DIVIDE[idx]} note" if idx is not None and idx < len(TAP_DIVIDE)
                            else f"stored {v}")
            k["note"] = ("Sync is on: the delay follows the patch tempo, and this field holds a note value "
                         "whose encoding isn't confirmed yet. Turn Sync off to set a time in ms.")
        elif sc["unit"] == "ms" and slot_name == "DLY" and q["name"].startswith("Time"):
            div = nearest_division(v, tempo)
            if div:
                k["note"] = f"{div} note at {tempo} BPM"
        elif not sc["editable"]:
            k["note"] = ("How the device stores this knob isn't known yet, so it can't be changed here."
                         if sc["confidence"] == "unknown" else
                         "Stored range only partly known; change it on the device.")
        out.append(k)
    return out


def _value(knobs: list[dict], *names: str) -> int | None:
    for n in names:
        for k in knobs:
            if k["name"] == n and not k["options"]:
                return k["value"]
    return None


def block_sentence(slot_name: str, model: dict, knobs: list[dict], tempo: int) -> str:
    t = model["tags"].get("type", "")
    based = f", based on the {model['based_on']}" if model.get("based_on") else ""
    name = model["name"]
    if t == "amp":
        g = model["tags"].get("gain")
        char = an(f"{GAIN_WORDS[g]} amp") if g is not None and g < len(GAIN_WORDS) else "an amp"
        drive = _value(knobs, "Gain", "Drive", "Volume", "Volume 1")
        bits = [f"{name} is {char}{based}."]
        if drive is not None:
            bits.append(f"Its gain is {level_word(drive)} ({drive}).")
        eq = [(n, _value(knobs, n)) for n in ("Bass", "Middle", "Treble", "Presence")]
        eq = [f"{n.lower()} {v}" for n, v in eq if v is not None]
        if eq:
            bits.append("Tone stack: " + ", ".join(eq) + ".")
        return " ".join(bits)
    if t in ("cab", "acoustic-body"):
        return f"{name} cabinet{based}. Mic and cut settings aren't decoded yet; adjust them on the device."
    if t == "delay":
        ms = _value(knobs, "Time", "Time A")
        mix, fb = _value(knobs, "Mix", "E.Level"), _value(knobs, "Feedback", "F.Back")
        timek = next((k for k in knobs if k["name"] in ("Time", "Time A")), None)
        if timek and timek["note"] and "Sync" in timek["note"]:
            when = f": synced to the patch tempo ({timek['display']})"
        elif ms is not None:
            div = nearest_division(ms, tempo)
            when = f": repeats every {ms} ms" + (f", {an(div)} note at {tempo} BPM" if div else "")
        else:
            when = ""
        bits = [f"{name} delay{based}{when}."]
        if fb is not None:
            bits.append(f"{'Few' if fb < 25 else 'Several' if fb < 55 else 'Many'} repeats (feedback {fb}).")
        if mix is not None:
            bits.append(f"Mix {mix}: {'subtle' if mix < 25 else 'clearly audible' if mix < 50 else 'prominent'}.")
        return " ".join(bits)
    if t == "reverb":
        mix, decay = _value(knobs, "Mix"), _value(knobs, "Decay")
        size = "" if decay is None else f", {'short' if decay < 35 else 'medium' if decay < 65 else 'long'} decay ({decay})"
        amount = "" if mix is None else f" with a {'light' if mix < 25 else 'moderate' if mix < 50 else 'heavy'} mix ({mix})"
        return f"{name} reverb{amount}{size}."
    if t == "noise-gate":
        th = _value(knobs, "Threshold")
        return (f"{name} noise gate" + (f", threshold {th}" if th is not None else "") +
                ". Higher cuts more hiss and hum, but can chop off quiet note tails.")
    if t in ("graphic-eq", "parametric-eq"):
        bands = [k for k in knobs if re.search(r"\d(Hz|kHz)$", k["name"]) and k["unit"] != "ms"]
        moves = [f"{k['display']} at {k['name']}" for k in bands if k["value"] not in (0, None)]
        return (f"{name}: " + (", ".join(moves) if moves else "flat") + "."
                if bands else f"{name}{based}.")
    cls = TYPE_CLASS.get(t, "")
    if cls == "drive" or t == "boost":
        g = _value(knobs, "Gain", "Drive", "Fuzz", "Boost", "Dist", "Saturation")
        return (f"{name}, {an(t.replace('-', ' '))} pedal{based}" +
                (f", gain {level_word(g)} ({g})" if g is not None else "") + ".")
    if t == "compressor":
        s = _value(knobs, "Sustain", "Ratio", "Comp")
        return f"{name} compressor{based}" + (f", {level_word(s)} squeeze ({s})" if s is not None else "") + \
            ": evens out loud and soft notes."
    kind = t.replace("-", " ") if t else "effect"
    return f"{name}, {an(kind)}{based}."


def describe(data: bytes, firmware: str = "4.0") -> dict:
    firmware = _firmware(firmware)
    p = _decode(data)
    catalog, ids = _catalog(firmware), _ids()
    version = data[VERSION_OFF]
    tempo = data[TEMPO_OFF]
    numbers = _numbers(firmware)
    blocks = []
    for i in p.chain if sorted(p.chain) == list(range(9)) else range(9):
        slot_name, s = SLOT_NAMES[i], p.slots[i]
        m = identify(slot_name, s, catalog, ids, version)
        b = {"slot": slot_name, "role": SLOT_ROLE[slot_name], "on": s.on, "number": s.model,
             "confidence": m.confidence, "model": None, "based_on": None, "type": None,
             "category": None, "knobs": [], "sentence": "", "ctrl": bool(p.ctrl_targets[i]),
             "models": [{"name": n, "category": (cm := next((x for x in catalog[slot_name]["models"]
                                                             if x["name"] == n), {})).get("category"),
                         "type": cm.get("tags", {}).get("type"), "confidence": c, "based_on": cm.get("based_on")}
                        for n, (num, c) in sorted(numbers[i].items(), key=lambda kv: kv[1][0])
                        if c != "tentative"]}
        if m.user_ir_slot is not None:
            ir = f" '{p.user_ir[1]}'" if p.user_ir else ""
            b.update(model=f"User IR {m.user_ir_slot + 1}", type="user-ir",
                     sentence=f"Your own cabinet impulse response from User IR slot {m.user_ir_slot + 1}{ir}. "
                              f"The IR file itself isn't in the patch: it must be loaded on the device.")
        elif m.model is None:
            b["sentence"] = f"Model #{s.model} isn't mapped yet, so this block can't be described or edited."
        else:
            b.update(model=m.model["name"], based_on=m.model.get("based_on"),
                     type=m.model["tags"].get("type"), category=m.model.get("category"))
            if slot_name == "CAB":
                b["knobs"] = [{"index": 0, "name": "Mic and cut", "stored": None, "value": None,
                               "display": "kept as they are", "raw": ", ".join(str(v) for v in s.knobs()),
                               "min": None, "max": None, "unit": "", "options": None, "editable": False,
                               "confidence": "unknown",
                               "note": "Set the mic and cut knobs on the Ampero itself; the site keeps them as they are."}]
            elif m.knobs_fit:
                b["knobs"] = _knobs(slot_name, s, m.model, tempo)
                for k in b["knobs"]:
                    k["pedal"] = pedal_knob(m.model, k["index"])
            else:
                b["fit_warning"] = ("The stored knob count doesn't match this model, so the number may be "
                                    "mapped wrong; knobs are shown raw and can't be edited.")
                b["knobs"] = [{"index": j, "name": f"knob {j + 1}", "stored": v, "value": v, "display": str(v),
                               "min": None, "max": None, "unit": "", "options": None, "editable": False,
                               "confidence": "unknown", "note": None} for j, v in enumerate(s.knobs())]
            b["sentence"] = block_sentence(slot_name, m.model, b["knobs"], tempo)
        if not s.on:
            b["sentence"] += (" Off when the patch loads; CTRL turns it on." if b["ctrl"]
                              else " Off in this patch.")
        blocks.append(b)
    controls = describe_controls(p, blocks)
    return {
        "name": p.name, "firmware": firmware, "tempo": tempo,
        "format": {"version": f"0x{version:02X}",
                   "note": ("older format; firmware 4.0 loads it" if version in OLDER_FORMATS else
                            "newer format" if version in (0x30, 0x40, 0x41) else
                            "format not seen before; the breakdown may be off")},
        "summary": summary(blocks, tempo, controls),
        "blocks": blocks, "controls": controls,
        "findings": [{"level": f.level, "where": f.where, "text": f.message}
                     for f in check(data, firmware)],
        "user_ir": {"slot": p.user_ir[0] + 1, "name": p.user_ir[1]} if p.user_ir else None,
    }


def describe_controls(p: Patch, blocks: list[dict]) -> dict:
    by_slot = {b["slot"]: b for b in blocks}
    ctrl = [{"slot": SLOT_NAMES[i], "model": by_slot[SLOT_NAMES[i]]["model"]}
            for i, v in enumerate(p.ctrl_targets) if v]
    exp = []
    for i, t in enumerate(p.exp):
        if not t.module or t.slot is None or t.slot > 8:
            continue
        b = by_slot[SLOT_NAMES[t.slot]]
        knob = next((k["name"] for k in b["knobs"] if k["index"] == t.param), f"knob {t.param + 1}")
        exp.append({"pedal": 1 + i // 4, "slot": b["slot"], "model": b["model"], "knob": knob,
                    "min": t.min, "max": t.max, "curve": CURVES[t.curve] if t.curve < 3 else str(t.curve),
                    "stale": t.model != p.slots[t.slot].model})
    lo, hi, c = p.vol_range
    lines = []
    if ctrl:
        lines.append("CTRL switches " + ", ".join(f"{c['slot']} ({c['model'] or '?'})" for c in ctrl) + " on and off.")
    for e in exp:
        pedal = "The built-in pedal" if e["pedal"] == 1 else "An external pedal (EXP 2)"
        lines.append(f"{pedal} moves {e['slot']} {e['model'] or ''} {e['knob']} from {e['min']} to {e['max']}"
                     + ("" if e["curve"] == "line" else f" ({e['curve']} curve)") + "."
                     + (" It was set for a different model, so it may move the wrong knob." if e["stale"] else ""))
    if (lo, hi, c) != (0, 100, 0):
        lines.append(f"As a volume pedal it goes from {lo} to {hi}.")
    return {"ctrl": ctrl, "exp": exp, "volume": {"min": lo, "max": hi, "curve": CURVES[c] if c < 3 else str(c)},
            "lines": lines or ["No footswitch or pedal assignments."],
            "note": "CTRL and pedal layout is decoded from patch files; still to confirm on the device."}


def summary(blocks: list[dict], tempo: int, controls: dict) -> str:
    on = [b for b in blocks if b["on"] and b["model"]]
    amp = next((b for b in on if b["slot"] == "AMP"), None)
    drives = [b for b in on if TYPE_CLASS.get(b["type"] or "") == "drive"]
    parts = []
    if amp:
        g = next((m for m in [_catalog_gain(amp)] if m is not None), None)
        char = GAIN_WORDS[min(4, g + (1 if drives and g < 3 else 0))] if g is not None else ""
        parts.append(f"{an(char).capitalize()} tone from the {amp['model']}" + (f" ({amp['based_on']})" if amp["based_on"] else "")
                     + (f", pushed by {', '.join(d['model'] for d in drives)}" if drives else "") + ".")
    else:
        parts.append("No amp block is on" + (f"; the sound comes from {', '.join(d['model'] for d in drives)}"
                                             if drives else "") + ".")
    extras = [b for b in on if b["slot"] in ("FX1", "FX2", "FX3", "DLY", "RVB") and b not in drives]
    if extras:
        parts.append("Effects: " + ", ".join(f"{b['model']} ({(b['type'] or 'effect').replace('-', ' ')})"
                                              for b in extras) + ".")
    # Only blocks a footswitch or pedal can bring in: other off blocks are just parked (cards still show them).
    pedal_slots = {e["slot"] for e in controls["exp"]}
    extra = [b for b in blocks if not b["on"] and b["model"] and not b.get("unused")
             and (b["ctrl"] or b["slot"] in pedal_slots)]
    if extra:
        parts.append("CTRL brings in: " + ", ".join(b["model"] for b in extra if b["ctrl"]) + "."
                     if all(b["ctrl"] for b in extra) else
                     "Off at load, switched in live: " + ", ".join(b["model"] for b in extra) + ".")
    parts.append(f"Patch tempo {tempo} BPM.")
    return " ".join(parts)


def _catalog_gain(block: dict) -> int | None:
    for slot in ("AMP",):
        for m in _catalog("4.1")[slot]["models"]:
            if m["name"] == block["model"]:
                return m["tags"].get("gain")
    return None


# --- edits --------------------------------------------------------------------
def apply(data: bytes, edits: dict, firmware: str = "4.0") -> tuple[bytes, list[str], list[str]]:
    firmware = _firmware(firmware)
    if not isinstance(edits, dict):
        raise ValueError("edits must be an object")
    p = _decode(data)
    catalog, ids = _catalog(firmware), _ids()
    version = data[VERSION_OFF]
    changes: list[str] = []
    by_hand: list[str] = []
    tempo = data[TEMPO_OFF]

    if "name" in edits:
        name = str(edits["name"]).strip()
        if not name or len(name) > NAME_MAX or not re.fullmatch(r"[ -~]+", name):
            raise ValueError(f"the patch name can have 1-{NAME_MAX} characters: English letters, numbers, spaces and simple symbols (the unit's screen can't show accents, emoji or other alphabets)")
        if name != p.name:
            changes.append(f"name '{p.name}' -> '{name}'")
            p.name = name

    if edits.get("order") is not None:
        order = edits["order"]
        if not isinstance(order, list) or sorted(map(str, order)) != sorted(SLOT_NAMES):
            raise ValueError("order must list each of the 9 slots once: " + ", ".join(SLOT_NAMES))
        chain = [SLOT_NAMES.index(n) for n in order]
        if chain != p.chain:
            p.chain = chain
            changes.append("signal order: " + " > ".join(order))

    for slot_name, e in (edits.get("slots") or {}).items():
        if slot_name not in SLOT_NAMES or not isinstance(e, dict):
            raise ValueError(f"unknown slot {slot_name!r}")
        i = SLOT_NAMES.index(slot_name)
        s = p.slots[i]
        if "model" in e:
            want = e["model"]
            hit = _numbers(firmware)[i].get(want)
            if not hit or hit[1] == "tentative":
                raise ValueError(f"{slot_name}: model {want!r} can't be written (unknown or unconfirmed number)")
            model = next(m for m in catalog[slot_name]["models"] if m["name"] == want)
            old = identify(slot_name, s, catalog, ids, version).model
            if hit[0] != s.model:
                s.model = hit[0]
                if slot_name != "CAB":  # cab knob encoding unknown: keep what's there
                    vals = [default_value(q) for q in model["params"]]
                    older = ids.get("older_format_knobs", {}).get(want)
                    if older and version in OLDER_FORMATS:
                        vals = vals[:older["knobs"]]
                    s.params = vals + [None] * (15 - len(vals))
                changes.append(f"{slot_name}: {old['name'] if old else '#?'} -> {want} (knobs reset to defaults)")
                for t in p.exp:
                    if t.module and t.slot == i:
                        t.module = t.model = t.param = t.min = t.max = t.curve = 0
                        changes.append(f"{slot_name}: pedal assignment removed (it pointed at the old model's knob)")
        if "on" in e:
            on = bool(e["on"])
            if on != s.on:
                s.on = on
                changes.append(f"{slot_name}: {'on' if on else 'off'}")
        if e.get("knobs"):
            m = identify(slot_name, s, catalog, ids, version)
            if m.model is None or slot_name == "CAB" or not m.knobs_fit:
                raise ValueError(f"{slot_name}: knobs of this block can't be edited here")
            names = [q["name"] for q in m.model["params"]]
            for key, val in e["knobs"].items():
                k = int(key)
                if not 0 <= k < len(names):
                    raise ValueError(f"{slot_name}: no knob {k}")
                sc = knob_scale(m.model["params"][k])
                if not sc["editable"]:
                    raise ValueError(f"{slot_name} {names[k]}: can't be edited here")
                stored = int(round(float(val))) - sc["offset"]
                stored = max(sc["min"], min(sc["max"], stored))
                old = s.knobs(len(names))[k]
                if stored != old:
                    s.params[k] = stored
                    changes.append(f"{slot_name} {names[k]}: {show(old, sc)} -> {show(stored, sc)}")
                    if old and not stored:
                        changes += _unsync(slot_name, s, names, m.model, names[k], tempo, e["knobs"])
    if edits.get("controls") is not None:
        changes += _set_controls(p, edits["controls"], catalog, ids, version)
    data = p.encode()

    if edits.get("bpm") is not None:
        bpm = _bpm_number(edits["bpm"])
        check_bpm(bpm)
        if round(bpm) != tempo:
            data, ch = retempo_patch(data, bpm, None, firmware)
            changes += ch
    if edits.get("fix"):
        try:
            data, ch, hand, _ = fix_patch(data, str(edits["fix"]), firmware)
        except ValueError as e:
            if "no quick fix matches" not in str(e):
                raise
            raise ValueError(f"The quick fix doesn't understand '{edits['fix']}'. It knows: harsh, fizzy, too dark, boomy, "
                             "muddy, thin, honky, scooped, more/less gain, reverb or delay, noisy, squashed, too loud, "
                             "too quiet (add 'a bit' or 'very').") from None
        changes += [f"fix: {c}" for c in ch]
        by_hand += hand
    return data, changes, by_hand


def pedal_knob(model: dict, k: int) -> bool:
    """A knob the expression pedal can sweep: a plain 0-100 knob (the only range whose pedal
    values are known to be stored as-is)."""
    rng = (model["params"][k].get("range") or "").replace(" ", "")
    return bool(re.fullmatch(r"0[~-]100", rng))


def _set_controls(p: Patch, c: dict, catalog, ids, version) -> list[str]:
    """This patch's own footswitch and pedal jobs (the Ampero keeps them per patch):
    {"ctrl": ["FX1", ...]                     blocks the CTRL footswitch switches on/off,
     "exp": [{"pedal": 1|2, "slot", "knob", "min", "max", "curve"}, ...]   up to 4 per pedal,
     "volume": {"min", "max", "curve"}}       the built-in pedal while it's a volume pedal.
    Each key is optional; a given key replaces that part completely."""
    if not isinstance(c, dict):
        raise ValueError("controls must be an object")
    changes: list[str] = []
    if "ctrl" in c:
        want = c["ctrl"] or []
        if not isinstance(want, list) or any(x not in SLOT_NAMES for x in want):
            raise ValueError("controls.ctrl must list slots: " + ", ".join(SLOT_NAMES))
        new = [1 if n in want else 0 for n in SLOT_NAMES]
        if new != list(p.ctrl_targets):
            p.ctrl_targets = new
            changes.append("CTRL switches " + (", ".join(n for n in SLOT_NAMES if n in want) or "nothing")
                           + " (this patch only)")
    if "exp" in c:
        targets = c["exp"] or []
        if not isinstance(targets, list):
            raise ValueError("controls.exp must be a list")
        recs = [[0] * 7 for _ in range(8)]
        count = {1: 0, 2: 0}
        lines = []
        for t in targets:
            if not isinstance(t, dict):
                raise ValueError("each pedal target must be an object")
            pedal, slot = int(t.get("pedal", 1)), t.get("slot")
            if pedal not in (1, 2) or slot not in SLOT_NAMES:
                raise ValueError("a pedal target needs pedal 1 or 2 and a slot")
            if count[pedal] == 4:
                raise ValueError(f"EXP {pedal} can move at most 4 knobs")
            i = SLOT_NAMES.index(slot)
            m = identify(slot, p.slots[i], catalog, ids, version)
            if m.model is None or slot == "CAB" or not m.knobs_fit:
                raise ValueError(f"{slot}: the pedal can't be pointed at this block from here")
            k = int(t.get("knob", -1))
            if not 0 <= k < len(m.model["params"]) or not pedal_knob(m.model, k):
                raise ValueError(f"{slot} {m.model['name']}: pick a 0-100 knob for the pedal")
            lo, hi = (max(0, min(100, int(round(float(t.get(x, d)))))) for x, d in (("min", 0), ("max", 100)))
            curve = t.get("curve", "line")
            if curve not in CURVES:
                raise ValueError("curve must be " + ", ".join(CURVES))
            recs[(pedal - 1) * 4 + count[pedal]] = [i + 1, p.slots[i].model, 0, k, lo, hi, CURVES.index(curve)]
            count[pedal] += 1
            lines.append(f"EXP {pedal} moves {slot} {m.model['name']} {m.model['params'][k]['name']} "
                         f"(heel {lo}, toe {hi}" + (", reversed" if lo > hi else "") + ("" if curve == "line" else f", {curve} curve") + ")")
        old = [[e.module, e.model, e.reserved, e.param, e.min, e.max, e.curve] if e.module else [0] * 7 for e in p.exp]
        if recs != old:
            for e, r in zip(p.exp, recs):
                e.module, e.model, e.reserved, e.param, e.min, e.max, e.curve = r
            changes += lines or ["pedal targets cleared"]
    if "volume" in c:
        v = c["volume"] or {}
        lo, hi = (max(0, min(100, int(round(float(v.get(x, d)))))) for x, d in (("min", 0), ("max", 100)))
        curve = v.get("curve", "line")
        if curve not in CURVES:
            raise ValueError("curve must be " + ", ".join(CURVES))
        new = (lo, hi, CURVES.index(curve))
        if new != tuple(p.vol_range):
            p.vol_range = new
            changes.append(f"volume pedal range: heel {lo}, toe {hi}" + ("" if curve == "line" else f", {curve} curve"))
    return changes


def _unsync(slot_name, s, names, model, sync_name, tempo, edited) -> list[str]:
    """Sync switched off: its Time field still holds a note-value code; give it a time in ms."""
    for t_name, syncs in SYNC_FOR.items():
        if sync_name not in syncs or t_name not in names:
            continue
        k = names.index(t_name)
        if str(k) in edited:
            return []
        code = s.params[k] or 0
        idx = code // SYNC_STEP if code % SYNC_STEP == 0 else None
        note = TAP_DIVIDE[idx] if idx is not None and idx < len(TAP_DIVIDE) else "1/4"
        ms = round(delay_ms(note.replace("D", ".").replace("T", "t"), tempo))
        sc = knob_scale(model["params"][k])
        s.params[k] = max(sc["min"], min(sc["max"], ms))
        return [f"{slot_name} {t_name}: set to {s.params[k]} ms ({note} at {tempo} BPM; the note value "
                f"read from Sync is a best guess, check it by ear)"]
    return []


def meta() -> dict:
    return {"firmwares": list(FIRMWARES), "name_max": NAME_MAX,
            "fixes": [{"id": f.id, "what": f.what, "example": FIX_EXAMPLES.get(f.id, f.id.replace("_", " "))} for f in FIXES]}
