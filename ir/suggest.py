"""Suggest cab IRs for a tone (#18).

A recipe's cab block says what cab the tone wants (match: gear, family, group, size, speaker).
This finds IR packs that capture that cab, from ir/sources.json: a hand-checked list of free and
paid packs, each with the cabs it contains and its license as the maker states it.

Free packs come first when they fit as well as a paid one. Packs whose license explicitly allows
sharing them ("free-to-share") may have their files shipped with this project (see `files`); all
others are links to the maker's page, never copies.

Usage:
  python ir/suggest.py RECIPE.json [--limit 3]
  python ir/suggest.py --cab "UK Green 4x12"        (an Ampero CAB model)
  python ir/suggest.py --family marshall-plexi --size 4x12
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "sources.json"

LICENSES = ("free-to-share", "free", "paid", "unknown")
LICENSE_WORDS = {
    "free-to-share": "Free, and may be shared",
    "free": "Free download from the maker",
    "paid": "Paid",
    "unknown": "License not stated: check before use",
}
# Without a cab block, the amp's group says what kind of cab it usually plays through.
AMP_TO_CAB = {
    "clean-american": "cab-american",
    "crunch-vintage-american": "cab-american",
    "clean-solid-state": "cab-solid-state",
    "clean-boutique": "cab-boutique",
    "smooth-boutique": "cab-boutique",
    "chime-class-a": "cab-class-a",
    "crunch-british": "cab-british",
    "hot-rod": "cab-british",
    "high-gain-modern": "cab-high-gain",
    "bass-amp": "bass-cab",
    "acoustic-preamp": "acoustic-body",
}
CAB_TYPES = ("cab", "user-ir", "acoustic-body")
GROUP_WORDS = {
    "cab-american": "American (Fender/Mesa-style) cab",
    "cab-british": "British (Marshall-style) cab",
    "cab-class-a": "class-A (Vox/Matchless-style) cab",
    "cab-boutique": "boutique cab",
    "cab-high-gain": "modern high-gain cab",
    "cab-solid-state": "solid-state combo cab",
    "bass-cab": "bass cab",
    "acoustic-body": "acoustic body",
}
MIN_SCORE = 15          # a group match at least: anything less isn't the same kind of cab
WEIGHTS = {"gear": 40, "family": 30, "related": 15, "group": 15, "size": 10, "speaker": 12}
STOP = {"cabinet", "cab", "with", "speakers", "speaker", "the", "and", "celestion"}


def load(path: Path | str = SOURCES) -> list[dict]:
    """The pack list; an empty list when there's no sources file."""
    p = Path(path)
    if not p.exists():
        return []
    doc = json.loads(p.read_text(encoding="utf-8"))
    return validate(doc.get("packs", []))


def validate(packs: list[dict]) -> list[dict]:
    seen = set()
    for p in packs:
        for k in ("id", "name", "maker", "url", "price", "license", "cabs"):
            if k not in p:
                raise ValueError(f"pack {p.get('id', '?')}: missing {k}")
        if p["id"] in seen:
            raise ValueError(f"pack {p['id']}: id used twice")
        seen.add(p["id"])
        if p["license"] not in LICENSES:
            raise ValueError(f"pack {p['id']}: license must be one of {', '.join(LICENSES)}")
        if not str(p["url"]).startswith("https://"):
            raise ValueError(f"pack {p['id']}: url must be https")
        if p.get("files") and p["license"] != "free-to-share":
            raise ValueError(f"pack {p['id']}: only free-to-share packs may ship files")
        for f in p.get("files", []):
            if not (HERE / f["path"]).is_file():
                raise ValueError(f"pack {p['id']}: file {f['path']} is missing")
        if not p["cabs"]:
            raise ValueError(f"pack {p['id']}: list at least one cab")
    return packs


# --- what the tone wants -------------------------------------------------------------------

def want_from_recipe(recipe: dict) -> dict | None:
    """The cab the recipe asks for: its cab block's match, filled in from the amp."""
    chain = recipe.get("chain", [])
    cab = next((b for b in chain if b["type"] in CAB_TYPES), None)
    amp = next((b for b in chain if b["type"] == "amp"), None)
    want: dict = {}
    if cab:
        want.update({k: v for k, v in cab.get("match", {}).items()
                     if k in ("gear", "family", "group", "size", "speaker", "instrument")})
        if cab["type"] == "acoustic-body":
            want.setdefault("group", "acoustic-body")
        ir = cab.get("settings", {}).get("ir")
        if ir:
            want["chosen"] = ir.get("name")
    if amp:
        am = amp.get("match", {})
        amp_cab = AMP_TO_CAB.get(am.get("group"))
        # The amp's own family is a fair guess for its cab, unless the cab block asks for another kind.
        if "family" not in want and am.get("family") and want.get("group", amp_cab) == amp_cab:
            want["family"] = am["family"]
        if "group" not in want and amp_cab:
            want["group"] = amp_cab
    want = {k: v for k, v in want.items() if v}
    return want or None


def want_from_model(model: dict) -> dict:
    """An Ampero CAB model (catalog entry) -> what to look for."""
    tags = model.get("tags", {})
    want = {k: tags[k] for k in ("family", "group", "size", "speaker") if tags.get(k)}
    if model.get("based_on"):
        want["gear"] = re.sub(r"\s*\(.*?\)", "", model["based_on"]).strip()
    return want


def describe(want: dict) -> str:
    """'a Marshall-style 4x12 (marshall-plexi)' in words."""
    if want.get("gear"):
        return want["gear"]
    parts = [want.get("size", ""), GROUP_WORDS.get(want.get("group", ""), "cab")]
    s = " ".join(p for p in parts if p)
    if want.get("family"):
        s += f" ({want['family'].replace('-', ' ')})"
    return s


