"""Tests for the Zoom and POD Go editors (web/device_edit.py) and the stand-in flags on made patches.
Run: python tests/test_device_edit.py"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import device_edit  # noqa: E402
import test_podgo  # noqa: E402
from podgo import pgp  # noqa: E402
from server import handle_api  # noqa: E402

BASE = {"tone": {"saved": "examples/strat-u2-chime"}, "guitar": "squier-tele-affinity"}
AMPERO_MODELS = {"Rector Dual M", "Aozora Chorus"}


def call(path, body):
    status, r = handle_api(path, body)
    assert status == 200, r
    return r


def zoom_file(made):
    return base64.b64encode(json.dumps({"patch": made["zoom"], "recipe": {"guitar": made["recipe"]["guitar"]}}).encode()).decode()


def test_detect():
    assert device_edit.detect((ROOT / "ampero/samples/Bogner.prst").read_bytes()) == "ampero"
    assert device_edit.detect((ROOT / "tests/fixtures/podgo/amp-us-deluxe-nrm.pgp").read_bytes()) == "podgo"
    assert device_edit.detect(b'{"patch": {"name": "x", "effects": []}}') == "zoom"
    status, err = handle_api("/api/describe", {"file": base64.b64encode(b'{"hello": 1}').decode()})
    assert status == 400 and ".zoom.json" in err["error"], err


def test_zoom_editor_offers_only_zoom_models():
    made = call("/api/make", {**BASE, "device": "zoom-g1x-on"})
    d = call("/api/describe", {"file": zoom_file(made)})
    assert d["device"] == "zoom" and d["ext"] == "zoom.json" and d["name_max"] == 10 and d["tempo"] is None
    assert d["device_name"] == "Zoom G1X On"
    assert [b["slot"] for b in d["blocks"]] == ["FX1", "FX2", "FX3", "FX4", "FX5"]
    names = {m["name"] for b in d["blocks"] for m in b["models"]}
    assert names and not names & AMPERO_MODELS
    amp = next(b for b in d["blocks"] if b["category"] == "Amp")
    r = call("/api/apply", {"file": zoom_file(made), "edits": {"slots": {amp["slot"]: {"model": "MS 1959"}}}})
    after = next(b for b in r["breakdown"]["blocks"] if b["slot"] == amp["slot"])
    assert after["model"] == "MS 1959" and r["breakdown"]["ext"] == "zoom.json"
    json.loads(base64.b64decode(r["file"]))                       # still the site's JSON file
    status, err = handle_api("/api/apply", {"file": zoom_file(made), "edits": {"slots": {amp["slot"]: {"model": "Rector Dual M"}}}})
    assert status == 400, err
    assert handle_api("/api/apply", {"file": zoom_file(made), "edits": {"name": "far too long a name"}})[0] == 400


def test_podgo_editor_offers_only_podgo_models():
    made = call("/api/make", {**BASE, "device": "podgo"})
    d = call("/api/describe", {"file": made["pgp"]})
    assert d["device"] == "podgo" and d["ext"] == "pgp" and d["device_name"] == "Line 6 POD Go"
    assert [b["slot"] for b in d["blocks"]] == [f"Block {i}" for i in range(1, 11)]
    assert {b["slot"] for b in made["report"]["blocks"]} <= {b["slot"] for b in d["blocks"]}  # same slot names
    names = {m["name"] for b in d["blocks"] for m in b["models"]}
    assert names and not names & AMPERO_MODELS
    amp = next(b for b in d["blocks"] if b["role"] == "Amp")
    for edits in ({"slots": {amp["slot"]: {"model": "Brit Plexi Brt"}}}, {"bpm": 90}, {"fix": "a bit harsh"}):
        r = call("/api/apply", {"file": made["pgp"], "edits": edits})
        assert r["changes"], edits
        test_podgo._check_doc(pgp.load(base64.b64decode(r["file"])))
    assert handle_api("/api/apply", {"file": made["pgp"], "edits": {"slots": {amp["slot"]: {"model": "Rector Dual M"}}}})[0] == 400
    assert handle_api("/api/apply", {"file": made["pgp"], "edits": {"slots": {"Block 1": {"model": "(none)"}}}})[0] == 400


def test_ampero_breakdown_says_its_device():
    prst = base64.b64encode((ROOT / "ampero/samples/Bogner.prst").read_bytes()).decode()
    d = call("/api/describe", {"file": prst})
    assert d["device"] == "ampero" and d["ext"] == "prst" and d["name_max"] == 16
    # "Open in editor" on a made Ampero patch uses /api/make's breakdown: it must say the same.
    made = call("/api/make", {**BASE, "device": "ampero"})["breakdown"]
    assert {k: made[k] for k in ("device", "device_id", "device_name", "ext", "name_max")} == \
        {"device": "ampero", "device_id": "ampero", "device_name": "Hotone Ampero MP-100", "ext": "prst", "name_max": 16}


def test_stand_ins_are_flagged():
    for device in ("ampero", "zoom-g1x-on", "podgo"):
        made = call("/api/make", {**BASE, "device": device})
        blocks = made["report"]["blocks"]
        assert all("flag" in b for b in blocks), device
        for b in blocks:
            assert b["flag"] in (None, "near", "other") and bool(b["flag"]) == bool(b["flag_words"])
    # A translation flags by its comparison: whatever it calls a stand-in is highlighted.
    prst = base64.b64encode((ROOT / "ampero/samples/Bogner.prst").read_bytes()).decode()
    t = call("/api/translate", {"source": {"prst": prst}, "device": "zoom-g1x-on"})
    levels = {r["part"]: r["level"] for r in t["missing"]["rows"]}
    for b in t["report"]["blocks"]:
        want = levels.get(b["part"]) if levels.get(b["part"]) in ("near", "other") else None
        assert b["flag"] == want, (b, levels)


def test_reorder_every_device():
    # Ampero: the 9 slots in any order.
    made = call("/api/make", {**BASE, "device": "ampero"})
    order = [b["slot"] for b in call("/api/describe", {"file": made["file"]})["blocks"]]
    new = order[1:] + order[:1]
    r = call("/api/apply", {"file": made["file"], "edits": {"order": new}})
    assert [b["slot"] for b in r["breakdown"]["blocks"]] == new and r["changes"]
    assert handle_api("/api/apply", {"file": made["file"], "edits": {"order": order[:-1]}})[0] == 400
    # Zoom: the used slots; names follow positions, so the effects move.
    made = call("/api/make", {**BASE, "device": "zoom-g1x-on"})
    d = call("/api/describe", {"file": zoom_file(made)})
    used = [b for b in d["blocks"] if not b.get("empty")]
    r = call("/api/apply", {"file": zoom_file(made), "edits": {"order": [b["slot"] for b in used][::-1]}})
    got = [b["model"] for b in r["breakdown"]["blocks"] if not b.get("empty")]
    assert got == [b["model"] for b in used][::-1]
    # POD Go: blocks move with their footswitches; the file stays valid.
    made = call("/api/make", {**BASE, "device": "podgo"})
    d = call("/api/describe", {"file": made["pgp"]})
    names = [b["slot"] for b in d["blocks"]]
    switched = {b["model"]: b.get("switch") for b in d["blocks"] if b.get("model")}
    new = names[:]
    new.insert(1, new.pop(names.index(next(b["slot"] for b in d["blocks"] if b["role"] == "Amp"))))
    r = call("/api/apply", {"file": made["pgp"], "edits": {"order": new}})
    after = r["breakdown"]["blocks"]
    assert after[1]["role"] == "Amp"
    assert {b["model"]: b.get("switch") for b in after if b.get("model")} == switched
    test_podgo._check_doc(pgp.load(base64.b64decode(r["file"])))
    assert handle_api("/api/apply", {"file": made["pgp"], "edits": {"order": ["Block 1"]}})[0] == 400


def test_models_and_guitars_carry_picture_hints():
    made = call("/api/make", {**BASE, "device": "podgo"})
    d = call("/api/describe", {"file": made["pgp"]})
    assert all("type" in m for b in d["blocks"] for m in b["models"] if m["name"] != "(none)")
    meta = call("/api/meta", None)
    assert {g["id"]: g["shape"] for g in meta["guitars"]} == {
        "squier-tele-affinity": "tele", "strat-mex-pickups": "strat", "jackson-ke3-emg": "superstrat",
        "squier-affinity-strat-jr-hss": "strat"}
    assert all(set(g["pickups"]) >= {p for pos in g["positions"] for p in pos.split("+")} for g in meta["guitars"])

    assert any(m.get("based_on") for b in d["blocks"] for m in b["models"])      # the browser's second line


def test_zoom_keeps_its_tempo_and_guitar():
    # The pedal stores no tempo: the site's file does, so delays move from the tempo they were set at.
    made = call("/api/make", {**{"tone": {"saved": "library/worship/worship-dotted-lead"}}, "guitar": "squier-tele-affinity",
                              "device": "zoom-g1x-on"})
    doc = {"patch": made["zoom"], "recipe": {"guitar": made["recipe"]["guitar"]}, "tempo": made["recipe"]["tempo"]["bpm"]}
    f = base64.b64encode(json.dumps(doc).encode()).decode()
    d = call("/api/describe", {"file": f})
    assert d["tempo"] == 120 and d["made_for"]["profile"] == "squier-tele-affinity"
    r = call("/api/apply", {"file": f, "edits": {"bpm": 100}})
    assert json.loads(base64.b64decode(r["file"]))["tempo"] == 100 and r["breakdown"]["tempo"] == 100
    delay = [c for c in r["changes"] if " ms (" in c]
    assert delay and all("at 100 BPM)" in c for c in delay), r["changes"]


def test_reports_speak_plainly():
    import make_api
    assert make_api.plain("patch volume 72 (location in the file not known yet)").startswith("Patch volume: set the patch level to 72")
    assert make_api.plain("wanted family timmy: Mini Tim needs firmware 4.1+") == "A closer match (Mini Tim) needs firmware 4.1 or newer."
    assert make_api.plain("cab: mic_position cap-edge, low_cut_hz 100") == "Cab: mic position cap-edge, low cut (Hz) 100"
    assert make_api._mark_unapplied(["guitar-eq: -2 dB", "amp gain 45 -> 51"], ["guitar-eq (eq, optional): only 5 effects fit"]) == \
        ["guitar-eq: -2 dB (not applied: guitar-eq was left out, no room for it)", "amp gain 45 -> 51"]
    # Names fit without cutting a word in half, and worship tones don't all read "Worship" on a Zoom.
    fit = make_api.zoom_write.fit_name
    assert fit("Worship Dotted Lead") == "Wrshp DtLd" and fit("Worship Rhythm Clean") != fit("Worship Crunch Build")
    assert fit("Worship Dotted Lead", 16) == "Worship Dttd Ld" and fit("Tele Worship Ambient Clean") == "Tele Wrshp"
    made = call("/api/make", {"tone": {"saved": "library/worship/worship-dotted-lead"}, "guitar": "squier-tele-affinity", "device": "ampero"})
    assert made["name"] == "Worship Dttd Ld"


def test_every_device_gets_settings_slot_by_slot():
    # The result's "dial" table: same shape for every device, knobs as the device shows them.
    for dev in ("ampero", "podgo", "zoom-g1x-on"):
        r = call("/api/make", {**BASE, "device": dev})
        assert r["dial"], dev
        assert all(b["model"] and isinstance(b["knobs"], list) for b in r["dial"]), dev
        assert any(k["display"] for b in r["dial"] for k in b["knobs"]), dev
    meta = call("/api/meta", None)
    jr = next(g for g in meta["guitars"] if g["id"] == "squier-affinity-strat-jr-hss")
    assert jr["look"]["board"] == "laurel" and "humbucker" in jr["pickups"]["bridge"]


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
