"""Tests for song-tempo handling (recipe/tempo.py, ampero/retempo.py). Run: python tests/test_tempo.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "ampero"))
from prst import Patch  # noqa: E402
from retempo import retempo_patch, suffixed  # noqa: E402
from tempo import nearest_division, retempo, tap  # noqa: E402
from write import write  # noqa: E402

TELE = json.loads((ROOT / "recipe/examples/tele-worship-ambient-clean.json").read_text(encoding="utf-8"))
SAMPLES = ROOT / "ampero" / "samples"


def test_nearest_division():
    assert nearest_division(375, 120) == "1/8."
    assert nearest_division(500, 120) == "1/4"
    assert nearest_division(333, 120) == "1/4t"
    assert nearest_division(167, 120) == "1/8t"
    assert nearest_division(610, 120) is None  # between note values


def test_recipe_retempo_keeps_divisions_and_converts_ms():
    r = json.loads(json.dumps(TELE))
    dly = next(b for b in r["chain"] if b["id"] == "delay")
    dly["settings"].pop("division")
    dly["settings"]["time_ms"] = 380  # ~1/8. at 120
    new, changes = retempo(r, 72)
    st = next(b for b in new["chain"] if b["id"] == "delay")["settings"]
    assert st["division"] == "1/8." and "time_ms" not in st
    assert new["tempo"] == {"bpm": 72, "source": "song"}
    assert r["tempo"]["bpm"] == 120  # original untouched


def test_bpm_out_of_range():
    for bad in (30, 300):
        try:
            retempo(TELE, bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_written_patch_follows_bpm():
    res = write(retempo(TELE, 72)[0])
    p = Patch.decode(res.data)
    assert res.data[0x1B8] == 72
    assert 625 in p.slots[7].params  # 1/8. at 72 BPM


def test_retempo_patch():
    data = write(TELE).data  # delay 375 ms at 120
    new, changes = retempo_patch(data, 90, suffixed("Tele Worship Amb", 90))
    p = Patch.decode(new)
    assert new[0x1B8] == 90 and 500 in p.slots[7].params  # 1/8. at 90
    assert p.name == "Tele Worship @90"
    assert len(new) == len(data)


def test_synced_delay_left_alone():
    data = (SAMPLES / "CLA-CLEAN-NOTHIN.prst").read_bytes()
    new, changes = retempo_patch(data, 90)
    assert any("Sync on" in c for c in changes)
    assert Patch.decode(new).slots[7].params == Patch.decode(data).slots[7].params


def test_tap():
    taps = iter([0, 0.5, 1.0, 1.5, 2.6, 2.5 + 0.5])  # one late tap is ignored as an outlier
    keys = iter([""] * 6 + ["q"])
    assert tap(read=lambda: next(keys), clock=lambda: next(taps), beats=6) == 120.0


if __name__ == "__main__":
    import builtins
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            real = builtins.print
            builtins.print = lambda *a, **k: None
            try:
                fn()
            finally:
                builtins.print = real
            print("ok", name)
