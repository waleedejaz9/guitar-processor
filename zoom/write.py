"""Tone recipe -> Zoom G1on / G1Xon patch (5 effects), with a report of every choice and compromise.

Usage:
  python zoom/write.py recipe.json [--pickup neck] [--bpm 72] [--out LINE] [--json patch.json]

The result is a device patch in the pedal's own display values (what its screen shows: Gain 0-100,
Level 0-150, Time in ms...). zoom/sysex.py turns it into MIDI messages; the website sends them to
the pedal over USB (Web MIDI). There is no patch file format to import on this pedal.

How the G1on/G1Xon differs from the Ampero:
  - 5 effect slots in a chain, any effect in any slot (amps are effects too);
  - the cab isn't a block: it's the CAB parameter of the amp effect, and OUT says what the
    pedal feeds (LINE = headphones/PA/FRFR, COMBO FRONT = a guitar amp's input...);
  - no CTRL footswitch or per-patch pedal assignments in the patch: footswitch/pedal setups
    go in the report as things to do on the pedal (the G1Xon's pedal drives the PEDAL effects).
"""
from __future__ import annotations

import copy
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for d in ("recipe", "guitars", "ampero"):
    sys.path.insert(0, str(ROOT / d))
from profile import adapt  # noqa: E402
from tempo import delay_ms  # noqa: E402
from validate import SCHEMA, TAXONOMY, schema_errors, tone_checks  # noqa: E402
from write import graphic_gains, merge_eqs, score  # noqa: E402  (ampero/write.py: device-neutral parts)

CATALOG = json.loads((HERE / "catalog" / "g1xon.json").read_text(encoding="utf-8"))
MODELS = {m["name"]: m for m in CATALOG["models"]}
CABS = [c for c in CATALOG["tables"]["cab"] if c.get("tags")]
OUTS = CATALOG["tables"]["out"]
SLOTS = CATALOG["chain_slots"]
NAME_MAX = 10
TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
IMPORTANCE = {"core": 0, "supporting": 1, "optional": 2}
EQ_TYPES = ("graphic-eq", "parametric-eq")
PEDAL_ONLY = {m["name"] for m in CATALOG["models"] if m["category"] == "Pedal"}  # G1Xon only
# Effects whose ID on the pedal is known (zoom/catalog/ids.json): only these can be sent over MIDI.
# The G1Xon's PEDAL effects aren't among them yet, so they're suggested as a swap instead.
SENDABLE = {n for n, i in json.loads((HERE / "catalog" / "ids.json").read_text(encoding="utf-8"))["effects"].items() if i}


@dataclass
class Effect:
    model: str
    on: bool
    values: dict[str, int | float | str]     # display values, by parameter name
    block: str = ""                           # recipe block id


@dataclass
class ZoomPatch:
    name: str
    effects: list[Effect]                    # signal order, at most 5
    level: int = 100                         # patch level (display value)
    device: str = "g1xon"


@dataclass
class Result:
    patch: ZoomPatch
    choices: list[dict]
    dropped: list[str]
    by_hand: list[str]
    adapt_changes: list[str]

    def report(self) -> str:
        lines = [f"Patch '{self.patch.name}' for Zoom {'G1Xon' if self.patch.device == 'g1xon' else 'G1on'}",
                 "Effects (signal order):"]
        for c in self.choices:
            lines.append(f"  {c['slot']}  {c['block']}{'' if c['on'] else ' (off)'} -> {c['model']} "
                         f"({', '.join(c['matched']) or 'closest type'})")
            lines += [f"       {n}" for n in c["notes"]]
        for d in self.dropped:
            lines.append(f"  left out: {d}")
        if self.adapt_changes:
            lines.append("Adjusted for the guitar:")
            lines += [f"  - {c}" for c in self.adapt_changes]
        if self.by_hand:
            lines.append("Set these by hand on the pedal:")
            lines += [f"  - {b}" for b in self.by_hand]
        return "\n".join(lines)


NAME_ABBR = {"rhythm": "Rhy", "ambient": "Amb", "overdrive": "OD", "distortion": "Dist", "clean": "Cln",
             "delay": "Dly", "reverb": "Verb"}


