"""Quick fixes: "too harsh", "a bit boomy", "too much gain" -> a new version of the tone.

Usage:
  python recipe/fix.py recipe.json "a bit harsh and boomy"   -> recipe-v2.json (+ notes)
  python recipe/fix.py patch.prst "too much reverb"          -> patch-v2.prst
  python recipe/fix.py --list                                -> what it understands

The complaint is matched against the rules below (no API call). "slightly"/"a bit"
halves the moves, "very"/"way too" makes them 1.5x. Each fix moves a few knobs
in device-neutral terms (amp treble, drive tone, an EQ band, cab cuts, reverb mix...);
the same moves apply to a recipe or straight to an Ampero patch. The original file
is never changed: the result is saved as the next version (-v2, -v3, ...), and a
recipe records the fix in its `history`.
"""
from __future__ import annotations

import copy
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
from validate import TAXONOMY  # noqa: E402

TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
EQ_TYPES = ("graphic-eq", "parametric-eq")


@dataclass
class Fix:
    id: str
    pattern: str                 # regex on the lower-cased complaint
    what: str                    # what the fix does, in a few words
    actions: list[tuple]         # see apply_actions
    next_step: str               # what to try if it's still not right
    example: str = ""            # what a player would type (shown as a chip in the editor)
    group: str = "Tone"          # chip group in the editor: Tone, Feel, Gain, Space, Volume


