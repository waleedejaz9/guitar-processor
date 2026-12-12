"""Translate a patch to another device (#20): device patch -> tone recipe -> the other device's writer,
plus a "what you're missing" report.

Usage:
  python recipe/translate.py patch.prst --to zoom-g1x-on [--firmware 4.0] [--out LINE]
  python recipe/translate.py patch.zoom.json --to ampero [--firmware 4.0]
  python recipe/translate.py preset.pgp --to ampero | zoom-g1x-on | podgo
  python recipe/translate.py preset.hlx --to ampero | zoom-g1x-on | podgo   (Line 6 Helix / HX / Helix Native)
  python recipe/translate.py patch.prst --to podgo

How it works:
  1. Read the source patch back into a device-neutral recipe:
     - from_ampero(): Ampero .prst. Knobs are turned back into recipe settings with the
       same mapping ampero/write.py uses forwards.
     - from_zoom(): a Zoom G1on/G1Xon patch (zoom/write.py output, a downloaded .zoom.json,
       or a dump read from the pedal and decoded by zoom/sysex.py).
     - from_podgo(): a Line 6 POD Go preset (.pgp), in podgo/read.py.
     - from_helix(): a Line 6 Helix preset (.hlx), in podgo/helix.py (read the POD Go way).
     Each block keeps what the source model is based on (gear, family, group, gain, voicing),
     so the target's writer looks for the same gear first. Off blocks that no footswitch or pedal
     turns on are left out: they don't sound.
  2. The target device's writer builds the patch (ampero/write.py or zoom/write.py).
  3. missing(): compare each source block with what the target got:
       same  - the target model is based on the same gear
       close - same family (e.g. another Fender blackface)
       near  - same kind of effect, different character
       other - only a stand-in of a related type
       lost  - no room, or no such effect on the target
     For everything that isn't the same, suggest gear that would close the gap (a real pedal in
     front of / after the device, an IR loader...). This is a comparison of models and settings,
     not of sound.

The guitar is left alone: a patch made for one guitar keeps its settings. Use the guitar
translation (#21) to move it to another guitar.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for d in ("ampero", "guitars", "recipe"):
    sys.path.insert(0, str(ROOT / d))
sys.path.insert(0, str(ROOT))
from prst import CURVES, IDS, SLOT_NAMES, Patch, identify, load_catalog  # noqa: E402
from tempo import nearest_division  # noqa: E402
from validate import SCHEMA, TAXONOMY, schema_errors, tone_checks  # noqa: E402
from write import knob_targets  # noqa: E402  (ampero/write.py)

from zoom import write as zoom_write  # noqa: E402

TYPE_CLASS = {t: cls for cls, types in TAXONOMY["types"].items() for t in types}
TEMPO_OFF, VERSION_OFF = 0x1B8, 0x0C
SYNC_STEP = 398
TAP_DIVIDE = ["1/1", "1/2", "1/2.", "1/2t", "1/4", "1/4.", "1/4t", "1/8", "1/8.", "1/8t", "1/16"]
MATCH_KEYS = ("family", "group", "gain", "voicing", "size")
DEVICE_NAMES = {"ampero": "Ampero", "g1xon": "Zoom G1X On", "g1on": "Zoom G1 On", "podgo": "POD Go", "helix": "Helix"}
CAN_IR = ("ampero", "podgo")


# --- shared helpers -------------------------------------------------------------
def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "block"


def _unique(base: str, taken: set[str]) -> str:
    bid, n = base, 2
    while bid in taken:
        bid, n = f"{base}-{n}", n + 1
    taken.add(bid)
    return bid


def gear_name(based_on: str | None) -> str | None:
    """'Fender Twin Reverb ('65)' -> 'Fender Twin Reverb': what a writer can find inside its own based_on."""
    if not based_on:
        return None
    g = re.sub(r"\s*\(.*?\)", "", based_on).strip(" ,")
    if re.search(r"\boriginal\b", g, re.I):       # 'Line 6 Original': the maker's own design, not a piece of gear
        return None
    return g or None