def patch_name(recipe: dict, limit: int = NAME_MAX) -> str:
    """The name to store in the patch: the recipe's own short_name when it fits, else the name fitted."""
    short = " ".join(re.sub(r"[^ -~]", "", str(recipe.get("short_name") or "")).split())
    return short if short and len(short) <= limit else fit_name(recipe["name"], limit)


def fit_name(name: str, limit: int = NAME_MAX) -> str:
    """Fit a name into the pedal's 10 characters: whole words, or the
    first word plus the others without vowels when that keeps more words
    ('Tele Worship Ambient Clean' -> 'Tele Wrshp')."""
    name = " ".join(re.sub(r"[^ -~]", "", name).split())
    if len(name) <= limit:
        return name
    # Cheap, readable steps first: drop a "(...)" note, then common abbreviations, then run the
    # words together ('Gospel Jazz Clean' -> 'GospelJazzClean' on a 16-character Ampero).
    bare = " ".join(re.sub(r"\([^)]*\)", " ", name).split()) or name
    abbr = " ".join(NAME_ABBR.get(w.lower(), w) for w in bare.split())
    for cand in (bare, abbr, bare.replace(" ", ""), abbr.replace(" ", "")):
        if len(cand) <= limit:
            return cand
    name = bare
    words = name.split()

    def join(ws):
        out = ""
        for w in ws:
            if len((out + " " + w).strip()) > limit:
                break
            out = (out + " " + w).strip()
        return out

    fit = join(words)
    novowel = [w[0] + re.sub(r"[aeiouAEIOU]", "", w[1:]) for w in words]
    short = join([words[0][:limit]] + novowel[1:])
    best = short if len(short.split()) > len(fit.split()) else (fit or short)
    # Only one word left of two or three: the first word, then the rest run together with at least
    # two letters each ('Worship Dotted Lead' -> 'Wrshp DtLd'), so names don't all read 'Worship'.
    if len(best.split()) == 1 and 2 <= len(words) <= 3:
        rest = novowel[1:]
        for n in range(max(len(w) for w in rest), 1, -1):
            tail = "".join(w[:n] for w in rest)
            for head in (words[0], novowel[0]):
                cand = f"{head} {tail}"
                if len(cand) <= limit:
                    return cand
    return best or name[:limit]


# --- values -------------------------------------------------------------------
def numeric_range(rng: str) -> tuple[float, float] | None:
    m = re.fullmatch(r"(-?[\d.]+)~(-?[\d.]+)", rng)
    return (float(m.group(1)), float(m.group(2))) if m else None


def options(rng: str) -> list[str] | None:
    if "~" in rng or "Table" in rng:
        return None
    return re.split(r"[,/]", rng)


def scale(v: float, rng: str) -> float:
    """Recipe knob 0-100 -> the parameter's own range."""
    lo, hi = numeric_range(rng)
    x = lo + (hi - lo) * max(0.0, min(100.0, v)) / 100
    return round(x, 1) if "." in rng else int(math.floor(x + 0.5))


def level_value(v: float) -> int:
    """Recipe level (50 = unity) -> Zoom Level 0-150 (100 = unity)."""
    v = max(0.0, min(100.0, v))
    return int(round(v * 2 if v <= 50 else 100 + (v - 50)))


def default_values(model: dict) -> dict:
    out = {}
    for p in model["params"]:
        rng = p["range"]
        if p["name"].lower() == "level":
            out[p["name"]] = 100
        elif p["name"] == "CAB":
            out[p["name"]] = "OFF"
        elif p["name"] == "OUT":
            out[p["name"]] = "LINE"
        elif options(rng):
            opts = options(rng)
            out[p["name"]] = "OFF" if "OFF" in opts else opts[0]
        elif numeric_range(rng):
            lo, hi = numeric_range(rng)
            mid = (lo + hi) / 2 if lo < 0 < hi or lo >= 0 else 0
            out[p["name"]] = 0 if lo < 0 < hi else (round(mid, 1) if "." in rng else int(mid))
        else:
            out[p["name"]] = None  # ranges given in Hz (ParaEQ Freq): not set
    return out


def first(names, *want):
    return next((w for w in want if w in names), None)


