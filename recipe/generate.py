"""Plain-language tone request -> tone recipe (recipe/schema.json), using Claude.

Usage:
  python recipe/generate.py "U2 chime for my Strat, delay at 128 bpm"
         [--guitar strat-mex-pickups] [--pickup bridge] [--firmware 4.0]
         [-o recipe.json] [--prst] [--effort medium] [--bpm 72]

  --prst   also write the Ampero patch (ampero/write.py) next to the recipe.
  --bpm    song tempo; overrides whatever tempo Claude picked (recipe/tempo.py).

Credentials: ANTHROPIC_API_KEY from the environment, or from a .env file in the
project root (git-ignored), or an `ant auth login` profile.

How it works: one Messages API call with structured output (the recipe schema,
minus the constraints the API doesn't accept) returns a recipe. The recipe is then
checked with recipe/validate.py; if that finds errors, they go back to Claude for
a corrected version (at most two rounds). The system prompt carries the gear
taxonomy, the guitar profiles and the Ampero model list, so Claude names families
that exist; it is the same on every call and is cached.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "ampero"))
from validate import SCHEMA, TAXONOMY, schema_errors, tone_checks  # noqa: E402

MODEL = "claude-opus-5-5"
MAX_REPAIRS = 2
PROFILES = json.loads((ROOT / "guitars" / "profiles.json").read_text(encoding="utf-8"))
EXAMPLES = sorted((ROOT / "recipe" / "examples").glob("*.json"))
# JSON Schema keywords structured outputs don't accept; validate.py still checks them afterwards.
UNSUPPORTED = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength",
               "maxLength", "pattern", "minItems", "maxItems", "uniqueItems", "default", "$schema", "$id"}


def load_env() -> None:
    """Read KEY=value lines from ROOT/.env into the environment (existing variables win)."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*", line)
        if m and not line.lstrip().startswith("#"):
            os.environ.setdefault(m.group(1), m.group(2).strip("'\""))


def output_schema() -> dict:
    """The recipe schema in the form structured outputs accepts."""
    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in UNSUPPORTED}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node
    s = strip(copy.deepcopy(SCHEMA))
    s["properties"].pop("adapted_for", None)  # set by guitars/profile.py, never by the generator
    s["properties"].pop("history", None)      # set by recipe/fix.py
    return s


def device_models(firmware: str) -> str:
    """Ampero models, one line each, grouped by type: what families exist on the device."""
    from prst import load_catalog
    lines, by_type = [], {}
    for slot, module in load_catalog(firmware).items():
        if slot in ("FX2", "FX3"):  # same list as FX1
            continue
        for m in module["models"]:
            t = m.get("tags", {})
            bits = [t.get("family") or "-"]
            if "gain" in t:
                bits.append(f"gain {t['gain']}")
            if t.get("group"):
                bits.append(t["group"])
            if t.get("voicing"):
                bits.append("/".join(t["voicing"]))
            based = f" ~ {m['based_on']}" if m.get("based_on") else ""
            by_type.setdefault(t.get("type", "?"), []).append(f"  {m['name']}{based} [{', '.join(bits)}]")
    for typ in sorted(by_type):
        lines.append(f"{typ}:")
        lines += by_type[typ]
    return "\n".join(lines)


def guitar_profiles() -> str:
    out = []
    for gid, g in PROFILES["guitars"].items():
        out.append(f"- {gid}: {g['name']}; positions {', '.join(g['positions'])}; default {g['default_pickup']}")
    return "\n".join(out)


def system_prompt(firmware: str) -> str:
    examples = "\n\n".join(p.read_text(encoding="utf-8") for p in EXAMPLES)
    return f"""You design guitar tones as device-neutral tone recipes. Your output is one recipe as JSON; a program then turns it into a patch file for the player's multi-effects unit and adapts it to their guitar.

How to write a recipe:
- Describe the tone the player asked for: the real gear lineage in `match` (gear, family, group, gain, voicing), knob settings in `settings`, and one plain line in `why` per block saying what the block does for this tone.
- Settings are for a reference pickup: a medium-output passive humbucker. Do not compensate for the player's guitar yourself; the adapter shifts gain, EQ and gate for the chosen guitar and pickup. Do pick the pickup position that suits the tone.
- Knobs are 0-100 with 50 at noon. Use `division` with `tempo.bpm` for rhythmic delays (`1/8.` = dotted eighth); set tempo.source to "song" when the player gave a tempo or the song's tempo is well known, else "default" with 120.
- `importance`: core = the tone falls apart without it; supporting = clearly audible; optional = nice to have. Devices with fewer slots drop optional blocks first.
- Keep the chain to what a compact unit holds: at most 3 pedal-type effects (drive, boost, compressor, wah, modulation, pitch) plus amp, cab, noise gate, one EQ, one delay and one reverb.
- Put a footswitch or expression-pedal job in `controls` when the request implies one (a solo boost, swells, wah), and make blocks that start off `"enabled": false`.
- Families are lineage slugs (fender-blackface, vox-ac30, tube-screamer, ...). Prefer a family that exists in the device list below when it is a fair stand-in; if the right gear isn't there, still name the right family and say in `why` what a stand-in will lose.
- When the request names a song or artist, aim for the recorded tone and add it to `intent.references`. If something about the request is ambiguous, choose the most common reading and say so in `notes`.
- guitar.profile must be one of the profile ids below, or leave `guitar` out if the request names none and none was given.

Gear taxonomy (types, gain scale, amp/cab groups, voicing words, delay/reverb families):
{json.dumps(TAXONOMY, ensure_ascii=False)}

Player's guitars (profile ids):
{guitar_profiles()}

Target device: Hotone Ampero MP-100, firmware {firmware}. Models by type: name ~ real gear [family, gain, group, voicing]:
{device_models(firmware)}

Example recipes:
{examples}"""


