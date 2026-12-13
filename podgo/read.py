"""POD Go preset (.pgp) -> tone recipe, for translation to another device (#22).

The inverse of podgo/write.py: each used block becomes a recipe block matched by its gear tags,
with its knobs turned back into recipe settings (0-100, Hz, ms...). Built-in Volume and FX Loop
blocks are left out; a Wah that's on (or switched by the toe switch) is kept; the input gate becomes
a noise-gate block. Footswitches become switch controls, EXP 1/EXP 2 assignments pedal controls.
Blocks that are off and that no footswitch turns on are left out, as for the Ampero.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("recipe",):
    sys.path.insert(0, str(ROOT / d))
sys.path.insert(0, str(ROOT))
from tempo import nearest_division  # noqa: E402

from podgo import pgp  # noqa: E402
from podgo.write import CAB_MICS, GRAPHIC_BANDS, KEYS, MIC_POSITION, TYPE_CLASS, kind_of  # noqa: E402

SKIP_ROLES = ("volume", "fxloop", "looper")
REVERSE = {kind: {pid: key for key, pids in reversed(list(keys.items())) for pid in pids}
           for kind, keys in KEYS.items()}
MIC_NAMES = {idx: name for name, (idx, _) in CAB_MICS.items()}


def _alt_id(mid: str, known: dict) -> str | None:
    """Helix and POD Go spell some ids with or without a Mono/Stereo ending (HD2_VolPanVol vs
    HD2_VolPanVolStereo): the same model under the other spelling, if the catalog has one."""
    base = re.sub(r"(Mono|Stereo)$", "", mid)
    return next((c for c in (base, base + "Mono", base + "Stereo") if c != mid and c in known), None)


def _pct(x: float) -> float:
    return max(0.0, min(100.0, round(float(x), 1)))


def unconvert(key: str, raw, p: dict):
    """The inverse of write.convert: a parameter's raw value -> the recipe value."""
    lo, hi, dt = p["min"], p["max"], p.get("displayType") or ""
    if isinstance(raw, bool) or isinstance(lo, bool):
        return None
    raw = float(raw)
    if key == "bright":
        return raw >= (lo + hi) / 2
    if key == "low_cut_hz":
        return None if raw <= max(lo, 20) + 0.5 else round(min(raw, 1000))       # at the bottom: no cut
    if key == "high_cut_hz":
        return None if raw >= min(hi, 20000) - 0.5 else round(max(raw, 1000))   # at the top: no cut
    if key == "semitones":
        return int(round(raw))
    if key == "high_damp":
        if dt.endswith("knob") or hi <= 1:
            return _pct((1 - raw) * 100)
        top, bottom = hi, max(lo, 1500.0)
        return _pct(math.log(max(raw, 1) / top) / math.log(bottom / top) * 100) if top != bottom else None
    if key == "decay" and hi > 1.5:
        return _pct(math.log(max(raw, 0.5) / 0.5) / math.log(20) * 100)
    if dt == "volume":
        if key == "level":
            return _pct(50 + raw / min(hi, 12.0) * 50 if raw >= 0 else 50 * 10 ** (raw / 20))
        if key == "threshold":
            return _pct((raw - lo) / (hi - lo) * 100)
        span = min(abs(lo), abs(hi), 12.0)
        return _pct(50 + raw / span * 50) if span else None
    if dt == "frequency" and lo > 0:
        return _pct(math.log(max(raw, lo) / lo) / math.log(hi / lo) * 100)
    return _pct((raw - lo) / (hi - lo) * 100) if hi != lo else None


