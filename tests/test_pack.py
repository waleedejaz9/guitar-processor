"""Tests for patch packs (recipe/pack.py). Run: python tests/test_pack.py"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "ampero"))
from pack import build, pack_errors, save  # noqa: E402
from prst import Patch  # noqa: E402
from validate import SCHEMA, schema_errors, tone_checks  # noqa: E402

PACK = json.loads((ROOT / "packs/tele-worship.json").read_text(encoding="utf-8"))


def test_library_recipes_valid():
    for f in sorted((ROOT / "recipe/library").rglob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        assert not schema_errors(r, SCHEMA), f.name
        assert not tone_checks(r)[0], f.name


def test_pack_builds_in_bank_order():
    patches, warnings = build(PACK)
    assert [p.name for p in patches] == [e["name"] for e in PACK["patches"]]
    assert [p.place for p in patches[:4]] == ["bank 1, footswitch 1", "bank 1, footswitch 2",
                                              "bank 1, footswitch 3", "bank 2, footswitch 1"]
    for p in patches:
        assert not [f for f in p.result.findings if f.level == "error"], p.name
        patch = Patch.decode(p.result.data)
        assert patch.name == p.name
        assert p.recipe["guitar"]["profile"] == "squier-tele-affinity"
        assert p.recipe["tempo"]["bpm"] == PACK["bpm"]
    assert any("patch volume" in w for w in warnings)


def test_pack_bpm_override_and_fixes():
    pack = copy.deepcopy(PACK)
    pack["patches"] = pack["patches"][:2]
    pack["patches"][0]["fixes"] = ["a bit harsh"]
    patches, _ = build(pack, bpm=90)
    assert all(p.recipe["tempo"]["bpm"] == 90 for p in patches)
    assert patches[0].recipe["history"][0]["request"] == "a bit harsh"
    assert any(n.startswith("fix 'a bit harsh'") for n in patches[0].notes)


def test_pack_errors():
    assert pack_errors({"name": "x", "guitar": "nope", "patches": []})
    bad = copy.deepcopy(PACK)
    bad["patches"][0]["request"] = "also a request"
    assert any("exactly one" in e for e in pack_errors(bad))
    bad = copy.deepcopy(PACK)
    bad["start_bank"] = 33  # 6 patches need 2 banks
    assert any("run past" in e for e in pack_errors(bad))


def test_duplicate_names_warned():
    pack = copy.deepcopy(PACK)
    pack["patches"] = pack["patches"][:2]
    pack["patches"][1]["name"] = "WP Rhythm and more"  # 16 chars: 'WP Rhythm and mo'
    pack["patches"][0]["name"] = "WP Rhythm and mo"
    _, warnings = build(pack)
    assert any("both called" in w for w in warnings)


def test_save_writes_files():
    pack = copy.deepcopy(PACK)
    pack["patches"] = pack["patches"][:1]
    patches, warnings = build(pack)
    with tempfile.TemporaryDirectory() as d:
        out = save(pack, patches, warnings, Path(d))
        names = sorted(f.name for f in out.iterdir())
        assert names == ["01-wp-rhythm.json", "01-wp-rhythm.prst", "pack.txt"]
        r = json.loads((out / "01-wp-rhythm.json").read_text(encoding="utf-8"))
        assert not schema_errors(r, SCHEMA)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