# Actions:
#   ("knob", target, setting, delta)   target: amp / drive / comp / gate / delay / reverb / mod
#   ("eq", freq_hz, gain_db)           add to the EQ (one is inserted after the cab if missing)
#   ("cab", setting, delta, default)   cab low/high cut; default = assumed value when unset
#   ("level", delta)                   patch output level
#   ("gate", threshold)                add a noise gate if there is none
FIXES = [
    Fix("harsh", r"harsh|shrill|ice ?pick|piercing|brittle|too bright|spiky|painful|(?<!not )(?<!not too )\bbright\b(?! enough)"
        r"|\bdarker\b|smoother|less (bright|treble|top|highs?|sparkle)|not dark enough|tame the (top|highs?|treble)",
        "less upper-mid bite and top end",
        [("knob", "amp", "treble", -10), ("knob", "amp", "presence", -10), ("knob", "drive", "tone", -10),
         ("eq", 3500, -2.0), ("cab", "high_cut_hz", -1500, 9000)],
        "Still harsh: try the neck pickup or roll the guitar's tone knob back a little."),
    Fix("warm", r"(?<!too )(?<!very )\bwarm(er|th)?\b|\bcold\b|sterile|clinical|digital|plastic|too clean and bright|needs? (more )?warmth",
        "warmer: rounder top, a little more body",
        [("knob", "amp", "treble", -8), ("knob", "amp", "presence", -10), ("knob", "amp", "bass", 5),
         ("knob", "drive", "tone", -8), ("eq", 250, 1.5), ("eq", 4500, -2.5), ("cab", "high_cut_hz", -1500, 9000)],
        "Want it warmer still: the neck pickup and the guitar's tone knob at 6-7 are the warmest moves of all.",
        "make it warm"),
    Fix("clinky", r"clink|klink|clank|plink|tink|chain[- ]?chain|ching|hurts? (my )?(ears?|head)|ear ?fatigue|headache|hammer"
        r"|stabb|high strings? (are |is )?(too )?(loud|sharp|harsh|bright|piercing)|sharp (highs?|top|notes?)|painfully bright|ear[- ]?piercing",
        "softer pick attack on the high strings",
        [("knob", "amp", "treble", -10), ("knob", "amp", "presence", -15), ("knob", "drive", "tone", -8),
         ("knob", "comp", "attack", -15), ("eq", 2500, -2.5), ("eq", 5000, -3.0), ("cab", "high_cut_hz", -2000, 9000)],
        "Still clinky: pick a little softer or angle the pick, use the neck or neck+middle pickup, "
        "and roll the guitar's tone knob to 6-7. Lighter, older strings are less clinky than brand-new ones.",
        "too clinky"),
    Fix("fizzy", r"fizz|buzzy|bees|sizzl",
        "less high-gain fizz",
        [("eq", 6000, -3.0), ("cab", "high_cut_hz", -2000, 9000), ("knob", "amp", "presence", -10),
         ("knob", "amp", "gain", -5)],
        "Still fizzy: lower the amp gain further; fizz grows fast above about 70."),
    Fix("dark", r"dull|too dark|muffled|lifeless tone|not bright enough|needs? (more )?(sparkle|brightness|treble|clarity)"
        r"|(?<!not )(?<!not too )\bdark\b(?! enough)|too warm|\bbrighter\b|crisper|more (treble|top|highs?|sparkle|clarity|presence|brightness)",
        "more brightness and clarity",
        [("knob", "amp", "treble", 10), ("knob", "amp", "presence", 10), ("eq", 3000, 2.0),
         ("cab", "high_cut_hz", 1500, 7000)],
        "Still dull: check the guitar's tone knob, and try a brighter pickup position."),
    Fix("boomy", r"boom|flubby|too much bass|bass[- ]heavy",
        "tighter low end",
        [("knob", "amp", "bass", -10), ("eq", 120, -2.5), ("cab", "low_cut_hz", 30, 80)],
        "Still boomy: stand further from the speaker, or check the room; low end builds up near walls."),
    Fix("muddy", r"mud|murky|wooll?y|cloudy|undefined",
        "less low-mid mud",
        [("knob", "amp", "bass", -5), ("eq", 300, -2.5), ("cab", "low_cut_hz", 20, 80)],
        "Still muddy: less gain helps chords most, and a lighter reverb clears the low mids."),
    Fix("thin", r"\bthin\b|patl[ia]\b|fuller|thicker|fatter|weak (bottom|low end)|no (low end|bass)|not enough bass|needs? more (bass|body|low end)",
        "more body",
        [("knob", "amp", "bass", 10), ("eq", 200, 2.0), ("cab", "low_cut_hz", -20, 80)],
        "Still thin: try the neck or middle pickup."),
    Fix("honky", r"honk|nasal|boxy|too much mid",
        "fewer honky mids",
        [("knob", "amp", "mid", -10), ("eq", 800, -2.0)],
        "Still honky: a different cab or mic position changes the mids most."),
    Fix("scooped", r"scooped|no mids|lost in the mix|buried|not enough mids?|needs? more mids?|can'?t hear (it|me|myself)",
        "more mids to cut through a band",
        [("knob", "amp", "mid", 10), ("eq", 800, 2.0)],
        "Still lost in the mix: a little more volume and less reverb usually help more than EQ."),
    Fix("gain_down", r"too much (gain|distortion|drive|dirt|fuzz)|too (distorted|dirty|fuzzy|saturated|hairy|crunchy)|less (gain|distortion|drive|dirt)|cleaner|breaks? up too (much|early|soon)",
        "less gain, same loudness",
        [("knob", "amp", "gain", -10), ("knob", "drive", "gain", -10), ("knob", "amp", "master", 3)],
        "Still too much: the guitar's volume knob at 7-8 cleans it up without changing the patch."),
    Fix("gain_up", r"(more|not enough) (gain|distortion|drive|dirt|crunch|bite)|too clean|needs? (more )?(crunch|bite|grit)",
        "more gain",
        [("knob", "amp", "gain", 10), ("knob", "drive", "gain", 8)],
        "Want more still: a boost or overdrive in front of the amp tightens it as well."),
    Fix("reverb_down", r"too much (reverb|verb)|too (wet|washy|ambient)|less (reverb|verb)|washy",
        "less reverb",
        [("knob", "reverb", "mix", -8), ("knob", "reverb", "decay", -10)],
        "Still washy: in a big room, the room adds its own reverb; go lower live than at home."),
    Fix("reverb_up", r"(more|not enough) (reverb|verb|space|ambience|room)|too dry|dreamy|dreamier|spacious|bigger space|more ambient",
        "more reverb",
        [("knob", "reverb", "mix", 8), ("knob", "reverb", "decay", 5)],
        "Want more space: longer decay before more mix keeps the attack clear."),
    Fix("delay_down", r"too much (delay|echo)|(delay|echo) (is |are )?too (loud|much)|less (delay|echo)|repeats? (are )?too (loud|many)|cluttered",
        "quieter, fewer repeats",
        [("knob", "delay", "mix", -8), ("knob", "delay", "feedback", -10)],
        "Still cluttered: check the delay is on the song's tempo (recipe/tempo.py)."),
    Fix("delay_up", r"(more|not enough) (delay|echo)|(delay|echo) (is )?too quiet|can'?t hear the (delay|echo)",
        "louder delay",
        [("knob", "delay", "mix", 8)],
        "Want more: raise feedback for longer tails."),
    Fix("sustain_up", r"(more|no|not enough|needs?) sustain|notes? (die|dies|fade|fades|decay|decays) (too )?(fast|quick|soon)|doesn'?t sustain|short notes",
        "notes ring longer",
        [("knob", "comp", "sustain", 12), ("knob", "drive", "gain", 5), ("knob", "amp", "gain", 3)],
        "Want more: a compressor first in the chain, or the neck pickup, gives the longest notes.",
        "more sustain"),
    Fix("tight", r"\bloose\b|flabby|sloppy|not tight|tighter|palm mutes? (are |sound )?(muddy|loose|flubby|messy)|chug",
        "tighter low end for fast riffs and palm mutes",
        [("eq", 100, -2.0), ("cab", "low_cut_hz", 40, 80), ("knob", "drive", "gain", -5), ("knob", "drive", "level", 8),
         ("knob", "gate", "threshold", 5)],
        "Still loose: a Tube Screamer in front (low gain, high level) tightens high-gain amps the most.",
        "tighter"),
    Fix("punch", r"no punch|more punch|punchier|not punchy|needs? punch|weak attack|soft attack|no attack|no impact",
        "more punch and pick attack",
        [("knob", "comp", "attack", 15), ("eq", 150, 1.0), ("eq", 1000, 1.5), ("knob", "amp", "mid", 5)],
        "Want more punch: less reverb and a little less gain let the attack through.",
        "more punch"),
    Fix("mod_down", r"too much (chorus|modulation|wobble|vibrato|phaser|flanger|shimmer)|seasick|wobbly|warbl|less (chorus|modulation|wobble)",
        "gentler chorus / modulation",
        [("knob", "mod", "depth", -15), ("knob", "mod", "mix", -10), ("knob", "mod", "rate", -5)],
        "Still too much: turn the chorus off for strummed chords and keep it for single notes.",
        "too much chorus"),
    Fix("mod_up", r"(more|not enough) (chorus|modulation|movement|width|lush)|wider|not wide|too narrow|lusher|more lush",
        "more chorus / width",
        [("knob", "mod", "depth", 12), ("knob", "mod", "mix", 10)],
        "Want more width: a stereo chorus into two speakers or headphones spreads furthest.",
        "more chorus"),
    Fix("noisy", r"nois|\bhum\b|hiss|\bbuzz\b",
        "less noise",
        [("gate", 35), ("knob", "gate", "threshold", 10), ("knob", "amp", "gain", -5)],
        "Still noisy: single coils hum less facing away from screens and amps; the middle+bridge position cancels hum on a Strat."),
    Fix("squashed", r"squash|over-?compressed|too compressed|no dynamics|not dynamic",
        "more dynamics",
        [("knob", "comp", "sustain", -15), ("knob", "amp", "gain", -5)],
        "Still flat: turn the compressor off and see whether you miss it."),
    Fix("loud", r"too loud|louder than (my |the )?other|volume jump",
        "lower patch volume",
        [("level", -10)],
        "Match patches against each other at the volume you play live."),
    Fix("quiet", r"too (quiet|soft)|not loud enough|quieter than (my |the )?other|volume drop",
        "higher patch volume",
        [("level", 10)],
        "Match patches against each other at the volume you play live."),
]