def _match(model: dict) -> dict:
    tags = model.get("tags", {})
    m = {k: tags[k] for k in MATCH_KEYS if k in tags and tags[k] not in (None, [], "")}
    g = gear_name(model.get("based_on"))
    if g:
        m["gear"] = g
    return m


def _importance(btype: str) -> str:
    cls = TYPE_CLASS.get(btype)
    if cls in ("amp", "cab", "drive"):
        return "core"
    if btype in ("noise-gate", "graphic-eq", "parametric-eq"):
        return "optional"
    return "supporting"


def _clamp(v: float) -> float:
    return max(0.0, min(100.0, round(float(v), 1)))


def _origin(device: str, slot: str, model: dict | None, extra: dict | None = None) -> dict:
    o = {"device": device, "slot": slot, "model": model["name"] if model else None,
         "based_on": model.get("based_on") if model else None,
         "tags": model.get("tags", {}) if model else {}}
    o.update(extra or {})
    return o


# --- Ampero -> recipe -----------------------------------------------------------
def _inverse(conv):
    """The ampero/write.py converters are: same, 100 - v, bool, + offset. Work out which, and undo it."""
    a, b = conv(20), conv(70)
    if (a, b) == (1, 1):
        return lambda s: bool(s)
    if b - a == -50:
        return lambda s: 100 - s
    return lambda s: s - (a - 20)


def _db(name: str, rng: str, stored: int) -> float:
    if "dB" in (rng or ""):
        return float(stored - 12)
    return round((stored - 50) * 12 / 50, 1)   # -50~+50 bands: taken as +-12 dB (scale unconfirmed)


