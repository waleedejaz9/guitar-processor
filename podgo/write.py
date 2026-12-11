"""Tone recipe -> Line 6 POD Go preset (.pgp), with a report of every choice and compromise (#22).

Usage:
  python podgo/write.py recipe.json [-o out.pgp] [--pickup neck] [--device podgo|podgo-wireless]

The preset keeps POD Go's stock layout, the one every POD Go accepts: the six built-in blocks
(Volume on EXP 2, Wah on EXP 1, FX Loop, Amp, Cab, Preset EQ) plus four free blocks.
  - amp -> the Amp block; cab -> the Cab block (the v2.00 cabs, with mic settings), or the IR block
    when the recipe names a third-party IR (you load it into an IR slot with POD Go Edit);
  - the first wah -> the Wah block (EXP 1); the first EQ after the amp -> the Preset EQ;
  - a noise gate -> the input's built-in gate (it costs no block);
  - everything else takes a free block: up to four, the least important left out first.
Effects before the amp go in front of it, the rest after the cab, in the recipe's order.
Footswitches: each switch the recipe asks for gets FS1, FS2...; every other free effect gets the next
switch, up to FS6. A pedal move goes on EXP 1 (with the toe switch on the Wah) when the recipe has no
wah; otherwise it's a by-hand step. Knob values are in POD Go's own units (0-1 knobs, dB, seconds, Hz).
"""
from __future__ import annotations

import copy
import json
import math
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for d in ("recipe", "guitars", "ampero"):
    sys.path.insert(0, str(ROOT / d))
sys.path.insert(0, str(ROOT))
from profile import adapt  # noqa: E402
from validate import SCHEMA, TAXONOMY, delay_ms, schema_errors, tone_checks  # noqa: E402
from write import merge_eqs, score  # noqa: E402  (ampero/write.py: device-neutral parts)

from podgo import pgp  # noqa: E402
from zoom.write import fit_name  # noqa: E402

TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
IMPORTANCE = {"core": 0, "supporting": 1, "optional": 2}
EQ_TYPES = ("graphic-eq", "parametric-eq")
CAB_TYPES = ("cab", "user-ir", "acoustic-body")
FREE_CATEGORIES = {"distortion", "compressor", "gate", "eq", "modulation", "delay", "reverb", "pitch-synth",
                   "filter"}
LEGACY_PENALTY = 4          # prefer the current model when a legacy one fits no better
SPECIALTY_PENALTY = 6       # odd-one-out models win only when nothing plainer fits
SPECIALTY = {"Harmony Delay", "Pitch Echo", "Glitch Delay", "Adriatic Swell", "Vintage Swell", "Ratchet",
             "Tesselator", "Euclidean Delay", "Ducked Delay", "Multi Pass", "Auto-Vol Echo", "Reverse Delay",
             "Sweep Echo", "Elephant Man", "Phaze Eko", "Bubble Echo", "Mod/Chorus Echo", "3-Band Comp"}
MAX_FS = 6                  # FS7/FS8 work only after a global setting change
DSP_WARN = 80.0             # the fullest stock presets we've seen total ~79 (POD Go Edit's per-model loads)
LED = {"distortion": 13676288, "compressor": 8716032, "gate": 8716032, "eq": 527360, "modulation": 13055,
       "delay": 458496, "reverb": 16723200, "pitch-synth": 3277055, "filter": 196619, "wah": 196619,
       "sendreturn": 462860, "volumepan": 65408, "amp": 13676288, "cab": 13676288}
# Guitar mics of the v2.00 cabs, in the manual's order (assumed to be the Mic index order).
CAB_MICS = {"dynamic": (0, "57 Dynamic"), "ribbon": (5, "121 Ribbon"), "condenser": (9, "414 Cond")}
MIC_POSITION = {"center": 0.0, "cap-edge": 0.3, "cone": 0.6, "edge": 1.0}
GRAPHIC_BANDS = [("31p25Hz", 31.25), ("62p5Hz", 62.5), ("125Hz", 125), ("250Hz", 250), ("500Hz", 500),
                 ("1kHz", 1000), ("2kHz", 2000), ("4kHz", 4000), ("8kHz", 8000), ("16kHz", 16000)]

