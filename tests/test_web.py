"""Tests for the patch page backend (web/patch_api.py, web/server.py). Run: python tests/test_web.py"""
from __future__ import annotations

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT / "ampero"))
import make_api  # noqa: E402
import patch_api as api  # noqa: E402
from prst import Patch  # noqa: E402
from server import handle_api  # noqa: E402

SAMPLES = ROOT / "ampero" / "samples"
NOTHIN = (SAMPLES / "CLA-CLEAN-NOTHIN.prst").read_bytes()
DOTTED = (ROOT / "patches/packs/tele-worship/03-wp-dotted.prst").read_bytes()


def block(d, slot):
    return next(b for b in d["blocks"] if b["slot"] == slot)


def test_describe_every_sample():
    for f in sorted(SAMPLES.glob("*.prst")):
        d = api.describe(f.read_bytes())
        assert d["summary"] and len(d["blocks"]) == 9, f.name
        assert all(b["sentence"] for b in d["blocks"]), f.name
        assert " a overdrive" not in d["summary"] + "".join(b["sentence"] for b in d["blocks"])


def test_describe_details():
    d = api.describe(NOTHIN)
    assert [b["slot"] for b in d["blocks"]][:3] == ["FX2", "AMP", "EQ"]  # signal order
    dly = block(d, "DLY")
    time = next(k for k in dly["knobs"] if k["name"] == "Time")
    assert not time["editable"] and "Sync" in time["note"]  # synced: Time holds a note code
    assert "CTRL turns it on" in block(d, "FX2")["sentence"]
    assert any("CTRL switches" in line for line in d["controls"]["lines"])
    d = api.describe(DOTTED)
    time = next(k for k in block(d, "DLY")["knobs"] if k["name"] == "Time")
    assert time["editable"] and time["unit"] == "ms" and time["note"] == "1/8. note at 72 BPM"


def test_apply_edits():
    new, changes, _ = api.apply(NOTHIN, {"name": "Tweak", "slots": {
        "RVB": {"knobs": {"0": 35}}, "FX2": {"on": True}, "FX3": {"model": "Aozora Chorus"}}})
    p = Patch.decode(new)
    assert p.name == "Tweak" and p.slots[1].on and p.slots[8].params[0] == 35
    d = api.describe(new)
    assert block(d, "FX3")["model"] == "Aozora Chorus"
    assert not [f for f in d["findings"] if f["level"] == "error"]
    assert len(changes) == 4


def test_knob_display_values_and_clamping():
    eq = api.apply(DOTTED, {"slots": {"EQ": {"knobs": {"7": -3}}}})[0]  # Graphic EQ 4kHz, dB
    k = next(k for k in block(api.describe(eq), "EQ")["knobs"] if k["index"] == 7)
    assert k["value"] == -3 and k["stored"] == 9 and k["display"] == "-3 dB"
    loud = api.apply(DOTTED, {"slots": {"RVB": {"knobs": {"0": 500}}}})[0]
    assert Patch.decode(loud).slots[8].params[0] == 100


def test_sync_off_gives_time_in_ms():
    new, changes, _ = api.apply(NOTHIN, {"slots": {"DLY": {"knobs": {"3": 0}}}})
    time = next(k for k in block(api.describe(new), "DLY")["knobs"] if k["name"] == "Time")
    assert time["editable"] and time["value"] == 333  # stored 6 x 398 -> 1/4T at 120 BPM
    assert any("best guess" in c for c in changes)


def test_model_swap_clears_pedal_target():
    gnr = (SAMPLES / "GnR November Rain.prst").read_bytes()  # pedal moves FX1 Green Drive Gain
    fx1 = block(api.describe(gnr), "FX1")
    other = next(m["name"] for m in fx1["models"] if m["name"] != fx1["model"])
    new, changes, _ = api.apply(gnr, {"slots": {"FX1": {"model": other}}})
    assert not any(t.module and t.slot == 0 for t in Patch.decode(new).exp)
    assert any("pedal assignment removed" in c for c in changes)


def test_tempo_and_fix():
    new, changes, by_hand = api.apply(DOTTED, {"bpm": 90, "fix": "too much reverb"})
    d = api.describe(new)
    assert d["tempo"] == 90
    assert next(k for k in block(d, "DLY")["knobs"] if k["name"] == "Time")["value"] == 500
    assert any(c.startswith("fix:") for c in changes)


def test_fix_leaves_ctrl_switched_eq_alone():
    new, _, by_hand = api.apply(NOTHIN, {"fix": "a bit harsh"})
    assert block(api.describe(new), "EQ")["model"] == "Guitar EQ 1"  # CTRL lead EQ kept
    assert any("switched by CTRL" in h for h in by_hand)


def test_bad_input():
    for edits in ({"name": "x" * 17}, {"name": "café"}, {"slots": {"CAB": {"knobs": {"0": 1}}}},
                  {"slots": {"AMP": {"model": "Nope"}}}, {"slots": {"ZZZ": {}}}, {"bpm": 500},
                  {"fix": "purple"}, {"slots": {"DLY": {"knobs": {"9": 1}}}}):
        try:
            api.apply(NOTHIN, edits)
        except ValueError:
            continue
        raise AssertionError(f"accepted {edits}")
    for data in (b"", b"junk" * 20, NOTHIN[:100]):
        try:
            api.describe(data)
        except ValueError:
            continue
        raise AssertionError("accepted a broken file")