def from_ampero(data: bytes, firmware: str = "4.0") -> tuple[dict, dict, list[str]]:
    """An Ampero .prst -> (recipe, origin per block id, notes)."""
    p = Patch.decode(data)
    p.name = p.name.strip()
    catalog = load_catalog(firmware)
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    version, tempo = data[VERSION_OFF], data[TEMPO_OFF]
    order = p.chain if sorted(p.chain) == list(range(9)) else list(range(9))
    ctrl = {i for i, v in enumerate(p.ctrl_targets) if v}
    exp = [(n, t) for n, t in enumerate(p.exp) if t.module and t.slot is not None and t.slot < 9]
    switched = ctrl | {t.slot for _, t in exp}
    notes, blocks, origin, taken = [], [], {}, set()
    by_slot: dict[int, tuple[str, dict, dict]] = {}   # slot -> (block id, model, inverse map)
    off = []
    amp_family = None
    for i in order:
        name, s = SLOT_NAMES[i], p.slots[i]
        m = identify(name, s, catalog, ids, version)
        if not s.on and i not in switched:
            if m.model:
                off.append(f"{name} {m.model['name']}")
            continue
        if m.user_ir_slot is not None:
            ir = p.user_ir[1] if p.user_ir else f"User IR {m.user_ir_slot + 1}"
            bid = _unique("cab", taken)
            blocks.append({"id": bid, "type": "cab", "enabled": s.on, "importance": "core",
                           "settings": {"ir": {"name": ir, "license": "unknown"}},
                           "why": f"Your own cab IR ('{ir}') in the Ampero's CAB block."})
            origin[bid] = _origin("ampero", name, None, {"model": f"User IR '{ir}'", "user_ir": ir})
            continue
        if m.model is None:
            notes.append(f"{name}: model #{s.model} isn't mapped yet, so it can't be translated")
            continue
        model, t = m.model, m.model["tags"].get("type")
        if TYPE_CLASS.get(t) is None:
            notes.append(f"{name} {model['name']}: no effect type known for it; left out")
            continue
        bid = _unique(_slug(t), taken)
        block = {"id": bid, "type": t, "enabled": s.on, "importance": _importance(t), "match": _match(model),
                 "why": f"{model['name']} in the Ampero's {name} block" +
                        (f" ({model['based_on']})" if model.get("based_on") else "") + "."}
        if t == "amp":
            amp_family = model["tags"].get("family")
        settings: dict = {}
        params = model["params"]
        names = [q["name"] for q in params]
        inv_map: dict[str, tuple[str, callable]] = {}
        if name != "CAB" and m.knobs_fit:
            values = s.knobs(len(names))
            for key, (pname, conv) in knob_targets(block, model).items():
                inv = _inverse(conv)
                inv_map[pname] = (key, inv)
                if pname in names and names.index(pname) < len(values):
                    v = inv(values[names.index(pname)])
                    settings[key] = v if isinstance(v, bool) else (
                        v if key in ("pre_delay_ms", "semitones") else _clamp(v))
            if t not in ("pitch-shift", "harmonizer", "octave"):
                settings.pop("semitones", None)
            if TYPE_CLASS.get(t) == "delay":
                tp = next((n for n in ("Time", "Time A") if n in names), None)
                sync = next((n for n in ("Sync",) if n in names), None)
                if tp and names.index(tp) < len(values):
                    v = values[names.index(tp)]
                    if sync and names.index(sync) < len(values) and values[names.index(sync)]:
                        idx = v // SYNC_STEP if v % SYNC_STEP == 0 else None
                        if idx is not None and idx < len(TAP_DIVIDE):
                            settings["division"] = TAP_DIVIDE[idx]
                            notes.append(f"{name}: Sync on, read as a {TAP_DIVIDE[idx]} note (encoding not confirmed)")
                    else:
                        div = nearest_division(v, tempo) if 30 <= tempo <= 300 else None
                        if div:
                            settings["division"] = div
                        settings["time_ms"] = v
                    if "division" in settings:
                        settings.pop("time_ms", None)
            if t in ("graphic-eq", "parametric-eq"):
                bands = []
                for q, v in zip(params, values):
                    f = zoom_write._freq(q["name"])
                    if f and v is not None:
                        g = _db(q["name"], q.get("range"), v)
                        if g:
                            bands.append({"freq_hz": f, "gain_db": max(-18, min(18, g))})
                if bands:
                    settings["bands"] = bands
                if "Volume" in names and names.index("Volume") < len(values):
                    settings["level"] = _clamp(values[names.index("Volume")])
        elif name != "CAB":
            notes.append(f"{name} {model['name']}: the stored knobs don't fit the model, so its settings "
                         f"weren't read (defaults used)")
        if settings:
            block["settings"] = settings
        by_slot[i] = (bid, model, inv_map)
        blocks.append(block)
        origin[bid] = _origin("ampero", name, model)
    for b in blocks:   # a User IR says nothing about the cab: aim for the amp's own kind of cab
        if b["type"] == "cab" and "match" not in b and amp_family:
            b["match"] = {"family": amp_family}
    if off:
        notes.append("Left out because they're off and nothing turns them on: " + ", ".join(off))
    controls = []
    tog = [by_slot[i][0] for i in sorted(ctrl) if i in by_slot]
    if tog:
        controls.append({"id": "ctrl", "label": "CTRL", "input": "switch",
                         "actions": [{"block": b, "toggle": True} for b in tog]})
    for pedal in (1, 2):
        actions, curve = [], "line"
        for n, t in exp:
            if 1 + n // 4 != pedal or t.slot not in by_slot:
                continue
            bid, model, inv_map = by_slot[t.slot]
            pname = model["params"][t.param]["name"] if t.param < len(model["params"]) else None
            if pname not in inv_map:
                notes.append(f"EXP {pedal}: moves {model['name']} {pname or f'knob {t.param + 1}'}, which has no "
                             f"device-neutral setting; left out")
                continue
            key, inv = inv_map[pname]
            if key in ("bright", "trails"):
                continue
            actions.append({"block": bid, "setting": key, "from": _clamp(inv(t.min)), "to": _clamp(inv(t.max))})
            curve = CURVES[t.curve] if t.curve < 3 else "line"
        if actions:
            controls.append({"id": f"pedal-{pedal}", "label": "Expression pedal" if pedal == 1 else "EXP 2 pedal",
                             "input": "pedal", "actions": actions, "curve": curve})
    recipe = {"recipe_version": 1, "name": p.name or "Translated patch",
              "description": f"Read back from the Ampero patch '{p.name}' (firmware {firmware}).",
              "chain": blocks}
    if 30 <= tempo <= 300:
        recipe["tempo"] = {"bpm": tempo, "source": "user"}
    if controls:
        recipe["controls"] = controls
    if not blocks:
        raise ValueError("nothing in that patch could be read back (every block is off or unmapped)")
    return recipe, origin, notes