def user_prompt(request: str, guitar: str | None, pickup: str | None) -> str:
    parts = [f"Tone request: {request}"]
    if guitar:
        parts.append(f"Guitar profile: {guitar}" + (f", pickup: {pickup}" if pickup else ""))
    return "\n".join(parts)


def _text(response) -> str:
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("the recipe was cut off (max_tokens); try a simpler request")
    return next(b.text for b in response.content if b.type == "text")


def generate(request: str, guitar: str | None = None, pickup: str | None = None,
             firmware: str = "4.0", effort: str = "medium", log=print) -> tuple[dict, list[str]]:
    """Returns (recipe, warnings). Raises if no valid recipe after the repair rounds."""
    import anthropic

    load_env()
    if guitar and guitar not in PROFILES["guitars"]:
        raise ValueError(f"unknown guitar {guitar!r}; known: {', '.join(PROFILES['guitars'])}")
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": user_prompt(request, guitar, pickup)}]
    params = dict(
        model=MODEL,
        max_tokens=16000,
        system=[{"type": "text", "text": system_prompt(firmware), "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": output_schema()}},
        # On a safety decline the API retries on a fallback model inside the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    for attempt in range(MAX_REPAIRS + 1):
        response = client.beta.messages.create(messages=messages, **params)
        u = response.usage
        log(f"  call {attempt + 1}: {u.input_tokens} in (+{u.cache_read_input_tokens or 0} cached), "
            f"{u.output_tokens} out")
        text = _text(response)
        recipe = json.loads(text)
        if guitar:  # the caller's choice wins over Claude's
            recipe.setdefault("guitar", {})["profile"] = guitar
            if pickup:
                recipe["guitar"]["pickup"] = pickup
        errors = schema_errors(recipe, SCHEMA)
        warnings: list[str] = []
        if not errors:
            errors, warnings = tone_checks(recipe)
        if not errors:
            return recipe, warnings
        log(f"  recipe has {len(errors)} problem(s); asking for a fix")
        messages += [
            {"role": "assistant", "content": response.content},
            {"role": "user", "content": "The recipe failed validation:\n- " + "\n- ".join(errors)
                                        + "\nReturn the corrected recipe."},
        ]
    raise ValueError("no valid recipe after repairs:\n  " + "\n  ".join(errors))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "recipe"


def main(args: list[str]) -> int:
    import anthropic

    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default

    make_prst = "--prst" in args
    args = [a for a in args if a != "--prst"]
    guitar, pickup, out = opt("--guitar"), opt("--pickup"), opt("-o")
    firmware, effort = opt("--firmware", "4.0"), opt("--effort", "medium")
    bpm = opt("--bpm")
    if bpm:
        from tempo import check_bpm
        try:
            check_bpm(float(bpm))
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    if len(args) != 1:
        print(__doc__)
        return 2
    print("asking Claude for a recipe...")
    try:
        recipe, warnings = generate(args[0], guitar, pickup, firmware, effort)
    except anthropic.AuthenticationError:
        print("error: the API key was rejected; check ANTHROPIC_API_KEY or .env", file=sys.stderr)
        return 1
    except anthropic.RateLimitError:
        print("error: rate limited even after retries; try again shortly", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as e:
        print(f"error: API returned {e.status_code}: {e.message} (request {e.request_id})", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("error: couldn't reach the API; check the internet connection", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if bpm:
        from tempo import retempo
        recipe, tempo_changes = retempo(recipe, float(bpm))
        warnings = [f"warning: {w}" for w in warnings] + tempo_changes
    else:
        warnings = [f"warning: {w}" for w in warnings]
    path = Path(out) if out else ROOT / "recipe" / "generated" / f"{_slug(recipe['name'])}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recipe, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path}: {recipe['name']}")
    if recipe.get("description"):
        print(f"  {recipe['description']}")
    for w in warnings:
        print(f"  {w}")
    if make_prst:
        from write import write
        res = write(recipe, firmware)
        prst = path.with_suffix(".prst")
        prst.write_bytes(res.data)
        path.with_suffix(".txt").write_text(res.report() + "\n", encoding="utf-8")
        print(f"wrote {prst}")
        print(res.report())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
