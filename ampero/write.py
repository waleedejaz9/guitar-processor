"""Tone recipe -> Ampero .prst patch, with a report of every choice and compromise.

Usage:
  python ampero/write.py recipe.json [-o out.prst] [--firmware 4.0] [--pickup neck]
                         [--allow-tentative] [--json report.json] [--bpm 72]

  --bpm sets the song tempo; delays given as note values follow it (recipe/tempo.py).

Steps:
  1. Validate the recipe, then adapt it to its guitar and pickup (guitars/profile.py).
  2. Give each block a slot: amp, cab, gate (NR), EQ, delay, reverb have their own;
     everything else shares FX1/FX2/FX3. Extra blocks are dropped, least important first.
  3. Pick a model per block: exact gear, then family, group, gain and voicing. Only models
     whose stored number is known can be written. Numbers marked tentative in
     catalog/ids.json are skipped unless --allow-tentative, since a wrong number loads
     a different model.
  4. Turn device-neutral settings into the model's knobs; knobs the recipe doesn't
     mention get a neutral default.
  5. Fill a template patch (templates/base.prst, a patch known to load on firmware 4.0),
     set the chain order and tempo, then run the patch checker on the result.

Not written yet (listed in the report): cab mic/cut knobs and patch volume (their
encoding is unknown, see ROADMAP #3), CTRL/expression assignments (#12).
"""
from __future__ import annotations

import copy
import itertools
import json
import math
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "guitars"))
from check import check  # noqa: E402
from prst import CURVES, IDS, OLDER_FORMATS, SLOT_NAMES, Patch, Slot, identify, load_catalog  # noqa: E402
from profile import adapt  # noqa: E402
from validate import SCHEMA, TAXONOMY, delay_ms, schema_errors, tone_checks  # noqa: E402

TEMPLATE = HERE / "templates" / "base.prst"
TEMPO_OFF = 0x1B8
VERSION_OFF = 0x0C
DEFAULT_ORDER = list(range(9))  # FX1 FX2 AMP NR CAB EQ FX3 DLY RVB
FX_SLOTS = (0, 1, 6)
FIXED_SLOT = {"amp": 2, "noise-gate": 3, "cab": 4, "acoustic-body": 4, "graphic-eq": 5,
              "parametric-eq": 5, "delay": 7, "reverb": 8}
TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
IMPORTANCE = {"core": 0, "supporting": 1, "optional": 2}
CONFIDENCE_PENALTY = {"confirmed": 0, "likely": 3, "tentative": 25}
MAX_NUMBER = 256


@dataclass
class Choice:
    block: dict
    slot: int
    model: dict
    number: int
    mapping: str              # confidence of the model number
    score: float
    matched: list[str]        # what matched: gear / family / group / type
    notes: list[str] = field(default_factory=list)


@dataclass
class Result:
    data: bytes
    choices: list[Choice]
    dropped: list[str]        # blocks that didn't fit, with reason
    not_written: list[str]    # settings the file format can't take yet
    adapt_changes: list[str]
    findings: list            # check.py findings on the result
    controls: list[str] = field(default_factory=list)  # footswitch/pedal assignments written

    def report(self) -> str:
        lines = []
        if self.adapt_changes:
            lines.append("Adjustments:")
            lines += [f"  - {c}" for c in self.adapt_changes]
        lines.append("Blocks (signal order):")
        for c in self.choices:
            state = "" if c.block.get("enabled", True) else " (off)"
            how = ", ".join(c.matched) if c.matched else "nearest type only"
            sure = "" if c.mapping == "confirmed" else f"; model number {c.mapping}"
            lines.append(f"  {SLOT_NAMES[c.slot]:<4} {c.block['id']}{state} -> {c.model['name']} "
                         f"(#{c.number}; matched {how}{sure})")
            lines += [f"       {n}" for n in c.notes]
        if self.controls:
            lines.append("Controls:")
            lines += [f"  {n}" for n in self.controls]
        if self.dropped:
            lines.append("Left out:")
            lines += [f"  - {d}" for d in self.dropped]
        if self.not_written:
            lines.append("Set these by hand on the device:")
            lines += [f"  - {n}" for n in self.not_written]
        issues = [f for f in self.findings if f.level != "info"]
        lines.append("Checker: " + ("no problems" if not issues else ""))
        lines += [f"  {f}" for f in issues]
        return "\n".join(lines)


