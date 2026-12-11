"""Decoder/encoder for Hotone Ampero (MP-100) .prst patch files.

Layout worked out from 17 patches (ampero/samples/, mostly from
guitarpatches.com; all load in Ampero Editor 1.3.2 on firmware 4.0). All
integers are little-endian. Fields marked "unknown" are kept as raw bytes so a
decoded patch always re-encodes to the identical file.

  0x00  "TSRP" + u32 size of rest      container ("PRST" reversed)
  0x08  "d-PM" + 4 bytes               device tag + format version (0x0126 or 0x0140 seen)
  0x10  16 bytes                       unknown (zero)
  0x20  u32 offset, u32 length         pointer to the PARM chunk
  0x28  "MRAP" + u32 size              PARM chunk
  0x30  4 bytes                        unknown; varies freely, not a checksum (patch location?)
  0x34  17 bytes                       patch name (assumed max 16 chars), NUL padded
  0x45  5 bytes                        unknown (0x48 varies: 0, 1, 39, 76, 124, 127, 180)
  0x4A  9 x u8                         CTRL footswitch targets, one per slot (FX1..RVB): 1 = CTRL
                                       toggles that module. Likely: DLY set in 35 of 67 files,
                                       FX2 in 27, NR in none.
  0x53  u8                             unknown (1 in one file)
  0x54  u8 min, u8 max, u8 curve       volume-pedal range (EXP 1 when it isn't in expression mode);
                                       min 60 in the CLA patches, else 0-100. Curve 0/1/2 = Line/Exp/Log
  0x57  8 x 7 bytes                    expression targets: EXP 1 targets 1-4, then EXP 2 targets 1-4.
                                       Each: u8 module (0 = off, 1-9 = FX1..RVB), u8 model number of
                                       that slot, u8 0, u8 parameter index, u8 min, u8 max, u8 curve.
                                       Wah patches target param 0 (Range), whammy patches Harmony's
                                       Hi Pitch (0). Off records keep leftover bytes; kept as read.
  0x8F  9 x 33 bytes                   effect slots: u8 on, u16 model, 15 x u16 params;
                                       unused params hold a filler value that differs
                                       between files (0x8000 in one, 0x4800 in the other)
  0x1B8 rest                           tail: tempo?, then at 0x1CA the chain order as
                                       9 x (u8 slot, u8 flag); flag meaning unknown
  0x1FB "RISU" + u32 size (34)         optional USIR chunk, only in patches using a User IR:
                                       u8 IR slot (0-based), 32-byte IR file name, u8 unknown
                                       (cab model number = 144 + IR slot)
  after the size field's end           some files carry 3 extra bytes; kept, never parsed
"""
from __future__ import annotations

import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_FILLER = 0x8000
NAME_OFF, NAME_MAX = 0x34, 16
CTRL_TARGETS_OFF = 0x4A          # 9 x u8, one per slot
VOL_RANGE_OFF = 0x54             # min, max, curve
EXP_OFF, EXP_COUNT, EXP_LEN = 0x57, 8, 7  # EXP 1 targets 1-4, EXP 2 targets 1-4
CURVES = ("line", "exp", "log")
SLOT_OFF, SLOT_COUNT, SLOT_LEN, PARAM_COUNT = 0x8F, 9, 33, 15
TAIL_OFF = SLOT_OFF + SLOT_COUNT * SLOT_LEN
CHAIN_OFF = 0x1CA  # 9 x (u8 slot, u8 flag) inside the tail
USIR_OFF, USIR_NAME_LEN = 0x1FB, 32
USER_IR_BASE = 144  # cab model number of User IR slot 0


@dataclass
class Slot:
    on: bool
    model: int
    params: list[int | None]  # None = parameter not used by this model
    filler_is_zero: bool = False  # file fills unused knobs with 0: real 0s look unused

    def knobs(self, count: int | None = None) -> list[int]:
        """Knob values. With a zero filler, pass the model's knob count to keep trailing 0s."""
        if self.filler_is_zero and count is not None:
            return [0 if v is None else v for v in self.params[:count]]
        return [v for v in self.params if v is not None]


@dataclass
class ExpTarget:
    """One expression-pedal target. module 0 = off; else slot index + 1."""
    module: int
    model: int
    reserved: int
    param: int
    min: int
    max: int
    curve: int  # 0 line, 1 exp, 2 log

    @property
    def slot(self) -> int | None:
        return self.module - 1 if self.module else None

    @classmethod
    def read(cls, b: bytes) -> "ExpTarget":
        return cls(*b)

    def bytes(self) -> bytes:
        return bytes([self.module, self.model, self.reserved, self.param, self.min, self.max, self.curve])