# recipe setting -> POD Go parameter ids to try, by kind of block.
KEYS = {
    "amp": {"gain": ["Drive", "Gain", "DriveNorm", "NrmDrive"], "bass": ["Bass"], "mid": ["Mid"],
            "treble": ["Treble"], "presence": ["Presence"], "master": ["Master"], "level": ["ChVol", "Ch Vol"],
            "bright": ["Bright"]},
    "cab": {"low_cut_hz": ["LowCut", "Low Cut"], "high_cut_hz": ["HighCut", "High Cut"], "level": ["Level"],
            "mic_distance": ["Distance"], "mic_position": ["Position"]},
    "drive": {"gain": ["Gain", "Drive", "Distortion", "Fuzz", "Sustain", "Boost", "Overdrive", "Dist"],
              "tone": ["Tone", "Filter", "Color"], "level": ["Level", "Output", "Volume"], "bass": ["Bass"],
              "mid": ["Mid"], "treble": ["Treble"], "mix": ["Mix", "Blend"]},
    "dynamics": {"sustain": ["Sensitivity", "Sustain", "Compression", "PeakReduction", "Comp"],
                 "attack": ["Attack"], "level": ["Level", "Gain"], "mix": ["Mix"], "tone": ["Tone", "Emphasis"],
                 "threshold": ["Threshold", "OpenThreshold"]},
    "modulation": {"rate": ["Speed", "Rate", "SlowSpeed"], "depth": ["Depth", "Intensity", "ChorusIntensity"],
                   "mix": ["Mix"], "feedback": ["Feedback", "Regen"], "tone": ["Tone"], "level": ["Level"]},
    "delay": {"feedback": ["Feedback"], "mix": ["Mix"], "level": ["Level"], "high_damp": ["HighCut", "Treble"],
              "modulation": ["Depth", "ModDepth"]},
    "reverb": {"decay": ["Decay", "Dwell"], "mix": ["Mix"], "level": ["Level"],
               "pre_delay_ms": ["Predelay", "PreDelay"], "high_damp": ["HighCut", "Damping", "Tone"]},
    "filter": {"position": ["Pedal", "Position", "Freq"], "mix": ["Mix"], "level": ["Level"],
               "rate": ["Speed", "Rate"], "depth": ["Range", "Q"], "gain": ["Drive"]},
    "pitch": {"semitones": ["Interval1", "Interval"], "mix": ["Mix"], "level": ["Level"],
              "position": ["Pedal"]},
    "eq": {"level": ["Level"], "low_cut_hz": ["LowCut"], "high_cut_hz": ["HighCut"]},
}
KIND = {"amp": "amp", "cab": "cab", "drive": "drive", "dynamics": "dynamics", "modulation": "modulation",
        "delay": "delay", "reverb": "reverb", "filter": "filter", "pitch": "pitch", "eq": "eq"}


@dataclass
class Slot:
    role: str                     # volume / wah / fxloop / amp / cab / ir / eq / free
    model: dict | None            # catalog entry (None: keep the template block)
    block: dict | None = None     # recipe block
    data: dict = field(default_factory=dict)   # the .pgp block
    matched: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class Result:
    data: bytes
    doc: dict
    choices: list[dict]
    dropped: list[str]
    by_hand: list[str]
    adapt_changes: list[str]
    controls: list[str]
    dsp: float
    gate: str | None = None        # the recipe's noise-gate block id, if it went to the input's gate

    def report(self) -> str:
        name = self.doc["data"]["meta"]["name"]
        lines = [f"Preset '{name}' for Line 6 POD Go (firmware {pgp.FIRMWARE}, stock layout)", "Blocks (signal order):"]
        for c in self.choices:
            why = "stock block" if c["part"] == "(built-in)" else ", ".join(c["matched"]) or "closest type"
            lines.append(f"  {c['slot']:<8} {c['part']}{'' if c['on'] else ' (off)'} -> {c['model']} ({why})")
            lines += [f"           {n}" for n in c["notes"]]
        for d in self.dropped:
            lines.append(f"  left out: {d}")
        if self.controls:
            lines.append("Footswitches and pedals:")
            lines += [f"  - {c}" for c in self.controls]
        if self.adapt_changes:
            lines.append("Adjusted for the guitar:")
            lines += [f"  - {c}" for c in self.adapt_changes]
        if self.by_hand:
            lines.append("Set these by hand (POD Go Edit or the unit):")
            lines += [f"  - {b}" for b in self.by_hand]
        return "\n".join(lines)


# --- values ---------------------------------------------------------------------------------
def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def level_db(v: float, lo: float = -60.0, hi: float = 6.0) -> float:
    """Recipe level (0-100, 50 = unity) -> dB."""
    v = _clamp(v, 0, 100)
    db = (v - 50) / 50 * min(hi, 12.0) if v >= 50 else 20 * math.log10(max(v, 0.5) / 50)
    return round(_clamp(db, lo, hi), 1)