# --- model numbers -----------------------------------------------------------
def number_index(catalog: dict, ids: dict) -> dict[int, dict[str, tuple[int, str]]]:
    """slot -> model name -> (stored number, mapping confidence), for every mapped number."""
    out: dict[int, dict[str, tuple[int, str]]] = {}
    for i, slot in enumerate(SLOT_NAMES):
        names: dict[str, tuple[int, str]] = {}
        for n in range(MAX_NUMBER):
            m = identify(slot, Slot(True, n, [None] * 15), catalog, ids)
            if m.model is None or m.user_ir_slot is not None:
                continue
            best = names.get(m.model["name"])
            if best is None or CONFIDENCE_PENALTY[m.confidence] < CONFIDENCE_PENALTY[best[1]]:
                names[m.model["name"]] = (n, m.confidence)
        out[i] = names
    return out


# --- model choice ------------------------------------------------------------
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def score(block: dict, model: dict) -> tuple[float, list[str]] | None:
    """How well a catalog model fits a recipe block; None if it can't stand in at all."""
    tags, want = model.get("tags", {}), block.get("match", {})
    btype, mtype = block["type"], tags.get("type")
    if btype in ("graphic-eq", "parametric-eq"):
        # Graphic EQ: the only EQ whose band gains are in dB with a known encoding.
        return (100.0, ["type"]) if model["name"] == "Graphic EQ" else None
    if mtype != btype and TYPE_CLASS.get(mtype) != TYPE_CLASS.get(btype):
        return None
    s, matched = 0.0, []
    if mtype == btype:
        s += 30
        matched.append("type")
    gear = want.get("gear")
    if gear and _norm(gear) in _norm(model.get("based_on") or ""):
        s += 100
        matched.append("gear")
    elif gear and len(gear.split()[0]) > 2 and _norm(gear.split()[0]) in _norm(model.get("based_on") or ""):
        s += 12  # same maker (a Marshall for a Marshall): a better stand-in than another brand
        matched.append("maker")
    if want.get("family") and want["family"] == tags.get("family"):
        s += 50
        matched.append("family")
    if want.get("group") and want["group"] == tags.get("group"):
        s += 20
        matched.append("group")
    if "gain" in want and "gain" in tags:
        s -= 8 * abs(want["gain"] - tags["gain"])
    s += 6 * len(set(want.get("voicing", [])) & set(tags.get("voicing", [])))
    if want.get("size") and want["size"] in model["name"]:
        s += 10
        matched.append("size")
    return s, matched


def few_knobs_penalty(block: dict, model: dict) -> float:
    """An Ampero model that can't take most of the block's settings (a preset-button chorus for a
    chorus with depth, rate and mix) loses what made it the same family: the knobs are the tone.
    Ampero only: knob_targets knows the Ampero's knob names."""
    st = [k for k in block.get("settings", {}) if k not in ("trails", "sync", "division", "time_ms", "bands")]
    if len(st) < 3 or block["type"] in ("amp", "cab") or not model.get("params"):
        return 0.0
    kept = set(knob_targets(block, model)) & set(st)
    return 60.0 if len(kept) * 2 < len(st) else 0.0


def candidates(block: dict, slot: int, catalog: dict, numbers: dict, allow_tentative: bool):
    """(score, model, number, confidence, matched), best first."""
    out = []
    for m in catalog[SLOT_NAMES[slot]]["models"]:
        if m["name"] not in numbers[slot]:
            continue
        n, conf = numbers[slot][m["name"]]
        # Never a guessed number by default: a wrong one can crash Ampero Editor on import.
        if conf == "tentative" and not allow_tentative:
            continue
        sc = score(block, m)
        if sc is None:
            continue
        out.append((sc[0] - CONFIDENCE_PENALTY[conf] - few_knobs_penalty(block, m), m, n, conf, sc[1]))
    return sorted(out, key=lambda c: -c[0])


