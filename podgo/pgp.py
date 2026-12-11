"""Line 6 POD Go preset files (.pgp): read, write and describe them (#22).

A .pgp is JSON (schema "L6Preset", version 6), exported and imported by POD Go Edit. What matters:

  data.meta.name          the preset name (POD Go keeps 16 characters)
  data.device             2162695 or 2162696 (both appear in real presets: POD Go and POD Go Wireless)
  data.device_version     firmware, packed BCD: 0x02500000 = 2.50
  data.tone.global        @tempo, @current_snapshot...
  data.tone.dsp0          input, output and block0..block9: ten slots in signal order by @position.
                          An empty slot is {"@position": n}; a used one has @model, @type, @enabled
                          and the model's parameters by id, in the units POD Go Edit's catalog gives
                          (knobs 0-1, levels in dB, times in seconds, frequencies in Hz).
  data.tone.footswitch    bypass assignments: block -> @fs_index 1-8 (FS1-FS8), 9 = the pedal's toe switch
  data.tone.controller    parameter assignments: block -> parameter -> @controller (1 = EXP 1, 2 = EXP 2,
                          11 = snapshots), @min, @max
  data.tone.snapshot0..3  per-snapshot block on/off and controller values

POD Go's stock preset has six built-in blocks (Volume on EXP 2, Wah on EXP 1, FX Loop, Amp, Cab, and
the Preset EQ) and four free blocks for any effect. Sources: POD Go 2.50 Owner's Manual; POD Go
Edit's model catalog and presets collected by github.com/fargraph/pod-go-presets (MIT); the format
notes of github.com/Ultchad/open-podgoedit (MIT).
"""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "templates" / "new-preset-2.50.pgp"
CATALOG = HERE / "catalog" / "podgo.json"

DEVICE_IDS = {"podgo": 2162695, "podgo-wireless": 2162696}
FIRMWARE = "2.50"
NAME_MAX = 16
SLOTS = 10
FREE_SLOTS = 4
EXP1, EXP2, SNAPSHOT_CONTROLLER = 1, 2, 11
TOE_SWITCH = 9

# Built-in roles, told apart by the @model prefix (POD Go Edit's own convention).
ROLES = [("HD2_VolPan", "volume"), ("HD2_Wah", "wah"), ("HD2_FXLoop", "fxloop"), ("HD2_EQ_STATIC", "eq"),
         ("HD2_Looper", "looper"), ("HD2_Amp", "amp"), ("HD2_Preamp", "amp"),
         ("HD2_ImpulseResponse", "ir"), ("HD2_Cab", "cab")]


def role(model_id: str) -> str:
    """volume / wah / fxloop / eq / looper / amp / cab / ir, or 'free' for a free-block effect."""
    return next((r for prefix, r in ROLES if model_id.startswith(prefix)), "free")


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict]:
    """Models by @model id (only those with gear tags: what the writer may pick)."""
    return {m["id"]: m for m in json.loads(CATALOG.read_text(encoding="utf-8"))["models"]}


@lru_cache(maxsize=1)
def source_catalog() -> dict[str, dict]:
    """Every POD Go model (POD Go Edit's catalog), for reading presets that use untagged ones."""
    return json.loads((HERE / "catalog" / "source" / "podgo-edit-2.50.json").read_text(encoding="utf-8"))["models"]


def template() -> dict:
    return load(TEMPLATE.read_bytes())


def load(data: bytes | str) -> dict:
    """Parse a .pgp. Hand-edited presets sometimes carry a trailing comma, which POD Go tolerates."""
    text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        try:
            doc = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))
        except json.JSONDecodeError as e:
            raise ValueError(f"not a POD Go preset (.pgp is JSON): {e}") from None
    if not isinstance(doc, dict) or doc.get("schema") != "L6Preset" or "tone" not in doc.get("data", {}):
        raise ValueError("not a POD Go preset: no L6Preset schema / data.tone")
    if "dsp0" not in doc["data"]["tone"]:
        raise ValueError("not a POD Go preset: no dsp0 signal chain")
    return doc


