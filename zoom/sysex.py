"""Zoom G1on / G1Xon patch <-> SysEx bytes, and the message plans the website sends over USB MIDI.

Usage:
  python zoom/sysex.py patch.json            # print the edit-buffer message (hex) for a zoom/write.py patch
  python zoom/sysex.py --decode "<hex>"      # decode a 28 (edit buffer) or 08 (stored patch) dump

The protocol isn't published by Zoom. What this file relies on (see zoom/README.md for the sources):
  - SysEx frame F0 52 00 <model> <command...> F7; model 0x63 = G1on, 0x64 = G1Xon;
  - 50 = editor mode on (needed before the pedal takes patch dumps); 51 = off (reloads the stored
    patch, so the sent patch is lost: never sent here);
  - 28 + 128 bytes = the edit buffer: the pedal plays it at once and doesn't store it;
  - 29 = ask for the edit buffer (the reply is 28 + 128 bytes);
  - Program Change (C0 nn) picks memory nn (0-99).
Never sent: 42 (erases a patch), 40/41 (delete an effect and save), 08 writes (untested on this pedal).
Storing therefore goes: pick the memory with Program Change, load the patch, and the player presses
the pedal's store button (or saves from Zoom's own editor). Nothing is overwritten without that.

The 128 bytes are 7-bit packed: each group of 8 is a byte holding the high bits (bit 6 = first data
byte) and 7 data bytes. Unpacked there are 112 bytes:
  bytes 0-89     5 effect slots x 18 bytes, read as one little-endian integer per slot:
                   bit 0 on/off, bits 1-29 effect ID, then the knobs P1-P9 (fields below);
                   amps: CAB index at bits 105-109 plus a 'cab set' flag at bit 127
  byte 90        bits 5-7: number of effects
  bits 728-734   patch level (0-120)
  bytes 101-110  name, 10 ASCII characters, space-padded
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATALOG = json.loads((HERE / "catalog" / "g1xon.json").read_text(encoding="utf-8"))
IDS = json.loads((HERE / "catalog" / "ids.json").read_text(encoding="utf-8"))
MODELS = {m["name"]: m for m in CATALOG["models"]}
EFFECT_IDS = {n: int(h, 16) for n, h in IDS["effects"].items() if h}
BY_ID = {v: k for k, v in EFFECT_IDS.items()}
CAB_ORDER = IDS["cab_order"]
PARAEQ_FREQS = IDS["paraeq_freqs_hz"]

MAKER = 0x52
DEVICE_IDS = {"g1on": 0x63, "g1xon": 0x64}
DEVICE_NAMES = {0x63: "G1on", 0x64: "G1Xon"}
PATCH_BYTES, PACKED_BYTES, SLOT_BYTES, SLOTS = 112, 128, 18, 5
NAME_AT, NAME_LEN = 101, 10
COUNT_BYTE, LEVEL_BIT = 90, 728
MEMORIES = 100
# Knob fields in a slot: (first bit, width) for P1..P9.
FIELDS = [(30, 12), (43, 12), (56, 12), (69, 8), (77, 8), (85, 8), (93, 8), (101, 8), (129, 7)]
CAB_BIT, CAB_WIDTH, CAB_FLAG = 105, 5, 127
FORBIDDEN = {0x40, 0x41, 0x42, 0x08}   # commands this file never builds


class SysexError(ValueError):
    pass


# --- 7-bit packing --------------------------------------------------------------
def pack7(data: bytes | list[int]) -> list[int]:
    out = []
    for i in range(0, len(data), 7):
        chunk = list(data[i:i + 7])
        high = 0
        for j, b in enumerate(chunk):
            if b & 0x80:
                high |= 0x40 >> j
        out.append(high)
        out += [b & 0x7F for b in chunk]
    return out


def unpack7(packed: bytes | list[int]) -> list[int]:
    out = []
    for i in range(0, len(packed), 8):
        high, chunk = packed[i], packed[i + 1:i + 8]
        out += [b | (0x80 if high & (0x40 >> j) else 0) for j, b in enumerate(chunk)]
    return out


# --- values ---------------------------------------------------------------------
def _choices(rng: str) -> list[str] | None:
    """The settings of a parameter that takes a list, in the pedal's order (raw = index)."""
    rng = rng.replace(" ", "")
    if re.fullmatch(r"-?\d+~-?\d+(,-?\d+~-?\d+|,-?\d+)+", rng):        # -10~-1,1~10 / -12~12,24
        out = []
        for part in rng.split(","):
            if "~" in part:
                a, b = (int(x) for x in part.split("~"))
                out += [str(x) for x in range(a, b + 1)]
            else:
                out.append(part)
        return out
    if "~" in rng or "Table" in rng:
        return None
    return re.split(r"[,/]", rng)


