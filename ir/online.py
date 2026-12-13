"""Find free cab IRs online for a tone (#39): Claude searches the web for packs that capture the cab.

The hand-checked list (ir/sources.json) can't cover every cab: a Two-Rock or Dumble cab, say, that the
device has no model for. This asks Claude, with web search and web fetch, for packs that are free from
the maker's own page, and returns them in the same shape as suggest.py's packs, marked as found online
(not hand-checked). Results are cached in data/ir_found.json, so the same cab is searched once a month
at most.

Only the cab is sent (e.g. "Two-Rock 2x12, boutique cab"): nothing about the player.

Usage:
  python ir/online.py --gear "Two-Rock 2x12" --family two-rock --size 2x12
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / "data" / "ir_found.json"
CACHE_DAYS = 30
MODEL = "claude-opus-5-5"
MAX_ROUNDS = 6           # server-tool turns that pause and resume
_lock = threading.Lock()

SYSTEM = """You find FREE guitar cabinet impulse responses (IRs) on the web for a guitarist.

Rules:
- Only packs that are free on the maker's or author's OWN page: a free download, or pay-what-you-want with
  $0 allowed. Open the page with web_fetch and check it; never trust a forum post or a list alone.
- Never include ripped, leaked or cracked commercial IRs, or files of unclear origin.
- license is "free-to-share" ONLY if the page explicitly allows sharing the files; otherwise "free".
- Prefer real captures of the named cab; if there is none, give the closest free match and say how it
  differs (speakers, open/closed back, size).
- Say if an email sign-up is needed.

Answer with ONE JSON object and nothing after it:
{"packs": [{"id": "kebab-case", "name": "...", "maker": "...", "url": "https://maker page",
            "license": "free" | "free-to-share", "license_note": "terms in a sentence",
            "cab": "the cab it captures, e.g. Two-Rock 2x12 (Celestion G12-65)",
            "match": "exact" | "close", "why": "one sentence: how close it is to the wanted cab",
            "formats": "e.g. 48 kHz 24-bit WAV, 200 ms", "signup": true | false}],
 "summary": "two sentences: what you found, and the gap if nothing exact is free"}
Give at most 5 packs, best first. An empty list is a fine answer."""


def _key(want: dict) -> str:
    return "|".join(str(want.get(k, "")).lower() for k in ("gear", "family", "size", "group"))


def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cached(want: dict) -> dict | None:
    hit = _load_cache().get(_key(want))
    if hit and time.time() - hit.get("at", 0) < CACHE_DAYS * 86400:
        return hit
    return None


def _save(want: dict, result: dict) -> None:
    with _lock:
        data = _load_cache()
        data[_key(want)] = result
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def _ask(want: dict, words: str) -> str:
    what = want.get("gear") or words
    return (f"Find free IRs of this guitar cab: {what}."
            + (f" Kind of cab: {words}." if words and words != what else "")
            + (f" Size: {want['size']}." if want.get("size") else "")
            + " The player loads 24-bit 44.1/48 kHz mono WAV IRs into a multi-effects unit.")


def _parse(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Claude didn't return a list of packs")
    data = json.loads(text[start:end + 1])
    packs = []
    for p in data.get("packs") or []:
        url = str(p.get("url", ""))
        lic = p.get("license", "free")
        if not re.match(r"https?://", url) or lic not in ("free", "free-to-share"):
            continue                      # no link, or not free: not for this list
        packs.append({
            "id": re.sub(r"[^a-z0-9-]+", "-", str(p.get("id") or p.get("name", "pack")).lower())[:60],
            "name": str(p.get("name", ""))[:120], "maker": str(p.get("maker", ""))[:80], "url": url[:300],
            "license": lic, "license_note": str(p.get("license_note", ""))[:300],
            "cab": str(p.get("cab", ""))[:160], "match": "exact" if p.get("match") == "exact" else "close",
            "why": str(p.get("why", ""))[:300], "formats": str(p.get("formats", ""))[:120],
            "signup": bool(p.get("signup")), "found_online": True,
        })
    return {"packs": packs[:5], "summary": str(data.get("summary", ""))[:600]}


def search(want: dict, words: str = "", log=lambda *a: None) -> dict:
    """{packs, summary, at, cached}: free IR packs for the wanted cab, from the web."""
    hit = cached(want)
    if hit:
        return {**hit, "cached": True}
    import anthropic
    sys.path.insert(0, str(ROOT / "recipe"))
    from generate import load_env
    load_env()
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": _ask(want, words)}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 8},
             {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 8}]
    for _ in range(MAX_ROUNDS):
        r = client.beta.messages.create(
            model=MODEL, max_tokens=8000, system=SYSTEM, messages=messages, tools=tools,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        log(f"  {r.stop_reason}: {r.usage.input_tokens} in, {r.usage.output_tokens} out")
        if r.stop_reason == "pause_turn":          # long server-tool work: let it carry on
            messages = [messages[0], {"role": "assistant", "content": r.content}]
            continue
        if r.stop_reason == "refusal":
            raise ValueError("Claude declined this search")
        text = "".join(b.text for b in r.content if b.type == "text")
        result = {**_parse(text), "at": time.time(), "want": want}
        _save(want, result)
        return {**result, "cached": False}
    raise ValueError("the search took too long; try again")


# --- background jobs for the website --------------------------------------------------
_jobs: dict[str, dict] = {}


def start(want: dict, words: str) -> dict:
    """Start (or join) a search for this cab; returns its job."""
    key = _key(want)
    hit = cached(want)
    if hit:
        return {"job": key, "status": "done", **hit, "cached": True}
    with _lock:
        job = _jobs.get(key)
        if job and job["status"] == "running":
            return {"job": key, **job}
        job = _jobs[key] = {"status": "running", "started": time.time()}

    def run():
        try:
            job.update(status="done", **search(want, words))
        except Exception as e:  # noqa: BLE001  shown to the player as a message
            job.update(status="error", error=_plain_error(e))

    threading.Thread(target=run, daemon=True).start()
    return {"job": key, **job}


def status(key: str) -> dict:
    job = _jobs.get(key)
    if not job:
        hit = _load_cache().get(key)
        return {"job": key, "status": "done", **hit, "cached": True} if hit else {"job": key, "status": "unknown"}
    return {"job": key, **job}


def _plain_error(e: Exception) -> str:
    try:
        import anthropic
    except ImportError:
        return str(e)
    if isinstance(e, anthropic.AuthenticationError):
        return "Claude rejected the API key; check it in .env."
    if isinstance(e, anthropic.RateLimitError):
        return "Claude is busy (rate limited); try again in a minute."
    if isinstance(e, anthropic.APIConnectionError):
        return "Couldn't reach Claude; check the internet connection."
    if isinstance(e, anthropic.APIStatusError):
        if "credit balance" in str(e.message).lower():
            return "The Claude API account has no credits, so the online search can't run."
        return f"Claude returned an error ({e.status_code})."
    return str(e) or "the search failed"


def main(args: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gear")
    ap.add_argument("--family")
    ap.add_argument("--group")
    ap.add_argument("--size")
    a = ap.parse_args(args)
    want = {k: v for k, v in vars(a).items() if v}
    print(json.dumps(search(want, log=print), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
