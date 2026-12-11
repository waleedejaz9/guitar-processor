"""IR conversion for the website (#17): WAV files or zipped IR packs in, Ampero-ready IRs out.

GET  /api/ir/cabs -> {cabs: [{name, based_on, group}]}  (the Ampero's CAB models, to pick from)
POST /api/ir/suggest {cab: "<Ampero CAB model>"} or {family, group, size}
  -> {want, words, free: [...], paid: [...]}  (#18)
POST /api/ir/convert {"files": [{"name": "x.wav" or "pack.zip", "data": "<base64>"}],
                      "channel": "mix|left|right", "keep_delay": false, "normalize": "peak|none"}
  -> {"results": [{name, source, changes, warnings, tail_lost_pct, data}], "errors": [...],
      "report": "<text>", "zip": "<base64 of all IRs + converted.txt>"}
"""
from __future__ import annotations

import base64
import binascii
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ir"))
import convert as irc  # noqa: E402  (ir/convert.py)
import suggest as irs  # noqa: E402  (ir/suggest.py)
sys.path.insert(0, str(ROOT / "ampero"))
from prst import load_catalog  # noqa: E402

MAX_INPUTS = 100


def convert(body: dict) -> dict:
    files = body.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("send files: [{name, data}]")
    if len(files) > MAX_INPUTS:
        raise ValueError(f"at most {MAX_INPUTS} files at a time")
    channel = body.get("channel") or "mix"
    normalize = body.get("normalize") or "peak"
    if channel not in ("mix", "left", "right") or normalize not in ("peak", "none"):
        raise ValueError("channel must be mix/left/right and normalize peak/none")
    wavs: list[tuple[str, bytes]] = []
    errors: list[str] = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
            raise ValueError("each file needs a name and data")
        name = Path(f["name"].replace("\\", "/")).name or "IR.wav"
        try:
            data = base64.b64decode(str(f.get("data", "")), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f"{name}: data must be base64") from None
        if name.lower().endswith(".zip"):
            try:
                found = irc.from_zip(data)
            except ValueError:
                raise
            except Exception as e:  # zipfile.BadZipFile and friends
                errors.append(f"{name}: not a readable zip ({e})")
                continue
            if not found:
                errors.append(f"{name}: no WAV files inside")
            wavs += found
        elif name.lower().endswith(".wav"):
            wavs.append((name, data))
        else:
            errors.append(f"{name}: not a .wav or .zip file")
        if len(wavs) > irc.MAX_FILES:
            raise ValueError(f"more than {irc.MAX_FILES} IRs at a time")
    results, errs = irc.convert_many(wavs, channel=channel, keep_delay=bool(body.get("keep_delay")),
                                     normalize=normalize)
    errors += errs
    report = irc.report(results, errors)
    return {
        "results": [{**r.as_dict(), "data": base64.b64encode(r.data).decode("ascii")} for r in results],
        "errors": errors,
        "report": report,
        "zip": base64.b64encode(irc.zip_results(results, report)).decode("ascii") if results else None,
    }


def _cabs() -> list[dict]:
    return [m for m in load_catalog("4.1")["CAB"]["models"]
            if m["tags"].get("type") in ("cab", "acoustic-body") and m["tags"].get("group") != "user-ir"]


def cabs() -> dict:
    return {"cabs": [{"name": m["name"], "based_on": m.get("based_on"), "group": m["tags"].get("group")}
                     for m in _cabs()]}


def suggest(body: dict) -> dict:
    limit = body.get("limit", 3)
    if not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ValueError("limit must be 1-10")
    if body.get("cab"):
        m = next((m for m in _cabs() if m["name"] == body["cab"]), None)
        if not m:
            raise ValueError("pick one of the Ampero's cabs")
        want = irs.want_from_model(m)
    else:
        want = {k: str(body[k]) for k in ("family", "group", "size") if body.get(k)}
        if not want:
            raise ValueError("send cab, or family / group / size")
    return irs.suggest(want, limit=limit)