def to_raw(model: str, pname: str, rng: str, value) -> int:
    if value is None:
        if "Hz" in rng:                         # ParaEQ frequency the writer left unset: 1 kHz
            return PARAEQ_FREQS.index(1000)
        return 0
    if "Hz" in rng:                             # 20Hz~20kHz: index into the pedal's frequency list
        f = float(value)
        return min(range(len(PARAEQ_FREQS)), key=lambda i: abs(PARAEQ_FREQS[i] - f))
    m = re.fullmatch(r"(-?[\d.]+)~(-?[\d.]+)(\(.*\))?", rng)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        v = float(value)
        if not lo <= v <= hi:
            raise SysexError(f"{model} {pname} = {value} is outside {rng}")
        return int(round((v - lo) * 10)) if "." in m.group(1) else int(round(v - lo))
    opts = _choices(rng)
    if opts:
        s = str(value).replace(" ", "")
        if isinstance(value, (int, float)) and float(value).is_integer():
            s = str(int(value))
        norm = [o.replace(" ", "").lower() for o in opts]
        if s.lower() in norm:
            return norm.index(s.lower())
    raise SysexError(f"{model} {pname}: '{value}' isn't one of {rng}")


def from_raw(rng: str, raw: int):
    if "Hz" in rng:
        return PARAEQ_FREQS[raw] if raw < len(PARAEQ_FREQS) else None
    m = re.fullmatch(r"(-?[\d.]+)~(-?[\d.]+)(\(.*\))?", rng)
    if m:
        lo = float(m.group(1))
        return round(lo + raw / 10, 1) if "." in m.group(1) else int(lo) + raw
    opts = _choices(rng) or []
    if raw < len(opts):
        o = opts[raw]
        return int(o) if re.fullmatch(r"-?\d+", o) else o
    return raw


def cab_index(cab: str | None) -> int | None:
    """'DZ DRIVE 4x12' or 'DZ DRIVE' -> 19; None when the amp keeps its own cab."""
    if not cab:
        return None
    base = re.sub(r"\s+\d+x\d+$", "", cab.strip()).upper()
    names = [c.upper() for c in CAB_ORDER]
    if base not in names:
        raise SysexError(f"unknown cab '{cab}'")
    return names.index(base)


# --- patch <-> 112 bytes --------------------------------------------------------
def encode(patch: dict) -> list[int]:
    """A zoom/write.py patch (dict: name, effects[{model, on, values}], level) -> 112 unpacked bytes."""
    effects = patch["effects"]
    if len(effects) > SLOTS:
        raise SysexError(f"{len(effects)} effects: the pedal holds {SLOTS}")
    data = [0] * PATCH_BYTES
    for i, e in enumerate(effects):
        model = MODELS.get(e["model"])
        if model is None:
            raise SysexError(f"unknown effect '{e['model']}'")
        fid = EFFECT_IDS.get(e["model"])
        if fid is None:
            raise SysexError(f"{e['model']} can't be sent yet: its ID on the pedal isn't known. "
                             f"Pick it on the pedal by hand.")
        bits = (1 if e.get("on", True) else 0) | (fid << 1)
        values = e.get("values", {})
        for k, p in enumerate(model["params"]):
            v = values.get(p["name"])
            if p["name"] == "CAB":
                idx = cab_index(v) if v else None
                if idx is not None:
                    bits |= (idx << CAB_BIT) | (1 << CAB_FLAG)
                continue
            if p["name"] == "OUT":
                raw = [o.upper() for o in CATALOG["tables"]["out"]].index(str(v or "LINE").upper())
            else:
                raw = to_raw(e["model"], p["name"], p["range"], v)
            start, width = FIELDS[k]
            if raw >= 1 << width:
                raise SysexError(f"{e['model']} {p['name']}: raw value {raw} doesn't fit {width} bits")
            bits |= raw << start
        data[i * SLOT_BYTES:(i + 1) * SLOT_BYTES] = list(bits.to_bytes(SLOT_BYTES, "little"))
    data[COUNT_BYTE] = (len(effects) & 0x7) << 5
    level = int(patch.get("level", 100))
    if not 0 <= level <= 120:
        raise SysexError(f"patch level {level} is outside 0-120")
    whole = int.from_bytes(bytes(data), "little") | (level << LEVEL_BIT)
    data = list(whole.to_bytes(PATCH_BYTES, "little"))
    name = re.sub(r"[^ -~]", "", patch.get("name", ""))[:NAME_LEN].ljust(NAME_LEN)
    data[NAME_AT:NAME_AT + NAME_LEN] = [ord(c) for c in name]
    return data


