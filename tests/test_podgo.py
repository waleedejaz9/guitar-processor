"""Tests for Line 6 POD Go support (podgo/, #22). Run: python tests/test_podgo.py"""
from __future__ import annotations

import base64
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT / "recipe"))
from podgo import pgp  # noqa: E402
from podgo import write as W  # noqa: E402
from podgo.read import from_podgo, unconvert  # noqa: E402
from server import handle_api  # noqa: E402
import translate as tr  # noqa: E402

RECIPES = sorted((ROOT / "recipe/library").rglob("*.json")) + sorted((ROOT / "recipe/examples").glob("*.json"))
FIX = ROOT / "tests/fixtures/podgo"


def _recipe(name: str) -> dict:
    return json.loads((ROOT / "recipe/examples" / f"{name}.json").read_text(encoding="utf-8"))


def _check_doc(doc: dict) -> None:
    """Every slot is there in order; every parameter is the model's own and inside its range."""
    src = pgp.source_catalog()
    keys = [k for k, _ in pgp.chain(doc)]
    assert keys == [f"block{i}" for i in range(pgp.SLOTS)], keys
    for i, (k, b) in enumerate(pgp.chain(doc)):
        assert b["@position"] == i
        if "@model" not in b:
            assert b == {"@position": i}
            continue
        params = {p["symbolicID"]: p for p in src[b["@model"]]["params"]}
        for pid, v in b.items():
            if pid.startswith("@"):
                continue
            assert pid in params, (k, b["@model"], pid)
            p = params[pid]
            if not isinstance(p["min"], bool) and not isinstance(v, bool):
                assert p["min"] - 1e-6 <= v <= p["max"] + 1e-6, (k, pid, v)
        for pid in params:
            assert pid.startswith("@") or pid in b, (k, "missing", pid)
    tone = doc["data"]["tone"]
    for sec in ("footswitch", "controller"):
        for k in tone[sec]["dsp0"]:
            assert "@model" in tone["dsp0"][k], (sec, k)
    for i in range(4):
        snap = tone[f"snapshot{i}"]
        assert set(snap["blocks"]["dsp0"]) == set(keys)


def test_catalog():
    cat = pgp.catalog()
    assert len(cat) > 400
    assert all(m.get("based_on") for m in cat.values())
    assert cat["HD2_AmpUSDeluxeNrm"]["tags"]["type"] == "amp"
    assert pgp.version_word("2.50") == 0x02500000
    assert pgp.firmware_of(pgp.template()) == "2.50"


def test_every_recipe_writes_a_valid_preset():
    for f in RECIPES:
        recipe = json.loads(f.read_text(encoding="utf-8"))
        res = W.write(recipe)
        doc = pgp.load(res.data)
        _check_doc(doc)
        assert len(doc["data"]["meta"]["name"]) <= pgp.NAME_MAX
        roles = [pgp.role(b["@model"]) for _, b in pgp.chain(doc) if "@model" in b]
        assert roles[:2] == ["volume", "wah"] and roles.count("free") <= pgp.FREE_SLOTS, (f.name, roles)
        assert roles.index("fxloop") < roles.index("amp") < roles.index("cab"), roles
        assert res.report()


def test_stock_layout_and_controls():
    res = W.write(_recipe("tele-worship-ambient-clean"))
    tone = res.doc["data"]["tone"]
    fs, ctl = tone["footswitch"]["dsp0"], tone["controller"]["dsp0"]
    assert fs["block0"]["@fs_index"] == pgp.TOE_SWITCH and ctl["block0"]["Pedal"]["@controller"] == pgp.EXP2
    assert ctl["block1"]["Pedal"]["@controller"] == pgp.EXP1
    used = sorted(f["@fs_index"] for k, f in fs.items() if k not in ("block0", "block1"))
    assert used == list(range(1, len(used) + 1)) and used[-1] <= W.MAX_FS
    assert any(c.startswith("FS1 'Lead lift'") for c in res.controls), res.controls
    # The reverb-wash pedal goes on EXP 1 (no wah in the recipe).
    rev = next(k for k, b in pgp.chain(res.doc) if "Reverb" in pgp.catalog().get(b.get("@model"), {}).get("category", "")
               or pgp.catalog().get(b.get("@model"), {}).get("category") == "reverb")
    assert ctl[rev]["Mix"]["@controller"] == pgp.EXP1
    assert tone["snapshot0"]["@valid"] and not tone["snapshot1"]["@valid"]


def test_values_in_pod_go_units():
    res = W.write(_recipe("strat-u2-chime"))
    blocks = {pgp.catalog()[b["@model"]]["category"]: b for _, b in pgp.chain(res.doc)
              if b.get("@model") in pgp.catalog()}
    delay = blocks["delay"]
    assert abs(delay["Time"] - 0.375) < 1e-6 and delay["TempoSync1"] is False      # 1/8. at 120 BPM, seconds
    assert 0 <= delay["Mix"] <= 1 and abs(delay["Feedback"] - 0.3) < 1e-6
    assert res.doc["data"]["tone"]["global"]["@tempo"] == 120
    gate = res.doc["data"]["tone"]["dsp0"]["input"]
    assert gate["noiseGate"] is True and -96 <= gate["threshold"] <= 0
    assert W.level_db(50) == 0.0 and W.level_db(100) == 6.0 and W.level_db(25) < 0


