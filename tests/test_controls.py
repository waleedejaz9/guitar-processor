"""Tests for footswitch/pedal assignments (#12). Run: python tests/test_controls.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ampero"))
sys.path.insert(0, str(ROOT / "recipe"))
from prst import SLOT_NAMES, Patch  # noqa: E402
from validate import SCHEMA, schema_errors  # noqa: E402
from write import write  # noqa: E402

SAMPLES = ROOT / "ampero" / "samples"
TELE = json.loads((ROOT / "recipe/examples/tele-worship-ambient-clean.json").read_text(encoding="utf-8"))
U2 = json.loads((ROOT / "recipe/examples/strat-u2-chime.json").read_text(encoding="utf-8"))


def slot(name):
    return SLOT_NAMES.index(name)


def test_decode_real_patch():
    p = Patch.decode((SAMPLES / "GnR Sweet Child of Mine.prst").read_bytes())
    assert [SLOT_NAMES[i] for i, v in enumerate(p.ctrl_targets) if v] == ["DLY"]
    t = p.exp[0]
    assert (t.slot, t.model, t.param, t.min, t.max, t.curve) == (slot("FX1"), 38, 0, 0, 100, 0)  # Cry Wah Range
    assert not any(x.module for x in p.exp[1:])


def test_tele_controls_written():
    res = write(TELE)
    p = Patch.decode(res.data)
    assert [SLOT_NAMES[i] for i, v in enumerate(p.ctrl_targets) if v] == ["FX2"]
    t = p.exp[0]
    assert t.slot == slot("RVB") and (t.min, t.max, t.curve) == (25, 60, 0)
    assert t.model == p.slots[slot("RVB")].model
    assert not any(x.module for x in p.exp[1:])
    assert p.vol_range == (0, 100, 0)
    assert not [f for f in res.findings if f.level != "info"]


def test_template_controls_cleared():
    p = Patch.decode(write(U2).data)  # U2 recipe has no controls; the template had CTRL -> FX3
    assert not any(p.ctrl_targets) and not any(x.module for x in p.exp)


def wah_recipe(**ctl):
    r = json.loads(json.dumps(U2))
    r["chain"].insert(0, {"id": "wah", "type": "wah", "settings": {"position": 50}})
    r["controls"] = [{"id": "wah-pedal", "input": "pedal", "curve": "log",
                      "actions": [{"block": "wah", "setting": "position", "from": 0, "to": 100}]}] + ctl.get("more", [])
    assert not schema_errors(r, SCHEMA)
    return r


def test_wah_on_pedal():
    res = write(wah_recipe())
    p = Patch.decode(res.data)
    wah = next(c for c in res.choices if c.block["id"] == "wah")
    t = p.exp[0]
    assert t.slot == wah.slot and t.curve == 2
    assert wah.model["params"][t.param]["name"] == "Range"


def test_limits_go_to_by_hand():
    more = [{"id": "sw1", "input": "switch", "actions": [{"block": "delay", "toggle": True}]},
            {"id": "sw2", "input": "switch", "actions": [{"block": "reverb", "toggle": True}]},
            {"id": "sw3", "input": "switch", "actions": [{"block": "amp", "setting": "gain", "from": 40, "to": 70}]}]
    r = wah_recipe(more=more)
    r["controls"][1:] = more[:1] + [more[1]]
    res = write(r)
    p = Patch.decode(res.data)
    assert [SLOT_NAMES[i] for i, v in enumerate(p.ctrl_targets) if v] == ["DLY"]
    assert any("one CTRL footswitch" in n for n in res.not_written)
    r["controls"] = [more[2]]
    res = write(r)
    assert any("can only switch modules" in n for n in res.not_written)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