def best_unrestricted(block: dict, slots: list[int], catalog: dict) -> tuple[float, dict] | None:
    """Best model ignoring whether its number is known: used to say what was given up."""
    best = None
    for slot in slots:
        for m in catalog[SLOT_NAMES[slot]]["models"]:
            sc = score(block, m)
            if sc and (best is None or sc[0] > best[0]):
                best = (sc[0], m)
    return best


# --- knobs -------------------------------------------------------------------
def _opts(rng: str | None) -> list[str] | None:
    if rng and "/" in rng and not re.search(r"\d(Hz|kHz)", rng):
        return rng.split("/")
    return None


def default_value(p: dict) -> int:
    rng = (p["range"] or "").replace(" ", "")
    if _opts(rng):
        return 0
    m = re.fullmatch(r"(\d+)ms-(\d+)ms", rng)
    if m:
        return max(int(m.group(1)), min(int(m.group(2)), 400 if int(m.group(2)) > 100 else 20))
    if rng in ("-12dB~+12dB", "±12dB"):
        return 12
    m = re.fullmatch(r"-(\d+)(?:Cents)?~(?:0~)?\+(\d+)(?:Cents)?", rng)
    if m:
        return int(m.group(1))
    if re.fullmatch(r"0~[+-]\d+", rng):
        return 0
    return 50


def _round(v: float) -> int:
    """Half away from zero (Python's round() sends 12.5 to 12)."""
    return int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))


def _first(names: list[str], *wanted: str) -> str | None:
    return next((w for w in wanted if w in names), None)


def knob_targets(block: dict, model: dict) -> dict[str, tuple[str, callable]]:
    """recipe setting -> (param name, converter). Converters get the recipe value."""
    names = [p["name"] for p in model["params"]]
    cls = TYPE_CLASS.get(block["type"])
    same = lambda v: v  # noqa: E731
    inv = lambda v: 100 - v  # noqa: E731
    t: dict[str, tuple[str, callable]] = {}

    def put(key, param, conv=same):
        if param and key not in t and param not in (p for p, _ in t.values()):
            t[key] = (param, conv)

    if cls == "amp":
        put("gain", _first(names, "Drive", "Gain", "Volume", "Volume 1"))
        put("master", _first(names, "Master", "Output", "Volume", "Volume 2"))
        put("bass", "Bass" if "Bass" in names else None)
        put("mid", _first(names, "Middle"))
        put("treble", _first(names, "Treble"))
        if "treble" not in t:
            put("treble", _first(names, "Tone", "Tone 1"))
            put("treble", _first(names, "Tone Cut"), inv)
        put("presence", _first(names, "Presence"))
        put("bright", _first(names, "Bright"), lambda v: int(bool(v)))
        put("level", _first(names, "Output", "Master"))
    elif cls in ("drive", "dynamics", "filter", "pitch", "modulation"):
        put("gain", _first(names, "Gain", "Drive", "Fuzz", "Boost", "Saturation"))
        put("sustain", _first(names, "Sustain", "Ratio"))
        put("attack", _first(names, "Attack"))
        put("threshold", _first(names, "Threshold"))
        put("level", _first(names, "Volume", "Level", "Output"))
        put("tone", _first(names, "Tone"))
        put("bass", _first(names, "Bass", "Low"))
        if "treble" in block.get("settings", {}) and "tone" not in block.get("settings", {}):
            put("treble", _first(names, "Treble", "High"))
        put("tone", _first(names, "Treble", "High"))
        put("mid", _first(names, "Middle", "Mid"))
        put("treble", _first(names, "Treble", "High"))
        put("rate", _first(names, "Rate", "Trm Rate", "Phaser Rate", "Flg Rate"))
        put("depth", _first(names, "Depth", "Trm Depth", "Phaser Depth", "Flg Depth"))
        put("feedback", _first(names, "Feedback"))
        put("mix", _first(names, "Mix", "Blend", "E.Level", "Wet"))
        put("position", _first(names, "Position"))
        if block["type"] == "wah":
            put("position", _first(names, "Range"))  # a wah's sweep is its Range knob
        put("semitones", _first(names, "Pitch"), lambda v: v + 24)
        if block["type"] == "acoustic-sim":      # AC Sim: body resonance and top-end sparkle
            put("body", _first(names, "Body"))
            put("top", _first(names, "Top"))
            put("shape", _first(names, "Shape"))
    elif cls == "delay":
        put("mix", _first(names, "Mix", "Dly Mix", "Mix A"))
        put("feedback", _first(names, "Feedback", "FB A"))
        put("modulation", _first(names, "Mod", "Sweep Depth", "Trem Depth"))
        put("high_damp", _first(names, "Tone"), inv)
        put("high_damp", _first(names, "Hi Cut"), inv)
        put("trails", _first(names, "Trail"), lambda v: int(bool(v)))
    elif cls == "reverb":
        put("mix", _first(names, "Mix"))
        put("decay", _first(names, "Decay"))
        put("pre_delay_ms", _first(names, "Pre Delay"), lambda v: max(0, min(100, round(v))))
        put("high_damp", _first(names, "High Damp"))
        put("high_damp", _first(names, "Tone"), inv)
        put("high_damp", _first(names, "Hi End"), inv)  # Hi End -50~+50, stored +50: 50 - damp + 50
        put("trails", _first(names, "Trail"), lambda v: int(bool(v)))
    elif block["type"] == "noise-gate":
        put("threshold", _first(names, "Threshold"))
    return t