def convert(key: str, v, p: dict):
    """A recipe value -> this parameter's raw value, or None if it can't be expressed."""
    lo, hi, dt = p["min"], p["max"], p.get("displayType") or ""
    if isinstance(lo, bool) or p["valueType"] == 2:
        return bool(v) if isinstance(v, bool) else bool(v >= 50)
    if key == "bright":                               # a switch on the recipe, sometimes a knob here
        return hi if v and (not isinstance(v, (int, float)) or v is True or v >= 50) else lo
    if p["valueType"] == 0 and key not in ("semitones",):
        return None                                   # an option list: index meanings unknown
    if key in ("low_cut_hz", "high_cut_hz"):
        return round(_clamp(float(v), lo, hi), 1)
    if key == "semitones":
        return int(_clamp(round(v), lo, hi))
    if key == "mic_distance":
        return round(lo + (hi - lo) * _clamp(v, 0, 100) / 100, 1)
    if key == "high_damp":                           # 0 = open, 100 = darkest
        if dt.endswith("knob") or hi <= 1:
            return round(1 - _clamp(v, 0, 100) / 100, 3)
        top, bottom = hi, max(lo, 1500.0)
        return round(top * (bottom / top) ** (_clamp(v, 0, 100) / 100))
    if key == "decay" and hi > 1.5:                  # seconds
        return round(_clamp(0.5 * 20 ** (_clamp(v, 0, 100) / 100), lo, hi), 2)
    if dt == "volume":
        if key == "level":
            return level_db(v, lo, hi)
        if key == "threshold":
            return round(lo + (hi - lo) * _clamp(v, 0, 100) / 100, 1)
        span = min(abs(lo), abs(hi), 12.0)
        return round(_clamp((v - 50) / 50 * span, lo, hi), 1)
    if dt == "frequency" and lo > 0:
        return round(lo * (hi / lo) ** (_clamp(v, 0, 100) / 100), 2)
    return round(lo + (hi - lo) * _clamp(v, 0, 100) / 100, 3)


def params_of(model: dict) -> dict[str, dict]:
    return {p["symbolicID"]: p for p in model["params"]}


def defaults(model: dict) -> dict:
    out = {}
    for p in model["params"]:
        if p["symbolicID"] in ("@enabled",):
            continue
        out[p["symbolicID"]] = p["default"]
    return out


def block_type(model: dict) -> int:
    cat, ids = model["category"], params_of(model)
    if cat == "amp":
        return 1
    if cat == "cab" or model["id"].startswith("HD2_ImpulseResponse"):
        return 2
    if "@trails" in ids:
        return 5
    return 0


def set_values(block: dict, model: dict, kind: str, bpm: float) -> tuple[dict, list[str]]:
    """Recipe settings -> parameter values. Returns (values, notes)."""
    params = params_of(model)
    values = defaults(model)
    st = block.get("settings", {})
    used, notes = set(), []

    def put(key: str, pid: str | None = None, value=None):
        cands = [pid] if pid else KEYS.get(kind, {}).get(key, [])
        for c in cands:
            if c in params:
                raw = convert(key, st[key] if value is None else value, params[c])
                if raw is not None:
                    values[c] = raw
                    used.add(key)
                    return c
        return None

    for key in st:
        if key in ("ir", "bands", "division", "sync", "time_ms", "trails", "tone", "mic", "mic_position",
                   "pre_delay_ms"):
            continue
        if key in KEYS.get(kind, {}):
            put(key)
    if "tone" in st:
        if kind == "amp":
            if "Tone" in params:
                put("tone", "Tone")
            elif "Cut" in params:                       # Vox-style Cut: more cut = darker
                values["Cut"] = round(1 - _clamp(st["tone"], 0, 100) / 100, 3)
                used.add("tone")
            elif "treble" not in st:
                put("tone", "Treble")
        else:
            put("tone")
    if "pre_delay_ms" in st:
        for c in ("Predelay", "PreDelay"):
            if c in params:
                p = params[c]
                x = st["pre_delay_ms"] / 1000 if p["max"] <= 2 else st["pre_delay_ms"]
                values[c] = round(_clamp(x, p["min"], p["max"]), 3)
                used.add("pre_delay_ms")
                break
    if kind == "delay" and ("time_ms" in st or "division" in st) and "Time" in params:
        p = params["Time"]
        ms = st.get("time_ms")
        if "division" in st:
            ms = delay_ms(st["division"], bpm)
            notes.append(f"{st['division']} at {bpm:g} BPM = {ms:.0f} ms (set as a fixed time)")
        sec = p["max"] > 10
        x = ms if sec else ms / 1000
        if not p["min"] <= x <= p["max"]:
            notes.append(f"delay time {ms:.0f} ms clamped to the model's range")
        values["Time"] = round(_clamp(x, p["min"], p["max"]), 3 if not sec else 0)
        if "TempoSync1" in params:
            values["TempoSync1"] = False
        used |= {"time_ms", "division", "sync"}
    if "trails" in st and "@trails" in params:
        values["@trails"] = bool(st["trails"])
        used.add("trails")
    if kind == "cab" and model["id"].startswith("HD2_ImpulseResponse"):
        used |= {"mic", "mic_position", "mic_distance"} & set(st)      # baked into the IR
    elif kind == "cab":
        if st.get("mic") and "Mic" in params and params["Mic"].get("displayType") == "cabMICir":
            idx, label = CAB_MICS[st["mic"]]
            values["Mic"] = idx
            notes.append(f"mic {label}")
            used.add("mic")
        if st.get("mic_position") and "Position" in params:
            values["Position"] = MIC_POSITION[st["mic_position"]]
            used.add("mic_position")
    if kind == "eq" and st.get("bands"):
        notes += eq_bands(st["bands"], model, values)
        used.add("bands")
    skipped = sorted(set(st) - used - {"ir"})
    if skipped:
        notes.append("no knob for: " + ", ".join(skipped))
    return values, notes


