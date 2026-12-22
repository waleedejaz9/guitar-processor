"""Website logic for #14: device + firmware + guitar + a tone (saved, or described in words) -> patch.

  library()                 saved tones the page can offer (recipe/library/**, recipe/examples)
  guitars()                 guitar profiles and their pickup positions
  claude_ready()            whether a described tone can go to Claude (an API key is configured)
  make(spec)                -> {file, name, recipe, report, breakdown}

spec: {"tone": {"saved": "<library id>"} or {"request": "<words>"},
       "guitar": "<profile id>", "pickup": "<position>" (optional: the tone's own choice),
       "firmware": "4.0", "device": "ampero", "bpm": 72 (optional), "fix": "a bit harsh" (optional)}
"""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("ampero", "recipe", "guitars", "web"):
    sys.path.insert(0, str(ROOT / d))
import patch_api  # noqa: E402
from library import brief  # noqa: E402
from fix import fix_recipe, known_words  # noqa: E402
from profile import PROFILES, REFERENCE, adapt, closest_position, describe_position, move  # noqa: E402
from tempo import check_bpm, retempo  # noqa: E402

def _bpm_number(v) -> float:
    """The tempo as a number, with a plain message for text like 'abc' (not Python's own)."""
    try:
        bpm = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"the tempo must be a number of beats per minute (40-250), not {str(v)[:20]!r}") from None
    if bpm != bpm:                       # NaN
        raise ValueError("the tempo must be a number of beats per minute (40-250)")
    return bpm

import translate as tr  # noqa: E402  (recipe/translate.py)
from write import SLOT_NAMES, write  # noqa: E402

sys.path.insert(0, str(ROOT))
from zoom import sysex as zoom_sysex  # noqa: E402
from zoom import write as zoom_write  # noqa: E402
from podgo import pgp  # noqa: E402
from podgo import write as podgo_write  # noqa: E402
from ir import suggest as ir_suggest  # noqa: E402

DEVICES = [
    {"id": "ampero", "name": "Hotone Ampero MP-100", "ready": True, "firmwares": ["4.0", "4.1"]},
    {"id": "zoom-g1x-on", "name": "Zoom G1X On", "ready": True, "zoom": "g1xon"},
    {"id": "zoom-g1-on", "name": "Zoom G1 On", "ready": True, "zoom": "g1on"},
    {"id": "podgo", "name": "Line 6 POD Go", "ready": True, "podgo": "podgo", "name_max": pgp.NAME_MAX},
]
# Gear the site can read patches from but not write for (Translate step 1 only).
SOURCES = [
    {"id": "helix", "name": "Line 6 Helix / HX", "ext": ".hlx",
     "note": "Helix Floor, LT, Rack, HX Stomp and Helix Native presets (.hlx), exported from HX Edit or the plugin"},
]
LIBRARY_DIRS = [ROOT / "recipe" / "library", ROOT / "recipe" / "examples"]
MAX_REQUEST = 1000


@lru_cache(maxsize=1)
def _library() -> dict[str, tuple[Path, dict]]:
    out = {}
    for base in LIBRARY_DIRS:
        for f in sorted(base.rglob("*.json")):
            r = json.loads(f.read_text(encoding="utf-8"))
            out[f.relative_to(ROOT / "recipe").with_suffix("").as_posix()] = (f, r)
    return out


def library() -> list[dict]:
    items = []
    for key, (f, r) in _library().items():
        g = r.get("guitar", {})
        look = brief(json.dumps(r))
        items.append({"character": look.get("character") or "", "chain": look.get("chain", []), "bpm": look.get("bpm"),
"id": key, "name": r["name"], "description": r.get("description", ""),
                      "styles": r.get("intent", {}).get("styles", []), "role": r.get("intent", {}).get("role"),
                      "pickup": g.get("pickup"),
                      "written_for": PROFILES["guitars"].get(g.get("profile"), {}).get("name"),
                      "group": f.parent.name if f.parent.name != "examples" else "examples"})
    return items


def _shape(g: dict) -> str:
    """Which drawing the page uses for a guitar: tele, strat or superstrat (pointy, humbuckers)."""
    words = g["name"].lower()
    if "tele" in words:
        return "tele"
    if "strat" in words and "super" not in words:
        return "strat"
    if any(w in " ".join(g["pickups"].values()).lower() for w in ("humbuck", "emg", "active")):
        return "superstrat"
    return "strat"


def guitars() -> list[dict]:
    return [{"id": k, "name": v["name"], "positions": list(v["positions"]), "default_pickup": v["default_pickup"],
             "pickups": v["pickups"], "shape": _shape(v), "look": v.get("look", {})}
            for k, v in PROFILES["guitars"].items()]


