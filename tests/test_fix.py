"""Tests for quick fixes (recipe/fix.py). Run: python tests/test_fix.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "ampero"))
from check import check  # noqa: E402
from fix import fix_patch, fix_recipe, parse  # noqa: E402
from prst import Patch  # noqa: E402
from validate import SCHEMA, schema_errors, tone_checks  # noqa: E402
from write import write  # noqa: E402

U2 = json.loads((ROOT / "recipe/examples/strat-u2-chime.json").read_text(encoding="utf-8"))
SAMPLES = ROOT / "ampero" / "samples"


def ids(text):
    return [f.id for f in parse(text)[0]]


def test_parse():
    assert ids("too harsh") == ["harsh"]
    assert ids("it's muddy and too much gain") == ["muddy", "gain_down"]
    assert ids("not enough reverb") == ["reverb_up"]
    assert ids("too much reverb") == ["reverb_down"]
    assert ids("need more mids, I get lost in the mix") == ["scooped"]
    assert ids("more gain but also too much gain") == []  # contradictory: cancel
    assert parse("a bit boomy")[1] == 0.5 and parse("way too boomy")[1] == 1.5 and parse("boomy")[1] == 1.0


def test_recipe_versions_and_stays_valid():
    v2, changes, _ = fix_recipe(U2, "harsh")
    v3, _, _ = fix_recipe(v2, "too much reverb")
    assert v3["name"].endswith(" v3") and [h["version"] for h in v3["history"]] == [2, 3]
    assert not schema_errors(v3, SCHEMA) and not tone_checks(v3)[0]
    amp = next(b for b in v2["chain"] if b["type"] == "amp")["settings"]
    assert amp["treble"] < next(b for b in U2["chain"] if b["type"] == "amp")["settings"]["treble"]
    assert U2["name"] == "Strat U2 Chime" and "history" not in U2  # original untouched
    assert any(b["id"] == "fix-eq" for b in v2["chain"])


def test_fixed_recipe_still_writes():
    v2, _, _ = fix_recipe(U2, "very muddy and noisy")
    res = write(v2)
    assert not [f for f in res.findings if f.level == "error"]


def test_patch_fix_moves_knobs():
    data = write(U2).data
    new, changes, by_hand, _ = fix_patch(data, "boomy")
    assert any("Bass" in c for c in changes) and any("EQ" in c for c in changes)
    assert any("cab" in h for h in by_hand)
    assert Patch.decode(new).name.endswith(" v2")
    assert not [f for f in check(new) if f.level == "error"]
    again, _, _, _ = fix_patch(new, "boomy")
    assert Patch.decode(again).name.endswith(" v3")


def test_patch_tone_cut_is_inverted():
    # Voxy 30HW Norm (Vox AC30 sample): treble is the inverted Tone Cut knob.
    p = Patch.decode(write(U2).data)
    p.slots[2].model, p.slots[2].params = 3, [20, 52, 80, 1] + [None] * 11  # Volume, Tone Cut, Master, Bright
    new, changes, _, _ = fix_patch(p.encode(), "too dark")
    assert Patch.decode(new).slots[2].params[1] < 52, changes  # brighter = less tone cut


def test_patch_other_eq_model_goes_by_hand():
    data = (SAMPLES / "CLA-CLEAN-01.prst").read_bytes()
    p = Patch.decode(data)
    p.slots[5].on = True  # Guitar EQ 1, switched on
    new, changes, by_hand, _ = fix_patch(p.encode(), "harsh")
    assert any("Guitar EQ 1" in h for h in by_hand)


def test_everyday_bright_and_dark_words():
    """What players actually type: 'a bit dark', 'darker', 'brighter', 'a bit bright'."""
    from fix import parse
    cases = {"a bit dark": "dark", "too dark": "dark", "brighter": "dark", "not bright enough": "dark",
             "more sparkle": "dark", "darker": "harsh", "a bit darker": "harsh", "a bit bright": "harsh",
             "warmer": "warm", "not dark enough": "harsh", "less treble": "harsh"}
    for text, want in cases.items():
        assert [f.id for f in parse(text)[0]] == [want], text
    assert parse("a bit dark")[1] == 0.5


def test_warm_clinky_and_other_practical_words():
    from fix import FIXES, GROUPS, parse
    cases = {"make it warm": "warm", "warmer": "warm", "not warm enough": "warm", "sounds cold and digital": "warm",
             "too warm": "dark", "too clinky": "clinky", "klinky": "clinky", "chain chain on the high strings": "clinky",
             "it hurts my ears": "clinky", "high strings are too sharp": "clinky", "more sustain": "sustain_up",
             "notes die too fast": "sustain_up", "loose palm mutes": "tight", "more punch": "punch",
             "too much chorus": "mod_down", "seasick": "mod_down", "more chorus": "mod_up", "wider": "mod_up",
             "dreamy": "reverb_up", "too much echo": "delay_down", "more echo": "delay_up", "cleaner": "gain_down",
             "a bit patla": "thin", "thicker": "thin"}
    for text, want in cases.items():
        assert [f.id for f in parse(text)[0]] == [want], (text, [f.id for f in parse(text)[0]])
    assert not parse("more chorus and too much chorus")[0]          # opposites cancel
    # every fix has a chip: an example the fix itself understands, in a known group
    for f in FIXES:
        assert f.group in GROUPS and f.id in [x.id for x in parse(f.example)[0]], (f.id, f.example)


def test_warm_moves_the_recipe_the_right_way():
    import json
    from fix import fix_recipe
    r = json.loads((ROOT / "recipe/library/rock/strat-rhythm-overdrive.json").read_text(encoding="utf-8"))
    new, changes, _ = fix_recipe(r, "too clinky")
    amp = next(b for b in new["chain"] if b["type"] == "amp")["settings"]
    assert amp["treble"] < 52 and amp["presence"] < 42
    bands = {b["freq_hz"]: b["gain_db"] for b in next(b for b in new["chain"] if b["type"] == "graphic-eq")["settings"]["bands"]}
    assert bands[2500] == -2.5 and bands[5000] == -3.0 and bands[3200] == -2
    new, _, _ = fix_recipe(r, "make it warm")
    assert next(b for b in new["chain"] if b["type"] == "amp")["settings"]["bass"] > 42


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