def eq_bands(bands: list[dict], model: dict, values: dict) -> list[str]:
    """Recipe EQ moves -> Parametric (3 bands) or 10 Band Graphic gains."""
    notes = []
    params = params_of(model)
    if "1kHz" in params:                                       # 10 Band Graphic
        gains: dict[str, float] = {}
        for b in bands:
            n, f = min(GRAPHIC_BANDS, key=lambda x: abs(math.log(x[1] / b["freq_hz"])))
            gains[n] = gains.get(n, 0) + b["gain_db"]
            if abs(math.log2(f / b["freq_hz"])) > 0.35:
                notes.append(f"{b['freq_hz']:g} Hz {b['gain_db']:+g} dB went to the {n.replace('p', '.')} band")
        for n, g in gains.items():
            p = params[n]
            values[n] = round(_clamp(g, p["min"], p["max"]), 1)
        return notes
    slots = {"Low": None, "Mid": None, "High": None}
    for b in sorted(bands, key=lambda b: -abs(b["gain_db"])):
        f = b["freq_hz"]
        want = "Low" if f < 300 else "Mid" if f < 4000 else "High"
        order = [want] + [s for s in ("Low", "Mid", "High") if s != want]
        s = next((s for s in order if slots[s] is None and f"{s}Freq" in params), None)
        if s is None:
            notes.append(f"{f:g} Hz {b['gain_db']:+g} dB: no band left (3-band parametric)")
            continue
        slots[s] = b
        pf, pg = params[f"{s}Freq"], params[f"{s}Gain"]
        values[f"{s}Freq"] = round(_clamp(f, pf["min"], pf["max"]), 1)
        values[f"{s}Gain"] = round(_clamp(b["gain_db"], pg["min"], pg["max"]), 1)
        if f"{s}Q" in params and b.get("q"):
            values[f"{s}Q"] = round(_clamp(b["q"], params[f"{s}Q"]["min"], params[f"{s}Q"]["max"]), 2)
        if not pf["min"] <= f <= pf["max"]:
            notes.append(f"{f:g} Hz moved to {values[f'{s}Freq']:g} Hz (the {s.lower()} band's range)")
    return notes


# --- model choice ----------------------------------------------------------------------------
def _instrument(block: dict) -> str:
    return block.get("match", {}).get("instrument", "guitar")


PREFER_BONUS = 30            # same-device translation: keep the model the preset already used


def pick(block: dict, categories: set[str], static_eq: bool = False,
         prefer: str | None = None) -> tuple[dict | None, list[str], float]:
    best = None
    for m in pgp.catalog().values():
        if m["category"] not in categories:
            continue
        if m["id"].startswith("HD2_EQ_STATIC") != static_eq:
            continue
        if m["tags"].get("instrument", "guitar") != _instrument(block) and \
                not (m["tags"].get("instrument") is None and _instrument(block) == "guitar"):
            continue
        s = score(block, m)
        if not s:
            continue
        val = s[0] - (LEGACY_PENALTY if m["legacy"] else 0) - (SPECIALTY_PENALTY if m["name"] in SPECIALTY else 0)
        val += _knobs(block, m)                     # tie-break: the model that can take more of the settings
        if prefer and m["name"] == prefer:
            val += PREFER_BONUS
            s = (s[0], s[1] + ["same model"])
        if best is None or val > best[0]:
            best = (val, m, s[1])
    return (best[1], best[2], best[0]) if best else (None, [], 0.0)


