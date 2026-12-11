"""Patch packs: a set of tones for one guitar, written as Ampero patches laid out in banks.

Usage:
  python recipe/pack.py packs/tele-worship.json [-o patches/packs] [--bpm 72] [--firmware 4.0]

A pack file (see packs/tele-worship.json) names the guitar, an optional song tempo
and a list of patches. Each patch is either
  {"recipe": "recipe/library/worship/worship-rhythm-clean.json", ...}  a stored recipe, or
  {"request": "dreamy clean for a slow intro", ...}                    made by Claude (recipe/generate.py,
                                                                       needs API credits)
plus optional "name" (16 characters on the device), "pickup", "fixes" (quick-fix
complaints, recipe/fix.py) and "use" (a note for the player).

Output, in <out>/<pack slug>/:
  NN-<name>.prst   one patch per entry, numbered in bank order
  NN-<name>.json   the final recipe (guitar, tempo and fixes applied), to tweak or re-fix
  pack.txt         where each patch goes (bank / footswitch), what CTRL and the pedal do,
                   what to set by hand, and the pack checks

The Ampero holds 3 patches per bank, picked with footswitches 1-3. Import the files
in order into consecutive slots starting at "start_bank" (default 1).
"""
from __future__ import annotations

import copy
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "recipe"))
sys.path.insert(0, str(ROOT / "ampero"))
sys.path.insert(0, str(ROOT / "guitars"))
from fix import fix_recipe  # noqa: E402
from profile import closest_position  # noqa: E402
from tempo import check_bpm, retempo  # noqa: E402
from write import SLOT_NAMES, write  # noqa: E402

PROFILES = json.loads((ROOT / "guitars" / "profiles.json").read_text(encoding="utf-8"))
PER_BANK = 3
USER_BANKS = 33
NAME_MAX = 16
LEVEL_SPREAD = 8  # recipe output levels further apart than this get a warning


@dataclass
class PackPatch:
    index: int
    name: str
    use: str
    recipe: dict
    result: object            # write.Result
    notes: list[str] = field(default_factory=list)  # fixes / tempo / source

    @property
    def place(self) -> str:
        return f"bank {self.bank}, footswitch {self.index % PER_BANK + 1}"

    bank: int = 1


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def device_name(name: str) -> str:
    return re.sub(r"[^ -~]", "", name)[:NAME_MAX].rstrip()


