"""Regression tests for the Ampero tools. Run: python tests/test_ampero.py (or pytest)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ampero"))
from check import check  # noqa: E402
from prst import SLOT_NAMES, Patch, identify, load_catalog  # noqa: E402
from write import write  # noqa: E402

SAMPLES = sorted((ROOT / "ampero" / "samples").glob("*.prst"))
RECIPES = sorted((ROOT / "recipe" / "examples").glob("*.json"))


def test_samples_round_trip():
    for f in SAMPLES:
        data = f.read_bytes()
        assert Patch.decode(data).encode() == data, f.name


def test_samples_check_without_errors():
    for f in SAMPLES:
        errors = [x for x in check(f.read_bytes()) if x.level == "error"]
        assert not errors, (f.name, errors)


def test_recipes_write_clean_patches():
    catalog = load_catalog("4.0")
    for f in RECIPES:
        recipe = json.loads(f.read_text(encoding="utf-8"))
        res = write(recipe)
        assert not [x for x in res.findings if x.level != "info"], (f.name, res.findings)
        p = Patch.decode(res.data)
        assert p.encode() == res.data
        assert sorted(p.chain) == list(range(9))
        # Every block the writer reports is in the file, and reads back as the same model.
        for c in res.choices:
            m = identify(SLOT_NAMES[c.slot], p.slots[c.slot], catalog, version=res.data[0x0C])
            assert m.model and m.model["name"] == c.model["name"], (f.name, c.block["id"])


def test_delay_division_becomes_ms():
    recipe = json.loads((ROOT / "recipe/examples/tele-worship-ambient-clean.json").read_text(encoding="utf-8"))
    res = write(recipe)
    dly = next(c for c in res.choices if c.block["id"] == "delay")
    time_i = [q["name"] for q in dly.model["params"]].index("Time")
    assert Patch.decode(res.data).slots[dly.slot].params[time_i] == 375  # 1/8. at 120 BPM


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