def set_values(block: dict, model: dict, bpm: float) -> tuple[dict, list[str]]:
    params = {p["name"]: p for p in model["params"]}
    names = list(params)
    values = default_values(model)
    st = block.get("settings", {})
    used, notes = set(), []
    t, cls = block["type"], TYPE_CLASS.get(block["type"])

    def put(key, pname, conv=None):
        if key in st and pname and pname in params and key not in used:
            v = st[key]
            values[pname] = conv(v) if conv else scale(v, params[pname]["range"])
            used.add(key)

    inv = lambda p: (lambda v: scale(100 - v, params[p]["range"]))  # noqa: E731
    put("level", first(names, "Level", "LEVEL"), level_value)
    if cls == "amp":
        put("gain", "Gain")
        put("treble", "Trebl")
        put("mid", "Middl")
        put("bass", "Bass")
        put("presence", "Prese")
        put("master", "Level", level_value)
        if "tone" in st and "treble" not in st:
            put("tone", "Trebl")
    elif t == "compressor":
        put("sustain", first(names, "Sense", "Ratio"))
        put("threshold", "THRSH", lambda v: scale(100 - v, params["THRSH"]["range"]))
        put("tone", first(names, "Tone"))
        if "attack" in st and "ATTCK" in params:
            values["ATTCK"] = "Fast" if st["attack"] < 50 else "Slow"
            used.add("attack")
    elif t == "noise-gate":
        put("threshold", "THRSH")
    elif t == "auto-swell":
        put("attack", "Time")
    elif cls in ("drive", "dynamics", "filter", "pitch", "modulation"):
        put("gain", first(names, "Gain", "Drive"))
        put("tone", first(names, "Tone", "TONE", "EQ"))
        put("rate", first(names, "Rate", "Speed", "SPEED"))
        put("depth", first(names, "Depth", "DEPTH"))
        put("mix", first(names, "Mix", "Bal", "E.LVL", "FxLVL"))
        put("feedback", first(names, "Reso"))
        if t == "wah":
            put("position", "Freq")
        if t == "pitch-shift" and "semitones" in st and "Shift" in params:
            s = st["semitones"]
            values["Shift"] = s if -12 <= s <= 12 else 24 if s > 12 else -12
            used.add("semitones")
    elif cls == "delay":
        tp = first(names, "Time", "DELAY", "TimeL")
        ms = st.get("time_ms")
        if "division" in st:
            ms = delay_ms(st["division"], bpm)
            notes.append(f"{st['division']} at {bpm:g} BPM = {ms:.0f} ms (set as a fixed time)")
            used.add("division")
        if ms and tp:
            lo, hi = numeric_range(params[tp]["range"])
            if not lo <= ms <= hi:
                notes.append(f"delay time {ms:.0f} ms clamped to {lo:g}-{hi:g} ms")
            values[tp] = int(max(lo, min(hi, round(ms))))
            if tp == "TimeL" and "TimeR" in params:
                values["TimeR"] = values[tp]
            used.add("time_ms")
        used.add("sync")
        put("feedback", first(names, "F. B", "REGEN", "LchFB"))
        put("mix", first(names, "Mix", "MIX", "Bal"))
        if "HiDMP" in params:
            put("high_damp", "HiDMP")
        if "modulation" in st and "MOD" in params:
            values["MOD"] = "ON" if st["modulation"] > 0 else "OFF"
            used.add("modulation")
    elif cls == "reverb":
        put("decay", first(names, "Decay", "DWELL"))
        put("mix", first(names, "Mix", "MIXER", "MIX"))
        if "pre_delay_ms" in st and "PreD" in params:
            lo, hi = numeric_range(params["PreD"]["range"])
            values["PreD"] = int(max(lo, min(hi, round(st["pre_delay_ms"]))))
            used.add("pre_delay_ms")
        if "HiDMP" in params:
            put("high_damp", "HiDMP")
        else:
            put("high_damp", first(names, "Tone", "TONE"), inv(first(names, "Tone", "TONE") or "Tone"))
    if "trails" in st and "Tail" in params:
        values["Tail"] = "ON" if st["trails"] else "OFF"
        used.add("trails")
    if t in EQ_TYPES and model["name"] == "GraphicEQ":
        gains, eq_notes = graphic_gains(st.get("bands", []), [(n, _freq(n)) for n in names if _freq(n)])
        notes += eq_notes
        for n, g in gains.items():
            values[n] = int(max(-12, min(12, round(g))))
        used.add("bands")
    skipped = sorted(set(st) - used)
    if skipped:
        notes.append("no knob for: " + ", ".join(skipped))
    return values, notes