# --- Zoom -> recipe -------------------------------------------------------------
ZOOM_KEYS = {"Gain": "gain", "Drive": "gain", "Tone": "tone", "TONE": "tone", "EQ": "tone",
             "Trebl": "treble", "Middl": "mid", "Bass": "bass", "Prese": "presence",
             "Rate": "rate", "Speed": "rate", "SPEED": "rate", "Depth": "depth", "DEPTH": "depth",
             "Mix": "mix", "MIX": "mix", "MIXER": "mix", "Bal": "mix", "E.LVL": "mix", "FxLVL": "mix",
             "F. B": "feedback", "REGEN": "feedback", "LchFB": "feedback", "Reso": "feedback",
             "Decay": "decay", "DWELL": "decay", "HiDMP": "high_damp", "THRSH": "threshold",
             "Sense": "sustain", "Freq": "position", "Time": "attack"}


def _unlevel(v: float) -> float:
    """Zoom Level 0-150 (100 = unity) -> recipe level (50 = unity): the inverse of zoom_write.level_value."""
    v = float(v)
    return _clamp(v / 2 if v <= 100 else 50 + (v - 100))


def _unscale(v, rng: str) -> float | None:
    r = zoom_write.numeric_range(rng)
    if not r or not isinstance(v, (int, float)):
        return None
    lo, hi = r
    return _clamp((float(v) - lo) / (hi - lo) * 100) if hi > lo else None


def _cab_entry(value) -> dict | None:
    if not value or str(value).upper() == "OFF":
        return None
    v = str(value).upper()
    for c in zoom_write.CABS:
        if c["name"].upper() == v or c["name"].upper().startswith(v + " "):
            return c
    return None