def decode(data: list[int]) -> dict:
    """112 unpacked bytes -> {name, level, effects[{model, on, values, id}]}. Unknown IDs keep model None."""
    if len(data) != PATCH_BYTES:
        raise SysexError(f"a patch is {PATCH_BYTES} bytes unpacked, got {len(data)}")
    count = data[COUNT_BYTE] >> 5
    whole = int.from_bytes(bytes(data), "little")
    effects = []
    for i in range(min(count, SLOTS)):
        bits = int.from_bytes(bytes(data[i * SLOT_BYTES:(i + 1) * SLOT_BYTES]), "little")
        fid = (bits >> 1) & ((1 << 29) - 1)
        name = BY_ID.get(fid)
        e = {"model": name, "id": f"0x{fid:08x}", "on": bool(bits & 1), "values": {}}
        if name:
            for k, p in enumerate(MODELS[name]["params"]):
                if p["name"] == "CAB":
                    flag = bits >> CAB_FLAG & 1
                    idx = bits >> CAB_BIT & ((1 << CAB_WIDTH) - 1)
                    e["values"]["CAB"] = (CAB_ORDER[idx] if idx < len(CAB_ORDER) else idx) if flag else None
                    continue
                start, width = FIELDS[k]
                raw = bits >> start & ((1 << width) - 1)
                if p["name"] == "OUT":
                    outs = CATALOG["tables"]["out"]
                    e["values"]["OUT"] = outs[raw] if raw < len(outs) else raw
                else:
                    e["values"][p["name"]] = from_raw(p["range"], raw)
        effects.append(e)
    name = "".join(chr(b) for b in data[NAME_AT:NAME_AT + NAME_LEN] if 32 <= b < 127).rstrip()
    return {"name": name, "level": whole >> LEVEL_BIT & 0x7F, "effects": effects}


# --- messages -------------------------------------------------------------------
def hexs(msg: list[int]) -> str:
    return " ".join(f"{b:02x}" for b in msg)


def frame(model_id: int, *body: int) -> list[int]:
    if body and body[0] in FORBIDDEN:
        raise SysexError(f"command {body[0]:02x} is never sent")
    return [0xF0, MAKER, 0x00, model_id, *body, 0xF7]


def edit_buffer_message(patch: dict, model_id: int) -> list[int]:
    return frame(model_id, 0x28, *pack7(encode(patch)))


def parse_dump(msg: list[int]) -> list[int]:
    """A 28 (edit buffer) or 08 (stored memory) reply -> 112 unpacked bytes."""
    if msg[:3] != [0xF0, MAKER, 0x00] or msg[-1] != 0xF7:
        raise SysexError("not a Zoom SysEx message")
    body = msg[4:-1]
    if body[0] == 0x28:
        packed = body[1:1 + PACKED_BYTES]
    elif body[0] == 0x08:                       # 08 00 00 nn 70 00 <128> <5 check bytes>
        packed = body[6:6 + PACKED_BYTES]
    else:
        raise SysexError(f"command {body[0]:02x} isn't a patch dump")
    if len(packed) != PACKED_BYTES:
        raise SysexError(f"patch dump is {len(packed)} bytes, expected {PACKED_BYTES}")
    return unpack7(packed)