# What a player would type for each fix, and where its chip goes in the editor.
_CHIPS = {
    "warm": ("make it warm", "Tone"), "clinky": ("too clinky", "Tone"), "harsh": ("too harsh", "Tone"),
    "fizzy": ("fizzy", "Tone"), "dark": ("too dark", "Tone"), "boomy": ("too boomy", "Tone"),
    "muddy": ("muddy", "Tone"), "thin": ("too thin", "Tone"), "honky": ("honky / boxy", "Tone"),
    "scooped": ("lost in the mix", "Tone"),
    "sustain_up": ("more sustain", "Feel"), "tight": ("tighter", "Feel"), "punch": ("more punch", "Feel"),
    "squashed": ("too squashed", "Feel"), "noisy": ("too noisy", "Feel"),
    "gain_down": ("too much gain", "Gain"), "gain_up": ("more gain", "Gain"),
    "reverb_down": ("too much reverb", "Space"), "reverb_up": ("more reverb", "Space"),
    "delay_down": ("too much delay", "Space"), "delay_up": ("more delay", "Space"),
    "mod_down": ("too much chorus", "Space"), "mod_up": ("more chorus", "Space"),
    "loud": ("too loud", "Volume"), "quiet": ("too quiet", "Volume"),
}
for _f in FIXES:
    _f.example, _f.group = _CHIPS.get(_f.id, (_f.example or _f.id.replace("_", " "), _f.group))
