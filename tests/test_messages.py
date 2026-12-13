"""Edge-case messages a player sees: plain words, never Python's own. Run: python tests/test_messages.py"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT / "ampero"))
import make_api  # noqa: E402
import patch_api as api  # noqa: E402

TONE = {"saved": "library/rock/linkin-park-rhythm"}
NOTHIN = (ROOT / "ampero" / "samples" / "CLA-CLEAN-NOTHIN.prst").read_bytes()


def error(fn, *args) -> str:
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError("expected an error")


def test_tempo_text_is_explained():
    msg = error(make_api.make, {"device": "ampero", "guitar": "strat-mex-pickups", "tone": TONE, "bpm": "abc"})
    assert "tempo" in msg and "could not convert" not in msg, msg
    msg = error(api.apply, NOTHIN, {"bpm": "fast"})
    assert "tempo" in msg and "could not convert" not in msg, msg


def test_names_outside_the_screen_alphabet_are_explained():
    for dev, limit in (("ampero", 16), ("zoom-g1-on", 10), ("podgo", 16)):
        msg = error(make_api.make, {"device": dev, "guitar": "strat-mex-pickups", "tone": TONE, "name": "Café 🎸"})
        assert f"1-{limit}" in msg and "accents" in msg, msg
    assert "accents" in error(api.apply, NOTHIN, {"name": "गिटार"})


def test_broken_prst_files_are_explained():
    assert "empty" in error(api.describe, b"")
    assert "cut short" in error(api.describe, NOTHIN[:100])
    msg = error(api.describe, b"hello, this is a text file" * 10)
    assert "isn't an Ampero patch" in msg or "cut short" in msg, msg


def test_unknown_quick_fix_lists_the_words():
    msg = error(api.apply, NOTHIN, {"fix": "zzz qqq"})
    assert "too dark" in msg and "--list" not in msg, msg


def test_pedal_range_is_not_written_as_a_change():
    d = api.describe(NOTHIN)
    blk = next(b for b in d["blocks"] if any(k.get("pedal") for k in b["knobs"]) and b["slot"] != "CAB")
    k = next(k for k in blk["knobs"] if k.get("pedal"))
    _, changes, _ = api.apply(NOTHIN, {"controls": {"exp": [{"pedal": 1, "slot": blk["slot"], "knob": k["index"],
                                                              "min": 90, "max": 10}]}})
    line = next(c for c in changes if c.startswith("EXP 1"))
    assert "heel 90, toe 10, reversed" in line and "->" not in line, line


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            n += 1
            print("ok  ", name)
    print(n, "passed")