# --- matching ---------------------------------------------------------------------------------

def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in STOP and len(w) > 1}


def _gear_hit(gear: str, cab: dict) -> bool:
    """All the significant words of the wanted gear appear in the cab's description."""
    want = _words(gear) - {w for w in _words(gear) if re.fullmatch(r"\d+x\d+", w)}
    have = _words(" ".join(str(cab.get(k, "")) for k in ("cab", "speakers")))
    return bool(want) and want <= have


def score_cab(want: dict, cab: dict) -> tuple[int, list[str]]:
    s, why = 0, []
    acoustic_want = want.get("group") == "acoustic-body" or want.get("instrument") == "acoustic"
    if acoustic_want != (cab.get("group") == "acoustic-body"):
        return 0, []
    if want.get("instrument") == "bass" or want.get("group") == "bass-cab":
        if cab.get("group") != "bass-cab":
            return 0, []
    elif cab.get("group") == "bass-cab":
        return 0, []
    if want.get("gear") and _gear_hit(want["gear"], cab):
        s += WEIGHTS["gear"]
        why.append("same cab")
    fam, cfam = want.get("family"), cab.get("family")
    if fam and cfam:
        if fam == cfam:
            s += WEIGHTS["family"]
            why.append("same family")
        elif fam.split("-")[0] == cfam.split("-")[0]:
            s += WEIGHTS["related"]
            why.append("same maker")
    if want.get("group") and want["group"] == cab.get("group"):
        s += WEIGHTS["group"]
        why.append("same kind of cab")
    if want.get("size") and want["size"] == cab.get("size"):
        s += WEIGHTS["size"]
        why.append(want["size"])
    if want.get("speaker") and _words(want["speaker"]) and \
            _words(want["speaker"]) <= _words(str(cab.get("speakers", ""))):
        s += WEIGHTS["speaker"]
        why.append(f"{want['speaker']} speakers")
    return s, why


def suggest(want: dict | None, packs: list[dict] | None = None, limit: int = 3) -> dict:
    """Packs that capture the wanted cab: {want, words, free: [...], paid: [...]}."""
    packs = load() if packs is None else packs
    out = {"want": want or {}, "words": describe(want) if want else "", "free": [], "paid": []}
    if not want:
        return out
    ranked = []
    for p in packs:
        best = max(((*score_cab(want, c), c) for c in p["cabs"]), key=lambda x: x[0])
        if best[0] < MIN_SCORE:
            continue
        ranked.append((best[0], LICENSES.index(p["license"]), p, best[2], best[1]))
    ranked.sort(key=lambda x: (-x[0], x[1], x[2]["name"]))
    for sc, _, p, cab, why in ranked:
        item = {
            "id": p["id"], "name": p["name"], "maker": p["maker"], "url": p["url"], "price": p["price"],
            "license": p["license"], "license_words": LICENSE_WORDS[p["license"]],
            "cab": cab["cab"] + (f" ({cab['speakers']})" if cab.get("speakers") else ""),
            "why": why, "score": sc, "formats": p.get("formats", ""), "note": p.get("note", ""),
        }
        if p.get("files"):
            item["files"] = [f["path"] for f in p["files"]]
        side = "paid" if p["license"] == "paid" else "free"
        if len(out[side]) < limit:
            out[side].append(item)
    return out


def for_recipe(recipe: dict, device: str = "ampero", packs: list[dict] | None = None, limit: int = 3) -> dict:
    """Suggestions plus what to do with them on this device."""
    res = suggest(want_from_recipe(recipe), packs, limit)
    if device == "ampero":
        res["how"] = ("Download an IR, convert it in the IRs tab (the Ampero needs 24-bit / 44.1 kHz mono, "
                      "1024 points), load it into a free User IR slot with Ampero Editor, and pick that slot "
                      "in the CAB block.")
    elif device == "podgo":
        res["how"] = ("Download an IR and import it with POD Go Edit (drag the .wav onto its IRs list: 128 slots, "
                      "it trims or pads the IR to 1024 samples itself), then pick that IR slot in the preset's "
                      "IR block (Cab slot: choose IR instead of a cab model).")
    else:
        res["how"] = ("The G1 On / G1X On can't load IRs. To use one, put an IR loader pedal after the Zoom "
                      "and set the amp's CAB to OFF.")
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("recipe", nargs="?")
    ap.add_argument("--cab", help="an Ampero CAB model name")
    ap.add_argument("--family")
    ap.add_argument("--group")
    ap.add_argument("--size")
    ap.add_argument("--limit", type=int, default=3)
    a = ap.parse_args(argv)
    if a.recipe:
        want = want_from_recipe(json.loads(Path(a.recipe).read_text(encoding="utf-8")))
    elif a.cab:
        sys.path.insert(0, str(HERE.parent / "ampero"))
        from prst import load_catalog
        m = next((m for m in load_catalog("4.1")["CAB"]["models"] if m["name"].lower() == a.cab.lower()), None)
        if not m:
            ap.error(f"no Ampero CAB model {a.cab!r}")
        want = want_from_model(m)
    else:
        want = {k: v for k, v in (("family", a.family), ("group", a.group), ("size", a.size)) if v}
    res = suggest(want, limit=a.limit)
    if not res["want"]:
        print("Nothing to look for: the recipe has no cab or amp block.")
        return 1
    print(f"IRs for: {res['words']}")
    for side in ("free", "paid"):
        print(f"\n{side.title()}:")
        if not res[side]:
            print("  (none in the list)")
        for i in res[side]:
            print(f"  {i['name']} by {i['maker']} ({i['price']}): {i['cab']}")
            print(f"    {i['url']}  [{i['license_words']}; {', '.join(i['why'])}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