def test_server_routes():
    b64 = base64.b64encode(DOTTED).decode()
    assert handle_api("/api/meta", None)[0] == 200
    status, d = handle_api("/api/describe", {"file": b64})
    assert status == 200 and d["name"] == "WP Dotted"
    status, r = handle_api("/api/apply", {"file": b64, "edits": {"name": "New"}})
    assert status == 200 and Patch.decode(base64.b64decode(r["file"])).name == "New"
    assert handle_api("/api/describe", {"file": "!!"})[0] == 400
    assert handle_api("/api/describe", {"file": b64, "firmware": "9"})[0] == 400
    assert handle_api("/api/nope", {})[0] == 404



def test_make_every_tone_on_every_guitar():
    for tone in make_api.library():
        for g in make_api.guitars():
            r = make_api.make({"tone": {"saved": tone["id"]}, "guitar": g["id"]})
            p = Patch.decode(base64.b64decode(r["file"]))
            assert r["recipe"]["guitar"]["pickup"] in g["positions"], (tone["id"], g["id"])
            assert not [f for f in r["breakdown"]["findings"] if f["level"] == "error"], (tone["id"], g["id"])
            assert p.name == r["name"] and r["report"]["blocks"]
            assert "Off at load: Aozora" not in r["breakdown"]["summary"]  # template leftovers aren't described


def test_make_options():
    r = make_api.make({"tone": {"saved": "examples/strat-u2-chime"}, "guitar": "squier-tele-affinity",
                       "pickup": "neck", "bpm": 100, "fix": "a bit boomy", "name": "U2 on Tele"})
    assert r["name"] == "U2 on Tele" and r["breakdown"]["tempo"] == 100
    assert r["recipe"]["guitar"]["pickup"] == "neck"
    assert any(n.startswith("Quick fix") for n in r["report"]["notes"])
    # a Strat-only position falls back to the closest one on the Tele
    tele = make_api.make({"tone": {"saved": "examples/strat-u2-chime"}, "guitar": "squier-tele-affinity"})
    strat_pickup = make_api._library()["examples/strat-u2-chime"][1]["guitar"]["pickup"]
    if strat_pickup not in ("bridge", "neck", "neck+bridge"):
        assert any("closest" in n for n in tele["report"]["notes"])


def test_make_errors():
    base = {"tone": {"saved": "examples/strat-u2-chime"}, "guitar": "squier-tele-affinity"}
    for bad in ({**base, "tone": {"saved": "../../.env"}}, {**base, "guitar": "les-paul"},
                {**base, "device": "pod-go"}, {**base, "firmware": "3.0"}, {**base, "pickup": "middle"},
                {**base, "bpm": 20}, {**base, "tone": {}}, {**base, "name": "x" * 17},
                {**base, "tone": {"request": "x" * 1001}}):
        try:
            make_api.make(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    assert handle_api("/api/make", {**base, "bpm": [1]})[0] == 400  # wrong shape -> 400, not a crash
    assert handle_api("/api/tones", None)[0] == 200


def test_translate_with_quick_fix():
    prst = base64.b64encode((ROOT / "ampero/samples/Bogner.prst").read_bytes()).decode()
    base = {"source": {"prst": prst}, "device": "zoom-g1x-on"}
    status, plain = handle_api("/api/translate", base)
    assert status == 200, plain
    status, fixed = handle_api("/api/translate", {**base, "fix": "too much reverb and a bit harsh"})
    assert status == 200, fixed
    assert any(n.startswith("Quick fix 'too much reverb and a bit harsh'") for n in fixed["report"]["notes"])
    assert fixed["zoom"] != plain["zoom"]                        # the knobs moved
    # The report still compares the patch's own blocks: a fix's added EQ isn't a "stand-in".
    assert [r["part"] for r in fixed["missing"]["rows"]] == [r["part"] for r in plain["missing"]["rows"]]
    status, err = handle_api("/api/translate", {**base, "fix": "make it sound like a cello"})
    assert status == 400 and "doesn't understand" in err["error"] and "--list" not in err["error"], err
    status, t = handle_api("/api/translate", {**base, "device": "podgo", "fix": "a bit boomy"})
    assert status == 200 and t["pgp"], t


def test_make_on_another_guitar_shows_what_changed():
    """A tone written for the Jackson, made for the Strat: the banner lists every setting that moved and why."""
    tone = {"saved": "library/rock/linkin-park-rhythm"}
    out = make_api.make({"device": "ampero", "guitar": "strat-mex-pickups", "pickup": "bridge", "tone": tone})
    gc = out["guitar_compare"]
    assert gc["from"]["profile"] == "jackson-ke3-emg" and gc["to"]["profile"] == "strat-mex-pickups"
    amp = next(c for c in gc["changes"] if c.startswith("amp gain"))
    old, new = (float(x) for x in amp.split("gain ")[1].split(" -> "))
    assert new > old                                    # weaker single coil: more gain
    assert any("threshold" in c for c in gc["changes"])  # noisier: the gate moves
    assert any("weaker" in w for w in gc["why"])
    same = make_api.make({"device": "ampero", "guitar": "jackson-ke3-emg", "pickup": "bridge", "tone": tone})
    assert same.get("guitar_compare") is None
    back = make_api.make({"device": "ampero", "guitar": "jackson-ke3-emg", "pickup": "bridge", "tone": tone,
                          "compare_guitar": {"profile": "strat-mex-pickups", "pickup": "bridge"}})
    assert back["guitar_compare"]["from"]["profile"] == "strat-mex-pickups"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