def dumps(doc: dict) -> bytes:
    """JSON the way POD Go Edit writes it (tab-indented, 'key : value')."""
    return (json.dumps(doc, indent="\t", separators=(",", " : "), ensure_ascii=False) + "\n").encode("utf-8")


def firmware_of(doc: dict) -> str:
    v = doc["data"].get("device_version") or 0
    return f"{(v >> 24) & 0xFF:x}.{(v >> 16) & 0xFF:02x}" if v else "?"


def version_word(fw: str = FIRMWARE) -> int:
    major, minor = fw.split(".")
    return (int(major, 16) << 24) | (int(minor, 16) << 16)


def chain(doc: dict) -> list[tuple[str, dict]]:
    """The ten slots as (key, block), in signal order."""
    dsp = doc["data"]["tone"]["dsp0"]
    blocks = [(k, v) for k, v in dsp.items() if re.fullmatch(r"block\d+", k) and isinstance(v, dict)]
    return sorted(blocks, key=lambda kv: (kv[1].get("@position", 99), int(kv[0][5:])))


def model_name(model_id: str) -> str:
    m = catalog().get(model_id) or source_catalog().get(model_id) or {}
    return m.get("name") or model_id


def describe(doc: dict) -> dict:
    """A plain summary: name, firmware, tempo and each slot's model and on/off state."""
    tone = doc["data"]["tone"]
    fs = tone.get("footswitch", {}).get("dsp0", {})
    ctl = tone.get("controller", {}).get("dsp0", {})
    blocks = []
    for key, b in chain(doc):
        if "@model" not in b:
            blocks.append({"slot": key, "empty": True})
            continue
        m = catalog().get(b["@model"], {})
        item = {"slot": key, "model": model_name(b["@model"]), "id": b["@model"], "role": role(b["@model"]),
                "on": bool(b.get("@enabled", True)), "based_on": m.get("based_on"),
                "type": m.get("tags", {}).get("type")}
        if key in fs and fs[key].get("@fs_index"):
            i = fs[key]["@fs_index"]
            item["footswitch"] = "toe switch" if i == TOE_SWITCH else f"FS{i}"
        if key in ctl:
            item["controllers"] = {p: ("EXP 1" if c.get("@controller") == EXP1 else
                                       "EXP 2" if c.get("@controller") == EXP2 else
                                       "snapshots" if c.get("@controller") == SNAPSHOT_CONTROLLER else
                                       f"controller {c.get('@controller')}") for p, c in ctl[key].items()}
        blocks.append(item)
    return {"name": doc["data"]["meta"].get("name", ""), "firmware": firmware_of(doc),
            "device": doc["data"].get("device"), "tempo": tone.get("global", {}).get("@tempo"),
            "blocks": blocks, "input_gate": bool(tone["dsp0"].get("input", {}).get("noiseGate"))}


def empty(position: int) -> dict:
    return {"@position": position}


def snapshots(doc: dict) -> None:
    """Rebuild snapshot0-3 from the blocks' current state (POD Go rebuilds them on import anyway)."""
    tone = doc["data"]["tone"]
    states = {k: bool(b.get("@enabled", True)) if "@model" in b else True for k, b in chain(doc)}
    ctl = tone.get("controller", {}).get("dsp0", {})
    values = {}
    for k, params in ctl.items():
        blk = tone["dsp0"].get(k, {})
        values[k] = {p: {"@fs_enabled": False, "@value": blk.get(p, 0)} for p, c in params.items()
                     if c.get("@controller") in (EXP1, EXP2)}
    tempo = tone["global"].get("@tempo", 120)
    for i in range(4):
        tone[f"snapshot{i}"] = {
            "@name": f"SNAPSHOT {i + 1}", "@tempo": tempo, "@valid": i == 0,
            "blocks": {"dsp0": dict(sorted(states.items(), key=lambda kv: int(kv[0][5:]))) if i == 0
                       else {k: True for k in sorted(states, key=lambda s: int(s[5:]))}},
            "@pedalstate": 2, "@ledcolor": 0,
            "controllers": {"dsp0": copy.deepcopy({k: v for k, v in values.items() if v})},
        }