def _knobs(block: dict, model: dict) -> int:
    kind = "amp" if block["type"] == "amp" else kind_of(block["type"])
    ids = params_of(model)
    return sum(any(c in ids for c in KEYS.get(kind, {}).get(k, [])) for k in block.get("settings", {}))


def pick_eq(block: dict, static: bool) -> dict:
    st = block.get("settings", {})
    graphic = block["type"] == "graphic-eq" or len(st.get("bands", [])) > 3
    name = "10 Band Graphic" if graphic else "Parametric"
    return next(m for m in pgp.catalog().values()
                if m["name"] == name and m["id"].startswith("HD2_EQ_STATIC") == static)


def kind_of(block_type: str) -> str:
    cls = TYPE_CLASS.get(block_type, "")
    if cls in ("drive",) or block_type == "boost":
        return "drive"
    if cls == "dynamics":
        return "dynamics"
    if cls == "eq":
        return "eq"
    return KIND.get(cls, cls)


# --- the preset ------------------------------------------------------------------------------
def write(recipe: dict, pickup: str | None = None, device: str = "podgo",
          prefer: dict[str, str] | None = None) -> Result:
    """prefer: block id -> POD Go model name to keep if it fits (translating a POD Go preset)."""
    if device not in pgp.DEVICE_IDS:
        raise ValueError(f"device must be one of {', '.join(pgp.DEVICE_IDS)}")
    errors = schema_errors(recipe, SCHEMA) or tone_checks(recipe)[0]
    if errors:
        raise ValueError("recipe is invalid:\n  " + "\n  ".join(errors))
    changes: list[str] = []
    if "adapted_for" not in recipe and "guitar" in recipe:
        recipe, changes = adapt(recipe, pickup)
    bpm = recipe.get("tempo", {}).get("bpm", 120)
    blocks, notes = merge_eqs(recipe["chain"])
    changes += notes
    doc = pgp.template()
    prefer = prefer or {}

    def _pref(b: dict) -> str | None:
        return prefer.get(b["id"])
    tmpl = {pgp.role(b["@model"]): b for _, b in pgp.chain(doc) if "@model" in b}
    dropped, by_hand, controls = [], [], []

    amp_i = next((i for i, b in enumerate(blocks) if b["type"] == "amp"), None)
    amp_b = blocks[amp_i] if amp_i is not None else None
    cab_b = next((b for b in blocks if b["type"] in CAB_TYPES), None)
    wah_b = next((b for i, b in enumerate(blocks) if b["type"] == "wah" and (amp_i is None or i < amp_i)), None)
    eq_b = next((b for i, b in enumerate(blocks) if b["type"] in EQ_TYPES and amp_i is not None and i > amp_i),
                None)
    gates = [b for b in blocks if b["type"] == "noise-gate"]
    special = {id(x) for x in (amp_b, cab_b, wah_b, eq_b) if x} | {id(g) for g in gates[:1]}
    free = [b for b in blocks if id(b) not in special]
    while len(free) > pgp.FREE_SLOTS:
        victim = max(free, key=lambda b: (IMPORTANCE[b.get("importance", "supporting")], free.index(b)))
        free.remove(victim)
        dropped.append(f"{victim['id']} ({victim['type']}, {victim.get('importance', 'supporting')}): "
                       f"only {pgp.FREE_SLOTS} free blocks")
    for g in gates[1:]:
        dropped.append(f"{g['id']} (noise-gate): one gate (the input's) is used")

    def from_model(role: str, block: dict | None, model: dict, kind: str, matched: list[str]) -> Slot:
        s = Slot(role, model, block, matched=matched)
        values, n = set_values(block, model, kind, bpm) if block else (defaults(model), [])
        s.notes += n
        s.data = {"@model": model["id"], "@type": block_type(model),
                  "@enabled": bool(block.get("enabled", True)) if block else False,
                  "@no_snapshot_bypass": False, **values}
        return s

    def keep(role: str, on: bool | None = None) -> Slot:
        s = Slot(role, None)
        s.data = copy.deepcopy(tmpl[role])
        if on is not None:
            s.data["@enabled"] = on
        s.data.pop("@position", None)
        return s

    # Built-ins and the core blocks.
    vol = keep("volume")
    if wah_b:
        m, matched, _ = pick(wah_b, {"wah"}, prefer=_pref(wah_b))
        wah = from_model("wah", wah_b, m, "filter", matched) if m else keep("wah", False)
    else:
        wah = keep("wah", False)
    fxloop = keep("fxloop", False)
    if amp_b:
        m, matched, _ = pick(amp_b, {"amp"}, prefer=_pref(amp_b))
        amp = from_model("amp", amp_b, m, "amp", matched)
    else:
        amp = keep("amp", False)
        by_hand.append("the recipe has no amp: the Amp block is left in but switched off")
    if cab_b and cab_b.get("settings", {}).get("ir"):
        ir = cab_b["settings"]["ir"]
        model = pgp.catalog().get("HD2_ImpulseResponse1024Mono") or _ir_model()
        cab = from_model("ir", cab_b, model, "cab", ["ir"])
        slot = re.fullmatch(r"POD Go IR slot (\d+)", ir["name"])
        idx = min(int(slot.group(1)), 128) if slot else 1
        cab.data["Index"] = idx
        if slot:
            by_hand.append(f"cab: the IR block uses IR slot {idx}, as the original preset did: the same IR must be "
                           f"in that slot on this POD Go")
        else:
            by_hand.append(f"cab: load the IR '{ir['name']}' with POD Go Edit (IRs folder) and pick it in the "
                           f"IR block (set to IR slot 1 here; POD Go Edit trims IRs to 1024 samples itself)")
    elif cab_b and cab_b["type"] != "acoustic-body":
        m, matched, _ = pick(cab_b, {"cabmicirs", "cab"}, prefer=_pref(cab_b))
        cab = from_model("cab", cab_b, m, "cab", matched)
    else:
        cab = keep("cab", bool(amp_b))
        if cab_b:
            dropped.append(f"{cab_b['id']} (acoustic-body): POD Go has no acoustic body models; use an "
                           f"acoustic IR in the IR block")
        elif amp_b:
            cab.notes.append("the recipe has no cab: kept POD Go's own cab for this amp slot")
    if eq_b:
        eq = from_model("eq", eq_b, pick_eq(eq_b, True), "eq", ["type"])
    else:
        eq = keep("eq", False)

    # Free blocks, split around the amp.
    pre, post = [], []
    for b in free:
        kind = kind_of(b["type"])
        if b["type"] in EQ_TYPES:
            m, matched = pick_eq(b, False), ["type"]
        else:
            m, matched, _ = pick(b, FREE_CATEGORIES, prefer=_pref(b))
        if m is None:
            dropped.append(f"{b['id']} ({b['type']}): no such effect on POD Go")
            continue
        s = from_model("free", b, m, kind, matched)
        idx = blocks.index(b)
        (pre if amp_i is None or idx < amp_i else post).append((idx, s))
    eq_idx = blocks.index(eq_b) if eq_b else 10 ** 6
    post_seq = [s for i, s in sorted(post + [(eq_idx, eq)], key=lambda x: x[0])]
    seq = [vol, wah] + [s for _, s in pre] + [fxloop, amp, cab] + post_seq
    while len(seq) < pgp.SLOTS:
        seq.append(Slot("empty", None))

    # Input gate.
    if gates:
        g = gates[0]
        inp = doc["data"]["tone"]["dsp0"]["input"]
        inp["noiseGate"] = bool(g.get("enabled", True))
        th = g.get("settings", {}).get("threshold")
        if th is not None:
            inp["threshold"] = round(-96 + 0.96 * _clamp(th, 0, 100), 1)
        controls.append(f"noise gate: the input block's gate ({'on' if inp['noiseGate'] else 'off'}, "
                        f"threshold {inp['threshold']:g} dB)")

    # Write the chain.
    dsp = doc["data"]["tone"]["dsp0"]
    for k in [k for k in dsp if k.startswith("block")]:
        del dsp[k]
    keys = {}
    for i, s in enumerate(seq):
        key = f"block{i}"
        keys[id(s)] = key
        dsp[key] = {**s.data, "@position": i} if s.role != "empty" else pgp.empty(i)

    tone = doc["data"]["tone"]
    tone["global"]["@tempo"] = bpm
    tone["global"]["@cursor_group"] = keys[id(amp)]
    if recipe.get("output", {}).get("level") is not None:
        dsp["output"]["gain"] = level_db(recipe["output"]["level"], -12.0, 12.0)

    # Footswitches and pedals.
    block_key = {s.block["id"]: keys[id(s)] for s in seq if s.block}
    slot_of = {keys[id(s)]: s for s in seq}
    fs: dict[str, dict] = {}
    ctl: dict[str, dict] = {}
    key_vol, key_wah = keys[id(vol)], keys[id(wah)]
    fs[key_vol] = {"@fs_label": "Volume Pedal", "@fs_enabled": True, "@fs_index": pgp.TOE_SWITCH,
                   "@fs_ledcolor": LED["volumepan"], "@fs_momentary": False}
    fs[key_wah] = {"@fs_label": _label(wah), "@fs_enabled": bool(wah.data.get("@enabled")),
                   "@fs_index": pgp.TOE_SWITCH, "@fs_ledcolor": LED["wah"], "@fs_primary": True,
                   "@fs_momentary": False}
    ctl[key_vol] = {"Pedal": {"@min": 0, "@controller": pgp.EXP2, "@max": 1}}
    ctl[key_wah] = {"Pedal": {"@min": 0, "@controller": pgp.EXP1, "@max": 1}}
    next_fs = 1
    exp1_free = wah_b is None

    def assign(key: str, label: str, index: int):
        s = slot_of[key]
        cat = (s.model or pgp.catalog().get(s.data.get("@model"), {})).get("category", "eq")
        fs[key] = {"@fs_label": label[:16], "@fs_enabled": bool(s.data.get("@enabled")), "@fs_index": index,
                   "@fs_ledcolor": LED.get(cat, 527360), "@fs_primary": True, "@fs_momentary": False}

    for c in recipe.get("controls", []):
        label = c.get("label") or c["id"]
        acts = [a for a in c["actions"] if a["block"] in block_key]
        missing = [a["block"] for a in c["actions"] if a["block"] not in block_key]
        if missing:
            by_hand.append(f"'{label}': {', '.join(sorted(set(missing)))} not in this preset")
        if c["input"] == "switch":
            toggles = [a for a in acts if a.get("toggle")]
            moves = [a for a in acts if not a.get("toggle")]
            if toggles and next_fs <= MAX_FS:
                for a in toggles:
                    assign(block_key[a["block"]], label, next_fs)
                controls.append(f"FS{next_fs} '{label}': switches "
                                + ", ".join(_label(slot_of[block_key[a['block']]]) for a in toggles))
                next_fs += 1
            elif toggles:
                by_hand.append(f"'{label}': no footswitch left (FS1-FS{MAX_FS} used)")
            for a in moves:
                by_hand.append(f"'{label}' switch: {a['block']} {a.get('setting')} {a.get('from')} -> "
                               f"{a.get('to')}: set it as a snapshot (or a footswitch Control) in POD Go Edit")
        else:
            for a in acts:
                s = slot_of[block_key[a["block"]]]
                if a.get("toggle") or not a.get("setting"):
                    by_hand.append(f"'{label}' pedal: switching {a['block']} on/off from the pedal isn't "
                                   f"written; use the toe switch or a footswitch")
                    continue
                if s is wah and a["setting"] == "position":
                    controls.append(f"EXP 1 '{label}': moves the {_label(wah)} (the toe switch turns it on)")
                    continue
                pid, lo, hi = _pedal_range(s, a)
                if pid is None:
                    by_hand.append(f"'{label}' pedal: no {a['setting']} knob on {_label(s)}")
                elif not exp1_free:
                    by_hand.append(f"'{label}' pedal: {_label(s)} {pid} {a.get('from')} -> {a.get('to')}; EXP 1 "
                                   f"is the wah's and EXP 2 the volume's: assign it in POD Go Edit")
                else:
                    ctl.setdefault(block_key[a["block"]], {})[pid] = {"@min": lo, "@controller": pgp.EXP1,
                                                                      "@max": hi}
                    controls.append(f"EXP 1 '{label}': {_label(s)} {pid} {lo:g} -> {hi:g} (press the toe "
                                    f"switch for EXP 1)")
    for s in seq:                                 # the rest of the free effects: the next switches
        key = keys[id(s)]
        if s.role == "free" and key not in fs and next_fs <= MAX_FS:
            assign(key, _label(s), next_fs)
            controls.append(f"FS{next_fs}: {_label(s)} on/off")
            next_fs += 1
    if eq_b and keys[id(eq)] not in fs and next_fs <= MAX_FS:       # the recipe's EQ, in the Preset EQ
        assign(keys[id(eq)], _label(eq), next_fs)
        controls.append(f"FS{next_fs}: {_label(eq)} on/off")
        next_fs += 1
    tone["footswitch"] = {"dsp0": fs}
    tone["controller"] = {"dsp0": ctl}
    pgp.snapshots(doc)

    # Name, device, firmware.
    meta = doc["data"]["meta"]
    meta["name"] = fit_name(recipe["name"], pgp.NAME_MAX)
    meta["modifieddate"] = int(time.time())
    doc["data"]["device"] = pgp.DEVICE_IDS[device]
    doc["data"]["device_version"] = pgp.version_word()
    meta["appversion"] = pgp.version_word()

    # DSP: a rough check against the fullest presets we know work.
    src = pgp.source_catalog()
    total = sum((src.get(b.get("@model"), {}).get("dsp_load") or 0) for b in dsp.values()
                if isinstance(b, dict) and b.get("@model", "").startswith(("HD2", "VIC", "L6")))
    if total > DSP_WARN:
        by_hand.append(f"DSP: these blocks add up to {total:.0f} on POD Go Edit's scale, more than any full preset "
                       f"we've checked (~79). If POD Go Edit reports DSP full, swap the reverb or delay for a "
                       f"lighter one (a legacy model) or leave out an optional block")

    choices = []
    for s in seq:
        if s.role == "empty":
            continue
        b = dsp[keys[id(s)]]
        m = s.model or pgp.catalog().get(b["@model"]) or {}
        if s.block is None and s.role in ("volume", "fxloop"):
            part = "(built-in)"
        else:
            part = s.block["id"] if s.block else "(built-in)"
        choices.append({"slot": keys[id(s)], "part": part, "type": s.block["type"] if s.block else s.role,
                        "on": bool(b.get("@enabled", True)), "model": pgp.model_name(b["@model"]),
                        "based_on": m.get("based_on"), "matched": s.matched, "notes": s.notes,
                        "why": s.block.get("why") if s.block else None, "role": s.role})
    data = pgp.dumps(doc)
    return Result(data, doc, choices, dropped, by_hand, changes, controls, round(total, 1),
                  gates[0]["id"] if gates else None)