# Claude Code on this computer stands in for the API when no key is set, but only while the
# server listens on this computer alone: it runs on the owner's own Claude login, which is for
# their own use, not for serving other people. server.py sets this from --host.
LOCAL_SERVER = True


def claude_backend() -> str | None:
    """'claude-code' (CLI on this machine, local server only), 'api' (key in .env) or None."""
    from generate import claude_code_path, load_env
    load_env()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    local_cli = LOCAL_SERVER and claude_code_path()
    # On a local server Claude Code comes first (no API credit needed); PATCHLAB_CLAUDE=api picks the key.
    if local_cli and os.environ.get("PATCHLAB_CLAUDE", "").lower() != "api":
        return "claude-code"
    return "api" if has_key else None


def claude_ready() -> bool:
    return claude_backend() is not None


YOUTUBE = re.compile(r"https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?[^\s]*v=|shorts/|live/)|youtu\.be/)[\w-]{6,}[^\s]*")


def youtube_title(url: str) -> tuple[str, str]:
    """(title, channel) of a YouTube video from YouTube's public oEmbed endpoint. No audio or video is fetched."""
    from urllib.parse import quote
    from urllib.request import Request, urlopen
    req = Request("https://www.youtube.com/oembed?format=json&url=" + quote(url, safe=""),
                  headers={"User-Agent": "PatchLab/1.0"})
    data = None
    for wait in (12, 20):  # one retry: the first connection is sometimes slow
        try:
            with urlopen(req, timeout=wait) as r:
                data = json.loads(r.read(200_000).decode("utf-8"))
            break
        except Exception:
            continue
    if not isinstance(data, dict):
        raise ValueError("Couldn't read that YouTube link (is the video public?). "
                         "Name the song and artist in words instead.") from None
    clean = lambda v: re.sub(r"[\x00-\x1f]", " ", str(v or "")).strip()[:200]
    return clean(data.get("title")), clean(data.get("author_name"))


def expand_links(request: str) -> tuple[str, list[str]]:
    """Swap YouTube links in a request for the video's title and channel."""
    notes = []
    def swap(m):
        title, channel = youtube_title(m.group(0))
        notes.append(f"YouTube: '{title}' from {channel}")
        return f'the YouTube video "{title}" (channel: {channel})'
    return YOUTUBE.sub(swap, request), notes


def _from_claude(request: str, guitar: str, pickup: str | None, firmware: str) -> tuple[dict, list[str]]:
    import anthropic
    from generate import ClaudeCodeError, generate
    backend = claude_backend()
    if not backend:
        raise ValueError("Describing a tone in words needs Claude: set up an API key, or install Claude Code "
                         "on the computer running this site. Pick a saved tone instead.")
    try:
        return generate(request, guitar, pickup, firmware, log=lambda *a: None, backend=backend)
    except ClaudeCodeError as e:
        raise ValueError(str(e)) from None
    except anthropic.AuthenticationError:
        raise ValueError("Claude rejected the API key; check it in .env.") from None
    except anthropic.RateLimitError:
        raise ValueError("Claude is busy (rate limited); try again in a minute.") from None
    except anthropic.APIStatusError as e:
        if "credit balance" in str(e.message).lower():
            raise ValueError("Claude can't make tones right now: the API account has no credits. "
                             "Pick a saved tone instead, or add credits.") from None
        raise ValueError(f"Claude returned an error ({e.status_code}): {e.message}") from None
    except anthropic.APIConnectionError:
        raise ValueError("Couldn't reach Claude; check the internet connection.") from None


FIX_WORDS = known_words()


def quick_fix(recipe: dict, complaint: str) -> tuple[dict, list[str]]:
    """The recipe quick fix, with a message the page can show when nothing matches."""
    try:
        r, changes, _ = fix_recipe(recipe, complaint)
    except ValueError:
        raise ValueError(f"The quick fix doesn't understand '{complaint}'. It knows: {FIX_WORDS} "
                         f"(add 'a bit' or 'very').") from None
    return r, changes