@dataclass
class Patch:
    name: str
    slots: list[Slot]
    chain: list[int]
    raw: bytes = field(repr=False)  # original bytes; unknown regions come from here
    filler: int = DEFAULT_FILLER    # value stored in unused parameter positions
    user_ir: tuple[int, str] | None = None  # (IR slot, IR file name) from the USIR chunk
    ctrl_targets: list[int] = field(default_factory=lambda: [0] * 9)  # 1 = CTRL toggles that slot
    vol_range: tuple[int, int, int] = (0, 100, 0)                     # volume pedal min, max, curve
    exp: list[ExpTarget] = field(default_factory=list)               # 4 x EXP 1, then 4 x EXP 2

    @classmethod
    def decode(cls, data: bytes) -> "Patch":
        if data[:4] != b"TSRP" or data[0x28:0x2C] != b"MRAP":
            raise ValueError("not an Ampero .prst file")
        if struct.unpack_from("<I", data, 4)[0] + 8 > len(data):
            raise ValueError("file is shorter than its size field says")
        name = data[NAME_OFF:NAME_OFF + NAME_MAX + 1].split(b"\0", 1)[0].decode("ascii")
        raw_slots = []
        for i in range(SLOT_COUNT):
            o = SLOT_OFF + i * SLOT_LEN
            on, model = struct.unpack_from("<BH", data, o)
            raw_slots.append((on, model, struct.unpack_from(f"<{PARAM_COUNT}H", data, o + 3)))
        # No model uses all 15 params, so the last position always holds the filler.
        filler = max(set(v[-1] for *_, v in raw_slots), key=[v[-1] for *_, v in raw_slots].count)
        slots = [Slot(bool(on), model, [None if v == filler else v for v in vals], filler == 0)
                 for on, model, vals in raw_slots]
        chain = list(data[CHAIN_OFF:CHAIN_OFF + 18:2])
        user_ir = None
        if data[USIR_OFF:USIR_OFF + 4] == b"RISU":
            o = USIR_OFF + 8
            ir_name = data[o + 1:o + 1 + USIR_NAME_LEN].split(b"\0", 1)[0].decode("ascii", "replace")
            user_ir = (data[o], ir_name)
        ctrl = list(data[CTRL_TARGETS_OFF:CTRL_TARGETS_OFF + 9])
        vol = tuple(data[VOL_RANGE_OFF:VOL_RANGE_OFF + 3])
        exp = [ExpTarget.read(data[EXP_OFF + i * EXP_LEN:EXP_OFF + (i + 1) * EXP_LEN]) for i in range(EXP_COUNT)]
        return cls(name, slots, chain, data, filler, user_ir, ctrl, vol, exp)

    def encode(self) -> bytes:
        out = bytearray(self.raw)
        name = self.name.encode("ascii")
        if len(name) > NAME_MAX:
            raise ValueError(f"name longer than {NAME_MAX} characters")
        if name != self.raw[NAME_OFF:NAME_OFF + NAME_MAX + 1].split(b"\0", 1)[0]:
            out[NAME_OFF:NAME_OFF + NAME_MAX + 1] = name.ljust(NAME_MAX + 1, b"\0")
        for i, s in enumerate(self.slots):
            o = SLOT_OFF + i * SLOT_LEN
            struct.pack_into("<BH", out, o, int(s.on), s.model)
            vals = [self.filler if v is None else v for v in s.params]
            struct.pack_into(f"<{PARAM_COUNT}H", out, o + 3, *vals)
        out[CHAIN_OFF:CHAIN_OFF + 18:2] = bytes(self.chain)
        out[CTRL_TARGETS_OFF:CTRL_TARGETS_OFF + 9] = bytes(self.ctrl_targets)
        out[VOL_RANGE_OFF:VOL_RANGE_OFF + 3] = bytes(self.vol_range)
        for i, t in enumerate(self.exp):
            out[EXP_OFF + i * EXP_LEN:EXP_OFF + (i + 1) * EXP_LEN] = t.bytes()
        return bytes(out)


SLOT_NAMES = ["FX1", "FX2", "AMP", "NR", "CAB", "EQ", "FX3", "DLY", "RVB"]
CATALOG = Path(__file__).parent / "catalog" / "ampero.json"
FIRMWARES = ("4.0", "4.1")


def load_catalog(firmware: str = "4.0", path: Path = CATALOG) -> dict[str, dict]:
    """Slot name -> catalog module, holding only the models that exist on `firmware`.

    FX1/FX2/FX3 all map to the "FX" module. Models tagged added_in "4.1" are
    dropped for 4.0, so list positions match that firmware's model lists.
    """
    if firmware not in FIRMWARES:
        raise ValueError(f"unknown firmware {firmware!r}; known: {', '.join(FIRMWARES)}")
    mods = {}
    for m in json.loads(path.read_text(encoding="utf-8"))["modules"]:
        keep = [x for x in m["models"] if x.get("added_in", "4.0") <= firmware]
        mods[m["module"]] = {**m, "models": keep}
    return {slot: mods["FX" if slot.startswith("FX") else slot] for slot in SLOT_NAMES}


IDS = Path(__file__).parent / "catalog" / "ids.json"


@dataclass
class Match:
    model: dict | None       # catalog model, or None if the number isn't mapped yet
    confidence: str          # confirmed / likely / tentative / unknown
    knobs_fit: bool = False  # used-parameter count equals the catalog's
    user_ir_slot: int | None = None