def set_knobs(block: dict, model: dict, bpm: float) -> tuple[list[int | None], list[str]]:
    params = model["params"]
    values = [default_value(p) for p in params]
    notes: list[str] = []
    names = [p["name"] for p in params]
    st = block.get("settings", {})
    used: set[str] = set()
    for key, (pname, conv) in knob_targets(block, model).items():
        if key in st:
            values[names.index(pname)] = _round(conv(st[key]))
            used.add(key)

    cls = TYPE_CLASS.get(block["type"])
    if cls == "delay":
        time_p = _first(names, "Time", "Time A")
        ms = st.get("time_ms")
        if "division" in st:
            ms = delay_ms(st["division"], bpm)
            notes.append(f"{st['division']} at {bpm:g} BPM = {ms:.0f} ms; Sync left off so the time "
                         f"stays put (tap tempo won't move it)")
            used.add("division")
        if ms and time_p:
            lo, hi = map(int, re.findall(r"\d+", params[names.index(time_p)]["range"])[:2])
            if not lo <= ms <= hi:
                notes.append(f"delay time {ms:.0f} ms clamped to {lo}-{hi} ms")
            values[names.index(time_p)] = max(lo, min(hi, round(ms)))
            used.add("time_ms")
        used.add("sync")
    if cls == "reverb" and st.get("pre_delay_ms", 0) > 100 and "Pre Delay" in names:
        notes.append(f"pre-delay {st['pre_delay_ms']} ms clamped to 100 ms (Ampero maximum)")
    if block["type"] in ("graphic-eq", "parametric-eq"):
        values, eq_notes = eq_values(st.get("bands", []), params, values)
        notes += eq_notes
        used.add("bands")
        if "level" in st:
            values[names.index("Volume")] = round(st["level"])
            used.add("level")
    if cls == "amp" and "tone" in st and "tone" not in used:
        taken = {p for p, _ in knob_targets(block, model).values()}
        tone_p = next((n for n in ("Tone", "Tone 1", "Tone Cut") if n in names and n not in taken), None)
        if tone_p:
            values[names.index(tone_p)] = round(100 - st["tone"] if tone_p == "Tone Cut" else st["tone"])
            used.add("tone")
    if block["type"] in ("cab", "acoustic-body"):
        used |= set(st)  # reported under "set by hand"

    skipped = sorted(set(st) - used)
    if skipped:
        notes.append("no knob for: " + ", ".join(skipped))
    return values, notes


