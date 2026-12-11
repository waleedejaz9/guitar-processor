"""Build zoom/catalog/g1xon.json from Zoom's "Effect Types and Parameters" PDF for the G1on / G1Xon.

Usage:
  python zoom/catalog/build_catalog.py [E_G1on_G1Xon_FX-list_0.pdf]

The PDF is AES-encrypted (no password, owner restrictions only); pypdf needs the
`cryptography` package to read it. Gear tags (type, family, gain...) are not in the PDF:
they come from tags.json, kept by hand, and are merged in here.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

CATEGORIES = {
    "DYNAMICS / FILTER": "Dynamics/Filter",
    "OVERDRIVE / DISTORTION": "Overdrive/Distortion",
    "AMP SIMULATOR": "Amp",
    "MODULATION / SFX": "Modulation/SFX",
    "DELA Y/REVERB": "Delay/Reverb",
    "DELAY/REVERB": "Delay/Reverb",
    "PEDAL (": "Pedal",
}
RANGE = re.compile(
    r"-?\d+(?: ?\.\d+)?\s*~\s*-?\d+(?:\.\d+)?(?:\s*\(See Table \d+\))?"  # 0~100, 1 .0 ~ 10.0, 1~9(See Table 4)
    r"|See Table \d+"
    r"|[A-Za-z0-9#.+-]+(?:\s*/\s*[A-Za-z0-9#.+-]+)+"                    # OFF/ON
    r"|[A-Za-z0-9#.+-]+(?:,\s*[A-Za-z0-9#.+-]+)+")                      # Slow, Fast


def normalize(text: str) -> str:
    return (text.replace("–", "~").replace("�", "~").replace("−", "-")
            .replace("“", '"').replace("”", '"'))


def P(spec: str) -> list[dict]:
    """'Rate 1~50 P; Color 4 STG,8 STG; ...' -> params (for layouts the text parser can't read)."""
    out = []
    for part in spec.split(";"):
        part = part.strip()
        pedal = part.endswith(" P")
        part = part[:-2] if pedal else part
        name, rng = part.split(" ", 1)
        out.append({"name": name, "range": rng.replace(", ", ","), "pedal": pedal})
    return out


# Effects whose parameter rows are laid out in ways the text parser misreads (multi-line option
# lists, options with spaces, split ranges). Taken from the same PDF pages by hand.
PARAM_FIXES = {
    "ParaEQ": P("Freq1 20Hz~20kHz; Q1 0.5,1,2,4,8,16; Gain1 -12~12; Freq2 20Hz~20kHz; Q2 0.5,1,2,4,8,16; "
                "Gain2 -12~12; Level 0~150 P"),
    "AutoWah": P("Sense -10~-1,1~10 P; Reso 0~10 P; Level 0~150 P"),
    "Cry": P("Range 1~10 P; Reso 0~10 P; Sense -10~-1,1~10 P; Bal 0~100 P; Level 0~150 P"),
    "M-Filter": P("Freq 0~100 P; Sense 0~10; Reso 0~10 P; Type HPF,BPF,LPF; Chara 2Pole,4Pole; "
                  "VLCTY Fast,Slow; Bal 0~100 P; Level 0~150 P"),
    "Phaser": P("Rate 1~50 P; Color 4 STG,8 STG,inv 4,inv 8; Level 0~150 P"),
    "TheVibe": P("Speed 0~50 P; Depth 0~100 P; Bias 0~100 P; Wave 0~100 P; Mode VIBRT,CHORS; Level 0~150 P"),
    "PitchSHFT": P("Shift -12~12,24; Tone 0~10; Bal 0~100 P; Fine -25~25; Level 0~150 P"),
    "MonoPitch": P("Shift -12~12,24; Tone 0~10; Bal 0~100 P; Fine -25~25; Level 0~150 P"),
    "HPS": P("Scale -6,-5,-4,-3,-m,m,3,4,5,6; Key C,C#,D,D#,E,F,F#,G,G#,A,A#,B; Mix 0~100 P; Tone 0~10; "
             "Level 0~150 P"),
}

# Headers the word-shape rule below gets wrong.
EXPLICIT_NAMES = ["Z Clean", "DZ DRIVE"]


def split_header(line: str) -> tuple[str, str]:
    """'BG CRUNCH Crunch sound of a ...' -> ('BG CRUNCH', 'Crunch sound of a ...')."""
    for name in EXPLICIT_NAMES:
        if line.startswith(name + " "):
            return name, line[len(name) + 1:]
    toks = line.split()
    for i in range(1, len(toks) - 1):
        if re.fullmatch(r"[A-Z][a-z]+", toks[i]) and re.fullmatch(r"[a-z][a-z,.']*", toks[i + 1]):
            return " ".join(toks[:i]), " ".join(toks[i:])
    return toks[0], " ".join(toks[1:])


def parse_params(line: str) -> list[dict]:
    out = []
    pos = 0
    for m in RANGE.finditer(line):
        name = line[pos:m.start()].strip()
        name = re.sub(r"^P\s+", "", name)  # the previous parameter's pedal mark
        pos = m.end()
        pedal = False
        rest = line[pos:]
        if re.match(r"\s+P(\s|$)", rest):
            pedal = True
            pos += len(re.match(r"\s+P", rest).group(0))
        if not name:
            continue
        rng = re.sub(r"\s+", "", m.group(0)) if "Table" not in m.group(0) else m.group(0)
        out.append({"name": name, "range": rng, "pedal": pedal})
    return out


def parse(text: str) -> list[dict]:
    lines = [ln.strip() for ln in normalize(text).splitlines()]
    models, category = [], None
    for i, ln in enumerate(lines):
        for head, cat in CATEGORIES.items():
            if ln.startswith(head):
                category = cat
        if ln != "Parameter1 Parameter2 Parameter3":
            continue
        if category is None:  # the "how to read this list" example on the contents page
            continue
        name, desc = split_header(lines[i - 1])
        params = []
        j = i + 1
        while j < len(lines) and lines[j] != "Parameter1 Parameter2 Parameter3":
            # A page row is the line after "PageNN", unless that line is already the next effect's header.
            if (re.fullmatch(r"Page0\d", lines[j]) and j + 1 < len(lines)
                    and (j + 2 >= len(lines) or lines[j + 2] != "Parameter1 Parameter2 Parameter3")):
                params += parse_params(lines[j + 1])
            j += 1
        models.append({"name": name, "category": category, "description": desc,
                       "params": PARAM_FIXES.get(name, params)})
    return models


def tables(text: str) -> dict:
    t = normalize(text)
    cabs = re.findall(r"^(.+?) (\d+x\d+) (.+? cabinet with .+?)$", t, re.M)
    return {
        "cab": [{"name": f"{n} {s}", "size": s, "description": d} for n, s, d in cabs] + [{"name": "OFF", "size": None,
                                                                                           "description": "No cabinet."}],
        "out": ["LINE", "COMBO FRONT", "STACK FRONT", "COMBO POWER AMP", "STACK POWER AMP"],
    }


def main(args: list[str]) -> int:
    from pypdf import PdfReader
    pdf = Path(args[0]) if args else ROOT / "E_G1on_G1Xon_FX-list_0.pdf"
    text = "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
    models = parse(text)
    tags = json.loads((HERE / "tags.json").read_text(encoding="utf-8"))
    missing = [m["name"] for m in models if m["name"] not in tags["models"]]
    for m in models:
        m["tags"] = tags["models"].get(m["name"], {})
        if m["name"] in tags.get("based_on", {}):
            m["based_on"] = tags["based_on"][m["name"]]
    catalog = {
        "device": "Zoom G1on / G1Xon",
        "source": pdf.name + " (Zoom, 2014)",
        "about": "Effects as listed in Zoom's FX list. Index = position in this list (1-based), which is NOT "
                 "the pedal's internal effect ID; see ids.json. 'pedal': the parameter can be assigned to the "
                 "expression pedal (G1Xon). Ranges use ~ for 'to'.",
        "chain_slots": 5,
        "models": [{"index": i + 1, **m} for i, m in enumerate(models)],
        "tables": tables(text),
    }
    for cab in catalog["tables"]["cab"]:
        if cab["name"] in tags.get("cabs", {}):
            cab["tags"] = {**tags["cabs"][cab["name"]], "size": cab["size"]}
    catalog = {**catalog,
    }
    (HERE / "g1xon.json").write_text(json.dumps(catalog, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(models)} effects; {len(catalog['tables']['cab'])} cabs")
    if missing:
        print("no tags yet for:", ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