GROUPS = ["Tone", "Feel", "Gain", "Space", "Volume"]


def known_words() -> str:
    """The quick fix's words, for a 'doesn't understand' message."""
    return ", ".join(f.example for f in FIXES)


def parse(complaint: str) -> tuple[list[Fix], float]:
    text = complaint.lower()
    scale = 1.0
    if re.search(r"slight|a (little )?bit|little|somewhat|a touch", text):
        scale = 0.5
    elif re.search(r"\bvery\b|way too|really|super|extremely|\bso\b|much too", text):
        scale = 1.5
    found = [f for f in FIXES if re.search(f.pattern, text)]
    # Opposites in one complaint ("more gain ... too much gain") cancel: keep neither.
    ids = {f.id for f in found}
    for a, b in (("gain_up", "gain_down"), ("reverb_up", "reverb_down"), ("delay_up", "delay_down"),
                 ("loud", "quiet"), ("harsh", "dark"), ("mod_up", "mod_down"), ("warm", "dark")):
        if a in ids and b in ids:
            found = [f for f in found if f.id not in (a, b)]
    return found, scale


def merge_changes(changes: list[str]) -> list[str]:
    """'amp gain 28 -> 23' then 'amp gain 23 -> 18' becomes 'amp gain 28 -> 18'."""
    out: list[str] = []
    where: dict[str, int] = {}
    for c in changes:
        m = re.fullmatch(r"(.+) (\S+) -> (\S+( dB)?)", c)
        if m and m.group(1) in where:
            i = where[m.group(1)]
            first = re.fullmatch(r"(.+) (\S+) -> (\S+( dB)?)", out[i]).group(2)
            out[i] = f"{m.group(1)} {first} -> {m.group(3)}"
        else:
            if m:
                where[m.group(1)] = len(out)
            out.append(c)
    return out


def _round_db(x: float) -> float:
    return math.copysign(math.floor(abs(x) * 2 + 0.5) / 2, x)


def _clamp(v: float, lo: float = 0, hi: float = 100) -> float:
    return max(lo, min(hi, round(v)))


# --- recipes -----------------------------------------------------------------
def _targets(chain: list[dict], target: str) -> list[dict]:
    def is_(b):
        t = b["type"]
        return {"amp": t == "amp",
                "drive": TYPE_CLASS.get(t) == "drive" or t == "boost",
                "comp": t == "compressor",
                "gate": t == "noise-gate",
                "delay": t == "delay",
                "reverb": t == "reverb",
                "mod": TYPE_CLASS.get(t) == "modulation"}[target]
    # A disabled drive (e.g. a solo boost) is part of a different sound; leave it.
    return [b for b in chain if is_(b) and (target == "amp" or b.get("enabled", True))]