OLDER_FORMATS = {0x11, 0x26}  # file versions that store fewer knobs for some models


def identify(slot_name: str, slot: Slot, catalog: dict[str, dict],
             ids: dict | None = None, version: int | None = None) -> Match:
    """Map a slot's stored model number to a catalog model using catalog/ids.json.

    version: the file's format byte (0x0C); older formats store fewer knobs for a few models.
    """
    ids = ids or json.loads(IDS.read_text(encoding="utf-8"))
    rules = ids[slot_name]
    module = catalog[slot_name]
    if slot_name == "CAB" and slot.model >= rules["user_ir_base"]:
        return Match(None, "confirmed", True, slot.model - rules["user_ir_base"])
    explicit = rules.get("explicit", {}).get(str(slot.model))
    if explicit:
        model = next(m for m in module["models"] if m["name"] == explicit["name"])
        conf = explicit["confidence"]
    else:
        blocks = [b for b in rules["blocks"] if b["base"] <= slot.model]
        if not blocks:
            return Match(None, "unknown")
        block = max(blocks, key=lambda b: b["base"])
        members = [m for m in module["models"] if block["category"] in (None, m["category"])]
        pos = slot.model - block["base"]
        if pos >= len(members):
            return Match(None, "unknown")
        model, conf = members[pos], block["confidence"]
    expected = len(model["params"]) or len(module.get("shared_params", []))
    older = ids.get("older_format_knobs", {}).get(model["name"])
    if older and version in OLDER_FORMATS:
        expected = older["knobs"]
    used = sum(v is not None for v in slot.params)
    if slot.filler_is_zero:  # trailing real 0s are indistinguishable from filler
        return Match(model, conf, used <= expected and all(v is None for v in slot.params[expected:]))
    return Match(model, conf, used == expected)


def main(path: str, firmware: str = "4.0") -> None:
    data = open(path, "rb").read()
    p = Patch.decode(data)
    catalog = load_catalog(firmware)
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    print(f"name:  {p.name}   (catalog: firmware {firmware})")
    print(f"chain: {' > '.join(SLOT_NAMES[i] for i in p.chain)}")
    for i, s in enumerate(p.slots):
        slot_name = SLOT_NAMES[i]
        m = identify(slot_name, s, catalog, ids, data[0x0C])
        used = s.knobs(len(m.model["params"]) if m.model else None)
        state = "ON " if s.on else "off"
        mark = "" if m.confidence == "confirmed" else f" ({m.confidence})"
        if m.user_ir_slot is not None:
            ir = f" '{p.user_ir[1]}'" if p.user_ir else ""
            print(f"{slot_name:<3} {state} User IR {m.user_ir_slot + 1}{ir}: {used}")
        elif m.model is None:
            print(f"{slot_name:<3} {state} model #{s.model} not mapped yet: {used}")
        elif slot_name == "CAB":
            # Older files store 5 cab knobs, newer ones 7; their order isn't confirmed.
            print(f"{slot_name:<3} {state} {m.model['name']}{mark}: cab knobs not mapped yet {used}")
        elif not m.knobs_fit:
            print(f"{slot_name:<3} {state} model #{s.model} = {m.model['name']}?{mark} "
                  f"but knob count doesn't fit: {used}")
        else:
            names = [q["name"] for q in m.model["params"]]
            knobs = ", ".join(f"{n} {v}" for n, v in zip(names, used))
            print(f"{slot_name:<3} {state} {m.model['name']}{mark}: {knobs}")
    for line in describe_controls(p, catalog, ids, data[0x0C]):
        print(line)
    print("round-trip:", "identical" if p.encode() == data else "MISMATCH")


def describe_controls(p: Patch, catalog: dict, ids: dict, version: int | None = None) -> list[str]:
    """CTRL targets, expression targets and volume-pedal range, one line each (likely layout)."""
    out = []
    ctrl = [SLOT_NAMES[i] for i, v in enumerate(p.ctrl_targets) if v]
    out.append(f"CTRL:  toggles {', '.join(ctrl)}" if ctrl else "CTRL:  no modules")
    for i, t in enumerate(p.exp):
        if not t.module or t.slot is None or t.slot > 8:
            continue
        slot = SLOT_NAMES[t.slot]
        s = p.slots[t.slot]
        m = identify(slot, s, catalog, ids, version).model
        stale = "" if t.model == s.model else f" (set for model #{t.model}; slot now holds #{s.model})"
        pname = (m["params"][t.param]["name"] if m and t.param < len(m["params"]) else f"param {t.param}")
        curve = CURVES[t.curve] if t.curve < len(CURVES) else f"curve {t.curve}"
        out.append(f"EXP {1 + i // 4}.{1 + i % 4}: {slot} {m['name'] if m else '#' + str(s.model)} "
                   f"{pname} {t.min}->{t.max} {curve}{stale}")
    lo, hi, c = p.vol_range
    if (lo, hi, c) != (0, 100, 0):
        out.append(f"Volume pedal: {lo}->{hi} {CURVES[c] if c < 3 else c}")
    return out


if __name__ == "__main__":
    main(*sys.argv[1:3])
