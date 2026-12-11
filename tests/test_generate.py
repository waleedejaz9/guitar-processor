"""Tests for recipe/generate.py with a stand-in for the API (no network, no credits).

Run: python tests/test_generate.py (or pytest)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
import anthropic  # noqa: E402
import generate  # noqa: E402

GOOD = json.loads((ROOT / "recipe/examples/jackson-nu-metal-dynamic.json").read_text(encoding="utf-8"))


class FakeClient:
    """Returns the queued recipes one per call and records each request."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(json.loads(json.dumps(kw, default=str)))
        text = json.dumps(self.replies.pop(0))
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=10, cache_read_input_tokens=0, output_tokens=10),
        )


def run(replies, **kw):
    fake = FakeClient(replies)
    real = anthropic.Anthropic
    anthropic.Anthropic = lambda *a, **k: fake
    try:
        return generate.generate("nu metal rhythm", log=lambda *_: None, **kw), fake
    finally:
        anthropic.Anthropic = real


def test_valid_recipe_in_one_call():
    (recipe, _), fake = run([GOOD])
    assert recipe["name"] == GOOD["name"]
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "adapted_for" not in call["output_config"]["format"]["schema"]["properties"]


def test_invalid_recipe_is_sent_back_for_repair():
    bad = json.loads(json.dumps(GOOD))
    bad["chain"][0]["settings"]["gain"] = 140  # over 100: schema error
    (recipe, _), fake = run([bad, GOOD])
    assert len(fake.calls) == 2
    feedback = fake.calls[1]["messages"][-1]["content"]
    assert "140 > 100" in feedback
    assert recipe == GOOD


def test_callers_guitar_wins():
    (recipe, _), _ = run([GOOD], guitar="squier-tele-affinity", pickup="neck")
    assert recipe["guitar"] == {"profile": "squier-tele-affinity", "pickup": "neck"}


def test_gives_up_after_repairs():
    bad = json.loads(json.dumps(GOOD))
    bad["chain"][0]["type"] = "not-a-type"
    try:
        run([bad] * (generate.MAX_REPAIRS + 1))
    except ValueError as e:
        assert "no valid recipe" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_schema_has_no_unsupported_keywords():
    text = json.dumps(generate.output_schema())
    for k in generate.UNSUPPORTED - {"default"}:  # "default" is also an enum value
        assert f'"{k}":' not in text, k


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
