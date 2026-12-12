"""Front-end checks (no browser needed): every script parses, and every drawing in web/static/art.js
is well-formed SVG. Needs Node.js; skipped without it. Run: python tests/test_frontend.py"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
NODE = shutil.which("node")

# Draw everything art.js can draw, in a fake window, and print the SVG strings as JSON.
DRAW_ALL = r"""
const fs = require("fs");
const win = {};
new Function("window", fs.readFileSync(process.argv[1], "utf8"))(win);
const A = win.Art, out = [];
for (const f of A.FAMILIES) for (const on of [true, false]) for (const flag of [null, "near", "other"]) out.push(A.pedal(f, { on, flag, title: `<${f}> & "x"` }));
for (const n of ["US Deluxe Nrm", "Rector Dual M", "MS 1959", "Z Clean", ""]) out.push(A.amp(n), A.amp(n, { on: false, flag: "near" }));
for (const n of ["4x12 V30", "2x12 Blue", "1x12 Brit", "Cab"]) out.push(A.cab(n));
for (const d of ["ampero", "podgo", "zoom-g1x-on", "zoom-g1-on"]) out.push(A.device(d));
for (const shape of ["tele", "strat", "superstrat", "other"])
  out.push(A.guitar({ shape, name: "G", pickups: { neck: "EMG 85, active", middle: "single-coil", bridge: "ceramic single-coil" } }, ["neck", "bridge"]));
for (const i of ["make", "open", "translate", "irs", "library", "theme", "trash", "nope"]) out.push(A.icon(i));
for (const t of ["amp", "cab", "delay", null]) out.push(A.block({ type: t, model: "4x12 Test", role: "Volume pedal" }));
const fam = [A.family("overdrive"), A.family(null, "Volume pedal (built-in)"), A.family(null, "FX Loop"), A.family("user-ir"), A.family(null, "zzz")];
console.log(JSON.stringify({ svgs: out, fam }));
"""


def test_scripts_parse():
    if not NODE:
        print("skip: node not installed")
        return
    for js in sorted(STATIC.glob("*.js")):
        r = subprocess.run([NODE, "--check", str(js)], capture_output=True, text=True)
        assert r.returncode == 0, f"{js.name}: {r.stderr}"


def test_every_drawing_is_valid_svg():
    if not NODE:
        print("skip: node not installed")
        return
    r = subprocess.run([NODE, "-e", DRAW_ALL, str(STATIC / "art.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    for s in data["svgs"]:
        root = ET.fromstring(s)  # raises on broken markup or unescaped text
        assert root.tag.endswith("svg") and root.get("viewBox"), s[:80]
    assert data["fam"] == ["drive", "volume", "loop", "ir", "other"]


def test_page_loads_only_local_files():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html
    assert "<script>" not in html and "style=" not in html   # the CSP allows neither inline scripts nor styles
    for src in ("/theme.js", "/art.js", "/zoom-midi.js", "/pictures.js", "/app.js", "/style.css", "/favicon.svg"):
        assert src in html and (STATIC / src.lstrip("/")).is_file(), src


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