def _block_settings(b: dict, model: dict, kind: str, tempo: float, notes: list[str], where: str,
                    word: str = "POD Go") -> dict:
    params = {p["symbolicID"]: p for p in model["params"]}
    st: dict = {}
    rev = REVERSE.get(kind, {})
    for pid, raw in b.items():
        if pid.startswith("@") or pid not in params:
            continue
        key = rev.get(pid)
        if key is None or key in st:
            continue
        if key == "pre_delay_ms":
            continue
        v = unconvert(key, raw, params[pid])
        if v is not None:
            st[key] = v
    if kind == "amp" and "Cut" in params and "tone" not in st and "Tone" not in params:
        st["tone"] = _pct((1 - float(b.get("Cut", 0.5))) * 100)
    for c in ("Predelay", "PreDelay"):
        if c in b and c in params:
            st["pre_delay_ms"] = round(float(b[c]) * 1000 if params[c]["max"] <= 2 else float(b[c]))
            break
    if kind == "delay" and "Time" in b and "Time" in params:
        ms = float(b["Time"]) if params["Time"]["max"] > 10 else float(b["Time"]) * 1000
        if b.get("TempoSync1"):
            notes.append(f"{where}: the delay is synced to tempo on the {word}; read as its stored time "
                         f"({ms:.0f} ms), the note value isn't decoded")
        div = nearest_division(ms, tempo) if 30 <= tempo <= 300 else None
        if div:
            st["division"] = div
            st["sync"] = True
        else:
            st["time_ms"] = round(ms)
    if "@trails" in b and kind in ("delay", "reverb"):
        st["trails"] = bool(b["@trails"])
    if kind == "cab" and not model["id"].startswith("HD2_ImpulseResponse"):
        mic = b.get("Mic")
        if params.get("Mic", {}).get("displayType") == "cabMICir" and mic in MIC_NAMES:
            st["mic"] = MIC_NAMES[mic]
        pos = b.get("Position")
        if isinstance(pos, (int, float)) and "Position" in params:
            st["mic_position"] = min(MIC_POSITION, key=lambda k: abs(MIC_POSITION[k] - pos))
        st.pop("mic_distance", None)
    if model["category"] == "eq" or model["id"].startswith("HD2_EQ"):
        bands = []
        if "1kHz" in params:
            for n, f in GRAPHIC_BANDS:
                g = b.get(n)
                if isinstance(g, (int, float)) and abs(g) >= 0.1:
                    bands.append({"freq_hz": f, "gain_db": round(float(g), 1)})
        else:
            shelves = "LowShelfHighShelf" in model["id"]
            for s in ("Low", "Mid", "High"):
                g, f = b.get(f"{s}Gain"), b.get(f"{s}Freq")
                if isinstance(g, (int, float)) and isinstance(f, (int, float)) and abs(g) >= 0.1:
                    band = {"freq_hz": round(float(f), 1), "gain_db": round(float(g), 1)}
                    if shelves and s != "Mid":
                        band["shape"] = f"{s.lower()}-shelf"
                    if isinstance(b.get(f"{s}Q"), (int, float)):
                        band["q"] = round(float(b[f"{s}Q"]), 2)
                    bands.append(band)
        st = {k: v for k, v in st.items() if k in ("level", "low_cut_hz", "high_cut_hz")}
        if bands:
            st["bands"] = bands
    return st


def from_podgo(data: bytes | str | dict) -> tuple[dict, dict, list[str]]:
    """A .pgp -> (recipe, origin per block id, notes). Same shape as translate.from_ampero."""
    return read_doc(data if isinstance(data, dict) else pgp.load(data))


