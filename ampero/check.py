"""Patch checker for Ampero .prst files: catches problems before a patch is imported.

Usage: python ampero/check.py [--firmware 4.0] file.prst [...]
Exit code 1 if any file has errors.

Checks: the file decodes; the chain order is complete; every slot's model is
known and exists on the target firmware; knob counts and knob values fit the
model; patch name, User IR slot and tempo are sane.

How a knob range is stored in the file (worked out from ampero/samples):
  0~100, 0-100            stored as-is                          confirmed
  Off/On, A/B/C options   0-based option number                 confirmed
  20ms-4000ms, 0ms-100ms  raw milliseconds                      confirmed
  -50~+50 (EQ bands)      value + 50, i.e. 0..100               confirmed
  -12dB~+12dB, ±12dB      dB + 12, i.e. 0..24                   likely
  other signed ranges     value + offset, i.e. 0..span          tentative
  Hz bands, Q, no range   not checked (encoding unknown)

File format version (byte 0x0C). The mappings come mostly from 0x26 files, which
the user's Editor 1.3.2 on firmware 4.0 loads. Newer versions (0x30, 0x40, 0x41)
store 7 cab values instead of 5 and at least one knob differently (Force Drive
Mode = 50), so out-of-range values there are warnings, not errors. 0x43 files
disagree with the catalog even on switched-on blocks.

Disabled blocks often hold more values than their model uses (left over from a
model picked earlier), so a knob-count mismatch in an "off" block is only info.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prst import IDS, SLOT_NAMES, Patch, identify, load_catalog  # noqa: E402

NAME_MAX = 16
USER_IR_SLOTS = 20
TEMPO_RANGE = (40, 250)
VERSION_OFF = 0x0C
VERIFIED_VERSIONS = {0x26}
KNOWN_VERSIONS = {0x11, 0x26, 0x30, 0x40, 0x41, 0x43}


@dataclass
class Finding:
    level: str   # error / warning / info
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level:<7} {self.where:<5} {self.message}"


def stored_range(rng: str | None) -> tuple[int, int, str] | None:
    """(lowest, highest stored value, confidence) for a catalog range string, or None if unknown."""
    if rng is None:
        return None
    r = rng.replace(" ", "")
    if r in ("0~100", "0-100"):
        return 0, 100, "confirmed"
    m = re.fullmatch(r"(\d+)ms-(\d+)ms", r)
    if m:
        return int(m.group(1)), int(m.group(2)), "confirmed"
    if r in ("-12dB~+12dB", "±12dB"):
        return 0, 24, "likely"
    m = re.fullmatch(r"-(\d+)(?:Cents)?~(?:0~)?\+(\d+)(?:Cents)?", r)
    if m:
        span = int(m.group(1)) + int(m.group(2))
        return 0, span, "confirmed" if r == "-50~+50" else "tentative"
    m = re.fullmatch(r"0~([+-])(\d+)", r)
    if m:
        return 0, int(m.group(2)), "tentative"
    m = re.fullmatch(r"(\d+)-(\d+)", r)
    if m and "." not in r:
        return 0, int(m.group(2)), "tentative"
    if "/" in r and not re.search(r"\d(?:Hz|kHz)", r):
        options = r.split("/")
        # Word options (Off/On, LP/HP...) are confirmed 0-based; numbered ones (1/2/3) likely the same.
        return 0, len(options) - 1, "likely" if options[0].isdigit() else "confirmed"
    return None  # Hz bands, Q, anything else: encoding unknown


def check(data: bytes, firmware: str = "4.0") -> list[Finding]:
    out: list[Finding] = []
    try:
        p = Patch.decode(data)
    except Exception as e:  # noqa: BLE001 - any decode failure is the finding
        return [Finding("error", "file", f"doesn't decode: {e}")]

    # Patch-level checks.
    version = data[VERSION_OFF]
    verified = version in VERIFIED_VERSIONS
    if version == 0x43:
        out.append(Finding("warning", "file", "format 0x43: model numbers in these files disagree with the "
                                              "catalog even on active blocks; may be another unit or firmware"))
    elif version not in KNOWN_VERSIONS:
        out.append(Finding("warning", "file", f"format {version:#04x} has not been seen before"))
    elif not verified:
        out.append(Finding("info", "file", f"format {version:#04x}: mappings were worked out mostly on 0x26 files"))
    if len(p.name) > NAME_MAX:
        out.append(Finding("error", "name", f"{p.name!r} is longer than {NAME_MAX} characters"))
    if not p.name.strip():
        out.append(Finding("warning", "name", "patch name is empty"))
    if sorted(p.chain) != list(range(9)):
        out.append(Finding("error", "chain", f"order {p.chain} is not each of the 9 slots exactly once"))
    tempo = data[0x1B8]
    if not TEMPO_RANGE[0] <= tempo <= TEMPO_RANGE[1]:
        out.append(Finding("warning", "tempo", f"{tempo} BPM looks wrong"))

    # Slot checks. Identify against 4.1 (a superset; 4.1 only appended models)
    # so 4.1-only models can be reported by name on a 4.0 device.
    full = load_catalog("4.1")
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    for i, s in enumerate(p.slots):
        slot = SLOT_NAMES[i]
        m = identify(slot, s, full, ids, version)
        used = s.knobs(len(m.model["params"]) if m.model else None)
        if m.user_ir_slot is not None:
            if m.user_ir_slot >= USER_IR_SLOTS:
                out.append(Finding("error", slot, f"User IR {m.user_ir_slot + 1} doesn't exist (1-{USER_IR_SLOTS})"))
            if not p.user_ir:
                out.append(Finding("warning", slot, "uses a User IR but the file has no IR name section"))
            else:
                out.append(Finding("info", slot, f"needs IR '{p.user_ir[1]}' loaded in User IR {m.user_ir_slot + 1}"))
            continue
        if m.model is None:
            level = "warning" if s.on else "info"
            out.append(Finding(level, slot, f"model #{s.model} isn't mapped yet; can't check it"))
            continue
        name = m.model["name"]
        if m.model.get("added_in", "4.0") > firmware:
            out.append(Finding("error", slot, f"{name} needs firmware {m.model['added_in']}; device runs {firmware}"))
        if m.confidence in ("likely", "tentative"):
            out.append(Finding("info", slot, f"#{s.model} read as {name} ({m.confidence} mapping)"))
        if slot == "CAB":
            continue  # cab knob order not mapped yet
        if not m.knobs_fit:
            out.append(Finding("warning" if s.on else "info", slot, f"{name} has {len(m.model['params'])} knobs, slot stores {len(used)} "
                                                f"(older firmware{' or' if s.on else ','} wrong mapping"
                                                f"{'' if s.on else ', or values left by an earlier model'})"))
            continue
        for q, v in zip(m.model["params"], used):
            rng = stored_range(q["range"])
            if rng is None:
                continue
            lo, hi, conf = rng
            if not lo <= v <= hi:
                level = "error" if conf == "confirmed" and verified else "warning"
                out.append(Finding(level, slot, f"{name} {q['name']} = {v}, allowed {lo}-{hi} "
                                                f"(range {q['range']}, {conf} encoding)"))
    out += check_controls(p, full, ids, version)
    return out


def check_controls(p: Patch, catalog: dict, ids: dict, version: int) -> list[Finding]:
    """CTRL targets, expression targets and volume-pedal range (likely layout, see prst.py)."""
    out: list[Finding] = []
    if any(v not in (0, 1) for v in p.ctrl_targets):
        out.append(Finding("warning", "CTRL", f"target flags {p.ctrl_targets} aren't all 0/1"))
    lo, hi, curve = p.vol_range
    if lo > 100 or hi > 100 or curve > 2:
        out.append(Finding("warning", "VOL", f"volume pedal range {lo}-{hi} curve {curve} looks wrong"))
    for i, t in enumerate(p.exp):
        if not t.module:
            continue
        where = f"EXP{1 + i // 4}"
        if t.module > 9:
            out.append(Finding("warning", where, f"target {1 + i % 4} points at module {t.module}"))
            continue
        s = p.slots[t.slot]
        if t.model != s.model:
            out.append(Finding("warning", where, f"target {1 + i % 4} was set for model #{t.model}, but "
                                                 f"{SLOT_NAMES[t.slot]} holds #{s.model}: the pedal may move "
                                                 f"the wrong knob"))
            continue
        m = identify(SLOT_NAMES[t.slot], s, catalog, ids, version).model
        if m and t.param >= len(m["params"]):
            out.append(Finding("warning", where, f"target {1 + i % 4}: {m['name']} has no parameter {t.param}"))
        if t.min > 100 or t.max > 100 or t.curve > 2:
            out.append(Finding("warning", where, f"target {1 + i % 4}: range {t.min}-{t.max} curve {t.curve} "
                                                 f"looks wrong"))
    return out


def main(args: list[str]) -> int:
    firmware = "4.0"
    if "--firmware" in args:
        i = args.index("--firmware")
        firmware, args = args[i + 1], args[:i] + args[i + 2:]
    failed = False
    for path in args:
        findings = check(Path(path).read_bytes(), firmware)
        errors = [f for f in findings if f.level == "error"]
        warnings = [f for f in findings if f.level == "warning"]
        status = "FAIL" if errors else ("warn" if warnings else "ok  ")
        print(f"{status} {Path(path).name}")
        for f in findings:
            if f.level != "info" or "-v" in sys.argv:
                print(f"     {f}")
        failed |= bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main([a for a in sys.argv[1:] if a != "-v"]))