def from_zoom(patch: dict) -> tuple[dict, dict, list[str]]:
    """A Zoom G1on/G1Xon patch ({name, effects[{model, on, values}], level}) -> (recipe, origin, notes)."""
    if not isinstance(patch, dict) or not isinstance(patch.get("effects"), list):
        raise ValueError("a Zoom patch needs an effects list")
    device = patch.get("device") if patch.get("device") in ("g1on", "g1xon") else "g1xon"
    notes, blocks, origin, taken = [], [], {}, set()
    for n, e in enumerate(patch["effects"]):
        if not isinstance(e, dict):
            raise ValueError("each effect must be an object")
        model = zoom_write.MODELS.get(e.get("model"))
        where = f"FX{n + 1}"
        if model is None:
            notes.append(f"{where}: effect {e.get('model') or e.get('id') or '?'} isn't known, so it can't be translated")
            continue
        if not e.get("on", True):
            notes.append(f"{where} {model['name']} is off in the patch: left out")
            continue
        t = model.get("tags", {}).get("type")
        if TYPE_CLASS.get(t) is None:
            notes.append(f"{where} {model['name']}: no effect type known for it; left out")
            continue
        bid = _unique(_slug(t), taken)
        block = {"id": bid, "type": t, "enabled": True, "importance": _importance(t), "match": _match(model),
                 "why": f"{model['name']} in the Zoom's {where}" +
                        (f" ({model['based_on']})" if model.get("based_on") else "") + "."}
        values = e.get("values") or {}
        params = {q["name"]: q for q in model["params"]}
        st: dict = {}
        cls = TYPE_CLASS.get(t)
        for pname, v in values.items():
            q = params.get(pname)
            if q is None or v is None:
                continue
            rng = q["range"]
            if pname.lower() == "level":
                st["level"] = _unlevel(v)
            elif pname in ("Time", "DELAY", "TimeL") and cls == "delay":
                st["time_ms"] = float(v)
            elif pname == "PreD" and cls == "reverb":
                st["pre_delay_ms"] = float(v)
            elif pname == "Tail":
                st["trails"] = str(v).upper() == "ON"
            elif pname == "Shift" and t == "pitch-shift":
                try:
                    st["semitones"] = int(v)
                except ValueError:
                    pass
            elif pname == "THRSH":
                x = _unscale(v, rng)
                if x is not None:
                    st["threshold"] = _clamp(100 - x) if t == "compressor" else x
            elif pname in ZOOM_KEYS:
                key = ZOOM_KEYS[pname]
                if key == "attack" and t != "auto-swell" or key == "position" and t != "wah":
                    continue
                if key == "sustain" and t != "compressor":
                    continue
                x = _unscale(v, rng)
                if x is not None and key not in st:
                    st[key] = x
        if model["name"] == "GraphicEQ":
            bands = [{"freq_hz": zoom_write._freq(k), "gain_db": float(v)} for k, v in values.items()
                     if zoom_write._freq(k) and isinstance(v, (int, float)) and v]
            st = {k: v for k, v in st.items() if k == "level"}
            if bands:
                st["bands"] = bands
        if st:
            block["settings"] = st
        blocks.append(block)
        origin[bid] = _origin(device, where, model)
        if cls == "amp":
            cab = _cab_entry(values.get("CAB"))
            if cab:
                cid = _unique("cab", taken)
                cm = {k: cab["tags"][k] for k in ("family", "group", "size") if k in cab.get("tags", {})}
                blocks.append({"id": cid, "type": "cab", "enabled": True, "importance": "core", "match": cm,
                               "why": f"{cab['name']} cab, set on the Zoom's {model['name']} amp."})
                origin[cid] = _origin(device, where, {"name": cab["name"], "based_on": cab.get("description"),
                                                       "tags": cab.get("tags", {})})
            elif str(values.get("CAB") or "").upper() == "OFF":
                notes.append(f"{model['name']}: CAB is OFF on the Zoom (it feeds an amp or an IR loader), so no cab "
                             f"block was added")
    if not blocks:
        raise ValueError("nothing in that patch could be read back")
    recipe = {"recipe_version": 1, "name": (patch.get("name") or "Translated patch").strip() or "Translated patch",
              "description": f"Read back from the {DEVICE_NAMES[device]} patch '{patch.get('name', '')}'.",
              "chain": blocks}
    if isinstance(patch.get("level"), (int, float)):
        recipe["output"] = {"level": _unlevel(patch["level"])}
    return recipe, origin, notes


# --- what you're missing ----------------------------------------------------------
LEVELS = ("same", "close", "near", "other", "lost")
LEVEL_WORDS = {"same": "the same gear", "close": "the same family", "near": "the same kind of effect",
               "other": "a stand-in", "lost": "missing"}
WEIGHT = {"core": 3, "supporting": 2, "optional": 1}
CREDIT = {"same": 1.0, "close": 0.8, "near": 0.5, "other": 0.25, "lost": 0.0}
BEFORE = ("drive", "dynamics", "filter", "pitch")


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def compare(source: dict, target: dict) -> str:
    """How close the target model is to the source model. Both: {model, based_on, tags}."""
    if not target:
        return "lost"
    sg, tg = _norm(gear_name(source.get("based_on"))), _norm(gear_name(target.get("based_on")))
    if _norm(source.get("model")) == _norm(target.get("model")) or (sg and tg and (sg in tg or tg in sg)):
        return "same"
    st, tt = source.get("tags", {}), target.get("tags", {})
    if st.get("family") and st.get("family") == tt.get("family"):
        return "close"
    if st.get("type") and st.get("type") == tt.get("type"):
        return "near"
    return "other"


