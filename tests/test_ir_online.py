"""Tests for the online IR search (#39), without the network. Run: python tests/test_ir_online.py"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT / "ir"))
import ir_api  # noqa: E402
import make_api  # noqa: E402
import online as iro  # noqa: E402

TMP = Path(tempfile.mkdtemp()) / "ir_found.json"
iro.CACHE = TMP                      # never the real data/ cache


def test_parse_keeps_only_free_packs_with_links():
    text = 'Here you go:\n{"packs": [' \
           '{"name": "Boutique 2x12", "maker": "A", "url": "https://a.example/ir", "license": "paid", "match": "exact"},' \
           '{"name": "No link", "maker": "B", "url": "javascript:alert(1)"},' \
           '{"name": "Shareable", "maker": "C", "url": "http://c.example", "license": "free-to-share", "signup": 1}],' \
           '"summary": "two found"}'
    r = iro._parse(text)
    assert [p["name"] for p in r["packs"]] == ["Shareable"]     # the paid one and the bad link are dropped
    assert r["packs"][0]["license"] == "free-to-share" and r["packs"][0]["signup"] is True
    assert all(p["found_online"] for p in r["packs"]) and r["summary"] == "two found"
    try:
        iro._parse("no json here")
    except ValueError:
        pass
    else:
        raise AssertionError("parsed nonsense")


def test_cache_answers_without_claude():
    want = {"gear": "Two-Rock 2x12", "size": "2x12"}
    iro._save(want, {"packs": [{"name": "x"}], "summary": "s", "at": time.time(), "want": want})
    r = ir_api.online({"gear": "Two-Rock 2x12", "size": "2x12"})
    assert r["status"] == "done" and r["cached"] and r["packs"][0]["name"] == "x"
    assert iro.status(iro._key(want))["status"] == "done"
    old = {"gear": "Old cab"}
    iro._save(old, {"packs": [], "summary": "", "at": time.time() - 40 * 86400, "want": old})
    assert iro.cached(old) is None                     # a month old: search again


def test_no_key_explains():
    ready = make_api.claude_ready
    make_api.claude_ready = lambda: False
    try:
        ir_api.online({"gear": "Dumble 1x12"})
    except ValueError as e:
        assert "API key" in str(e)
    else:
        raise AssertionError("started without a key")
    finally:
        make_api.claude_ready = ready
    for bad in ({}, {"cab": "No Such Cab"}):
        try:
            ir_api.online(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
