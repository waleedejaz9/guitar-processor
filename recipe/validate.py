"""Validate tone recipes: schema (recipe/schema.json) plus tone-specific checks.

Usage: python recipe/validate.py [recipe.json ...]   (default: recipe/examples/*.json)
Errors make the file invalid (exit 1). Warnings are worth a look but allowed.
No third-party packages: the schema check covers the JSON Schema subset that
schema.json uses.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "recipe" / "schema.json").read_text(encoding="utf-8"))
TAXONOMY = json.loads((ROOT / "gear" / "taxonomy.json").read_text(encoding="utf-8"))
CATALOGS = [ROOT / "ampero" / "catalog" / "ampero.json"]

TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
CAB_TYPES = set(TAXONOMY["types"]["cab"])

# Settings keys that make sense per type class; others get a warning.
SETTINGS_FOR = {
    "dynamics": {"gain", "level", "tone", "bass", "treble", "sustain", "attack", "threshold", "mix", "bright"},
    "drive": {"gain", "level", "tone", "bass", "mid", "treble", "mix", "bright"},
    "filter": {"level", "tone", "mix", "rate", "depth", "position", "sync", "low_cut_hz", "high_cut_hz", "attack",
               "body", "top", "shape"},
    "pitch": {"level", "mix", "semitones", "position"},
    "modulation": {"level", "tone", "mix", "rate", "depth", "feedback", "sync", "division"},
    "amp": {"gain", "level", "bass", "mid", "treble", "presence", "master", "bright", "tone"},
    "cab": {"level", "low_cut_hz", "high_cut_hz", "mic", "mic_position", "mic_distance", "ir"},
    "eq": {"level", "bands", "low_cut_hz", "high_cut_hz"},
    "delay": {"level", "mix", "feedback", "time_ms", "division", "sync", "tone", "high_damp", "trails", "modulation"},
    "reverb": {"level", "mix", "decay", "pre_delay_ms", "high_damp", "tone", "trails", "modulation", "low_cut_hz", "high_cut_hz"},
}
# Usual signal order; out-of-order blocks get a warning, not an error (it can be deliberate).
ORDER = ["filter", "dynamics", "pitch", "drive", "amp", "cab", "eq", "modulation", "delay", "reverb"]


# --- minimal JSON Schema check (only the keywords schema.json uses) ---------
def _resolve(ref: str) -> dict:
    node = SCHEMA
    for part in ref.lstrip("#/").split("/"):
        node = node[part]
    return node


def schema_errors(value, schema: dict, path: str = "$") -> list[str]:
    if "$ref" in schema:
        merged = {**_resolve(schema["$ref"]), **{k: v for k, v in schema.items() if k != "$ref"}}
        return schema_errors(value, merged, path)
    errs: list[str] = []
    t = schema.get("type")
    checks = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if t and (not isinstance(value, checks[t]) or (t in ("integer", "number") and isinstance(value, bool))):
        return [f"{path}: expected {t}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not one of {schema['enum']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: {value} < {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: {value} > {schema['maximum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errs.append(f"{path}: too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: {value!r} doesn't match {schema['pattern']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errs.append(f"{path}: missing {key!r}")
        props = schema.get("properties", {})
        for key, v in value.items():
            if key in props:
                errs += schema_errors(v, props[key], f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unknown field {key!r}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errs.append(f"{path}: needs at least {schema['minItems']} item(s)")
        for i, item in enumerate(value):
            errs += schema_errors(item, schema.get("items", {}), f"{path}[{i}]")
    return errs


# --- tone-specific checks ---------------------------------------------------
def known_families() -> set[str]:
    fams = set(TAXONOMY["delay_families"]) | set(TAXONOMY["reverb_families"])
    for path in CATALOGS:
        for m in json.loads(path.read_text(encoding="utf-8"))["modules"]:
            fams |= {x["tags"]["family"] for x in m["models"] if x.get("tags", {}).get("family")}
    return fams


# Pitch blocks use the most processing power on a modelling pedal.
PITCH_TYPES = {"octave", "detune", "pitch-shift", "harmonizer", "whammy"}


def tone_checks(r: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    families = known_families()
    profiles = json.loads((ROOT / "guitars" / "profiles.json").read_text(encoding="utf-8"))["guitars"]
    g = r.get("guitar")
    if g:
        if g["profile"] not in profiles:
            errors.append(f"guitar: unknown profile {g['profile']!r}; known: {', '.join(profiles)}")
        elif "pickup" in g and g["pickup"] not in profiles[g["profile"]]["positions"]:
            errors.append(f"guitar: {g['profile']} has no {g['pickup']!r} position")
    ids = [b["id"] for b in r["chain"]]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"block id {dup!r} used more than once")
    blocks = {b["id"]: b for b in r["chain"]}
    last_order = -1
    for b in r["chain"]:
        where = f"chain.{b['id']}"
        cls = TYPE_CLASS.get(b["type"])
        if cls is None:
            errors.append(f"{where}: unknown type {b['type']!r}")
            continue
        m, s = b.get("match", {}), b.get("settings", {})
        if "group" in m:
            groups = TAXONOMY["cab_groups"] if b["type"] in CAB_TYPES else TAXONOMY["amp_groups"]
            if m["group"] not in groups:
                errors.append(f"{where}: group {m['group']!r} not valid for {b['type']}")
        bad = set(m.get("voicing", [])) - set(TAXONOMY["voicing"])
        if bad:
            errors.append(f"{where}: unknown voicing {sorted(bad)}")
        if "family" in m and m["family"] not in families:
            warnings.append(f"{where}: family {m['family']!r} isn't used by any device catalog yet")
        odd = set(s) - SETTINGS_FOR[cls]
        if odd:
            warnings.append(f"{where}: settings {sorted(odd)} are unusual for type {b['type']!r}")
        if "division" in s and "tempo" not in r:
            errors.append(f"{where}: division {s['division']!r} needs a recipe tempo")
        if "division" in s and "time_ms" in s:
            warnings.append(f"{where}: both division and time_ms given; division wins")
        pos = ORDER.index(cls) if cls in ORDER else last_order
        if pos < last_order:
            warnings.append(f"{where}: {b['type']} after a later-stage block; intended?")
        last_order = max(last_order, pos)
    for c in r.get("controls", []):
        for a in c["actions"]:
            where = f"controls.{c['id']}"
            if a["block"] not in blocks:
                errors.append(f"{where}: no block {a['block']!r}")
                continue
            if not a.get("toggle") and "setting" not in a:
                errors.append(f"{where}: action needs toggle or setting")
            if "setting" in a:
                if a["setting"] not in SCHEMA["$defs"]["settings"]["properties"]:
                    errors.append(f"{where}: unknown setting {a['setting']!r}")
                if "from" not in a or "to" not in a:
                    errors.append(f"{where}: setting action needs from and to")
            if c["input"] == "pedal" and a.get("toggle"):
                warnings.append(f"{where}: a pedal usually moves a setting rather than toggling")
    warnings += name_checks(r)
    pitch = [b["id"] for b in r["chain"] if b["type"] in PITCH_TYPES]
    if len(pitch) > 1:
        warnings.append(f"chain: {len(pitch)} pitch shifters ({', '.join(pitch)}); on the Ampero, two pitch blocks with a high-gain "
                        "amp and a cab can overload the DSP ('system overloaded'). Keep one; a chorus gives a similar shimmer")
    return errors, warnings


# Words in a patch name that promise an effect, and the block types (or families) that keep the promise.
# "Chorus" in a name reads as the chorus effect, so a song's chorus section needs another word
# ("Crunch Rhythm", "Big Rhythm").
NAME_PROMISES = {
    "chorus": {"chorus"}, "delay": {"delay"}, "echo": {"delay"}, "reverb": {"reverb"}, "verb": {"reverb"},
    "shimmer": {"reverb"}, "tremolo": {"tremolo"}, "trem": {"tremolo"}, "phaser": {"phaser", "phaser-pan"},
    "flanger": {"flanger", "flanger-tremolo"}, "wah": {"wah"}, "fuzz": {"fuzz"}, "vibe": {"univibe", "vibrato"},
    "rotary": {"rotary"}, "octave": {"pitch", "octave"}, "swell": {"auto-swell", "volume"},
    "overdrive": {"overdrive", "boost", "distortion", "fuzz"}, "drive": {"overdrive", "boost", "distortion", "fuzz"},
    "distortion": {"distortion", "overdrive", "fuzz"}, "compressor": {"compressor"}, "comp": {"compressor"},
}


def name_checks(r: dict) -> list[str]:
    """A name must describe what the chain does: a 'Chorus' patch needs a chorus block, and so on.
    Drive words are also kept by a driven amp (gain 2 or more)."""
    words = set(re.findall(r"[a-z]+", " ".join([r.get("name", ""), r.get("short_name", "")]).lower()))
    have = {b["type"] for b in r.get("chain", [])} | {(b.get("match") or {}).get("family", "") for b in r.get("chain", [])}
    driven_amp = any(b["type"] == "amp" and (b.get("match") or {}).get("gain", 0) >= 2 for b in r.get("chain", []))
    out = []
    for w in sorted(words & set(NAME_PROMISES)):
        if have & NAME_PROMISES[w]:
            continue
        if driven_amp and w in ("overdrive", "drive", "distortion"):
            continue
        out.append(f"name: says {w!r} but the chain has no {w} block; rename it so the name matches the sound")
    return out


def delay_ms(division: str, bpm: float) -> float:
    """Note value at a tempo, e.g. delay_ms('1/8.', 120) == 375.0."""
    m = re.fullmatch(r"1/(\d+)([.t]?)", division)
    if not m:
        raise ValueError(f"bad division {division!r}")
    ms = 60000 / bpm * 4 / int(m.group(1))
    return ms * {"": 1, ".": 1.5, "t": 2 / 3}[m.group(2)]


def validate(path: Path) -> tuple[list[str], list[str]]:
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"not valid JSON: {e}"], []
    errors = schema_errors(r, SCHEMA)
    if errors:
        return errors, []
    return tone_checks(r)


def main(args: list[str]) -> int:
    paths = [Path(a) for a in args] or sorted((ROOT / "recipe" / "examples").glob("*.json"))
    failed = False
    for p in paths:
        errors, warnings = validate(p)
        print(f"{'FAIL' if errors else 'ok  '} {p.name}")
        for e in errors:
            print(f"     error: {e}")
        for w in warnings:
            print(f"     warning: {w}")
        failed |= bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