def suggestion(block: dict, src: dict, level: str, target_name: str, can_ir: bool) -> str | None:
    """Gear that would close the gap between source and target, if any."""
    if level in ("same", "close"):
        return None
    cls = TYPE_CLASS.get(block["type"])
    gear = gear_name(src.get("based_on"))
    if src.get("user_ir"):
        return None if can_ir else (f"an IR loader after the {target_name} with '{src['user_ir']}' loaded "
                                    f"(set the amp's CAB to OFF)")
    if not gear:
        return None
    if cls == "amp":
        return f"a preamp or amp-in-a-box pedal voiced like the {gear}, into the {target_name}"
    if cls == "cab":
        return (f"an IR of the {gear} loaded as a User IR" if can_ir
                else f"an IR loader after the {target_name} with an IR of the {gear} (set the amp's CAB to OFF)")
    if cls in BEFORE:
        return f"a {gear} pedal in front of the {target_name}"
    if cls in ("modulation", "delay", "reverb"):
        return f"a {gear} pedal after the {target_name} (or in the amp's effects loop)"
    return None


def missing(recipe: dict, origin: dict, placed: dict, target: str, by_hand: list[str] | None = None,
            unreadable: list[str] | None = None) -> dict:
    """The "what you're missing" report.

    placed: block id -> {model, based_on, tags} on the target (absent = left out).
    target: device key (ampero / g1xon / g1on).
    unreadable: notes about source blocks that couldn't be read ("FX2: model #137 isn't mapped yet, ...");
    each counts as a lost part, so the score and the list don't hide them.
    """
    target_name = DEVICE_NAMES.get(target, target)
    can_ir = target in CAN_IR
    rows, score, total = [], 0.0, 0.0
    for b in recipe["chain"]:
        src = origin.get(b["id"], {})
        got = placed.get(b["id"])
        level = compare(src, got)
        if src.get("user_ir"):
            level = "same" if can_ir else "lost"
        w = WEIGHT.get(b.get("importance", "supporting"), 2)
        total += w
        score += w * CREDIT[level]
        rows.append({"part": b["id"], "type": b["type"], "importance": b.get("importance", "supporting"),
                     "from": src.get("model"), "from_based_on": src.get("based_on"),
                     "to": got.get("model") if got else None, "to_based_on": got.get("based_on") if got else None,
                     "level": level, "level_words": LEVEL_WORDS[level],
                     "gap": suggestion(b, src, level, target_name, can_ir)})
    for i, note in enumerate(unreadable or []):
        where, _, why = note.partition(":")
        total += WEIGHT["supporting"]
        rows.append({"part": f"unread{i + 1}", "type": "other", "importance": "supporting",
                     "from": where.strip(), "from_based_on": None, "to": None, "to_based_on": None,
                     "level": "lost", "level_words": "couldn't be read",
                     "gap": f"{why.strip().capitalize()}: set this part by hand on the {target_name}."})
    pct = round(100 * score / total) if total else 0
    word = ("very close" if pct >= 85 else "close" if pct >= 65 else "partly there" if pct >= 40 else "far off")
    lost_controls = [x for x in (by_hand or []) if re.match(r"('[^']+' (switch|pedal)|(switch|pedal) '[^']+':)", x)]
    gaps = [r["gap"] for r in rows if r["gap"]]
    headline = (f"{word.capitalize()} ({pct}% by model match): "
                + (f"{sum(r['level'] in ('same', 'close') for r in rows)} of {len(rows)} parts have the same gear or "
                   f"family on the {target_name}."))
    return {"score": pct, "word": word, "headline": headline, "rows": rows, "gear": list(dict.fromkeys(gaps)),
            "controls": lost_controls,
            "note": "Compares models and settings, not sound: trust your ears."}