def _freq(name: str) -> float | None:
    m = re.fullmatch(r"([\d.]+)(k?)Hz", name)
    return float(m.group(1)) * (1000 if m.group(2) else 1) if m else None


# --- model choice -------------------------------------------------------------
DELAY_KIN = {"analog": "tape", "tape": "analog"}   # the closest sound when the asked-for family can't be used


def _too_short(block: dict, m: dict, bpm: float) -> bool:
    """A delay whose longest time can't reach the time the block asks for (repeats would miss the beat)."""
    st = block.get("settings", {})
    ms = delay_ms(st["division"], bpm) if "division" in st else st.get("time_ms")
    if block["type"] != "delay" or not ms:
        return False
    params = {q["name"]: q for q in m.get("params", [])}
    tp = first(list(params), "Time", "DELAY", "TimeL")
    rng = numeric_range(params[tp]["range"]) if tp else None
    return bool(rng) and ms > rng[1]


def pick(block: dict, device: str, bpm: float = 120) -> tuple[dict | None, list[str], float, str | None]:
    """Best sendable effect for a block, plus a PEDAL effect that would suit it better (G1Xon), if any.
    A delay too short for the asked-for time loses 60 points, so one that reaches it wins (missed beats
    are worse than the wrong flavour); then the nearest flavour, tape for analog, gets a small lead."""
    if block["type"] in EQ_TYPES:
        name = "GraphicEQ" if block["type"] == "graphic-eq" or block.get("settings", {}).get("bands") else "ParaEQ"
        return MODELS[name], ["type"], 100.0, None
    best, pedal = None, None
    for m in CATALOG["models"]:
        if m["name"] in PEDAL_ONLY and device == "g1on":
            continue
        s = score(block, m)
        if not s:
            continue
        if _too_short(block, m, bpm):
            s = (s[0] - 60, s[1])
        elif block["type"] == "delay" and DELAY_KIN.get(block.get("match", {}).get("family")) == m.get("tags", {}).get("family"):
            s = (s[0] + 10, s[1])
        if m["name"] not in SENDABLE:
            if pedal is None or s[0] > pedal[0]:
                pedal = (s[0], m["name"])
            continue
        if best is None or s[0] > best[0]:
            best = (s[0], m, s[1])
    alt = pedal[1] if pedal and (best is None or pedal[0] > best[0]) else None
    return (best[1], best[2], best[0], alt) if best else (None, [], 0.0, alt)


def pick_cab(block: dict) -> tuple[dict, list[str]]:
    scored = [(score(block, c) or (-1, []), c) for c in CABS]
    (s, matched), cab = max(scored, key=lambda x: x[0][0])
    return cab, matched


