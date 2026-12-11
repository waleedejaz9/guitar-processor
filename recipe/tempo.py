"""Song tempo for tone recipes: set a recipe's BPM, and keep its delays on the beat.

Usage:
  python recipe/tempo.py recipe.json --bpm 72 [-o out.json]   set the tempo, re-time delays
  python recipe/tempo.py --tap                                  tap Enter on the beat to measure BPM

A delay given as a note value (`division`, e.g. 1/8.) follows the tempo by itself:
the writer turns it into milliseconds. A delay given in milliseconds (`time_ms`)
is converted to the note value it matches at the old tempo, if it matches one
within 4%; a time that matches no note value (e.g. a 90 ms slapback) is left alone.
"""
from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import delay_ms  # noqa: E402

BPM_RANGE = (40, 250)  # what the Ampero accepts for a patch tempo
TOLERANCE = 0.04       # how close a time must be to a note value to count as one
# Note values a delay can sit on; same set as the schema's `division` pattern.
DIVISIONS = [f"1/{n}{m}" for n in (1, 2, 4, 8, 16, 32) for m in ("", ".", "t")]


def nearest_division(ms: float, bpm: float, tolerance: float = TOLERANCE) -> str | None:
    """The note value at this tempo closest to ms, if within tolerance; else None."""
    best = min(DIVISIONS, key=lambda d: abs(delay_ms(d, bpm) - ms))
    return best if abs(delay_ms(best, bpm) - ms) <= tolerance * ms else None


def check_bpm(bpm: float) -> float:
    if not BPM_RANGE[0] <= bpm <= BPM_RANGE[1]:
        raise ValueError(f"{bpm:g} BPM is outside {BPM_RANGE[0]}-{BPM_RANGE[1]}")
    return bpm


def retempo(recipe: dict, bpm: float, source: str = "song") -> tuple[dict, list[str]]:
    """Copy of the recipe at a new tempo, plus a list of what changed."""
    check_bpm(bpm)
    r = copy.deepcopy(recipe)
    old = r.get("tempo", {}).get("bpm", 120)
    r["tempo"] = {"bpm": bpm, "source": source}
    changes = [f"tempo {old:g} -> {bpm:g} BPM"]
    for b in r["chain"]:
        st = b.get("settings", {})
        if "division" in st:
            changes.append(f"{b['id']}: {st['division']} = {delay_ms(st['division'], bpm):.0f} ms "
                           f"(was {delay_ms(st['division'], old):.0f})")
        elif "time_ms" in st and b["type"] == "delay":
            div = nearest_division(st["time_ms"], old)
            if div:
                del st["time_ms"]
                st["division"] = div
                changes.append(f"{b['id']}: {div} = {delay_ms(div, bpm):.0f} ms (was a fixed "
                               f"{delay_ms(div, old):.0f} ms, which is {div} at {old:g} BPM)")
            else:
                changes.append(f"{b['id']}: {st['time_ms']:g} ms matches no note value; left as is")
    return r, changes


def tap(read=input, clock=time.perf_counter, beats: int = 8) -> float:
    """Measure BPM from Enter presses: average of the intervals, outliers (>15% off the median) dropped."""
    print(f"Tap Enter on the beat ({beats} taps; type q to stop early).")
    stamps = []
    while len(stamps) < beats:
        if read().strip().lower() == "q":
            break
        stamps.append(clock())
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    if len(gaps) < 2:
        raise ValueError("need at least 3 taps")
    med = sorted(gaps)[len(gaps) // 2]
    good = [g for g in gaps if abs(g - med) <= 0.15 * med]
    return round(60 / (sum(good) / len(good)), 1)


def main(args: list[str]) -> int:
    import json
    if args == ["--tap"]:
        print(f"{tap():g} BPM")
        return 0
    if "--bpm" not in args or len(args) < 3:
        print(__doc__)
        return 2
    i = args.index("--bpm")
    bpm = float(args[i + 1])
    rest = args[:i] + args[i + 2:]
    out = None
    if "-o" in rest:
        j = rest.index("-o")
        out, rest = rest[j + 1], rest[:j] + rest[j + 2:]
    src = Path(rest[0])
    recipe = json.loads(src.read_text(encoding="utf-8"))
    try:
        r, changes = retempo(recipe, bpm)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    dest = Path(out) if out else src.with_name(f"{src.stem}-{bpm:g}bpm.json")
    dest.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {dest}")
    for c in changes:
        print(f"  {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