def fix_recipe(recipe: dict, complaint: str) -> tuple[dict, list[str], list[Fix]]:
    """(new recipe, changes, fixes matched). Raises ValueError if nothing matched."""
    fixes, scale = parse(complaint)
    if not fixes:
        raise ValueError(f"no quick fix matches {complaint!r}; see --list")
    r = copy.deepcopy(recipe)
    chain = r["chain"]
    changes: list[str] = []
    for f in fixes:
        for a in f.actions:
            kind = a[0]
            if kind == "knob":
                _, target, key, delta = a
                for b in _targets(chain, target):
                    st = b.setdefault("settings", {})
                    old = st.get(key, 50)
                    new = _clamp(old + delta * scale)
                    if new != old:
                        st[key] = new
                        changes.append(f"{b['id']} {key} {old:g} -> {new:g}")
            elif kind == "eq":
                _, freq, db = a
                db = _round_db(db * scale)
                eq = next((b for b in chain if b["type"] in EQ_TYPES), None)
                if eq is None:
                    eq = {"id": "fix-eq", "type": "graphic-eq", "importance": "supporting",
                          "settings": {"bands": []}, "why": "Quick-fix EQ moves."}
                    after = max((i for i, b in enumerate(chain) if b["type"] in ("cab", "amp")), default=len(chain) - 1)
                    chain.insert(after + 1, eq)
                    changes.append("added an EQ block (fix-eq) after the cab")
                eq["enabled"] = True
                bands = eq.setdefault("settings", {}).setdefault("bands", [])
                near = next((x for x in bands if abs(x["freq_hz"] - freq) <= 0.15 * freq), None)
                if near:
                    near["gain_db"] = round(near["gain_db"] + db, 1)
                    changes.append(f"{eq['id']}: {near['freq_hz']:g} Hz now {near['gain_db']:+g} dB")
                else:
                    bands.append({"freq_hz": freq, "gain_db": db})
                    bands.sort(key=lambda x: x["freq_hz"])
                    changes.append(f"{eq['id']}: {freq:g} Hz {db:+g} dB")
            elif kind == "cab":
                _, key, delta, default = a
                lo, hi = (20, 1000) if key == "low_cut_hz" else (1000, 20000)
                for b in (b for b in chain if b["type"] == "cab"):
                    st = b.setdefault("settings", {})
                    old = st.get(key, default)
                    new = max(lo, min(hi, round(old + delta * scale, -1)))
                    st[key] = new
                    changes.append(f"{b['id']} {key} {old:g} -> {new:g}")
            elif kind == "level":
                out = r.setdefault("output", {})
                old = out.get("level", 70)
                out["level"] = _clamp(old + a[1] * scale)
                changes.append(f"patch level {old:g} -> {out['level']:g}")
            elif kind == "gate" and not _targets(chain, "gate"):
                amp = next((i for i, b in enumerate(chain) if b["type"] == "amp"), 0)
                chain.insert(amp, {"id": "fix-gate", "type": "noise-gate", "importance": "supporting",
                                   "settings": {"threshold": a[1]}, "why": "Quick fix: noise."})
                changes.append(f"added a noise gate (fix-gate, threshold {a[1]}) before the amp")
    changes = merge_changes(changes)
    history = r.setdefault("history", [])
    version = (history[-1]["version"] if history else 1) + 1
    history.append({"version": version, "request": complaint, "fixes": [f.id for f in fixes],
                    "changes": changes})
    r["name"] = re.sub(r" v\d+$", "", r["name"]) + f" v{version}"
    return r, changes, fixes