def test_dropped_when_no_room():
    r = _recipe("strat-u2-chime")
    extra = [{"id": f"fx{i}", "type": "chorus", "importance": "optional", "settings": {"mix": 30}} for i in range(4)]
    r["chain"] += extra
    res = W.write(r)
    assert sum(c["role"] == "free" for c in res.choices) == pgp.FREE_SLOTS
    assert len(res.dropped) >= 3 and all("free blocks" in d for d in res.dropped)


def test_ir_cab():
    r = _recipe("strat-u2-chime")
    for b in r["chain"]:
        if b["type"] == "cab":
            b["settings"]["ir"] = {"name": "York Blue 2x12"}
    res = W.write(r)
    ir = next(b for _, b in pgp.chain(res.doc) if b.get("@model", "").startswith("HD2_ImpulseResponse"))
    assert ir["@type"] == 2 and ir["Index"] == 1
    assert any("York Blue 2x12" in x for x in res.by_hand)


def test_read_back_round_trip():
    for name in ("strat-u2-chime", "jackson-nu-metal-dynamic", "tele-worship-ambient-clean"):
        res = W.write(_recipe(name))
        recipe, origin, notes = from_podgo(res.data)
        assert not tr.check(recipe), tr.check(recipe)
        types = [b["type"] for b in recipe["chain"]]
        assert "amp" in types and "cab" in types and "wah" not in types      # the stock wah stays out
        again = W.write(recipe, prefer=tr.podgo_prefer(origin))
        a = [b.get("@model") for _, b in pgp.chain(res.doc)]
        b = [b.get("@model") for _, b in pgp.chain(again.doc)]
        assert a == b, (name, a, b)
        rep = tr.missing(recipe, origin, W.placed(again), "podgo", again.by_hand)
        assert rep["score"] == 100, rep


def test_unconvert_inverts_convert():
    cat = pgp.catalog()
    for mid, key, pid in (("HD2_AmpUSDeluxeNrm", "gain", "Drive"), ("HD2_DelaySimpleDelayStereo", "mix", "Mix"),
                          ("HD2_DelaySimpleDelayStereo", "level", "Level")):
        p = next(x for x in cat[mid]["params"] if x["symbolicID"] == pid)
        for v in (10, 50, 80):
            assert abs(unconvert(key, W.convert(key, v, p), p) - v) <= 1.0, (mid, key, v)


def test_read_real_presets():
    recipe, origin, notes = from_podgo((FIX / "amp-us-deluxe-nrm.pgp").read_bytes())
    assert not tr.check(recipe)
    assert [b["type"] for b in recipe["chain"]][:2] == ["amp", "cab"]
    assert recipe["chain"][0]["match"]["gear"].startswith("Fender Deluxe")
    assert any(c["input"] == "switch" for c in recipe.get("controls", []))      # the Parametric EQ on FS1
    recipe, origin, notes = from_podgo((FIX / "delay-page-1a.pgp").read_bytes())
    assert not tr.check(recipe)
    assert sum(b["type"] == "delay" for b in recipe["chain"]) == 6
    res = W.write(recipe)                    # six delays: four fit
    assert len(res.dropped) == 2


def test_bad_files():
    for bad in (b"not json", b'{"schema": "Other"}', json.dumps({"schema": "L6Preset", "data": {"tone": {}}}).encode()):
        try:
            from_podgo(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    t = pgp.template()
    t["data"]["tone"]["dsp0"]["block5"]["@enabled"] = False
    for k in ("block0", "block1", "block4", "block6", "block7"):
        t["data"]["tone"]["dsp0"][k]["@enabled"] = False
    t["data"]["tone"]["dsp0"]["input"]["noiseGate"] = False
    t["data"]["tone"]["footswitch"]["dsp0"] = {}             # nothing can switch them on either
    try:
        from_podgo(t)
    except ValueError:
        pass
    else:
        raise AssertionError("an all-off preset has nothing to translate")
    try:
        W.write(_recipe("strat-u2-chime"), device="helix")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown device id")


def test_device_and_name():
    r = _recipe("tele-worship-ambient-clean")
    r["name"] = "A Very Long Preset Name For POD Go"
    res = W.write(r, device="podgo-wireless")
    assert res.doc["data"]["device"] == pgp.DEVICE_IDS["podgo-wireless"]
    assert len(res.doc["data"]["meta"]["name"]) <= pgp.NAME_MAX


def test_server_routes():
    status, made = handle_api("/api/make", {"device": "podgo", "tone": {"saved": "examples/strat-u2-chime"},
                                            "guitar": "squier-tele-affinity"})
    assert status == 200, made
    data = base64.b64decode(made["pgp"])
    _check_doc(pgp.load(data))
    assert made["summary"] and made["podgo"]["firmware"] == "2.50" and "POD Go Edit" in made["irs"]["how"]
    assert "_res" not in made
    for target in ("ampero", "zoom-g1x-on", "podgo"):
        status, t = handle_api("/api/translate", {"source": {"pgp": made["pgp"]}, "device": target})
        assert status == 200, t
        assert t["translated"] and t["source"]["device"] == "podgo" and t["missing"]["rows"]
        assert "_res" not in t
    prst = base64.b64encode((ROOT / "ampero/samples/Bogner.prst").read_bytes()).decode()
    status, t = handle_api("/api/translate", {"source": {"prst": prst}, "device": "podgo"})
    assert status == 200 and t["pgp"], t
    status, t = handle_api("/api/translate", {"source": {"pgp": base64.b64encode(b"junk").decode()}, "device": "ampero"})
    assert status == 400
    status, meta = handle_api("/api/meta", None)
    assert any(d["id"] == "podgo" for d in meta["devices"])


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
