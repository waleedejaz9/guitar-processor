"""Tests for reading Line 6 Helix presets (.hlx) and translating them (podgo/helix.py, #36).
Run: python tests/test_helix.py"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("", "web", "recipe"):
    sys.path.insert(0, str(ROOT / d) if d else str(ROOT))
import device_edit  # noqa: E402
from podgo import helix  # noqa: E402
from server import handle_api  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/helix/test-crunch.hlx"


def test_reads_both_dsps_amp_cab_and_controls():
    recipe, origin, notes = helix.from_helix(FIXTURE.read_bytes())
    types = [b["type"] for b in recipe["chain"]]
    assert types == ["noise-gate", "compressor", "overdrive", "amp", "cab", "delay", "reverb"], types
    amp = next(b for b in recipe["chain"] if b["type"] == "amp")
    assert amp["settings"]["gain"] == 62.0 and "Deluxe" in amp["why"]
    cab = next(b for b in recipe["chain"] if b["type"] == "cab")
    assert cab["settings"]["low_cut_hz"] == 80 and "cab0" in cab["why"]          # the amp's "@cab"
    drive = next(b for b in recipe["chain"] if b["type"] == "overdrive")
    assert drive["enabled"] is False and drive["settings"]["gain"] == 30.0      # off, but on a footswitch
    assert recipe["tempo"]["bpm"] == 120
    ctl = {c["id"]: c for c in recipe["controls"]}
    assert ctl["fs7"]["actions"] == [{"block": "overdrive", "toggle": True}]
    assert ctl["exp-1"]["actions"][0]["setting"] == "mix" and ctl["exp-1"]["actions"][0]["block"] == "reverb"
    assert all(o["device"] == "helix" for o in origin.values())
    assert any("parallel paths" in n for n in notes)
    assert any(n.startswith("DSP 1 block3") and "left out" in n for n in notes), notes   # Helix-only model


def test_pod_go_style_switches_and_bare_preset():
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    tone = doc["data"]["tone"]
    tone.pop("footswitches"), tone.pop("controllers")
    tone["footswitch"] = {"dsp0": {"block0": {"@fs_index": 2, "@fs_label": "Comp"}}}
    tone["controller"] = {"dsp1": {"block0": {"Mix": {"@controller": 2, "@min": 0.0, "@max": 0.5}}}}
    recipe, _, _ = helix.from_helix(json.dumps(doc["data"]).encode())       # the {"data"} wrapper left off
    ctl = {c["id"]: c for c in recipe["controls"]}
    assert ctl["fs2"]["actions"] == [{"block": "compressor", "toggle": True}]
    assert ctl["exp-2"]["actions"][0]["block"] == "delay"


def test_translates_to_every_device():
    b64 = base64.b64encode(FIXTURE.read_bytes()).decode()
    for dev in ("ampero", "zoom-g1x-on", "podgo"):
        status, r = handle_api("/api/translate", {"source": {"hlx": b64}, "device": dev})
        assert status == 200, (dev, r)
        assert r["report"]["notes"][0].startswith("Translated from the Line 6 Helix / HX patch 'Helix Test Crunch'")
        assert r["dial"], dev
    status, r = handle_api("/api/translate", {"source": {"hlx": b64}, "device": "podgo"})
    assert "US Deluxe Nrm" in [b["model"] for b in r["report"]["blocks"]]        # same model ids: kept exactly
    assert any("HelixOnly" in (x["from"] or "") and x["level"] == "lost" for x in r["missing"]["rows"])  # counted, not hidden
    meta = handle_api("/api/meta", None)[1]
    assert [s["id"] for s in meta["sources"]] == ["helix"]


def test_editor_points_helix_presets_to_translate():
    try:
        device_edit.detect(FIXTURE.read_bytes())
    except ValueError as e:
        assert "Translate" in str(e)
    else:
        raise AssertionError("a Helix preset must not open as a POD Go one")
    assert device_edit.detect((ROOT / "tests/fixtures/podgo/amp-us-deluxe-nrm.pgp").read_bytes()) == "podgo"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
