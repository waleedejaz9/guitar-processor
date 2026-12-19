"""Patch names say what the patch does, and fit the unit's screen readably."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "recipe"))
from validate import name_checks  # noqa: E402
from zoom import write as W  # noqa: E402

RECIPES = sorted((ROOT / "recipe/library").rglob("*.json"))


def test_library_names_match_their_chains():
    bad = {}
    for p in RECIPES:
        r = json.loads(p.read_text(encoding="utf-8"))
        if "chain" in r and (w := name_checks(r)):
            bad[p.name] = w
    assert not bad, bad


def test_name_check_catches_a_song_section_called_chorus():
    r = {"name": "Song Chorus Rhythm", "chain": [{"id": "amp", "type": "amp", "match": {"gain": 2}},
                                                 {"id": "push", "type": "overdrive"}]}
    assert any("'chorus'" in w for w in name_checks(r))
    r["chain"].append({"id": "ch", "type": "chorus"})
    assert not name_checks(r)
    # a driven amp keeps the promise of 'Overdrive' on its own
    assert not name_checks({"name": "Strat Overdrive", "chain": [{"id": "a", "type": "amp", "match": {"gain": 2}}]})
    assert name_checks({"name": "Strat Overdrive", "chain": [{"id": "a", "type": "amp", "match": {"gain": 0}}]})


def test_short_names_are_readable():
    assert W.fit_name("Gospel Jazz Clean", 16) == "Gospel Jazz Cln"      # not 'Gospel Jazz Clea'
    assert W.fit_name("Sadda Haq Solo (Strat Jr)", 16) == "Sadda Haq Solo"
    assert W.fit_name("Warm Ambient Clean Delay", 16) == "Warm Amb Cln Dly"
    assert W.patch_name({"name": "Sun Raha Hai Crunch Rhythm", "short_name": "SunRaCrnch"}) == "SunRaCrnch"
    # a short_name too long for the Zoom falls back to the fitted name
    assert len(W.patch_name({"name": "Beautiful Things", "short_name": "Beautiful Crunch"})) <= 10
    for p in RECIPES:
        r = json.loads(p.read_text(encoding="utf-8"))
        if "name" in r:
            for limit in (10, 16):
                n = W.patch_name(r, limit)
                assert 0 < len(n) <= limit and n == n.strip(), (p.name, n)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