def _freq(name: str) -> float | None:
    m = re.fullmatch(r"([\d.]+)(k?)Hz", name)
    return float(m.group(1)) * (1000 if m.group(2) else 1) if m else None


def graphic_gains(bands: list[dict], freqs: list[tuple]) -> tuple[dict, list[str]]:
    """Recipe EQ moves -> gain per graphic-EQ band. freqs: [(key, Hz)], keys are what the dict uses.

    A peak goes to the nearest band. A shelf moves every band past its corner: full gain from an
    octave beyond it, half at the corner, nothing from half an octave before it."""
    notes: list[str] = []
    gains: dict = {}
    for b in bands:
        shape = b.get("shape", "peak")
        if shape in ("low-shelf", "high-shelf"):
            sign = 1 if shape == "high-shelf" else -1
            for k, f in freqs:
                w = max(0.0, min(1.0, 0.5 + sign * math.log2(f / b["freq_hz"])))
                if w:
                    gains[k] = gains.get(k, 0) + b["gain_db"] * w
            continue
        k, f = min(freqs, key=lambda x: abs(math.log(x[1] / b["freq_hz"])))
        gains[k] = gains.get(k, 0) + b["gain_db"]
        if abs(math.log2(f / b["freq_hz"])) > 0.35:
            notes.append(f"{b['freq_hz']:g} Hz {b['gain_db']:+g} dB went to the {k} band")
    return gains, notes


def eq_values(bands: list[dict], params: list[dict], values: list[int]) -> tuple[list[int], list[str]]:
    """Put each recipe band on the nearest Graphic EQ band (dB + 12, whole dB); shelves spread."""
    freqs = [(i, _freq(p["name"])) for i, p in enumerate(params) if _freq(p["name"])]
    gains, notes = graphic_gains(bands, freqs)
    notes = [re.sub(r"the (\d+) band", lambda m: f"the {params[int(m.group(1))]['name']} band", n) for n in notes]
    for i, g in gains.items():
        values[i] = max(0, min(24, _round(g + 12)))
    return values, notes


# --- slots -------------------------------------------------------------------
def merge_eqs(blocks: list[dict]) -> tuple[list[dict], list[str]]:
    """The Ampero has one EQ slot: fold every EQ block into the first one."""
    eqs = [b for b in blocks if b["type"] in ("graphic-eq", "parametric-eq")]
    if len(eqs) < 2:
        return blocks, []
    first = copy.deepcopy(eqs[0])
    bands = list(first.get("settings", {}).get("bands", []))
    for e in eqs[1:]:
        bands += e.get("settings", {}).get("bands", [])
    first.setdefault("settings", {})["bands"] = bands
    first["enabled"] = any(e.get("enabled", True) for e in eqs)
    note = f"merged EQ blocks {', '.join(e['id'] for e in eqs)} into one EQ (one EQ slot)"
    out = [first if b is eqs[0] else b for b in blocks if b not in eqs[1:]]
    return out, [note]