# --- Ampero patches ------------------------------------------------------------
def fix_patch(data: bytes, complaint: str, firmware: str = "4.0") -> tuple[bytes, list[str], list[str], list[Fix]]:
    """(new patch, changes, things to do by hand, fixes matched)."""
    sys.path.insert(0, str(ROOT / "ampero"))
    from prst import IDS, NAME_MAX, SLOT_NAMES, Patch, identify, load_catalog
    from write import knob_targets, number_index

    fixes, scale = parse(complaint)
    if not fixes:
        raise ValueError(f"no quick fix matches {complaint!r}; see --list")
    p = Patch.decode(data)
    catalog = load_catalog(firmware)
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    version = data[0x0C]
    changes: list[str] = []
    by_hand: list[str] = []

    def models():
        for i, s in enumerate(p.slots):
            m = identify(SLOT_NAMES[i], s, catalog, ids, version)
            if m.model:
                yield i, s, m.model

    def role(i, model) -> str | None:
        t = model["tags"].get("type")
        name = SLOT_NAMES[i]
        if name == "AMP":
            return "amp"
        if name in ("FX1", "FX2", "FX3"):
            if TYPE_CLASS.get(t) == "modulation":
                return "mod"
            return "drive" if TYPE_CLASS.get(t) == "drive" or t == "boost" else ("comp" if t == "compressor" else None)
        return {"NR": "gate", "DLY": "delay", "RVB": "reverb"}.get(name)

    def nudge(i, s, model, key, delta) -> bool:
        params = model["params"]
        tgt = knob_targets({"type": model["tags"]["type"]}, model).get(key)
        if not tgt:
            return False
        pname, conv = tgt
        k = [q["name"] for q in params].index(pname)
        if s.params[k] is None or not re.fullmatch(r"0[~-]100", (params[k]["range"] or "").replace(" ", "")):
            return False
        a, b = conv(0), conv(100)
        if a == b:
            return False
        neutral = (s.params[k] - a) * 100 / (b - a)
        new = round(conv(_clamp(neutral + delta)))
        if new != s.params[k]:
            changes.append(f"{SLOT_NAMES[i]} {model['name']} {pname} {s.params[k]} -> {new}")
            s.params[k] = new
        return True

    def switched(i) -> bool:
        """CTRL or a pedal turns this slot on/off or moves it: it belongs to another sound."""
        return bool(p.ctrl_targets[i]) or any(t.module and t.slot == i for t in p.exp)

    eq_numbers = number_index(catalog, ids)[SLOT_NAMES.index("EQ")]
    for f in fixes:
        for a in f.actions:
            kind = a[0]
            if kind == "knob":
                _, target, key, delta = a
                for i, s, model in list(models()):
                    if role(i, model) == target and (s.on or target == "amp"):
                        if not nudge(i, s, model, key, delta * scale) and key in ("presence", "mid", "bass", "treble"):
                            by_hand.append(f"{model['name']} has no {key} knob")
            elif kind == "eq":
                _, freq, db = a
                db = _round_db(db * scale)
                e = SLOT_NAMES.index("EQ")
                s = p.slots[e]
                m = identify("EQ", s, catalog, ids, version).model
                if not s.on and switched(e):
                    by_hand.append(f"EQ is off and switched by CTRL/pedal (part of another sound): "
                                   f"{freq:g} Hz {db:+g} dB by hand")
                    continue
                if not m or m["name"] != "Graphic EQ":
                    if s.on and m:
                        by_hand.append(f"EQ is {m['name']}: {freq:g} Hz {db:+g} dB by hand")
                        continue
                    gm = next(x for x in catalog["EQ"]["models"] if x["name"] == "Graphic EQ")
                    s.model = eq_numbers["Graphic EQ"][0]
                    s.params = [12] * 10 + [50] + [None] * 4
                    m = gm
                    changes.append("EQ switched on as a flat Graphic EQ")
                s.on = True
                bands = [(k, q["name"]) for k, q in enumerate(m["params"]) if q["name"].endswith("Hz")]
                hz = lambda n: float(n[:-3]) * 1000 if n.endswith("kHz") else float(n[:-2])  # noqa: E731
                k, bname = min(bands, key=lambda kb: abs(math.log(hz(kb[1]) / freq)))
                old = s.params[k]
                s.params[k] = max(0, min(24, round(old + db)))
                changes.append(f"EQ {bname} {old - 12:+d} -> {s.params[k] - 12:+d} dB")
            elif kind == "cab":
                by_hand.append(f"cab {a[1]} {'+' if a[2] > 0 else ''}{round(a[2] * scale, -1):g} Hz "
                               "(cab knobs aren't decoded yet)")
            elif kind == "level":
                for i, s, model in list(models()):
                    if role(i, model) == "amp":
                        nudge(i, s, model, "master", a[1] * scale)
            elif kind == "gate":
                n = SLOT_NAMES.index("NR")
                if not p.slots[n].on and switched(n):
                    by_hand.append("NR (noise gate) is switched by CTRL/pedal; turn it on by hand if wanted")
                elif not p.slots[n].on:
                    p.slots[n].on = True
                    changes.append("NR (noise gate) switched on")
    old_name = re.sub(r" v\d+$", "", p.name)
    num = int(m.group(1)) + 1 if (m := re.search(r" v(\d+)$", p.name)) else 2
    tag = f" v{num}"
    p.name = old_name[:NAME_MAX - len(tag)].rstrip() + tag
    return p.encode(), merge_changes(changes), sorted(set(by_hand)), fixes


# --- files -------------------------------------------------------------------
def next_path(src: Path) -> Path:
    stem = re.sub(r"-v\d+$", "", src.stem)
    n = int(m.group(1)) + 1 if (m := re.search(r"-v(\d+)$", src.stem)) else 2
    while (dest := src.with_name(f"{stem}-v{n}{src.suffix}")).exists():
        n += 1
    return dest


def main(args: list[str]) -> int:
    if args == ["--list"]:
        for f in FIXES:
            print(f"{f.id:<12} {f.what}  (e.g. {f.pattern.split('|')[0].replace(chr(92) + 'b', '')})")
        return 0
    if len(args) != 2:
        print(__doc__)
        return 2
    src, complaint = Path(args[0]), args[1]
    try:
        if src.suffix == ".prst":
            new, changes, by_hand, fixes = fix_patch(src.read_bytes(), complaint)
            dest = next_path(src)
            dest.write_bytes(new)
        else:
            recipe = json.loads(src.read_text(encoding="utf-8"))
            new_r, changes, fixes = fix_recipe(recipe, complaint)
            by_hand = []
            dest = next_path(src)
            dest.write_text(json.dumps(new_r, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {dest}")
    print("Fixes: " + "; ".join(f"{f.id} ({f.what})" for f in fixes))
    for c in changes:
        print(f"  {c}")
    if by_hand:
        print("Do by hand:")
        for h in by_hand:
            print(f"  {h}")
    if not changes:
        print("  nothing to change: this tone has no block the fix works on")
    print("If it's still not right:")
    for f in fixes:
        print(f"  {f.next_step}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
