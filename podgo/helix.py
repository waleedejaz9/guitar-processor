"""Line 6 Helix presets (.hlx) -> tone recipe, for translation to another device (#36).

A .hlx is JSON like a POD Go .pgp (schema "L6Preset"; POD Go Edit's format grew out of it) and uses
the same model ids and parameter units, so it's read by laying it out the POD Go way and handing it
to podgo/read.py. What differs (from presets exported by HX Edit and Helix Native):

  data.tone.dsp0 / dsp1   two DSPs, each with blocks block0..blockN placed by @position and @path
                          (0 = path A, 1 = the parallel path B), in/out/split/join objects, and
                          cab0..cabN: an amp's cab, named by the amp's "@cab" ("cab0"), with "@mic".
                          dsp0's output feeds dsp1 in a serial preset.
  footswitches            either POD Go-style data.tone.footswitch.dspN.blockK.@fs_index, or lists
                          per switch: data.tone.footswitches["@fs7"] = [{@dsp, @group: "block3", ...}]
  pedals                  either data.tone.controller.dspN.blockK.<param>.@controller/@min/@max, or
                          data.tone.controllers["@expPedal1"] = [{@dsp, @group, @param, @min, @max}]

Line 6 doesn't publish the format. The layout above was checked against presets in the community
dump github.com/thestratmanblues/l6-helix and the format notes of MatchPatch; Helix models the
POD Go doesn't have (newer amps, Poly effects...) aren't in the catalog and are reported as unread.
"""
from __future__ import annotations

import json
import re

from podgo import pgp

POD_GO_DEVICES = set(pgp.DEVICE_IDS.values())


def load(data: bytes | str | dict) -> dict:
    """Parse a .hlx: the preset itself ({"tone": ...}), or wrapped in {"data": ...} like a .pgp."""
    doc = data
    if not isinstance(data, dict):
        text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
        try:
            doc = json.loads(text)
        except json.JSONDecodeError:
            try:
                doc = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))    # a stray trailing comma
            except json.JSONDecodeError:
                raise ValueError("not a Helix preset (.hlx is Line 6 JSON)") from None
    if isinstance(doc, dict) and "data" not in doc and "tone" in doc:
        doc = {"schema": "L6Preset", "data": doc}
    tone = doc.get("data", {}).get("tone") if isinstance(doc, dict) else None
    if not isinstance(tone, dict):
        raise ValueError("not a Helix preset: no data.tone")
    if not isinstance(tone.get("dsp0"), dict):
        raise ValueError("that Helix preset has no signal chain (dsp0)")
    return doc


def is_helix(doc: dict) -> bool:
    """A Line 6 preset that isn't a POD Go one: Helix Floor/LT/Rack, HX Stomp, Helix Native."""
    d = doc.get("data", {})
    tone = d.get("tone", {})
    if d.get("device") in POD_GO_DEVICES:
        return False
    return "dsp1" in tone or any(k.startswith("cab") for k in tone.get("dsp0", {})) or d.get("device") is not None


def _blocks(dsp: dict) -> list[tuple[str, dict]]:
    found = [(k, v) for k, v in dsp.items() if re.fullmatch(r"block\d+", k) and isinstance(v, dict) and v.get("@model")]
    return sorted(found, key=lambda kv: (kv[1].get("@position", 99), kv[1].get("@path", 0), int(kv[0][5:])))


def _dsp_index(dsp) -> int | None:
    if isinstance(dsp, int):
        return dsp
    m = re.fullmatch(r"dsp(\d)", str(dsp))
    return int(m.group(1)) if m else None