def route(blocks: list[dict], catalog: dict, numbers: dict, allow_tentative: bool):
    """Assign blocks to slots. Returns (choices, dropped)."""
    dropped: list[str] = []
    fixed: dict[int, dict] = {}
    fx: list[dict] = []
    by_importance = sorted(blocks, key=lambda b: IMPORTANCE[b.get("importance", "supporting")])
    for b in by_importance:
        slot = FIXED_SLOT.get(b["type"])
        if slot is None:
            fx.append(b)
        elif slot in fixed:
            dropped.append(f"{b['id']} ({b['type']}): the Ampero has one {SLOT_NAMES[slot]} slot, "
                           f"used by {fixed[slot]['id']}")
        else:
            fixed[slot] = b
    if len(fx) > len(FX_SLOTS):
        for b in fx[len(FX_SLOTS):]:
            dropped.append(f"{b['id']} ({b['type']}): only 3 FX slots; kept more important blocks")
        fx = fx[:len(FX_SLOTS)]

    choices: list[Choice] = []
    for slot, b in fixed.items():
        cand = candidates(b, slot, catalog, numbers, allow_tentative)
        if not cand:
            dropped.append(f"{b['id']} ({b['type']}): no writable model for this type")
            continue
        sc, m, n, conf, matched = cand[0]
        choices.append(Choice(b, slot, m, n, conf, sc, matched))

    # FX: try every way of putting the blocks into FX1/FX2/FX3; keep the best total.
    best_total, best = -math.inf, []
    for perm in itertools.permutations(FX_SLOTS, len(fx)):
        total, picked = 0.0, []
        for b, slot in zip(fx, perm):
            cand = candidates(b, slot, catalog, numbers, allow_tentative)
            if not cand:
                total -= 1000  # the block would be lost in this arrangement
                continue
            sc, m, n, conf, matched = cand[0]
            total += sc
            picked.append(Choice(b, slot, m, n, conf, sc, matched))
        if total > best_total:
            best_total, best = total, picked
    placed = {c.block["id"] for c in best}
    for b in fx:
        if b["id"] not in placed:
            dropped.append(f"{b['id']} ({b['type']}): no writable model for this type")
    return choices + best, dropped


def chain_order(blocks: list[dict], choices: list[Choice]) -> list[int]:
    """Used slots take the recipe's order; unused slots keep their default positions."""
    slot_of = {c.block["id"]: c.slot for c in choices}
    used = [slot_of[b["id"]] for b in blocks if b["id"] in slot_of]
    positions = [i for i, s in enumerate(DEFAULT_ORDER) if s in used]
    order = list(DEFAULT_ORDER)
    for pos, slot in zip(positions, used):
        order[pos] = slot
    return order


# --- main --------------------------------------------------------------------
def write(recipe: dict, firmware: str = "4.0", pickup: str | None = None,
          allow_tentative: bool = False, template: Path = TEMPLATE) -> Result:
    errors = schema_errors(recipe, SCHEMA)
    if not errors:
        errors = tone_checks(recipe)[0]
    if errors:
        raise ValueError("recipe is invalid:\n  " + "\n  ".join(errors))
    changes: list[str] = []
    if "adapted_for" not in recipe and "guitar" in recipe:
        recipe, changes = adapt(recipe, pickup)

    catalog = load_catalog(firmware)
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    numbers = number_index(catalog, ids)
    bpm = recipe.get("tempo", {}).get("bpm", 120)

    blocks, merge_notes = merge_eqs(recipe["chain"])
    changes += merge_notes
    choices, dropped = route(blocks, catalog, numbers, allow_tentative)

    patch = Patch.decode(template.read_bytes())
    patch.name = _patch_name(recipe)
    for s in patch.slots:
        s.on = False
    not_written: list[str] = []
    for c in choices:
        values, c.notes = set_knobs(c.block, c.model, bpm)
        older = ids.get("older_format_knobs", {}).get(c.model["name"])
        if older and patch.raw[VERSION_OFF] in OLDER_FORMATS and len(values) > older["knobs"]:
            cut = [p["name"] for p in c.model["params"][older["knobs"]:]]
            values = values[:older["knobs"]]
            c.notes.append(f"{', '.join(cut)} left out: the template's older file format stores "
                           f"{older['knobs']} knobs for {c.model['name']}")
        slot = patch.slots[c.slot]
        slot.on = c.block.get("enabled", True)
        slot.model = c.number
        if c.slot == 4:  # cab: knob encoding unknown, keep the template's knobs
            cab = c.block.get("settings", {})
            if cab:
                not_written.append(f"cab {c.model['name']}: " + ", ".join(f"{k} {v}" for k, v in cab.items()
                                                                          if k != "ir"))
            if "ir" in cab:
                not_written.append(f"cab: recipe asks for IR '{cab['ir']['name']}'; load it as a User IR "
                                   f"and pick it in the CAB block (convert it first: IRs tab, or ir/convert.py)")
        else:
            slot.params = values + [None] * (15 - len(values))
        # What the best model would have been, if it couldn't be written.
        ideal = best_unrestricted(c.block, [c.slot], catalog)
        if ideal and ideal[1]["name"] != c.model["name"] and ideal[0] > c.score + CONFIDENCE_PENALTY[c.mapping]:
            n = numbers[c.slot].get(ideal[1]["name"])
            why = ("its model number is only a guess (use --allow-tentative to try it)" if n
                   else "its model number isn't known yet")
            c.notes.insert(0, f"closer match {ideal[1]['name']} skipped: {why}")
        want = c.block.get("match", {})
        if want.get("family") and want["family"] != c.model["tags"].get("family"):
            have = load_catalog("4.1")
            newer = [m for m in have[SLOT_NAMES[c.slot]]["models"]
                     if m["tags"].get("family") == want["family"] and m.get("added_in", "4.0") > firmware]
            if newer:
                c.notes.insert(0, f"wanted family {want['family']}: {', '.join(m['name'] for m in newer)} "
                                  f"needs firmware {min(m['added_in'] for m in newer)}+")
    for c in choices:
        if c.mapping == "tentative" and not allow_tentative:
            not_written.append(f"check the {SLOT_NAMES[c.slot]} block shows {c.model['name']} after loading: its model "
                               f"number is a best guess; pick {c.model['name']} there if it shows something else")
    controls, by_hand = apply_controls(patch, recipe, choices)
    not_written += by_hand
    patch.chain = chain_order(blocks, choices)
    choices.sort(key=lambda c: patch.chain.index(c.slot))
    data = bytearray(patch.encode())
    data[TEMPO_OFF] = max(40, min(250, round(bpm)))

    if "output" in recipe:
        not_written.append(f"patch volume {recipe['output'].get('level')} (location in the file not known yet)")
    findings = check(bytes(data), firmware)
    return Result(bytes(data), choices, dropped, not_written, changes, findings, controls)