def memory_label(n: int) -> str:
    """Memory 0-99 as the pedal shows it: banks A-J, patches 0-9 (42 -> E2)."""
    return f"{'ABCDEFGHIJ'[n // 10]}{n % 10}"


def check_pedal(device: str, pedal: dict | None) -> tuple[int, list[str]]:
    """The model byte for `device`, checked against the pedal's identity reply when the browser has one."""
    if device not in DEVICE_IDS:
        raise SysexError(f"'{device}' isn't a Zoom G1on/G1Xon")
    want, notes = DEVICE_IDS[device], []
    if pedal and pedal.get("model") is not None:
        got = int(pedal["model"])
        if pedal.get("maker") not in (None, MAKER):
            raise SysexError("the connected device isn't a Zoom")
        if got not in DEVICE_NAMES:
            raise SysexError(f"the connected Zoom (model 0x{got:02x}) isn't a G1on or G1Xon")
        if got != want:
            notes.append(f"The patch was made for the {DEVICE_NAMES[want]} but a {DEVICE_NAMES[got]} is "
                         f"connected; sending it to the {DEVICE_NAMES[got]}.")
            want = got
        ver = (pedal.get("version") or "").strip()
        if ver and ver != "1.21":
            notes.append(f"Firmware {ver}: the patch format was worked out on 1.21.")
    return want, notes


def plan(patch: dict, device: str, action: str = "edit", slot: int | None = None,
         pedal: dict | None = None) -> dict:
    """The messages the browser sends, in order, with waits and expected replies.

    edit:  editor mode on, then the patch into the edit buffer (plays at once, not stored).
    store: Program Change to the chosen memory first, then the same; the player presses the
           pedal's store button to keep it there.
    """
    model_id, notes = check_pedal(device, pedal)
    if model_id == DEVICE_IDS["g1on"] and any(e["model"] in PEDAL_EFFECTS for e in patch["effects"]):
        raise SysexError("this patch uses a pedal effect, which the G1on doesn't have")
    msgs = []
    if action == "store":
        if slot is None or not 0 <= int(slot) < MEMORIES:
            raise SysexError("pick a memory 0-99 to store into")
        slot = int(slot)
        msgs.append({"hex": hexs([0xC0, slot]), "wait_ms": 400, "label": f"Selecting memory {memory_label(slot)}"})
    elif action != "edit":
        raise SysexError(f"unknown action '{action}'")
    msgs.append({"hex": hexs(frame(model_id, 0x50)), "wait_ms": 250, "label": "Editor mode on"})
    msgs.append({"hex": hexs(edit_buffer_message(patch, model_id)), "wait_ms": 600,
                 "label": f"Sending '{patch['name']}'"})
    if action == "store":
        notes.append(f"Now press the pedal's store button to keep it in {memory_label(slot)} "
                     f"(the G1on/G1Xon manual calls it 'storing a patch'). Until then it's only playing.")
    else:
        notes.append("Press the pedal's store button to keep it; switching patches drops it.")
    return {"messages": msgs, "notes": notes, "device": DEVICE_NAMES[model_id],
            "read_back": {"hex": hexs(frame(model_id, 0x29)), "expect": hexs([0xF0, MAKER, 0x00, model_id, 0x28]),
                          "timeout_ms": 2000}}


PEDAL_EFFECTS = {m["name"] for m in CATALOG["models"] if m["category"] == "Pedal"}


def main(args: list[str]) -> int:
    if args[:1] == ["--decode"] and len(args) == 2:
        msg = [int(h, 16) for h in args[1].split()]
        print(json.dumps(decode(parse_dump(msg)), indent=1))
        return 0
    if len(args) != 1:
        print(__doc__)
        return 2
    doc = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    patch = doc.get("patch", doc)
    print(hexs(edit_buffer_message(patch, DEVICE_IDS[patch.get("device", "g1xon")])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