def to_podgo_layout(doc: dict) -> tuple[dict, list[str]]:
    """The Helix preset laid out as one POD Go chain (dsp0 then dsp1, each amp followed by its cab),
    with footswitches and pedals moved to the new block keys. Returns (doc, notes)."""
    d = doc["data"]
    tone = d["tone"]
    notes: list[str] = []
    chain: list[dict] = []
    where: dict[tuple[int, str], str] = {}        # (dsp, old block key) -> new key
    labels: list[str] = []
    parallel = False
    for n in (0, 1):
        dsp = tone.get(f"dsp{n}")
        if not isinstance(dsp, dict):
            continue
        for key, b in _blocks(dsp):
            if b.get("@path", 0):
                parallel = True
            new = f"block{len(chain)}"
            where[(n, key)] = new
            blk = {k: v for k, v in b.items() if k not in ("@cab", "@path")}
            blk["@position"] = len(chain)
            chain.append(blk)
            labels.append(f"DSP {n + 1} {key}")
            cab_key = b.get("@cab")
            cab = dsp.get(cab_key) if isinstance(cab_key, str) else None
            if isinstance(cab, dict) and cab.get("@model"):
                c = {k: v for k, v in cab.items() if k != "@mic"}
                if "@mic" in cab and "Mic" not in c:
                    c["Mic"] = cab["@mic"]
                c.setdefault("@enabled", b.get("@enabled", True))
                c["@position"] = len(chain)
                chain.append(c)
                labels.append(f"DSP {n + 1} {cab_key}")
    if parallel:
        notes.append("The Helix preset splits into two parallel paths; they're read one after the other")
    if not chain:
        raise ValueError("nothing in that Helix preset to read (no blocks with a model)")

    fs: dict[str, dict] = {}
    for n, blocks in (tone.get("footswitch") or {}).items():
        for key, f in (blocks or {}).items():
            new = where.get((_dsp_index(n), key))
            if new and isinstance(f, dict) and f.get("@fs_index"):
                fs[new] = {"@fs_index": f["@fs_index"], "@fs_label": f.get("@fs_label") or f"FS{f['@fs_index']}"}
    for sw, items in (tone.get("footswitches") or {}).items():
        m = re.fullmatch(r"@fs(\d+)", sw)
        if not m or not isinstance(items, list):
            continue
        for it in items:
            new = where.get((_dsp_index(it.get("@dsp")), it.get("@group")))
            if new and new not in fs:
                i = int(m.group(1))
                fs[new] = {"@fs_index": i if 1 <= i <= 8 else 1, "@fs_label": it.get("@label") or f"FS{i}"}
    ctl: dict[str, dict] = {}
    for n, blocks in (tone.get("controller") or {}).items():
        for key, params in (blocks or {}).items():
            new = where.get((_dsp_index(n), key))
            if new and isinstance(params, dict):
                ctl[new] = {p: c for p, c in params.items() if isinstance(c, dict)}
    for name, items in (tone.get("controllers") or {}).items():
        m = re.fullmatch(r"@expPedal(\d)", name)
        if not m or not isinstance(items, list):
            continue
        for it in items:
            new = where.get((_dsp_index(it.get("@dsp")), it.get("@group")))
            if new and it.get("@param"):
                ctl.setdefault(new, {})[it["@param"]] = {"@controller": int(m.group(1)),
                                                         "@min": it.get("@min", 0), "@max": it.get("@max", 1)}
    dsp0 = tone.get("dsp0", {})
    last = tone.get("dsp1") if any(re.fullmatch(r"block\d+", k) for k in tone.get("dsp1", {}) or {}) else dsp0
    inp = dsp0.get("inputA") or dsp0.get("input") or {}
    out = (last or {}).get("outputA") or (last or {}).get("output") or {}
    flat = {f"block{i}": b for i, b in enumerate(chain)}
    flat["input"] = {k: v for k, v in inp.items() if k in ("noiseGate", "threshold", "decay")}
    flat["output"] = {k: v for k, v in out.items() if k in ("gain", "pan")}
    laid = {"schema": "L6Preset", "data": {
        "meta": {"name": (d.get("meta") or {}).get("name", "")},
        "device": d.get("device"), "device_version": d.get("device_version") or 0,
        "tone": {"global": {"@tempo": (tone.get("global") or {}).get("@tempo", 120)}, "dsp0": flat,
                 "footswitch": {"dsp0": fs}, "controller": {"dsp0": ctl}}}}
    laid["_labels"] = labels
    return laid, notes


def from_helix(data: bytes | str | dict) -> tuple[dict, dict, list[str]]:
    """A .hlx -> (recipe, origin per block id, notes). Same shape as translate.from_podgo."""
    from podgo.read import read_doc
    doc = load(data)
    laid, notes = to_podgo_layout(doc)
    labels = laid.pop("_labels")
    recipe, origin, more = read_doc(laid, device="helix", word="Helix", stock_wah=False, extra_notes=notes)
    recipe["description"] = recipe["description"].replace(f" (firmware {pgp.firmware_of(laid)})", "")
    # Name slots as the Helix shows them ("DSP 2 block1"), not by their place in the one chain.
    named = lambda s: re.sub(r"\bblock(\d+)\b", lambda m: labels[int(m.group(1))] if int(m.group(1)) < len(labels) else m.group(0), s)  # noqa: E731
    for b in recipe["chain"]:
        b["why"] = named(b.get("why", ""))
    for o in origin.values():
        o["slot"] = named(o.get("slot") or "")
    return recipe, origin, [named(n) for n in more]