def make(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ValueError("send an object")
    device = spec.get("device", "ampero")
    dev = next((d for d in DEVICES if d["id"] == device), None)
    if not dev:
        raise ValueError(f"unknown device {device!r}")
    if not dev["ready"]:
        raise ValueError(f"{dev['name']} isn't supported yet: {dev['note']}")
    firmware = str(spec.get("firmware", "4.0"))
    if "firmwares" in dev and firmware not in dev["firmwares"]:
        raise ValueError(f"unknown firmware {firmware!r}; known: {', '.join(dev['firmwares'])}")
    guitar = spec.get("guitar")
    if guitar not in PROFILES["guitars"]:
        raise ValueError("pick one of your guitars")
    pickup = spec.get("pickup") or None
    if pickup and pickup not in PROFILES["guitars"][guitar]["positions"]:
        raise ValueError(f"that guitar has no {pickup!r} position")
    bpm = spec.get("bpm")
    if bpm not in (None, ""):
        bpm = _bpm_number(bpm)
        check_bpm(bpm)
    else:
        bpm = None

    tone = spec.get("tone") or {}
    notes: list[str] = []
    if isinstance(tone.get("saved"), str):
        hit = _library().get(tone["saved"])
        if not hit:
            raise ValueError("unknown saved tone")
        recipe = copy.deepcopy(hit[1])
        notes.append(f"Saved tone '{recipe['name']}'")
    elif isinstance(tone.get("request"), str) and tone["request"].strip():
        request = tone["request"].strip()
        if len(request) > MAX_REQUEST:
            raise ValueError(f"keep the description under {MAX_REQUEST} characters")
        asked, link_notes = expand_links(request)
        recipe, warnings = _from_claude(asked, guitar, pickup, firmware)
        notes.append(f"Made by Claude from: {request}")
        notes += link_notes
        notes += [f"Claude's recipe: {w}" for w in warnings]
    else:
        raise ValueError("pick a saved tone or describe the tone you want")

    g = recipe.setdefault("guitar", {})
    # Compare with the guitar the tone was written for, or the one the player last made it on.
    was = spec.get("compare_guitar") if isinstance(spec.get("compare_guitar"), dict) else None
    was = (was or {}).get("profile") in PROFILES["guitars"] and was or (
        {"profile": g["profile"], "pickup": g.get("pickup")} if g.get("profile") in PROFILES["guitars"] else None)
    base_recipe = copy.deepcopy(recipe)
    if g.get("profile") not in (None, guitar):
        notes.append(f"Tone was set up on {PROFILES['guitars'].get(g['profile'], {}).get('name', g['profile'])}; "
                     f"adapted to your {PROFILES['guitars'][guitar]['name']}")
    g["profile"] = guitar
    g["pickup"], note = closest_position(guitar, pickup or g.get("pickup"))
    if note:
        notes.append(note)
    if spec.get("fix"):
        name = recipe["name"]
        recipe, changes = quick_fix(recipe, str(spec["fix"]))
        recipe["name"] = name  # a new patch, not a new version of one
        notes.append(f"Quick fix '{spec['fix']}': " + "; ".join(changes))
    if bpm:
        recipe, changes = retempo(recipe, bpm, "song")
        notes += changes[1:]
    out = _build(dev, recipe, notes, g["pickup"], spec, firmware)
    if was:
        out["guitar_compare"] = compare_guitars(base_recipe, was, {"profile": guitar, "pickup": g["pickup"]})
    return out


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compare_guitars(recipe: dict, a: dict, b: dict) -> dict | None:
    """The same tone set up for guitar a and for guitar b: every setting that differs, in plain lines
    ("amp gain 43 -> 60"), plus why each guitar needs what it gets. None when it's the same guitar and pickup."""
    sides = []
    for g in (a, b):
        r = copy.deepcopy(recipe)
        r.pop("adapted_for", None)
        pickup, _ = closest_position(g["profile"], g.get("pickup") or None)
        r["guitar"] = {"profile": g["profile"], "pickup": pickup}
        ad, _ = adapt(r)
        words, pos, _ = describe_position(g["profile"], pickup)
        name = PROFILES["guitars"][g["profile"]]["name"].split(" (")[0]
        sides.append({"recipe": ad, "profile": g["profile"], "pickup": pickup, "name": name, "words": words,
                      "output_db": pos["output_db"], "noise": pos["noise"], "why": pos.get("why", "")})
    x, y = sides
    if (x["profile"], x["pickup"]) == (y["profile"], y["pickup"]):
        return None
    blocks_x = {bl["id"]: bl for bl in x["recipe"]["chain"]}
    lines: list[str] = []
    for bl in y["recipe"]["chain"]:
        old = blocks_x.get(bl["id"])
        if old is None:
            lines.append(f"added {bl['id']} ({bl['type']}): {bl.get('why', '')}".rstrip(": "))
            continue
        so, sn = old.get("settings", {}), bl.get("settings", {})
        for k, v in sn.items():
            if k != "bands" and _num(v) and _num(so.get(k)) and so[k] != v:
                lines.append(f"{bl['id']} {k} {so[k]:g} -> {v:g}")
        bo = {e["freq_hz"]: e["gain_db"] for e in so.get("bands", [])}
        bn = {e["freq_hz"]: e["gain_db"] for e in sn.get("bands", [])}
        for f in sorted(set(bo) | set(bn)):
            if bo.get(f, 0) != bn.get(f, 0):
                hz = f"{f / 1000:g} kHz" if f >= 1000 else f"{f:g} Hz"
                lines.append(f"{bl['id']} {hz} {bo.get(f, 0):+g} dB -> {bn.get(f, 0):+g} dB")
    ids_y = {bl["id"] for bl in y["recipe"]["chain"]}
    lines += [f"removed {i}: not needed on this guitar" for i in blocks_x if i not in ids_y]
    diff = y["output_db"] - x["output_db"]
    why = []
    if diff:
        why.append(f"{y['words'][0].upper() + y['words'][1:]} is {abs(diff):g} dB {'hotter' if diff > 0 else 'weaker'} "
                   f"than {x['words']}, so drive and amp gain go {'down' if diff > 0 else 'up'} to keep the same saturation.")
    for s in (x, y):
        if s["why"]:
            why.append(f"{s['name']} {s['pickup']}: {s['why']}")
    if x["noise"] != y["noise"]:
        why.append(f"Noise: {x['noise']} on the {x['name']}, {y['noise']} on the {y['name']}, so the gate moves.")
    pick = lambda s: {"profile": s["profile"], "pickup": s["pickup"], "name": s["name"]}
    return {"from": pick(x), "to": pick(y), "changes": lines, "why": why}


FLAG_WORDS = {"near": "same kind of effect, different model", "other": "stand-in: this device has no such effect"}


def _flag_level(block: dict, matched: list[str]) -> str | None:
    """How far a placed model is from what the recipe block asked for: None (fine), 'near' or 'other'."""
    if "type" not in matched and block["type"] not in ("graphic-eq", "parametric-eq"):
        return "other"
    want = block.get("match", {})
    if want.get("gear") and "gear" not in matched and "family" not in matched:
        return "near"
    if not want.get("gear") and want.get("family") and "family" not in matched:
        return "near"
    return None


def _mark_unapplied(changes: list[str], dropped: list[str]) -> list[str]:
    """Guitar adjustments name the block they touch ("guitar-eq: ...", "added guitar-gate ..."); a block
    that was left out for lack of room didn't get its adjustment, so say so instead of listing it as done."""
    gone = {d.split(" (", 1)[0].strip() for d in dropped or []}
    out = []
    for c in changes or []:
        m = re.match(r"(?:added )?([a-z0-9-]+)[: ]", c)
        out.append(f"{c} (not applied: {m.group(1)} was left out, no room for it)" if m and m.group(1) in gone else c)
    return out


def flag_blocks(out: dict, recipe: dict, levels: dict[str, str] | None = None,
                origins: dict[str, str] | None = None) -> None:
    """Mark report blocks that aren't what the tone asked for, so the page can highlight them.
    levels (part id -> translate level) wins when given; otherwise the match tags decide."""
    by_id = {b["id"]: b for b in recipe.get("chain", [])}
    for b in out["report"]["blocks"]:
        if levels is not None:
            lvl = levels.get(b["part"])
            lvl = lvl if lvl in ("near", "other") else None
        else:
            blk = by_id.get(b["part"])
            lvl = _flag_level(blk, b.get("matched") or []) if blk else None
        b["flag"] = lvl
        b["flag_words"] = FLAG_WORDS.get(lvl)
        if lvl and origins and origins.get(b["part"]):
            b["flag_words"] += f" (stands in for the {origins[b['part']]})"


def _build(dev: dict, recipe: dict, notes: list[str], pickup: str | None, spec: dict, firmware: str) -> dict:
    """Recipe -> the device's patch and report (shared by make and translate)."""
    out = _build_one(dev, recipe, notes, pickup, spec, firmware)
    flag_blocks(out, recipe)
    _plain_report(out["report"])
    out["dial"] = dial(out)
    return out


def _dial_knob(k: dict) -> dict:
    return {"name": k["name"], "display": k.get("display"), "value": k.get("value"),
            "min": k.get("min"), "max": k.get("max"), "options": k.get("options")}


def dial(out: dict) -> list[dict]:
    """Every block with its knobs as the device shows them: the same table for every device, so a
    player can dial the patch in by hand or check it after loading."""
    import device_edit
    try:
        if out.get("breakdown"):
            blocks = out["breakdown"]["blocks"]
        elif out.get("pgp"):
            blocks = device_edit.describe(base64.b64decode(out["pgp"]), "podgo")["blocks"]
        elif out.get("zoom"):
            data = json.dumps({"patch": out["zoom"], "recipe": {"guitar": out["recipe"].get("guitar")}}).encode()
            blocks = device_edit.describe(data, "zoom")["blocks"]
        else:
            return []
    except Exception:            # the table is a convenience: never fail the patch over it
        return []
    return [{"slot": b["slot"], "role": b.get("role"), "model": b.get("model"), "on": b.get("on", True),
             "type": b.get("type"), "based_on": b.get("based_on"), "category": b.get("category"),
             "knobs": [_dial_knob(k) for k in b.get("knobs", []) if k.get("display") not in (None, "")]}
            for b in blocks if b.get("model") and b.get("model") != "(none)"]


# The engine's notes are written for the command line; players get them in plain words.
PLAIN_IDS = {"guitar-eq": "the guitar EQ", "guitar-gate": "the guitar noise gate", "fxloop": "the FX loop",
             "fx-loop": "the FX loop", "user-ir": "the IR"}
PLAIN_KEYS = {"mic_position": "mic position", "mic_distance": "mic distance", "low_cut_hz": "low cut (Hz)",
              "high_cut_hz": "high cut (Hz)", "early_reflections": "early reflections", "mic": "mic"}
PLAIN_RULES = [
    (re.compile(r"^patch volume (\S+) \(location in the file not known yet\)$"),
     lambda m: f"Patch volume: set the patch level to {m.group(1)} on the device by hand (the site can't write it yet)."),
    (re.compile(r"^wanted family (\S+): (.+) needs firmware (\S+?)\+?$"),
     lambda m: f"A closer match ({m.group(2)}) needs firmware {m.group(3)} or newer."),
]


def plain(text: str) -> str:
    if not isinstance(text, str):
        return text
    for rx, fn in PLAIN_RULES:
        m = rx.match(text)
        if m:
            return fn(m)
    for k, v in PLAIN_KEYS.items():
        text = re.sub(rf"\b{k}\b", v, text)
    for k, v in PLAIN_IDS.items():
        text = re.sub(rf"(?<![\w-]){re.escape(k)}(?![\w-])", v, text)
    return text[:1].upper() + text[1:] if text else text


def _plain_report(rep: dict) -> None:
    for key in ("notes", "by_hand", "guitar_changes", "dropped"):
        if isinstance(rep.get(key), list):
            rep[key] = [plain(x) for x in rep[key]]
    for b in rep.get("blocks", []):
        if isinstance(b.get("notes"), list):
            b["notes"] = [plain(x) for x in b["notes"]]


def _build_one(dev: dict, recipe: dict, notes: list[str], pickup: str | None, spec: dict, firmware: str) -> dict:
    if not spec.get("name") and "zoom" not in dev and "podgo" not in dev and (
            len(recipe.get("name", "")) > patch_api.NAME_MAX or recipe.get("short_name")):
        spec = {**spec, "name": zoom_write.patch_name(recipe, patch_api.NAME_MAX)}   # not cut mid-word
    if spec.get("name"):
        name = str(spec["name"]).strip()
        limit = zoom_write.NAME_MAX if "zoom" in dev else pgp.NAME_MAX if "podgo" in dev else patch_api.NAME_MAX
        if not name or len(name) > limit or not all(" " <= ch <= "~" for ch in name):
            raise ValueError(f"the patch name can have 1-{limit} characters: English letters, numbers, spaces and simple symbols (the unit's screen can't show accents, emoji or other alphabets)")
        recipe["name"] = name
    if "zoom" in dev:
        out = _make_zoom(dev, recipe, notes, pickup, spec)
        out["irs"] = ir_suggest.for_recipe(recipe, "zoom")
        return out
    if "podgo" in dev:
        out = _make_podgo(dev, recipe, notes, pickup, spec)
        out["irs"] = ir_suggest.for_recipe(recipe, "podgo")
        if not spec.get("keep_result"):
            out.pop("_res")
        return out
    res = write(recipe, firmware, None, False)
    breakdown = {**patch_api.describe(res.data, firmware), **patch_api.DEVICE_INFO}
    used = {SLOT_NAMES[c.slot] for c in res.choices}
    for b in breakdown["blocks"]:
        if b["slot"] not in used:
            b["unused"] = True
            b["sentence"] = "Not used by this tone; left off."
    breakdown["summary"] = patch_api.summary(breakdown["blocks"], breakdown["tempo"], breakdown["controls"])
    return {
        "file": base64.b64encode(res.data).decode("ascii"),
        "name": breakdown["name"],
        "recipe": recipe,
        "report": {
            "notes": notes,
            "pickup": pickup,
            "blocks": [{"slot": SLOT_NAMES[c.slot], "part": c.block["id"], "type": c.block["type"],
                        "on": c.block.get("enabled", True), "model": c.model["name"],
                        "why": c.block.get("why"), "matched": c.matched, "notes": c.notes}
                       for c in res.choices],
            "dropped": res.dropped,
            "guitar_changes": _mark_unapplied(res.adapt_changes, res.dropped),
            "controls": res.controls,
            "by_hand": res.not_written,
        },
        "breakdown": breakdown,
        "irs": ir_suggest.for_recipe(recipe, "ampero"),
    }


def _make_zoom(dev: dict, recipe: dict, notes: list[str], pickup: str, spec: dict) -> dict:
    out = spec.get("zoom_out") or "LINE"
    res = zoom_write.write(recipe, dev["zoom"], None, out)
    data = zoom_write.to_json(res)
    return {
        "device": dev["id"],
        "name": res.patch.name,
        "recipe": recipe,
        "zoom": data["patch"],
        "report": {
            "notes": notes,
            "pickup": pickup,
            "blocks": [{"slot": f"FX{c['slot']}", "part": c["block"], "type": c["type"], "on": c["on"],
                        "model": c["model"], "why": c.get("why"), "matched": c["matched"], "notes": c["notes"]}
                       for c in res.choices],
            "dropped": res.dropped,
            "guitar_changes": _mark_unapplied(res.adapt_changes, res.dropped),
            "controls": [],
            "by_hand": res.by_hand,
        },
        "summary": zoom_summary(res),
    }


def _make_podgo(dev: dict, recipe: dict, notes: list[str], pickup: str | None, spec: dict) -> dict:
    res = podgo_write.write(recipe, None, dev["podgo"], spec.get("prefer"))
    d = pgp.describe(res.doc)
    return {
        "device": dev["id"],
        "name": d["name"],
        "recipe": recipe,
        "pgp": base64.b64encode(res.data).decode("ascii"),
        "podgo": {"firmware": d["firmware"], "tempo": d["tempo"], "dsp": res.dsp,
                  "blocks": [b for b in d["blocks"] if not b.get("empty")]},
        "report": {
            "notes": notes,
            "pickup": pickup,
            "blocks": [{"slot": f"Block {int(c['slot'][5:]) + 1}", "part": c["part"], "type": c["type"],
                        "on": c["on"], "model": c["model"], "why": c.get("why") or (
                            "POD Go's stock block (every preset has it)" if c["part"] == "(built-in)" else None),
                        "matched": c["matched"], "notes": c["notes"]}
                       for c in res.choices],
            "dropped": res.dropped,
            "guitar_changes": _mark_unapplied(res.adapt_changes, res.dropped),
            "controls": res.controls,
            "by_hand": res.by_hand,
        },
        "summary": podgo_summary(res),
        "_res": res,
    }


def podgo_summary(res) -> str:
    amp = next((c for c in res.choices if c["role"] == "amp" and c["part"] != "(built-in)"), None)
    parts = []
    if amp:
        parts.append(amp["model"] + (f" ({amp['based_on']})" if amp.get("based_on") else "") + " amp")
    others = [f"{c['model']}{'' if c['on'] else ' (off)'}" for c in res.choices
              if c is not amp and c["part"] != "(built-in)"]
    if others:
        parts.append("with " + ", ".join(others))
    free = sum(c["role"] == "free" for c in res.choices)
    return (" ".join(parts) or "No effects") + f". {free} of {pgp.FREE_SLOTS} free blocks used."


def translate(body: dict) -> dict:
    """POST /api/translate: a patch from one device -> the same tone on another, with what's missing.

    body: {"source": {"prst": "<base64>"} or {"zoom": <zoom patch>} or {"pgp": "<base64>"} or {"hlx": "<base64>"},
           "device": target,
           "firmware": "4.0" (Ampero source and/or target), "zoom_out": "LINE", "name": optional,
           "from_guitar": {"profile", "pickup"} (what the patch was set up on; optional),
           "to_guitar": {"profile", "pickup"} (move it to this guitar, #21; optional),
           "fix": "a bit harsh" (quick fix after translating; optional)}
    """
    if not isinstance(body, dict):
        raise ValueError("send an object")
    src = body.get("source")
    if not isinstance(src, dict):
        raise ValueError("source must be {prst: base64}, {zoom: patch} or {pgp: base64}")
    firmware = str(body.get("firmware", "4.0"))
    if firmware not in DEVICES[0]["firmwares"]:
        raise ValueError(f"unknown firmware {firmware!r}")
    if "prst" in src:
        data = base64.b64decode(str(src["prst"]), validate=True)
        patch_api._decode(data)  # size and format checks
        recipe, origin, notes = tr.from_ampero(data, firmware)
        source = {"device": "ampero", "name": recipe["name"]}
        drawn = {"breakdown": patch_api.describe(data, firmware)}
    elif "zoom" in src:
        recipe, origin, notes = tr.from_zoom(src["zoom"])
        source = {"device": "zoom-g1-on" if src["zoom"].get("device") == "g1on" else "zoom-g1x-on",
                  "name": recipe["name"]}
        drawn = {"zoom": src["zoom"], "recipe": {}}
    elif "pgp" in src:
        data = base64.b64decode(str(src["pgp"]), validate=True)
        if len(data) > 512 * 1024:
            raise ValueError("that file is too big to be a POD Go preset")
        recipe, origin, notes = tr.from_podgo(data)
        source = {"device": "podgo", "name": recipe["name"]}
        drawn = {"pgp": src["pgp"]}
    elif "hlx" in src:
        data = base64.b64decode(str(src["hlx"]), validate=True)
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("that file is too big to be a Helix preset")
        recipe, origin, notes = tr.from_helix(data)
        source = {"device": "helix", "name": recipe["name"]}
        drawn = None                       # no editor for Helix files: drawn from what was read
    else:
        raise ValueError("source must be {prst: base64}, {zoom: patch}, {pgp: base64} or {hlx: base64}")
    dev = next((d for d in DEVICES if d["id"] == body.get("device")), None)
    if not dev or not dev["ready"]:
        raise ValueError("pick a device to translate to")
    errors = tr.check(recipe)
    if errors:
        raise ValueError("the patch couldn't be read back cleanly: " + "; ".join(errors[:3]))
    guitar_move = None
    to_g, from_g = body.get("to_guitar") or None, body.get("from_guitar") or None
    if to_g:
        dst, dst_pickup = _guitar(to_g, "to_guitar", allow_reference=False)
        if from_g:
            src, src_pickup = _guitar(from_g, "from_guitar", allow_reference=True)
        else:
            src, src_pickup = REFERENCE, None
            notes.append("The guitar the patch was made on wasn't given: taken as a medium-output passive humbucker")
        recipe, changes, gnotes = move(recipe, src, src_pickup, dst, dst_pickup)
        guitar_move = {"from": src, "from_pickup": src_pickup, "to": dst, "to_pickup": recipe["guitar"]["pickup"],
                       "changes": changes, "notes": gnotes}
    compared = recipe                      # "what you're missing" compares the patch's own blocks
    if body.get("fix"):
        complaint = str(body["fix"]).strip()
        if len(complaint) > 200:
            raise ValueError("keep the quick fix under 200 characters")
        name = recipe["name"]
        recipe, fixed = quick_fix(recipe, complaint)
        recipe["name"] = name
        notes.append(f"Quick fix '{complaint}': " + ("; ".join(fixed) or "nothing needed changing"))
    src_name = next((d["name"] for d in DEVICES + SOURCES if d["id"] == source["device"]), source["device"])
    notes = [f"Translated from the {src_name} patch '{source['name']}'"] + notes
    spec = {"name": body.get("name") or None, "zoom_out": body.get("zoom_out")}
    if not spec["name"] and "zoom" in dev:
        spec["name"] = zoom_write.fit_name(recipe["name"])
    if not spec["name"] and "podgo" in dev:
        spec["name"] = zoom_write.fit_name(recipe["name"], pgp.NAME_MAX)
    if "podgo" in dev:
        spec["prefer"] = tr.podgo_prefer(origin)
        spec["keep_result"] = True
    out = _build(dev, recipe, notes, recipe.get("guitar", {}).get("pickup"), spec, firmware)
    if guitar_move:
        guitar_move["changes"] = [plain(x) for x in _mark_unapplied(guitar_move["changes"], out["report"]["dropped"])]
        out["report"]["guitar_changes"] = guitar_move["changes"]
    target = dev.get("zoom") or dev.get("podgo") or "ampero"
    if "podgo" in dev:
        placed = podgo_write.placed(out.pop("_res"))
    elif "zoom" in dev:
        placed = {}
        for b in out["report"]["blocks"]:
            m = zoom_write.MODELS[b["model"]]
            placed[b["part"]] = {"model": m["name"], "based_on": m.get("based_on"), "tags": m.get("tags", {})}
        amp = next((e for e in out["zoom"]["effects"] if "CAB" in e["values"]), None)
        cab = tr._cab_entry(amp["values"].get("CAB")) if amp else None
        cab_block = next((b for b in recipe["chain"] if b["type"] in ("cab", "acoustic-body", "user-ir")), None)
        if cab and cab_block:
            placed[cab_block["id"]] = {"model": cab["name"], "based_on": cab.get("description"),
                                       "tags": cab.get("tags", {})}
    else:
        cat = patch_api._catalog(firmware)
        placed = {}
        for b in out["report"]["blocks"]:
            m = next(x for x in cat[b["slot"]]["models"] if x["name"] == b["model"])
            placed[b["part"]] = {"model": m["name"], "based_on": m.get("based_on"), "tags": m.get("tags", {})}
    unreadable = [n for n in notes if any(w in n for w in ("isn't mapped yet", "no effect type known", "isn't in the model list"))]
    out["missing"] = tr.missing(compared, origin, placed, target, out["report"]["by_hand"], unreadable)
    out["missing"]["guitar"] = guitar_move
    flag_blocks(out, recipe, {r["part"]: r["level"] for r in out["missing"]["rows"]},
                {r["part"]: r["from"] for r in out["missing"]["rows"] if r.get("from")})
    out["source"] = source
    out["source_dial"] = source_dial(drawn, origin) if drawn else []
    out["translated"] = True
    return out


def _model_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\(legacy\)", "", (name or "").lower()))


def source_dial(drawn: dict, origin: dict) -> list[dict]:
    """The source patch exactly as its device shows it (every block, real knobs), for the "before"
    picture of a translation. Each block that was carried over gets the recipe part it became, so
    the page can draw a line from it to what plays it now; the rest (a POD Go's volume pedal, an
    unused FX loop, a gate) keep no part."""
    rows = dial(drawn)
    taken: set[int] = set()
    for part, o in origin.items():
        want = _model_key(o.get("model"))
        i = next((i for i, r in enumerate(rows) if i not in taken and want and _model_key(r["model"]) == want), None)
        if i is None:
            i = next((i for i, r in enumerate(rows) if i not in taken and r["slot"] == o.get("slot")), None)
        if i is not None:
            taken.add(i)
            rows[i]["part"] = part
    return rows


def _guitar(g, what: str, allow_reference: bool) -> tuple[str, str | None]:
    if not isinstance(g, dict):
        raise ValueError(f"{what} must be {{profile, pickup}}")
    pid, pickup = g.get("profile"), g.get("pickup") or None
    if allow_reference and pid == REFERENCE:
        return pid, None
    if pid not in PROFILES["guitars"]:
        raise ValueError(f"{what}: pick one of the guitars")
    if pickup is not None and pickup not in PROFILES["guitars"][pid]["positions"]:
        raise ValueError(f"{what}: that guitar has no {pickup!r} position")
    return pid, pickup


def zoom_decode(body: dict) -> dict:
    """POST /api/zoom/decode {hex}: a patch dump read from the pedal -> the patch."""
    try:
        msg = [int(h, 16) for h in str(body.get("hex", "")).split()]
    except ValueError:
        raise ValueError("hex must be space-separated bytes") from None
    if not 10 < len(msg) < 400:
        raise ValueError("that isn't a patch dump")
    patch = zoom_sysex.decode(zoom_sysex.parse_dump(msg))
    patch["device"] = "g1on" if msg[3] == 0x63 else "g1xon"
    unknown = [e["id"] for e in patch["effects"] if not e["model"]]
    return {"patch": patch, "unknown": unknown}


def zoom_plan(body: dict) -> dict:
    """POST /api/zoom/sysex: the MIDI messages that put a made patch on the pedal (see zoom/sysex.py)."""
    dev = next((d for d in DEVICES if d["id"] == body.get("device") and "zoom" in d), None)
    if dev is None:
        raise ValueError("device must be a Zoom G1 On / G1X On")
    patch = body.get("patch")
    if not isinstance(patch, dict) or not isinstance(patch.get("effects"), list):
        raise ValueError("patch must be the 'zoom' object from /api/make")
    slot = body.get("slot")
    return zoom_sysex.plan(patch, dev["zoom"], str(body.get("action") or "edit"),
                           None if slot is None else int(slot), body.get("pedal") or None)


def zoom_summary(res) -> str:
    fx = res.patch.effects
    amp = next((c for c in res.choices if c["type"] == "amp"), None)
    parts = []
    if amp:
        parts.append(f"{amp['model']}" + (f" ({amp['based_on']})" if amp.get("based_on") else "") + " amp")
    others = [f"{c['model']}{'' if c['on'] else ' (off)'}" for c in res.choices if c is not amp]
    if others:
        parts.append("with " + ", ".join(others))
    return (" ".join(parts) or "No effects") + f". {len(fx)} of 5 effect slots used."


def meta() -> dict:
    return {"devices": DEVICES, "sources": SOURCES, "guitars": guitars(), "claude": claude_ready(), "claude_via": claude_backend()}