INPUT_GATE = {"model": "Input Noise Gate", "based_on": None, "tags": {"type": "noise-gate"}}


def placed(res: Result) -> dict:
    """Recipe block id -> {model, based_on, tags} of what it became (for translate's "what you're missing")."""
    out = {}
    ids = {k: b.get("@model") for k, b in pgp.chain(res.doc)}
    for c in res.choices:
        if c["part"] == "(built-in)":
            continue
        m = pgp.catalog().get(ids.get(c["slot"]), {})
        out[c["part"]] = {"model": c["model"], "based_on": c.get("based_on"), "tags": m.get("tags", {})}
    if res.gate:
        out[res.gate] = dict(INPUT_GATE)
    return out


def _ir_model() -> dict:
    m = pgp.source_catalog()["HD2_ImpulseResponse1024Mono"]
    return {"id": "HD2_ImpulseResponse1024Mono", "name": m["name"], "category": "fixed", "legacy": False,
            "based_on": None, "tags": {"type": "user-ir"},
            "params": [{k: p[k] for k in ("symbolicID", "name", "min", "max", "default", "valueType",
                                           "displayType")} for p in m["params"]]}


def _label(s: Slot) -> str:
    return pgp.model_name(s.data.get("@model", "")) if s.data else s.role


def _pedal_range(s: Slot, action: dict) -> tuple[str | None, float, float]:
    model = s.model or pgp.catalog().get(s.data.get("@model"))
    if not model:
        return None, 0, 0
    kind = "amp" if s.role == "amp" else kind_of(s.block["type"]) if s.block else "eq"
    params = params_of(model)
    for pid in KEYS.get(kind, {}).get(action["setting"], []):
        if pid in params:
            lo = convert(action["setting"], action.get("from", 0), params[pid])
            hi = convert(action["setting"], action.get("to", 100), params[pid])
            if lo is not None and hi is not None and not isinstance(lo, bool):
                return pid, lo, hi
    return None, 0, 0


def to_json(res: Result) -> dict:
    return {"name": res.doc["data"]["meta"]["name"], "choices": res.choices, "dropped": res.dropped,
            "by_hand": res.by_hand, "guitar_changes": res.adapt_changes, "controls": res.controls,
            "dsp": res.dsp}


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Tone recipe -> POD Go preset (.pgp)")
    ap.add_argument("recipe")
    ap.add_argument("-o", "--out")
    ap.add_argument("--pickup")
    ap.add_argument("--device", default="podgo", choices=sorted(pgp.DEVICE_IDS))
    a = ap.parse_args(argv)
    recipe = json.loads(Path(a.recipe).read_text(encoding="utf-8"))
    res = write(recipe, a.pickup, a.device)
    out = Path(a.out or Path(a.recipe).with_suffix(".pgp").name)
    out.write_bytes(res.data)
    print(res.report())
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