def apply_controls(patch: Patch, recipe: dict, choices: list[Choice]) -> tuple[list[str], list[str]]:
    """Write the recipe's footswitch and pedal jobs. Returns (what was set, what to do by hand).

    The Ampero has one CTRL footswitch per patch, which can only switch modules on/off,
    and two expression inputs (EXP 1 built in, EXP 2 external) with up to 4 targets each.
    Anything from the template is cleared first.
    """
    patch.ctrl_targets = [0] * 9
    for t in patch.exp:
        t.module = 0
    patch.vol_range = (0, 100, 0)
    by_id = {c.block["id"]: c for c in choices}
    done: list[str] = []
    by_hand: list[str] = []
    switches = [c for c in recipe.get("controls", []) if c["input"] == "switch"]
    pedals = [c for c in recipe.get("controls", []) if c["input"] == "pedal"]

    def label(ctl):
        return f"'{ctl.get('label', ctl['id'])}'"

    for n, ctl in enumerate(switches):
        if n:
            by_hand.append(f"switch {label(ctl)}: the Ampero has one CTRL footswitch per patch; "
                           f"make a second patch or use a footswitch on the device")
            continue
        toggled = []
        for a in ctl["actions"]:
            c = by_id.get(a["block"])
            if c is None:
                by_hand.append(f"switch {label(ctl)}: block {a['block']} isn't in this patch")
            elif a.get("toggle"):
                patch.ctrl_targets[c.slot] = 1
                toggled.append(f"{SLOT_NAMES[c.slot]} ({c.block['id']}, "
                               f"{'off' if not c.block.get('enabled', True) else 'on'} at patch load)")
            else:
                by_hand.append(f"switch {label(ctl)}: CTRL can only switch modules on/off, not move "
                               f"{a['block']} {a.get('setting')}")
        if toggled:
            done.append(f"CTRL {label(ctl)} toggles " + ", ".join(toggled))

    for n, ctl in enumerate(pedals):
        if n > 1:
            by_hand.append(f"pedal {label(ctl)}: only EXP 1 and EXP 2 exist")
            continue
        exp_name = "EXP 1 (built-in pedal)" if n == 0 else "EXP 2 (external pedal)"
        curve = CURVES.index(ctl.get("curve", "line"))
        k = 0
        for a in ctl["actions"]:
            c = by_id.get(a["block"])
            target = knob_targets(c.block, c.model).get(a.get("setting", "")) if c else None
            if c is None:
                by_hand.append(f"pedal {label(ctl)}: block {a['block']} isn't in this patch")
                continue
            if a.get("toggle") or not target:
                by_hand.append(f"pedal {label(ctl)}: {c.model['name']} has no knob for "
                               f"{a.get('setting') or 'switching'}")
                continue
            pname, conv = target
            names = [q["name"] for q in c.model["params"]]
            idx = names.index(pname)
            if not re.fullmatch(r"0[~-]100", (c.model["params"][idx]["range"] or "").replace(" ", "")):
                by_hand.append(f"pedal {label(ctl)}: {pname} isn't a 0-100 knob; set its range by hand")
                continue
            if k == 4:
                by_hand.append(f"pedal {label(ctl)}: more than 4 targets; {a['block']} left out")
                continue
            lo = max(0, min(100, round(conv(a.get("from", 0)))))
            hi = max(0, min(100, round(conv(a.get("to", 100)))))
            rec = patch.exp[n * 4 + k]
            rec.module, rec.model, rec.reserved, rec.param = c.slot + 1, c.number, 0, idx
            rec.min, rec.max, rec.curve = lo, hi, curve
            k += 1
            done.append(f"{exp_name} {label(ctl)}: {SLOT_NAMES[c.slot]} {c.model['name']} {pname} "
                        f"{lo}->{hi} ({CURVES[curve]})")
        if k and n == 0:
            done.append("  If the built-in pedal acts as a volume pedal, press its toe switch to make it "
                        "an expression pedal (where the patch stores that mode isn't known yet).")
    return done, by_hand


