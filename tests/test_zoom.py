"""Tests for the Zoom G1on / G1Xon writer and SysEx encoder (zoom/). Run: python tests/test_zoom.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))
from zoom import sysex as S  # noqa: E402
from zoom import write as W  # noqa: E402
from server import handle_api  # noqa: E402

# 128 bytes a real G1Xon (firmware 1.21) accepted and sent back unchanged (from the zoomfx project's
# tests): ZNR, T Scream, BG DRIVE (OUT COMBO FRONT), GraphicEQ, Room; level 80; name HEAVY.
GOLDEN = [int(x, 16) for x in (
    "40 21 00 00 42 02 00 00 00 64 00 00 00 00 00 00 00 00 00 00 00 41 00 00 14 06 00 38 01 02 "
    "00 00 00 00 00 00 00 00 00 00 01 00 41 02 00 08 0f 38 16 01 50 00 47 66 26 05 00 00 00 00 "
    "02 00 21 00 21 00 04 03 50 00 0c 40 30 41 01 01 0c 00 00 00 00 00 00 41 00 00 52 01 0c 20 "
    "00 08 40 01 0c 00 01 00 00 00 00 00 00 20 00 50 00 00 00 00 00 00 00 00 00 00 48 45 41 56 "
    "00 59 20 20 20 20 20 00").split()]
RECIPES = sorted((ROOT / "recipe/library").rglob("*.json")) + sorted((ROOT / "recipe/examples").glob("*.json"))


def test_pack7_roundtrip():
    data = [(b * 37) & 0xFF for b in range(112)]
    packed = S.pack7(data)
    assert len(packed) == 128 and all(b < 0x80 for b in packed)
    assert S.unpack7(packed) == data
    assert S.pack7(S.unpack7(GOLDEN)) == GOLDEN


def test_decode_device_patch():
    p = S.decode(S.unpack7(GOLDEN))
    assert p["name"] == "HEAVY" and p["level"] == 80
    assert [e["model"] for e in p["effects"]] == ["ZNR", "T Scream", "BG DRIVE", "GraphicEQ", "Room"]
    amp, eq, room = p["effects"][2]["values"], p["effects"][3]["values"], p["effects"][4]["values"]
    assert (amp["Gain"], amp["Tube"], amp["Level"], amp["Prese"], amp["OUT"]) == (60, 55, 80, 45, "COMBO FRONT")
    assert (eq["160Hz"], eq["400Hz"], eq["12kHz"]) == (2, -2, 0)
    assert (room["Decay"], room["PreD"], room["Tail"]) == (6, 15, "OFF")     # ranges starting at 1
    assert p["effects"][0]["values"]["DETCT"] == "GtrIn"


def test_encode_matches_device_bytes():
    assert S.pack7(S.encode(S.decode(S.unpack7(GOLDEN)))) == GOLDEN


def test_cab_matches_factory_patches():
    # G1Xon factory patches: DZ DRIVE's own cab is raw 38 in packed byte 15, REVO-1's is 42, with flag 0x20 in byte 16.
    for amp, raw in (("DZ DRIVE", 38), ("REVO-1", 42)):
        model = W.MODELS[amp]
        values = {**W.default_values(model), "CAB": f"{amp} 4x12"}
        packed = S.pack7(S.encode({"name": "C", "level": 80, "effects": [{"model": amp, "on": True, "values": values}]}))
        assert packed[15] & 0x3F == raw and packed[16] & 0x20, amp
        assert S.decode(S.unpack7(packed))["effects"][0]["values"]["CAB"] == amp


def test_every_recipe_encodes_for_both_pedals():
    for f in RECIPES:
        recipe = json.loads(f.read_text(encoding="utf-8"))
        for dev in ("g1xon", "g1on"):
            patch = W.to_json(W.write(recipe, dev))["patch"]
            back = S.decode(S.unpack7(S.edit_buffer_message(patch, S.DEVICE_IDS[dev])[5:-1]))
            assert back["name"] == patch["name"] and back["level"] == patch["level"], f.name
            for sent, got in zip(patch["effects"], back["effects"]):
                assert sent["model"] == got["model"] and sent["on"] == got["on"], f.name
                for k, v in sent["values"].items():
                    if v is not None and k != "CAB":
                        assert got["values"][k] == v, (f.name, sent["model"], k, v, got["values"][k])


def test_every_effect_extremes():
    for name, model in W.MODELS.items():
        if name not in S.EFFECT_IDS:
            continue
        for end in (0, -1):
            values = {}
            for p in model["params"]:
                if p["name"] in ("CAB", "OUT"):
                    continue
                rng = p["range"]
                opts = S._choices(rng)
                if "Hz" in rng:
                    values[p["name"]] = 20 if end == 0 else 20000
                elif opts:
                    values[p["name"]] = opts[end]
                else:
                    lo, hi = (float(x) for x in rng.split("(")[0].split("~"))
                    v = lo if end == 0 else hi
                    values[p["name"]] = v if "." in rng else int(v)
            patch = {"name": "X", "level": 100, "effects": [{"model": name, "on": True, "values": values}]}
            got = S.decode(S.encode(patch))["effects"][0]["values"]
            for k, v in values.items():
                want = int(v) if isinstance(v, str) and v.lstrip("-").isdigit() else v
                assert got[k] == want, (name, k, v, got[k])


def test_bad_patches_refused():
    ok = {"model": "Comp", "on": True, "values": {}}
    for bad, words in (
        ({"name": "X", "effects": [ok] * 6}, "holds 5"),
        ({"name": "X", "effects": [{"model": "Nope", "values": {}}]}, "unknown effect"),
        ({"name": "X", "effects": [{"model": "PedalVx", "values": {}}]}, "can't be sent"),
        ({"name": "X", "effects": [{"model": "Comp", "values": {"Sense": 11}}]}, "outside"),
        ({"name": "X", "effects": [{"model": "Comp", "values": {"ATTCK": "Medium"}}]}, "isn't one of"),
        ({"name": "X", "level": 130, "effects": [ok]}, "0-120"),
    ):
        try:
            S.encode(bad)
        except S.SysexError as e:
            assert words in str(e), (words, e)
        else:
            raise AssertionError(f"accepted: {bad}")


def test_plan_messages():
    patch = W.to_json(W.write(json.loads(RECIPES[0].read_text(encoding="utf-8")), "g1xon"))["patch"]
    p = S.plan(patch, "g1xon", "edit")
    assert [m["hex"][:14] for m in p["messages"]] == ["f0 52 00 64 50", "f0 52 00 64 28"]
    assert len(p["messages"][1]["hex"].split()) == 134
    p = S.plan(patch, "g1xon", "store", 42, {"maker": 0x52, "model": 0x64, "version": "1.21"})
    assert p["messages"][0]["hex"] == "c0 2a" and "E2" in p["notes"][-1]
    # a G1on on the cable: the patch goes to the G1on, with a note
    p = S.plan(patch, "g1xon", "edit", pedal={"maker": 0x52, "model": 0x63, "version": "1.21"})
    assert p["messages"][0]["hex"].startswith("f0 52 00 63") and "G1on" in p["notes"][0]
    for args in (("store", None), ("store", 100), ("erase", None)):
        try:
            S.plan(patch, "g1xon", *args)
        except S.SysexError:
            pass
        else:
            raise AssertionError(args)
    try:
        S.plan(patch, "g1xon", pedal={"maker": 0x52, "model": 0x58})
    except S.SysexError as e:
        assert "isn't a G1on" in str(e)
    for cmd in S.FORBIDDEN:
        try:
            S.frame(0x64, cmd)
        except S.SysexError:
            pass
        else:
            raise AssertionError(hex(cmd))


def test_writer_skips_unsendable_pedal_effects():
    for f in RECIPES:
        res = W.write(json.loads(f.read_text(encoding="utf-8")), "g1xon")
        assert all(e.model in S.EFFECT_IDS for e in res.patch.effects), f.name


def test_server_route():
    status, made = handle_api("/api/make", {"device": "zoom-g1x-on", "tone": {"saved": "examples/tele-worship-ambient-clean"},
                                            "guitar": "squier-tele-affinity"})
    assert status == 200, made
    status, p = handle_api("/api/zoom/sysex", {"patch": made["zoom"], "device": "zoom-g1x-on", "action": "edit"})
    assert status == 200 and len(p["messages"]) == 2, p
    status, p = handle_api("/api/zoom/sysex", {"patch": made["zoom"], "device": "ampero", "action": "edit"})
    assert status == 400
    status, p = handle_api("/api/zoom/sysex", {"patch": "x", "device": "zoom-g1x-on"})
    assert status == 400


def test_delay_long_enough_for_the_tempo():
    """A quarter note at 90 BPM is 667 ms: CarbonDly stops at 581, so a delay that reaches it is used."""
    from zoom import write as zw
    blk = {"id": "delay", "type": "delay", "match": {"family": "analog"},
           "settings": {"division": "1/4", "sync": True, "feedback": 30, "mix": 24}}
    model, *_ = zw.pick(blk, "g1xon", 90)
    assert model["name"] == "TapeEcho"
    model, *_ = zw.pick(blk, "g1xon", 140)       # 429 ms: CarbonDly reaches it, the asked-for analog wins
    assert model["name"] == "CarbonDly"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
