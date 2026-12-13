"""Tests for patch translation between devices (recipe/translate.py, #20). Run: python tests/test_translate.py"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "guitars"))
sys.path.insert(0, str(ROOT / "web"))
import translate as tr  # noqa: E402
from server import handle_api  # noqa: E402

sys.path.insert(0, str(ROOT))
from zoom import sysex as S  # noqa: E402
from zoom import write as W  # noqa: E402

SAMPLES = sorted((ROOT / "ampero/samples").glob("*.prst"))
RECIPES = sorted((ROOT / "recipe/library").rglob("*.json")) + sorted((ROOT / "recipe/examples").glob("*.json"))


def b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def test_every_ampero_sample_reads_back_to_a_valid_recipe():
    for f in SAMPLES:
        recipe, origin, notes = tr.from_ampero(f.read_bytes())
        assert not tr.check(recipe), (f.name, tr.check(recipe))
        assert set(origin) == {b["id"] for b in recipe["chain"]}, f.name


def test_ampero_settings_come_back():
    # The site's own Tele patch: written from a recipe, read back, the amp keeps its gear and gain.
    data = (ROOT / "patches/tele-worship-ambient-clean.prst").read_bytes()
    recipe, origin, _ = tr.from_ampero(data)
    amp = next(b for b in recipe["chain"] if b["type"] == "amp")
    assert amp["match"].get("family") and "gain" in amp.get("settings", {})
    delay = next(b for b in recipe["chain"] if b["type"] == "delay")
    assert "division" in delay["settings"] or "time_ms" in delay["settings"]
    assert recipe["tempo"]["bpm"] == data[0x1B8]


def test_ampero_controls_become_recipe_controls():
    data = (ROOT / "ampero/samples/GnR Sweet Child of Mine.prst").read_bytes()
    recipe, _, _ = tr.from_ampero(data)
    kinds = {c["input"] for c in recipe.get("controls", [])}
    assert kinds == {"switch", "pedal"}, recipe.get("controls")


def test_ampero_round_trip_keeps_the_gear():
    from write import write  # ampero/write.py
    for f in SAMPLES:
        recipe, origin, _ = tr.from_ampero(f.read_bytes())
        res = write(recipe)
        rep = tr.missing(recipe, origin, tr.placed_ampero(res), "ampero", res.not_written)
        amps = [r for r in rep["rows"] if r["type"] == "amp"]
        assert all(r["level"] == "same" for r in amps), (f.name, amps)
        assert rep["score"] >= 90, (f.name, rep["score"])


def test_zoom_round_trip():
    for f in RECIPES:
        patch = W.to_json(W.write(json.loads(f.read_text(encoding="utf-8")), "g1xon"))["patch"]
        recipe, origin, _ = tr.from_zoom(patch)
        assert not tr.check(recipe), (f.name, tr.check(recipe))
        res = W.write(recipe, "g1xon")
        on = [e["model"] for e in patch["effects"] if e["on"]]
        assert [e.model for e in res.patch.effects] == on, (f.name, on, [e.model for e in res.patch.effects])
        rep = tr.missing(recipe, origin, tr.placed_zoom(res, recipe), "g1xon", res.by_hand)
        assert rep["score"] >= 90, (f.name, rep)


def test_zoom_values_read_back():
    patch = {"name": "T", "level": 100, "effects": [
        {"model": "BG DRIVE", "on": True, "values": {"Gain": 60, "Level": 120, "Trebl": 70, "CAB": "BG DRIVE 4x12", "OUT": "LINE"}},
        {"model": "Delay", "on": True, "values": {"Time": 375, "Mix": 30, "Tail": "ON"}},
        {"model": "GraphicEQ", "on": True, "values": {"800Hz": 3, "12kHz": -2, "Level": 100}}]}
    recipe, origin, _ = tr.from_zoom(patch)
    amp, cab, dly, eq = recipe["chain"]
    assert amp["settings"]["gain"] == 60 and amp["settings"]["level"] == 70 and amp["settings"]["treble"] == 70
    assert cab["type"] == "cab" and cab["match"]["family"]
    assert dly["settings"] == {"time_ms": 375.0, "mix": 30.0, "trails": True}
    assert {b["freq_hz"]: b["gain_db"] for b in eq["settings"]["bands"]} == {800: 3, 12000: -2}
    assert recipe["output"]["level"] == 50


def test_decoded_pedal_dump_translates():
    patch = W.to_json(W.write(json.loads(RECIPES[0].read_text(encoding="utf-8")), "g1xon"))["patch"]
    status, d = handle_api("/api/zoom/decode", {"hex": S.hexs(S.edit_buffer_message(patch, 0x64))})
    assert status == 200 and d["patch"]["name"] == patch["name"] and not d["unknown"]
    status, r = handle_api("/api/translate", {"source": {"zoom": d["patch"]}, "device": "ampero"})
    assert status == 200 and r["file"] and r["missing"]["rows"], r


def test_ampero_keeps_a_choruss_knobs():
    # A friend's G1X On chorus with depth, rate, tone, mix and level: Liquid C (same family, but only a
    # mode button) would throw them all away; a chorus with Depth/Rate/Tone keeps most of them.
    patch = {"name": "Friend", "device": "g1xon", "effects": [
        {"model": "StereoCho", "on": True, "values": {"Depth": 91, "Rate": 33, "Mix": 60, "Tone": 5, "Level": 133}}]}
    status, r = handle_api("/api/translate", {"source": {"zoom": patch}, "device": "ampero"})
    assert status == 200, r
    chorus = next(d for d in r["dial"] if d["on"] and d["type"] == "chorus")
    knobs = {k["name"]: k["display"] for k in chorus["knobs"]}
    assert chorus["model"] != "Liquid C" and knobs.get("Depth") == "91", chorus


def test_shelves_spread_over_graphic_bands_and_drive_treble_kept():
    # A friend's Line 6 preset (as .hlx): Tube Drive with treble, and a -12 dB high shelf at 4.2 kHz.
    # The shelf must pull down every graphic band above it, not just the nearest; Treble must be set.
    hlx = {"data": {"meta": {"name": "Shelf"}, "tone": {"dsp0": {
        "block0": {"@model": "HD2_DM4TubeDrive", "@position": 0, "@path": 0, "@enabled": True,
                   "Drive": 0.76, "Bass": 0.59, "Mid": 0.5, "Treble": 0.46, "Output": 0.84},
        "block1": {"@model": "HD2_EQLowShelfHighShelfStereo", "@position": 1, "@path": 0, "@enabled": True,
                   "LowFreq": 248.0, "LowGain": 4.0, "HighFreq": 4200.0, "HighGain": -12.0, "Level": 0.0}}}}}
    src = {"hlx": base64.b64encode(json.dumps(hlx).encode()).decode()}
    for device in ("ampero", "zoom-g1x-on"):          # graphic EQs (the POD Go uses its Parametric)
        status, r = handle_api("/api/translate", {"source": src, "device": device})
        assert status == 200, (device, r)
        eq = next(d for d in r["dial"] if d["type"] in ("graphic-eq", "parametric-eq"))
        gains = {k["name"]: k["value"] for k in eq["knobs"]}
        hi = [v for n, v in gains.items() if (W._freq(n) or 0) >= 6000]          # every band above the shelf
        assert hi and all(v <= -10 for v in hi), (device, gains)
    status, r = handle_api("/api/translate", {"source": src, "device": "ampero"})
    drive = next(d for d in r["dial"] if d["type"] == "overdrive")
    assert {k["name"]: k["value"] for k in drive["knobs"]}.get("Treble") == 46, drive


def test_before_picture_is_the_original_patch():
    # The "before" of a translation is the source patch as its own device shows it: every block
    # (a POD Go's volume pedal, wah and FX loop too), with its knobs; carried-over blocks name their part.
    import make_api
    pg = make_api.make({"device": "podgo", "firmware": "4.0", "tone": {"saved": "library/friends/chaye-solo"},
                        "guitar": "squier-tele-affinity"})
    status, r = handle_api("/api/translate", {"source": {"pgp": pg["pgp"]}, "device": "ampero"})
    assert status == 200, r
    before = r["source_dial"]
    assert [b["model"] for b in before] == [b["model"] for b in pg["dial"]], before
    parts = {b["model"]: b.get("part") for b in before}
    assert parts["Volume"] is None and parts["Line 6 Litigator"] == "amp" and parts["Valve Driver"] == "overdrive", parts
    rows = {x["part"] for x in r["missing"]["rows"]}
    assert {b["part"] for b in before if b.get("part")} <= rows


def test_compare_levels():
    tsr = {"model": "Green Drive", "based_on": "Ibanez TS-808 Tube Screamer", "tags": {"type": "overdrive", "family": "tube-screamer"}}
    assert tr.compare(tsr, {"model": "T Scream", "based_on": "Ibanez TS808 Tube Screamer", "tags": {}}) != "lost"
    assert tr.compare(tsr, {"model": "X", "based_on": "Ibanez TS-808 Tube Screamer (mod)", "tags": {}}) == "same"
    assert tr.compare(tsr, {"model": "Y", "based_on": "Other", "tags": {"type": "overdrive", "family": "tube-screamer"}}) == "close"
    assert tr.compare(tsr, {"model": "Z", "based_on": "Other", "tags": {"type": "overdrive"}}) == "near"
    assert tr.compare(tsr, {"model": "Z", "based_on": "Other", "tags": {"type": "fuzz"}}) == "other"
    assert tr.compare(tsr, None) == "lost"


def test_missing_report_suggests_gear():
    recipe, origin, _ = tr.from_ampero((ROOT / "ampero/samples/GnR Sweet Child of Mine.prst").read_bytes())
    res = W.write(recipe, "g1xon")
    rep = tr.missing(recipe, origin, tr.placed_zoom(res, recipe), "g1xon", res.by_hand)
    assert 0 < rep["score"] < 100 and rep["gear"]
    assert any("in front of the Zoom G1X On" in g for g in rep["gear"])
    assert rep["controls"] and all(c.startswith("'") for c in rep["controls"])
    lost = [r for r in rep["rows"] if r["level"] == "lost"]
    assert lost and all(r["to"] is None for r in lost)


def test_user_ir_to_zoom_is_lost_with_a_loader_suggestion():
    recipe = {"recipe_version": 1, "name": "IR", "chain": [
        {"id": "amp", "type": "amp", "match": {"family": "fender-blackface"}},
        {"id": "cab", "type": "cab", "settings": {"ir": {"name": "my.wav"}}, "match": {"family": "fender-blackface"}}]}
    origin = {"amp": {"model": "A", "based_on": "Fender Twin Reverb", "tags": {"type": "amp", "family": "fender-blackface"}},
              "cab": {"model": "User IR 'my.wav'", "user_ir": "my.wav", "tags": {}}}
    res = W.write(recipe, "g1xon")
    rep = tr.missing(recipe, origin, tr.placed_zoom(res, recipe), "g1xon")
    cab = next(r for r in rep["rows"] if r["part"] == "cab")
    assert cab["level"] == "lost" and "IR loader" in cab["gap"]


def test_translate_api():
    src = {"prst": b64(ROOT / "ampero/samples/Bogner.prst")}
    for dev in ("zoom-g1x-on", "zoom-g1-on", "ampero"):
        status, r = handle_api("/api/translate", {"source": src, "device": dev})
        assert status == 200, r
        assert r["translated"] and r["source"]["device"] == "ampero" and "headline" in r["missing"]
        if dev.startswith("zoom"):
            assert len(r["name"]) <= 10 and r["zoom"]["effects"]
    for bad in ({}, {"source": {"prst": "!!"}, "device": "ampero"}, {"source": {"zoom": {"effects": "x"}}, "device": "ampero"},
                {"source": src, "device": "pod-go"}, {"source": src, "device": "ampero", "firmware": "9"},
                {"source": {"prst": base64.b64encode(b"nope").decode()}, "device": "ampero"}):
        assert handle_api("/api/translate", bad)[0] == 400, bad
    assert handle_api("/api/zoom/decode", {"hex": "f0 00 f7"})[0] == 400
    assert handle_api("/api/zoom/decode", {"hex": "zz"})[0] == 400


def test_guitar_move_reverses_and_applies_corrections():
    from profile import adapt, move
    base = json.loads((ROOT / "recipe/examples/jackson-nu-metal-dynamic.json").read_text(encoding="utf-8"))
    on_tele, _ = adapt({**base, "guitar": {"profile": "squier-tele-affinity", "pickup": "bridge"}})
    on_jackson, _ = adapt({**base, "guitar": {"profile": "jackson-ke3-emg", "pickup": "bridge"}})
    moved, changes, notes = move(on_tele, "squier-tele-affinity", "bridge", "jackson-ke3-emg")
    gains = lambda r: {b["id"]: b["settings"]["gain"] for b in r["chain"] if "gain" in b.get("settings", {})}  # noqa: E731
    assert gains(moved) == gains(on_jackson), (gains(moved), gains(on_jackson))
    assert moved["guitar"] == {"profile": "jackson-ke3-emg", "pickup": "bridge"}
    assert moved["adapted_for"]["profile"] == "jackson-ke3-emg" and changes
    assert any("sparkle and twang" in n for n in notes)
    # gate: a noisy single-coil to quiet actives lowers the threshold by 20
    gate = lambda r: next(b for b in r["chain"] if b["type"] == "noise-gate")["settings"]["threshold"]  # noqa: E731
    assert gate(moved) == gate(on_tele) - 20


def test_guitar_move_to_single_coil_and_back():
    from profile import move
    base = json.loads((ROOT / "recipe/examples/jackson-nu-metal-dynamic.json").read_text(encoding="utf-8"))
    there, _, notes = move(base, "jackson-ke3-emg", "bridge", "strat-mex-pickups")
    assert any("less output and sustain" in n for n in notes)
    back, _, _ = move(there, "strat-mex-pickups", "bridge", "jackson-ke3-emg", "bridge")
    for a, b in zip(base["chain"], back["chain"]):
        if "gain" in a.get("settings", {}):
            assert a["settings"]["gain"] == b["settings"]["gain"], a["id"]
    # same guitar, same pickup: nothing to change
    same, changes, _ = move(base, "jackson-ke3-emg", "bridge", "jackson-ke3-emg", "bridge")
    assert len(changes) == 1 and changes[0].startswith("no setting changes")
    # a position the new guitar doesn't have -> the closest one, with a note
    _, _, notes = move(base, "strat-mex-pickups", "middle", "squier-tele-affinity")
    assert any("closest sound" in n for n in notes)


def test_translate_api_moves_guitar():
    src = {"prst": b64(ROOT / "patches/tele-worship-ambient-clean.prst")}
    body = {"source": src, "device": "zoom-g1x-on",
            "from_guitar": {"profile": "squier-tele-affinity", "pickup": "neck"}, "to_guitar": {"profile": "jackson-ke3-emg"}}
    status, r = handle_api("/api/translate", body)
    assert status == 200, r
    g = r["missing"]["guitar"]
    assert g["to"] == "jackson-ke3-emg" and g["to_pickup"] == "neck" and r["report"]["guitar_changes"] == g["changes"]
    assert r["recipe"]["guitar"]["profile"] == "jackson-ke3-emg"
    status, r = handle_api("/api/translate", {"source": src, "device": "ampero", "to_guitar": {"profile": "jackson-ke3-emg"}})
    assert status == 200 and any("medium-output passive humbucker" in n for n in r["report"]["notes"])
    for bad in ({"profile": "les-paul"}, {"profile": "jackson-ke3-emg", "pickup": "middle"}, "x"):
        assert handle_api("/api/translate", {"source": src, "device": "ampero", "to_guitar": bad})[0] == 400, bad
    assert handle_api("/api/translate", {"source": src, "device": "ampero", "from_guitar": {"profile": "x"},
                                         "to_guitar": {"profile": "jackson-ke3-emg"}})[0] == 400


def test_zoom_names_fit():
    assert W.fit_name("Tele Worship Ambient Clean") == "Tele Wrshp"
    assert W.fit_name("Gospel Jazz Clean") == "Gospel Jzz"
    assert W.fit_name("GnR Sweet Child") == "GnR Sweet"
    assert all(len(W.fit_name(n)) <= 10 for n in ("Supercalifragilistic", "a b c d e f g h", "Jackson Nu-Metal Dynamic"))


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
