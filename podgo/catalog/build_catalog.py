"""Build podgo/catalog/podgo.json: every POD Go model the writer can use, with what it's based on.

Usage:
  python podgo/catalog/build_catalog.py ["POD Go 2.50 Owner's Manual - English.pdf"]

Three sources are merged:
  1. source/podgo-edit-2.50.json: POD Go Edit 2.50's own model catalog (@model id, display name,
     category, DSP load, every parameter's id, range and default, the firmware that added it),
     as snapshotted by github.com/fargraph/pod-go-presets (MIT; see source/LICENSE-...).
  2. The POD Go 2.50 Owner's Manual: the "Based On" / "Captured From" tables (real gear).
  3. tags.json (by hand): gear tags in gear/taxonomy.json terms (type, family, group, gain...).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SOURCE = HERE / "source" / "podgo-edit-2.50.json"
MANUAL = ROOT / "POD Go 2.50 Owner's Manual - English.pdf"
OUT = HERE / "podgo.json"

# Manual table heading -> catalog categories it lists (in that order of preference).
SECTIONS = [
    ("Amp/Preamp Models", ("amp", "preamp")),
    ("Cab Models\nModel Captured From", ("cabmicirs",)),
    ("Legacy Cab Models\nModel Based On", ("cab",)),
    ("Distortion Models", ("distortion",)),
    ("Dynamics Models", ("compressor", "gate")),
    ("EG Models", ("eq",)),
    ("Modulation Models", ("modulation",)),
    ("Delay Models", ("delay",)),
    ("Reverb Models", ("reverb",)),
    ("Pitch/Synth Models", ("pitch-synth",)),
    ("Filter Models", ("filter",)),
    ("Wah Models", ("wah",)),
    ("Volume/Pan Models", ("volumepan",)),
]
END_MARKERS = ("Cab Microphone Models", "Legacy Cab Microphone Models", "Common Amp Settings", "Cab Settings",
               "Common FX Settings", "Looper", "Preset EQ", "Wah/Volume", "FX Loop", "Editing Legacy")
# The catalog lists a few cabs under a name that isn't the model's own (two models share one).
NAME_FIX = {"HD2_CabMicIr_2x12MatchG25": "2x12 Match G25", "HD2_Cab1x12MatchG25": "2x12 Match G25",
            "HD2_Cab1x12MatchH30": "2x12 Match H30"}
# Where the manual spells a model differently from POD Go Edit (catalog id -> manual name).
MANUAL_NAME = {
    "HD2_AmpAguaSledge": "Agua Sledge", "HD2_AmpGrammaticoNrm": "GrammaticoLG Nrm",
    "HD2_AmpGrammaticoBrt": "GrammaticoLG Brt", "HD2_AmpGrammaticoJump": "GrammaticoLGJump",
    "HD2_AmpLine6Kinetic": "Line 6 Kinetic", "HD2_AmpSVT4Pro": "Ampeg SVT -4PRO",
    "HD2_AmpUSDripmanNorm": "US Dripman Nrm", "HD2_CabMicIr_4x12WhoWatt100": "4x12 WhoWatt",
    "HD2_DL4AutoVolStereo": "Auto-Volume Echo", "HD2_DL4DigDelayWithMod": "Dig w/Mod",
    "HD2_DistDhyanaDriveMono": "Dhyana Drive", "HD2_DistRatatouilleDistMono": "Ratatoullie Dist",
    "HD2_EQSimpleTiltStereo": "Tilt", "HD2_EQ_STATIC_SimpleTiltStereo": "Tilt",
    "HD2_MM4BarberpolePhaser": "Barberpole", "HD2_MM4FrequencyShifter": "Frequency Shift",
    "HD2_MM4PatternTrem": "Pattern Tremolo", "Warble_Matic": "Warble-Matic", "HD2_VolPanVolStereo": "Volume Pedal",
}
SKIP_CATEGORIES = {"io", "fixed", "sendreturn", "preamp"}


def norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("×", "x")
    return re.sub(r"[^a-z0-9)]+", "", s.lower())


def manual_text(pdf: Path) -> str:
    from pypdf import PdfReader
    import logging
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)


def _split(line: str, names: list[str]) -> tuple[str, str] | None:
    """'Scream 808 Ibanez TS808' -> ('Scream 808', 'Ibanez TS808'), using the longest catalog name."""
    best = None
    for n in names:
        target = norm(n)
        acc = ""
        for i, ch in enumerate(line):
            acc += norm(ch)
            if acc == target and (i + 1 == len(line) or line[i + 1] in " \t"):
                if best is None or len(n) > len(best[0]):
                    best = (n, line[i + 1:].strip())
                break
            if not target.startswith(acc):
                break
    return best


def based_on_tables(text: str, models: dict) -> dict[str, dict[str, str]]:
    """{category key of SECTIONS: {catalog display name: based on}}."""
    out: dict[str, dict[str, str]] = {}
    for heading, cats in SECTIONS:
        i = text.find(heading)
        if i < 0:
            raise ValueError(f"manual: no '{heading}' table")
        names = sorted({MANUAL_NAME.get(k, NAME_FIX.get(k, m["name"])) for k, m in models.items()
                        if m["category"] in cats},
                       key=len, reverse=True)
        rows: dict[str, str] = {}
        legacy = False
        for line in text[i + len(heading):].splitlines()[1:]:
            line = line.strip()
            if any(line.startswith(e) for e in END_MARKERS) and rows:
                break
            if line.startswith("—Legacy"):
                legacy = True
                continue
            hit = _split(line, names)
            if hit and hit[1] and hit[0] not in rows:
                based = re.sub(r"[®™*]", "", hit[1]).strip()
                based = (based.replace("’", "'").replace("‘", "'").replace("”", '"').replace("“", '"')
                         .replace("×", "x"))
                if re.fullmatch(r"(19\d\d) .*", based) and hit[0] in ("Bias Tremolo", "Opto Tremolo"):
                    based = based[5:]          # 'Bias Tremolo 1960' / 'Opto Tremolo 1964' in the manual
                rows[hit[0]] = based + (" [legacy]" if legacy else "")
        out[cats[0]] = rows
    return out


def main(argv: list[str]) -> int:
    pdf = Path(argv[0]) if argv else MANUAL
    src = json.loads(SOURCE.read_text(encoding="utf-8"))["models"]
    tables = based_on_tables(manual_text(pdf), src)
    tags = json.loads((HERE / "tags.json").read_text(encoding="utf-8")) if (HERE / "tags.json").exists() else {}
    models, missing_based, missing_tags = [], [], []
    for mid, m in sorted(src.items()):
        cat = m["category"]
        if cat in SKIP_CATEGORIES or not m.get("name"):
            continue
        name = NAME_FIX.get(mid, m["name"])
        table = next((tables[c[0]] for _, c in SECTIONS if cat in c), {})
        based = table.get(MANUAL_NAME.get(mid, name))
        legacy = bool(based and based.endswith(" [legacy]")) or cat == "cab"
        if based:
            based = based.replace(" [legacy]", "")
        else:
            missing_based.append(f"{cat}: {name} ({mid})")
        entry = {"id": mid, "name": name, "category": cat, "based_on": based, "legacy": legacy,
                 "dsp_load": m.get("dsp_load"),
                 "added_in": min((d["version"] for d in m.get("devices", [])), default=None),
                 "params": [{k: p[k] for k in ("symbolicID", "name", "min", "max", "default", "valueType",
                                                "displayType")} for p in m["params"]]}
        t = tags.get(mid)
        if not t:        # synths (no taxonomy type) and Volume/Pan: the writer doesn't pick them
            missing_tags.append(f"{cat}: {name}")
            continue
        entry["tags"] = t
        models.append(entry)
    doc = {"about": "POD Go models (firmware 2.50, POD Go Edit 2.50). Built by build_catalog.py from POD Go "
                    "Edit's model catalog (via github.com/fargraph/pod-go-presets, MIT), the POD Go 2.50 Owner's "
                    "Manual 'Based On' tables, and tags.json.",
           "models": models}
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(models)} models -> {OUT.name}; no based-on: {len(missing_based)}; "
          f"left out (no tags): {len(missing_tags)}")
    for x in missing_based:
        print("  no based-on:", x)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