# --- glue -------------------------------------------------------------------------
def placed_ampero(res) -> dict:
    return {c.block["id"]: {"model": c.model["name"], "based_on": c.model.get("based_on"), "tags": c.model.get("tags", {})}
            for c in res.choices}


def placed_zoom(res, recipe: dict) -> dict:
    out = {}
    for c in res.choices:
        m = zoom_write.MODELS[c["model"]]
        out[c["block"]] = {"model": m["name"], "based_on": m.get("based_on"), "tags": m.get("tags", {})}
    # The Zoom's cab is the amp's CAB knob: credit it to the recipe's (first) cab block.
    amp = next((e for e in res.patch.effects if "CAB" in e.values), None)
    cab = _cab_entry(amp.values.get("CAB")) if amp else None
    cab_block = next((b for b in recipe["chain"] if b["type"] in ("cab", "acoustic-body", "user-ir")), None)
    if cab and cab_block:
        out[cab_block["id"]] = {"model": cab["name"], "based_on": cab.get("description"), "tags": cab.get("tags", {})}
    return out


def placed_podgo(res) -> dict:
    from podgo.write import placed
    return placed(res)


def podgo_prefer(origin: dict) -> dict[str, str]:
    """Block id -> source model, when the source is itself a POD Go preset."""
    return {bid: o["model"] for bid, o in origin.items() if o.get("device") in ("podgo", "helix") and o.get("model")}


def from_podgo(data: bytes) -> tuple[dict, dict, list[str]]:
    from podgo.read import from_podgo as read
    return read(data)


def from_helix(data: bytes) -> tuple[dict, dict, list[str]]:
    from podgo.helix import from_helix as read
    return read(data)


def check(recipe: dict) -> list[str]:
    return schema_errors(recipe, SCHEMA) or tone_checks(recipe)[0]


def main(args: list[str]) -> int:
    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default
    to = opt("--to")
    firmware = opt("--firmware", "4.0")
    out = opt("--out", "LINE")
    if len(args) != 1 or to not in ("ampero", "zoom-g1x-on", "zoom-g1-on", "podgo"):
        print(__doc__)
        return 2
    path = Path(args[0])
    if path.suffix.lower() == ".prst":
        recipe, origin, notes = from_ampero(path.read_bytes(), firmware)
    elif path.suffix.lower() == ".pgp":
        recipe, origin, notes = from_podgo(path.read_bytes())
    elif path.suffix.lower() == ".hlx":
        recipe, origin, notes = from_helix(path.read_bytes())
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        recipe, origin, notes = from_zoom(doc.get("patch", doc))
    errors = check(recipe)
    if errors:
        print("recipe errors:", *errors, sep="\n  ")
        return 1
    if to == "ampero":
        from write import write
        res = write(recipe, firmware)
        placed, by_hand, key = placed_ampero(res), res.not_written, "ampero"
        print(res.report())
    elif to == "podgo":
        from podgo import write as podgo_write
        res = podgo_write.write(recipe, prefer=podgo_prefer(origin))
        placed, by_hand, key = placed_podgo(res), res.by_hand, "podgo"
        print(res.report())
    else:
        key = "g1xon" if to == "zoom-g1x-on" else "g1on"
        res = zoom_write.write(recipe, key, None, out)
        placed, by_hand = placed_zoom(res, recipe), res.by_hand
        print(res.report())
    for n in notes:
        print("note:", n)
    rep = missing(recipe, origin, placed, key, by_hand)
    print("\nWhat you're missing:", rep["headline"])
    for r in rep["rows"]:
        print(f"  {r['part']:<14} {r['from'] or '?'} -> {r['to'] or '(left out)'}: {r['level_words']}"
              + (f"; to close the gap: {r['gap']}" if r["gap"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