def _patch_name(recipe: dict, limit: int = 16) -> str:
    """The recipe's short_name, or its name shortened readably (zoom/write.py's fit_name) to 16 characters."""
    import importlib.util
    mod = sys.modules.get("zoom_write_names")
    if mod is None:
        spec = importlib.util.spec_from_file_location("zoom_write_names", Path(__file__).parent.parent / "zoom" / "write.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["zoom_write_names"] = mod
        spec.loader.exec_module(mod)
    return mod.patch_name(recipe, limit)


def main(args: list[str]) -> int:
    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default

    allow = "--allow-tentative" in args
    args = [a for a in args if a != "--allow-tentative"]
    out, firmware, pickup, report_json = opt("-o"), opt("--firmware", "4.0"), opt("--pickup"), opt("--json")
    bpm = opt("--bpm")
    if len(args) != 1:
        print(__doc__)
        return 2
    src = Path(args[0])
    recipe = json.loads(src.read_text(encoding="utf-8"))
    try:
        tempo_changes: list[str] = []
        if bpm:
            from tempo import retempo
            recipe, tempo_changes = retempo(recipe, float(bpm))
        res = write(recipe, firmware, pickup, allow)
        res.adapt_changes[:0] = tempo_changes
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = Path(out) if out else src.with_suffix(".prst")
    out.write_bytes(res.data)
    print(f"wrote {out} ({len(res.data)} bytes, firmware {firmware})")
    print(res.report())
    if report_json:
        Path(report_json).write_text(json.dumps({
            "file": str(out),
            "blocks": [{"id": c.block["id"], "slot": SLOT_NAMES[c.slot], "model": c.model["name"],
                        "number": c.number, "mapping": c.mapping, "matched": c.matched, "notes": c.notes}
                       for c in res.choices],
            "dropped": res.dropped, "set_by_hand": res.not_written, "guitar_changes": res.adapt_changes,
            "checker": [str(f) for f in res.findings],
        }, indent=1), encoding="utf-8")
    return 1 if any(f.level == "error" for f in res.findings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
