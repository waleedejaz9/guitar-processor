"""Tests for IR suggestions (ir/suggest.py, #18). Run: python tests/test_ir_suggest.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))
from ir import suggest as S  # noqa: E402
from server import handle_api  # noqa: E402

PACKS = [
    {"id": "brit-free", "name": "Brit Free", "maker": "A", "url": "https://a.example", "price": "free",
     "license": "free", "cabs": [{"cab": "Marshall 1960A 4x12", "speakers": "Celestion G12M Greenback",
                                  "size": "4x12", "family": "marshall-plexi", "group": "cab-british"}]},
    {"id": "brit-paid", "name": "Brit Paid", "maker": "B", "url": "https://b.example", "price": "$20",
     "license": "paid", "cabs": [{"cab": "Marshall 1960AV 4x12", "speakers": "Celestion Vintage 30",
                                  "size": "4x12", "family": "marshall-jcm800", "group": "cab-british"}]},
    {"id": "recto", "name": "Recto", "maker": "C", "url": "https://c.example", "price": "$15",
     "license": "paid", "cabs": [{"cab": "Mesa/Boogie Rectifier 4x12", "speakers": "Celestion Vintage 30",
                                  "size": "4x12", "family": "mesa-rectifier", "group": "cab-high-gain"}]},
    {"id": "twin", "name": "Twin", "maker": "D", "url": "https://d.example", "price": "free",
     "license": "free", "cabs": [{"cab": "Fender Twin Reverb 2x12", "size": "2x12",
                                  "family": "fender-blackface", "group": "cab-american"}]},
    {"id": "acoustic", "name": "Bodies", "maker": "E", "url": "https://e.example", "price": "free",
     "license": "free", "cabs": [{"cab": "Dreadnought body", "group": "acoustic-body", "family": "dreadnought"}]},
]


def recipe(*blocks: dict) -> dict:
    return {"name": "t", "chain": list(blocks)}


def test_exact_family_beats_related():
    r = S.suggest({"family": "marshall-plexi", "group": "cab-british", "size": "4x12"}, PACKS)
    assert [i["id"] for i in r["free"]] == ["brit-free"]
    assert [i["id"] for i in r["paid"]] == ["brit-paid"]          # a related Marshall, not the Mesa
    assert "same family" in r["free"][0]["why"] and "same maker" in r["paid"][0]["why"]


def test_gear_and_speaker():
    want = S.want_from_model({"name": "UK Green 4x12", "based_on": "Marshall 4x12\" cabinet with Celestion Greenback speakers",
                              "tags": {"type": "cab", "family": "marshall-plexi", "group": "cab-british",
                                       "size": "4x12", "speaker": "Celestion Greenback"}})
    i = S.suggest(want, PACKS)["free"][0]
    assert i["id"] == "brit-free" and "Celestion Greenback speakers" in i["why"]
    assert S._gear_hit("Mesa/Boogie Rectifier 4x12", PACKS[2]["cabs"][0])
    assert not S._gear_hit("Mesa/Boogie Rectifier 4x12", PACKS[1]["cabs"][0])


def test_no_wrong_kind():
    r = S.suggest({"group": "cab-class-a", "size": "2x12"}, PACKS)
    assert not r["free"] and not r["paid"]                          # a size alone isn't enough
    r = S.suggest({"group": "acoustic-body"}, PACKS)
    assert [i["id"] for i in r["free"]] == ["acoustic"] and not r["paid"]
    r = S.suggest({"group": "cab-american"}, PACKS)
    assert "acoustic" not in [i["id"] for i in r["free"]]


def test_want_from_recipe():
    amp = {"id": "amp", "type": "amp", "match": {"family": "marshall-plexi", "group": "crunch-british"}}
    cab = {"id": "cab", "type": "cab", "match": {"group": "cab-british", "size": "4x12"}}
    assert S.want_from_recipe(recipe(amp, cab)) == {"group": "cab-british", "size": "4x12", "family": "marshall-plexi"}
    # A Fender amp into a British cab: the amp's family isn't the cab's.
    fender = {"id": "amp", "type": "amp", "match": {"family": "fender-blackface", "group": "clean-american"}}
    assert "family" not in S.want_from_recipe(recipe(fender, cab))
    # No cab block: the amp's group says what cab.
    assert S.want_from_recipe(recipe(fender)) == {"family": "fender-blackface", "group": "cab-american"}
    ir = {"id": "cab", "type": "user-ir", "settings": {"ir": {"name": "My Cab"}}}
    assert S.want_from_recipe(recipe(ir))["chosen"] == "My Cab"
    assert S.want_from_recipe(recipe({"id": "d", "type": "delay"})) is None
    assert S.suggest(None, PACKS) == {"want": {}, "words": "", "free": [], "paid": []}


def test_free_first_and_limit():
    packs = PACKS + [dict(PACKS[0], id="brit-free-2", name="Another", license="free-to-share")]
    r = S.suggest({"family": "marshall-plexi", "group": "cab-british", "size": "4x12"}, packs, limit=1)
    assert len(r["free"]) == 1 and r["free"][0]["id"] == "brit-free-2"   # equal fit: shareable first
    assert r["free"][0]["license_words"] == S.LICENSE_WORDS["free-to-share"]


def test_validate():
    S.validate(PACKS)
    for bad in (dict(PACKS[0], license="cc"), dict(PACKS[0], url="http://x"), dict(PACKS[0], cabs=[]),
                dict(PACKS[0], files=[{"path": "x.wav"}])):
        try:
            S.validate([bad])
        except ValueError:
            continue
        raise AssertionError(bad)
    try:
        S.validate([PACKS[0], PACKS[0]])
        raise AssertionError("duplicate id")
    except ValueError:
        pass


def test_sources_file():
    packs = S.load()          # the shipped list must validate
    for p in packs:
        assert p["license"] != "free-to-share" or p.get("license_quote"), f"{p['id']}: quote the sharing permission"
        for c in p["cabs"]:
            assert c.get("group"), f"{p['id']}: every cab needs a group"


def test_api():
    status, r = handle_api("/api/ir/cabs", None)
    assert status == 200 and any(c["name"] == "UK Green 4x12" for c in r["cabs"])
    assert not any(c["name"].startswith("User IR") for c in r["cabs"])
    status, r = handle_api("/api/ir/suggest", {"cab": "Rector 4x12"})
    assert status == 200 and r["want"]["family"] == "mesa-rectifier" and "free" in r and "paid" in r
    for bad in ({}, {"cab": "Nope 4x12"}, {"cab": "Rector 4x12", "limit": 0}):
        assert handle_api("/api/ir/suggest", bad)[0] == 400, bad


def test_make_result_has_irs():
    spec = {"tone": {"saved": "examples/jackson-nu-metal-dynamic"}, "guitar": "squier-tele-affinity", "device": "ampero"}
    status, r = handle_api("/api/make", spec)
    assert status == 200, r
    assert r["irs"]["want"]["family"] == "mesa-rectifier" and "User IR" in r["irs"]["how"]
    status, r = handle_api("/api/make", dict(spec, device="zoom-g1x-on"))
    assert status == 200, r
    assert "IR loader" in r["irs"]["how"]


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