def write(recipe: dict, device: str = "g1xon", pickup: str | None = None, out: str = "LINE") -> Result:
    if device not in ("g1on", "g1xon"):
        raise ValueError("device must be g1on or g1xon")
    if out not in OUTS:
        raise ValueError(f"out must be one of {', '.join(OUTS)}")
    errors = schema_errors(recipe, SCHEMA) or tone_checks(recipe)[0]
    if errors:
        raise ValueError("recipe is invalid:\n  " + "\n  ".join(errors))
    changes: list[str] = []
    if "adapted_for" not in recipe and "guitar" in recipe:
        recipe, changes = adapt(recipe, pickup)
    bpm = recipe.get("tempo", {}).get("bpm", 120)
    blocks, notes = merge_eqs(recipe["chain"])
    changes += notes

    cab_block = next((b for b in blocks if b["type"] in ("cab", "acoustic-body", "user-ir")), None)
    fx = [b for b in blocks if b is not cab_block]
    dropped, by_hand = [], []
    # Fit 5 slots: drop the least important blocks, later ones first.
    while len(fx) > SLOTS:
        victim = max(fx, key=lambda b: (IMPORTANCE[b.get("importance", "supporting")], fx.index(b)))
        fx.remove(victim)
        dropped.append(f"{victim['id']} ({victim['type']}, {victim.get('importance', 'supporting')}): "
                       f"only {SLOTS} effects fit")

    effects, choices = [], []
    amp_effect = None
    for b in fx:
        model, matched, _, alt = pick(b, device, bpm)
        if alt:
            by_hand.append(f"{b['id']}: on the G1Xon, {alt} (moved by the expression pedal) suits this better than "
                           f"{model['name'] if model else 'what was sent'}; swap it in on the pedal (pedal effects "
                           f"can't be sent over USB yet)")
        if model is None:
            dropped.append(f"{b['id']} ({b['type']}): no {b['type']} effect on this pedal")
            continue
        values, notes = set_values(b, model, bpm)
        e = Effect(model["name"], b.get("enabled", True), values, b["id"])
        effects.append(e)
        choices.append({"slot": len(effects), "block": b["id"], "type": b["type"], "on": e.on,
                        "model": model["name"], "based_on": model.get("based_on"), "matched": matched,
                        "notes": notes, "why": b.get("why")})
        if TYPE_CLASS.get(b["type"]) == "amp" and amp_effect is None:
            amp_effect = (e, choices[-1])

    if amp_effect:
        e, c = amp_effect
        e.values["OUT"] = out
        c["notes"].append(f"OUT {out}" + (": for headphones, a PA or a full-range speaker" if out == "LINE" else ""))
        if cab_block and cab_block.get("enabled", True):
            cab, matched = pick_cab(cab_block)
            e.values["CAB"] = cab["name"]
            c["notes"].append(f"CAB {cab['name']} for the recipe's cab ({', '.join(matched) or 'closest'})")
            st = {k: v for k, v in cab_block.get("settings", {}).items() if k != "ir"}
            if st:
                by_hand.append("cab mic/cut settings have no G1on equivalent: "
                               + ", ".join(f"{k} {v}" for k, v in st.items()) + " (use an EQ effect if it matters)")
        else:
            e.values["CAB"] = "OFF" if out != "LINE" else e.values.get("CAB", "OFF")
    elif cab_block:
        dropped.append(f"{cab_block['id']} (cab): the G1on's cabs come with an amp effect, and the recipe has none")

    model_of = {e.block: e.model for e in effects}
    for ctl in recipe.get("controls", []):
        label = ctl.get("label") or ctl["id"]
        moves = []
        for a in ctl["actions"]:
            m = model_of.get(a["block"], f"{a['block']} (not in this patch)")
            moves.append(f"{m} on/off" if a.get("toggle") else
                         f"{m} {a.get('setting', '')} {a.get('from', '')}->{a.get('to', '')}".strip())
        if ctl["input"] == "switch":
            by_hand.append(f"'{label}' switch ({'; '.join(moves)}): the G1on has no assignable footswitch in a "
                           f"patch; switch the effect on/off on the pedal, or save a second patch with it on")
        else:
            by_hand.append(f"'{label}' pedal ({'; '.join(moves)}): pedal assignments aren't written to "
                           f"G1on/G1Xon patches yet")

    level = level_value(recipe["output"]["level"]) if "output" in recipe else 100
    name = patch_name(recipe)
    return Result(ZoomPatch(name, effects, min(120, level), device), choices, dropped, by_hand, changes)


def to_json(res: Result) -> dict:
    return {"patch": asdict(res.patch), "choices": res.choices, "dropped": res.dropped,
            "by_hand": res.by_hand, "guitar_changes": res.adapt_changes}


def main(args: list[str]) -> int:
    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default

    pickup, bpm, out, js = opt("--pickup"), opt("--bpm"), opt("--out", "LINE"), opt("--json")
    device = opt("--device", "g1xon")
    if len(args) != 1:
        print(__doc__)
        return 2
    recipe = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    try:
        if bpm:
            from tempo import retempo
            recipe, _ = retempo(recipe, float(bpm))
        res = write(copy.deepcopy(recipe), device, pickup, out)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(res.report())
    for e in res.patch.effects:
        print(f"  {e.model}{'' if e.on else ' (off)'}: " + ", ".join(f"{k} {v}" for k, v in e.values.items()))
    if js:
        Path(js).write_text(json.dumps(to_json(res), indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
