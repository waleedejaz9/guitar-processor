"""Check device catalogs' gear tags against gear/taxonomy.json.

Usage: python gear/validate.py [catalog.json ...]   (default: every known catalog)
Exits non-zero if any model has a missing or unknown tag.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY = json.loads((ROOT / "gear" / "taxonomy.json").read_text(encoding="utf-8"))
CATALOGS = [ROOT / "ampero" / "catalog" / "ampero.json", ROOT / "zoom" / "catalog" / "g1xon.json",
            ROOT / "podgo" / "catalog" / "podgo.json"]

TYPES = {t for group in TAXONOMY["types"].values() for t in group}
GAIN_TYPES = {"amp", "overdrive", "distortion", "fuzz", "bass-drive", "boost"}
INSTRUMENTS = {"guitar", "bass", "acoustic"}
KNOWN_FIELDS = set(TAXONOMY["fields"])


def check_model(label: str, tags: dict | None) -> list[str]:
    if not tags:
        return [f"{label}: no tags"]
    errors = []
    t = tags.get("type")
    unknown = set(tags) - KNOWN_FIELDS
    if unknown:
        errors.append(f"{label}: unknown fields {sorted(unknown)}")
    if t not in TYPES:
        errors.append(f"{label}: unknown type {t!r}")
    if t in GAIN_TYPES and tags.get("gain") not in (0, 1, 2, 3, 4):
        errors.append(f"{label}: {t} needs gain 0-4")
    if t == "amp" and tags.get("group") not in TAXONOMY["amp_groups"]:
        errors.append(f"{label}: amp group {tags.get('group')!r} not in amp_groups")
    if t in ("cab", "acoustic-body", "user-ir") and tags.get("group") not in TAXONOMY["cab_groups"]:
        errors.append(f"{label}: cab group {tags.get('group')!r} not in cab_groups")
    if t == "delay" and tags.get("family") not in TAXONOMY["delay_families"]:
        errors.append(f"{label}: delay family {tags.get('family')!r} not in delay_families")
    if t == "reverb" and tags.get("family") not in TAXONOMY["reverb_families"]:
        errors.append(f"{label}: reverb family {tags.get('family')!r} not in reverb_families")
    if t != "user-ir" and not tags.get("family"):
        errors.append(f"{label}: no family")
    bad_voicing = set(tags.get("voicing", [])) - set(TAXONOMY["voicing"])
    if bad_voicing:
        errors.append(f"{label}: unknown voicing {sorted(bad_voicing)}")
    if tags.get("instrument", "guitar") not in INSTRUMENTS:
        errors.append(f"{label}: unknown instrument {tags['instrument']!r}")
    return errors


def validate(path: Path) -> tuple[list[str], Counter]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    errors, families = [], Counter()
    # Ampero catalogs group models in modules; Zoom catalogs have one flat list plus a cab table.
    modules = doc.get("modules") or [{"module": "FX", "models": doc["models"]},
                                     {"module": "CAB", "models": [{"index": i + 1, **c} for i, c in enumerate(
                                         doc.get("tables", {}).get("cab", [])) if c["name"] != "OFF"]}]
    for module in modules:
        for m in module["models"]:
            label = f"{path.stem}:{module['module']}#{m.get('index', m.get('id'))} {m['name']}"
            errors += check_model(label, m.get("tags"))
            if m.get("tags", {}).get("family"):
                families[m["tags"]["family"]] += 1
    return errors, families


def main(paths: list[str]) -> int:
    failed = False
    for path in [Path(p) for p in paths] or CATALOGS:
        errors, families = validate(path)
        print(f"{path.name}: {sum(families.values())} models with a family, {len(families)} families")
        for e in errors:
            print("  ERROR", e)
        failed |= bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