def read_doc(doc: dict, device: str = "podgo", word: str = "POD Go", stock_wah: bool = True,
             extra_notes: list[str] | None = None) -> tuple[dict, dict, list[str]]:
    """A POD Go-layout preset doc -> recipe. Helix presets come here too, laid out the POD Go way
    by podgo/helix.py (device "helix"): same model ids and parameter units."""
    from translate import _importance, _match, _origin, _slug, _unique  # recipe/translate.py helpers

    tone = doc["data"]["tone"]
    name = (doc["data"].get("meta", {}).get("name") or "").strip()
    tempo = float(tone.get("global", {}).get("@tempo") or 120)
    fs = tone.get("footswitch", {}).get("dsp0", {})
    ctl = tone.get("controller", {}).get("dsp0", {})
    notes, blocks, origin, taken = list(extra_notes or []), [], {}, set()
    by_key: dict[str, tuple[str, dict, str]] = {}
    off = []
    tagged, src = pgp.catalog(), pgp.source_catalog()
    amp_family = None

    inp = tone["dsp0"].get("input", {})
    if inp.get("noiseGate"):
        th = inp.get("threshold", -48)
        bid = _unique("noise-gate", taken)
        blocks.append({"id": bid, "type": "noise-gate", "enabled": True, "importance": "optional",
                       "settings": {"threshold": _pct((float(th) + 96) / 0.96)},
                       "why": f"The {word} input's noise gate (threshold {th:g} dB)."})
        origin[bid] = {"device": device, "slot": "input", "model": "Input Noise Gate", "based_on": None,
                       "tags": {"type": "noise-gate"}}

    for key, b in pgp.chain(doc):
        mid = b.get("@model")
        if not mid:
            continue
        role = pgp.role(mid)
        mname = pgp.model_name(mid if mid in tagged or mid in src else (_alt_id(mid, tagged) or _alt_id(mid, src) or mid))
        switched = bool(fs.get(key, {}).get("@fs_index")) and fs[key]["@fs_index"] != pgp.TOE_SWITCH
        if role in SKIP_ROLES:
            if role == "fxloop" and b.get("@enabled"):
                notes.append(f"{key} {mname}: the FX loop is on (outboard gear); it can't be translated")
            continue
        on = bool(b.get("@enabled", True))
        if role == "wah" and not on and stock_wah:
            continue                     # the stock wah, off until the toe switch: every POD Go preset has it
        if not on and not switched:
            off.append(f"{key} {mname}")
            continue
        if role == "ir":
            bid = _unique("cab", taken)
            idx = b.get("Index", 1)
            blocks.append({"id": bid, "type": "cab", "enabled": on, "importance": "core",
                           "settings": {"ir": {"name": f"POD Go IR slot {idx}", "license": "unknown"}},
                           "why": f"An impulse response (IR slot {idx}) in the {word}'s cab slot."})
            origin[bid] = _origin(device, key, None, {"model": f"IR slot {idx}", "user_ir": f"IR slot {idx}"})
            by_key[key] = (bid, {}, "cab")
            continue
        model = tagged.get(mid) or tagged.get(_alt_id(mid, tagged))
        if model is None:
            why = "it isn't in the model list" if mid not in src and _alt_id(mid, src) not in src else "no effect type is known for it"
            notes.append(f"{key} {mname}: {why}; left out")
            continue
        t = model["tags"].get("type")
        if TYPE_CLASS.get(t) is None:
            notes.append(f"{key} {mname}: no effect type known for it; left out")
            continue
        kind = "amp" if t == "amp" else "cab" if TYPE_CLASS.get(t) == "cab" else kind_of(t)
        if model["id"].startswith("HD2_EQ"):
            kind = "eq"
        bid = _unique(_slug(t), taken)
        block = {"id": bid, "type": t, "enabled": on, "importance": _importance(t), "match": _match(model),
                 "why": f"{mname} in the {word}'s {key}" +
                        (f" ({model['based_on']})" if model.get("based_on") else "") + "."}
        st = _block_settings(b, model, kind, tempo, notes, key, word)
        if t == "wah":
            st.pop("position", None)
        if st:
            block["settings"] = st
        if t == "amp":
            amp_family = model["tags"].get("family")
        blocks.append(block)
        origin[bid] = _origin(device, key, model)
        by_key[key] = (bid, model, kind)
    for b in blocks:
        if b["type"] == "cab" and "match" not in b and amp_family:
            b["match"] = {"family": amp_family}
    if off:
        notes.append("Left out because they're off and nothing turns them on: " + ", ".join(off))
    if not blocks:
        raise ValueError("nothing in that preset could be read back (every block is off or unknown)")

    controls = []
    by_index: dict[int, list[str]] = {}
    labels: dict[int, str] = {}
    for key, f in fs.items():
        i = f.get("@fs_index")
        if key in by_key and isinstance(i, int) and 1 <= i <= 8:
            by_index.setdefault(i, []).append(by_key[key][0])
            labels.setdefault(i, f.get("@fs_label") or f"FS{i}")
    for i in sorted(by_index):
        controls.append({"id": f"fs{i}", "label": labels[i][:40], "input": "switch",
                         "actions": [{"block": b, "toggle": True} for b in by_index[i]]})
    for pedal, num in ((1, pgp.EXP1), (2, pgp.EXP2)):
        actions = []
        for key, params in ctl.items():
            if key not in by_key:
                continue
            bid, model, kind = by_key[key]
            for pid, c in params.items():
                if c.get("@controller") != num:
                    continue
                if model.get("tags", {}).get("type") == "wah" and pid == "Pedal":
                    actions.append({"block": bid, "setting": "position", "from": 0, "to": 100})
                    continue
                pmap = {p["symbolicID"]: p for p in model.get("params", [])}
                setting = REVERSE.get(kind, {}).get(pid)
                if setting is None or pid not in pmap:
                    notes.append(f"EXP {pedal}: moves {pgp.model_name(model.get('id', ''))} {pid}, which has no "
                                 f"device-neutral setting; left out")
                    continue
                lo, hi = unconvert(setting, c.get("@min", 0), pmap[pid]), unconvert(setting, c.get("@max", 1), pmap[pid])
                if lo is None or hi is None:
                    continue
                actions.append({"block": bid, "setting": setting, "from": lo, "to": hi})
        if actions:
            controls.append({"id": f"exp-{pedal}", "label": f"EXP {pedal} pedal", "input": "pedal",
                             "actions": actions})
    recipe = {"recipe_version": 1, "name": name or "Translated patch",
              "description": f"Read back from the {word} preset '{name}' (firmware {pgp.firmware_of(doc)}).",
              "chain": blocks, "tempo": {"bpm": tempo, "source": "user"}}
    out = tone["dsp0"].get("output", {}).get("gain")
    if isinstance(out, (int, float)) and out:
        recipe["output"] = {"level": _pct(50 + out / 12 * 50 if out >= 0 else 50 * 10 ** (out / 20))}
    if controls:
        recipe["controls"] = controls
    return recipe, origin, notes


def describe_settings(recipe: dict) -> str:
    return "\n".join(f"{b['id']}: {b.get('settings', {})}" for b in recipe["chain"])


if __name__ == "__main__":
    import json
    r, o, n = from_podgo(Path(sys.argv[1]).read_bytes())
    print(json.dumps(r, indent=1))
    for x in n:
        print("note:", x)
