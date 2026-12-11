"""Re-time an existing Ampero patch for a song: set its tempo and move its delays with it.

Usage:
  python ampero/retempo.py patch.prst --bpm 72 [--bpm 128 ...] [-o out.prst]

For each BPM it writes a copy (patch-72bpm.prst, ...). With more than one BPM the
patch names get a suffix ("Worship Amb @72") so they are told apart on the device.

Each delay time is read as a note value at the patch's current tempo (within 4%)
and recalculated at the new one. A delay whose time matches no note value is left
alone and reported. A delay with Sync on already follows the patch tempo: only the
tempo byte changes for it. Times past the model's range are clamped and reported.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "recipe"))
from check import check  # noqa: E402
from prst import IDS, NAME_MAX, SLOT_NAMES, Patch, identify, load_catalog  # noqa: E402
from tempo import check_bpm, delay_ms, nearest_division  # noqa: E402

TEMPO_OFF = 0x1B8
SYNC_FOR = {"Time": ("Sync", "Time Sync"), "Time A": ("A Sync",), "Time B": ("B Sync",)}


def retempo_patch(data: bytes, bpm: float, name: str | None = None,
                  firmware: str = "4.1") -> tuple[bytes, list[str]]:
    """New patch bytes at this tempo, plus what changed."""
    check_bpm(bpm)
    p = Patch.decode(data)
    old = data[TEMPO_OFF]
    changes = [f"tempo {old} -> {bpm:g} BPM"]
    catalog = load_catalog(firmware)
    ids = json.loads(IDS.read_text(encoding="utf-8"))
    for i, s in enumerate(p.slots):
        m = identify(SLOT_NAMES[i], s, catalog, ids, data[0x0C])
        if m.model is None:
            continue
        params = m.model["params"]
        names = [q["name"] for q in params]
        values = s.knobs(len(names))
        for t_name, syncs in SYNC_FOR.items():
            if t_name not in names:
                continue
            k = names.index(t_name)
            rng = re.findall(r"\d+", params[k]["range"] or "")
            if len(rng) < 2 or "ms" not in (params[k]["range"] or ""):
                continue
            lo, hi = int(rng[0]), int(rng[1])
            where = f"{SLOT_NAMES[i]} {m.model['name']} {t_name}"
            sync = next((values[names.index(n)] for n in syncs if n in names), 0)
            if sync:
                changes.append(f"{where}: Sync on, follows the patch tempo")
                continue
            ms = values[k]
            div = nearest_division(ms, old)
            if not div:
                changes.append(f"{where}: {ms} ms is no note value at {old} BPM; left as is")
                continue
            new = round(delay_ms(div, bpm))
            note = ""
            if not lo <= new <= hi:
                note = f" (clamped from {new} ms to the model's {lo}-{hi} ms)"
                new = max(lo, min(hi, new))
            s.params[k] = new
            state = "" if s.on else " [block off]"
            changes.append(f"{where}: {div} {ms} -> {new} ms{note}{state}")
    if name:
        p.name = name[:NAME_MAX]
    out = bytearray(p.encode())
    out[TEMPO_OFF] = round(bpm)
    return bytes(out), changes


def suffixed(name: str, bpm: float) -> str:
    tag = f" @{bpm:g}"
    return name[:NAME_MAX - len(tag)].rstrip() + tag


def main(args: list[str]) -> int:
    bpms, rest, out = [], [], None
    it = iter(args)
    for a in it:
        if a == "--bpm":
            bpms.append(float(next(it)))
        elif a == "-o":
            out = next(it)
        else:
            rest.append(a)
    if len(rest) != 1 or not bpms or (out and len(bpms) > 1):
        print(__doc__)
        return 2
    src = Path(rest[0])
    data = src.read_bytes()
    name = Patch.decode(data).name
    failed = False
    for bpm in bpms:
        try:
            new, changes = retempo_patch(data, bpm, suffixed(name, bpm) if len(bpms) > 1 else None)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        dest = Path(out) if out else src.with_name(f"{src.stem}-{bpm:g}bpm.prst")
        dest.write_bytes(new)
        problems = [f for f in check(new) if f.level == "error"]
        failed |= bool(problems)
        print(f"wrote {dest} ({Patch.decode(new).name})")
        for c in changes:
            print(f"  {c}")
        for f in problems:
            print(f"  {f}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