def pack_errors(pack: dict) -> list[str]:
    errs = []
    if not isinstance(pack.get("name"), str) or not pack["name"].strip():
        errs.append("pack needs a name")
    if pack.get("guitar") not in PROFILES["guitars"]:
        errs.append(f"guitar must be one of {', '.join(PROFILES['guitars'])}")
    patches = pack.get("patches")
    if not isinstance(patches, list) or not patches:
        errs.append("pack needs a non-empty patches list")
        return errs
    start = pack.get("start_bank", 1)
    if not isinstance(start, int) or not 1 <= start <= USER_BANKS:
        errs.append(f"start_bank must be 1-{USER_BANKS}")
    elif start - 1 + -(-len(patches) // PER_BANK) > USER_BANKS:
        errs.append(f"{len(patches)} patches from bank {start} run past bank {USER_BANKS}")
    for i, p in enumerate(patches, 1):
        if not isinstance(p, dict) or ("recipe" in p) == ("request" in p):
            errs.append(f"patch {i}: give exactly one of 'recipe' or 'request'")
        elif "fixes" in p and not (isinstance(p["fixes"], list) and all(isinstance(f, str) for f in p["fixes"])):
            errs.append(f"patch {i}: fixes must be a list of complaints")
    return errs


def load_recipe(entry: dict, base: Path, guitar: str, firmware: str, log) -> tuple[dict, str]:
    if "recipe" in entry:
        path = Path(entry["recipe"])
        if not path.is_absolute():
            path = (ROOT / path) if (ROOT / path).exists() else (base / path)
        return json.loads(path.read_text(encoding="utf-8")), f"recipe {path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path}"
    from generate import generate  # needs the anthropic SDK and API credits
    recipe, warnings = generate(entry["request"], guitar, entry.get("pickup"), firmware, log=log)
    return recipe, "made by Claude from: " + entry["request"] + "".join(f"\n      warning: {w}" for w in warnings)


def build(pack: dict, base: Path = ROOT, bpm: float | None = None, firmware: str | None = None,
          allow_tentative: bool = False, log=lambda *a: None) -> tuple[list[PackPatch], list[str]]:
    """(patches in bank order, pack-level warnings). Raises ValueError on a bad pack or recipe."""
    errs = pack_errors(pack)
    if errs:
        raise ValueError("pack is invalid:\n  " + "\n  ".join(errs))
    firmware = firmware or pack.get("firmware", "4.0")
    bpm = bpm or pack.get("bpm")
    if bpm:
        check_bpm(bpm)
    guitar = pack["guitar"]
    start = pack.get("start_bank", 1)
    out: list[PackPatch] = []
    for i, entry in enumerate(pack["patches"]):
        try:
            recipe, source = load_recipe(entry, base, guitar, firmware, log)
            recipe = copy.deepcopy(recipe)
            notes = [source]
            g = recipe.setdefault("guitar", {})
            if g.get("profile") not in (None, guitar):
                notes.append(f"guitar {g['profile']} -> {guitar}")
            g["profile"] = guitar
            g["pickup"], note = closest_position(guitar, entry.get("pickup") or g.get("pickup"))
            if note:
                notes.append(note)
            for complaint in entry.get("fixes", []):
                recipe, changes, _ = fix_recipe(recipe, complaint)
                notes.append(f"fix '{complaint}': " + "; ".join(changes))
            if bpm:
                recipe, changes = retempo(recipe, bpm, "song")
                notes += changes[1:]
            if entry.get("name"):
                recipe["name"] = entry["name"]
            res = write(recipe, firmware, None, allow_tentative)
        except ValueError as e:
            raise ValueError(f"patch {i + 1} ({entry.get('name') or entry.get('recipe') or entry.get('request')}): {e}")
        out.append(PackPatch(i, device_name(recipe["name"]), entry.get("use", recipe.get("description", "")),
                             recipe, res, notes, bank=start + i // PER_BANK))
    return out, pack_checks(out, bpm)


def pack_checks(patches: list[PackPatch], bpm: float | None) -> list[str]:
    warn = []
    seen: dict[str, int] = {}
    for p in patches:
        if p.name in seen:
            warn.append(f"patches {seen[p.name] + 1} and {p.index + 1} are both called '{p.name}' on the device")
        seen.setdefault(p.name, p.index)
        errors = [f for f in p.result.findings if f.level == "error"]
        if errors:
            warn.append(f"{p.name}: checker errors: " + "; ".join(str(f) for f in errors))
        if p.result.dropped:
            warn.append(f"{p.name}: blocks left out: " + "; ".join(p.result.dropped))
    tempos = {p.recipe.get("tempo", {}).get("bpm", 120) for p in patches}
    if not bpm and len(tempos) > 1:
        warn.append(f"patches have different tempos ({', '.join(f'{t:g}' for t in sorted(tempos))} BPM); "
                    f"give the pack a bpm to line the delays up")
    levels = [p.recipe["output"]["level"] for p in patches if "output" in p.recipe]
    if levels and max(levels) - min(levels) > LEVEL_SPREAD:
        warn.append(f"output levels range {min(levels)}-{max(levels)}; check they're meant to differ")
    warn.append("patch volume isn't written yet: after importing, play each patch at band volume and "
                "match levels by hand (each patch's 'set by hand' list has the intended value)")
    return warn


def report(pack: dict, patches: list[PackPatch], warnings: list[str], files: list[Path]) -> str:
    profile = PROFILES["guitars"][pack["guitar"]]
    lines = [pack["name"], "=" * len(pack["name"])]
    if pack.get("description"):
        lines.append(pack["description"])
    lines += [f"Guitar: {profile.get('name', pack['guitar'])}",
              f"Tempo: {patches[0].recipe.get('tempo', {}).get('bpm', 120):g} BPM"
              + ("" if len({p.recipe.get('tempo', {}).get('bpm') for p in patches}) == 1 else " (varies)")
              + "  (tap tempo won't move the delays: Sync is left off)", ""]
    lines.append("Layout:")
    for p in patches:
        lines.append(f"  {p.place:<24} {p.name:<16}  {p.use}")
    lines.append("")
    for p, f in zip(patches, files):
        r = p.result
        lines.append(f"{p.index + 1:02d} {p.name}  ->  {f.name}  ({p.place})")
        pickup = p.recipe.get("guitar", {}).get("pickup")
        if pickup:
            lines.append(f"   pickup: {pickup}")
        for n in p.notes:
            lines.append(f"   {n}")
        lines.append("   blocks: " + ", ".join(f"{SLOT_NAMES[c.slot]} {c.model['name']}"
                                               + ("" if c.block.get("enabled", True) else " (off)")
                                               for c in r.choices))
        for c in r.controls:
            lines.append(f"   {c}")
        for n in r.not_written:
            lines.append(f"   by hand: {n}")
        problems = [str(f) for f in r.findings if f.level != "info"]
        lines.append("   checker: " + ("; ".join(problems) if problems else "no problems"))
        lines.append("")
    lines.append("Pack checks:")
    lines += [f"  - {w}" for w in warnings]
    return "\n".join(lines) + "\n"


def save(pack: dict, patches: list[PackPatch], warnings: list[str], out_dir: Path) -> Path:
    d = out_dir / slug(pack["name"])
    d.mkdir(parents=True, exist_ok=True)
    files = []
    for p in patches:
        stem = f"{p.index + 1:02d}-{slug(p.name)}"
        (d / f"{stem}.prst").write_bytes(p.result.data)
        (d / f"{stem}.json").write_text(json.dumps(p.recipe, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        files.append(d / f"{stem}.prst")
    (d / "pack.txt").write_text(report(pack, patches, warnings, files), encoding="utf-8")
    return d


def main(args: list[str]) -> int:
    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default

    allow = "--allow-tentative" in args
    args = [a for a in args if a != "--allow-tentative"]
    out, bpm, firmware = opt("-o", str(ROOT / "patches" / "packs")), opt("--bpm"), opt("--firmware")
    if len(args) != 1:
        print(__doc__)
        return 2
    src = Path(args[0])
    try:
        pack = json.loads(src.read_text(encoding="utf-8"))
        patches, warnings = build(pack, src.parent, float(bpm) if bpm else None, firmware, allow, log=print)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    d = save(pack, patches, warnings, Path(out))
    print((d / "pack.txt").read_text(encoding="utf-8"))
    print(f"wrote {len(patches)} patches to {d}")
    return 1 if any(f.level == "error" for p in patches for f in p.result.findings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
