"""Adapt a tone recipe to a specific guitar and pickup position.

Recipe settings are written for the reference pickup (profiles.json). adapt()
returns a copy of the recipe with gain, EQ and noise-gate settings corrected
for the recipe's guitar, plus a plain-language list of what changed.

move() moves a recipe whose settings are right for one guitar to another guitar (#21): it takes
off the first pickup's corrections, puts on the second's, and says what the new guitar can't do.

Usage: python guitars/profile.py recipe.json [pickup] [-o adapted.json]
       python guitars/profile.py recipe.json --move FROM[:pickup] TO[:pickup] [-o moved.json]
       (FROM may be "reference", the medium passive humbucker recipes are written for)
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES = json.loads((ROOT / "guitars" / "profiles.json").read_text(encoding="utf-8"))
GAIN_TYPES = {"amp", "overdrive", "distortion", "fuzz", "boost", "bass-drive"}
EQ_TYPES = {"graphic-eq", "parametric-eq"}
SAME_BAND = 0.15  # EQ moves within 15% of each other's frequency are merged


def profile(profile_id: str) -> dict:
    try:
        return PROFILES["guitars"][profile_id]
    except KeyError:
        raise ValueError(f"unknown guitar profile {profile_id!r}; known: {', '.join(PROFILES['guitars'])}") from None


def _clamp(v: float) -> float:
    return max(0, min(100, round(v)))


def _merge_bands(bands: list[dict], extra: list[dict]) -> list[dict]:
    out = [dict(b) for b in bands]
    for e in extra:
        near = next((b for b in out if abs(b["freq_hz"] - e["freq_hz"]) <= SAME_BAND * e["freq_hz"]), None)
        if near:
            near["gain_db"] = round(near["gain_db"] + e["gain_db"], 1)
        else:
            out.append(dict(e))
    return sorted((b for b in out if b["gain_db"] != 0), key=lambda b: b["freq_hz"])


# A pickup position the guitar doesn't have -> its closest sound on this guitar, in order of preference.
NEAREST = {
    "middle": ["neck+bridge", "neck", "bridge"],
    "middle+bridge": ["neck+bridge", "bridge"],
    "neck+middle": ["neck", "neck+bridge"],
    "neck+bridge": ["middle+bridge", "neck+middle", "neck"],
}


def closest_position(profile_id: str, pickup: str | None) -> tuple[str, str | None]:
    """(position to use, note if it differs). None/unknown -> the guitar's default."""
    prof = profile(profile_id)
    if pickup in prof["positions"]:
        return pickup, None
    for p in NEAREST.get(pickup or "", []):
        if p in prof["positions"]:
            return p, f"{prof['name']} has no {pickup} position; using {p}, the closest sound"
    d = prof["default_pickup"]
    return d, (f"{prof['name']} has no {pickup} position; using {d}" if pickup else None)


def adapt(recipe: dict, pickup: str | None = None) -> tuple[dict, list[str]]:
    """Return (adapted recipe, changes). The recipe must name a guitar profile."""
    if "adapted_for" in recipe:
        raise ValueError("recipe is already adapted; adapt the reference version instead")
    if "guitar" not in recipe:
        raise ValueError("recipe has no guitar; nothing to adapt to")
    prof = profile(recipe["guitar"]["profile"])
    pickup = pickup or recipe["guitar"].get("pickup") or prof["default_pickup"]
    if pickup not in prof["positions"]:
        raise ValueError(f"{prof['name']} has no {pickup!r} position; has: {', '.join(prof['positions'])}")
    pos = prof["positions"][pickup]
    rules = PROFILES["rules"]
    r = copy.deepcopy(recipe)
    r["guitar"]["pickup"] = pickup
    changes: list[str] = []
    who = (f"the {pickup} pickup ({prof['pickups'][pickup]})" if pickup in prof["pickups"]
           else f"the {pickup} position")

    # 1. Gain stages follow the pickup's output.
    delta = -pos["output_db"] * rules["gain_points_per_db"]
    if delta:
        hotter = "hotter" if pos["output_db"] > 0 else "weaker"
        for b in r["chain"]:
            s = b.get("settings", {})
            if b["type"] in GAIN_TYPES and "gain" in s:
                new = _clamp(s["gain"] + delta)
                if new != s["gain"]:
                    changes.append(f"{b['id']} gain {s['gain']} -> {new}: {who} is "
                                   f"{abs(pos['output_db'])} dB {hotter} than the reference pickup")
                    s["gain"] = new

    # 2. EQ corrections go into the recipe's EQ block, or a new one after the cab.
    if pos["eq"]:
        eq = next((b for b in r["chain"] if b["type"] in EQ_TYPES), None)
        if eq is None:
            eq = {"id": "guitar-eq", "type": "graphic-eq", "importance": "optional", "settings": {"bands": []},
                  "why": f"Corrects for the {prof['name']} {pickup} pickup."}
            after = max((i for i, b in enumerate(r["chain"]) if b["type"] in ("amp", "cab")), default=len(r["chain"]) - 1)
            r["chain"].insert(after + 1, eq)
        s = eq.setdefault("settings", {})
        s["bands"] = _merge_bands(s.get("bands", []), pos["eq"])
        moves = ", ".join(f"{e['gain_db']:+g} dB at {e['freq_hz']:g} Hz" for e in pos["eq"])
        changes.append(f"{eq['id']}: {moves}: {pos['why']}")

    # 3. Noise: adjust gate thresholds; add a gate for noisy pickups into real gain.
    step = rules["gate_points_by_noise"][pos["noise"]]
    gates = [b for b in r["chain"] if b["type"] == "noise-gate"]
    for g in gates:
        s = g.setdefault("settings", {})
        if step and "threshold" in s:
            new = _clamp(s["threshold"] + step)
            changes.append(f"{g['id']} threshold {s['threshold']} -> {new}: {pos['noise']}-noise pickup")
            s["threshold"] = new
    amp_gain = max((b.get("match", {}).get("gain", 0) for b in r["chain"] if b["type"] == "amp"), default=0)
    if not gates and pos["noise"] == "high" and amp_gain >= 2:
        r["chain"].insert(0, {"id": "guitar-gate", "type": "noise-gate", "importance": "optional",
                              "settings": {"threshold": 25}, "why": "Single-coil hum into a driven amp."})
        changes.append("added guitar-gate (threshold 25): single-coil hum gets loud with this much gain")

    r["adapted_for"] = {"profile": recipe["guitar"]["profile"], "pickup": pickup, "changes": changes}
    return r, changes


# --- moving a tone between guitars (#21) -------------------------------------------
REFERENCE = "reference"
REFERENCE_POS = {"output_db": 0, "eq": [], "noise": "medium", "voicing": [], "why": ""}


def kind(pickup_text: str | None) -> str:
    t = (pickup_text or "").lower()
    if "active" in t:
        return "active humbucker"
    if "single" in t:
        return "single-coil"
    return "humbucker"


def describe_position(profile_id: str, pickup: str) -> tuple[str, dict, str]:
    """(words for it, position data, pickup kind)."""
    if profile_id == REFERENCE:
        return "a medium-output passive humbucker", REFERENCE_POS, "humbucker"
    prof = profile(profile_id)
    pos = prof["positions"][pickup]
    parts = [prof["pickups"][p] for p in prof["pickups"] if p in pickup.split("+")]
    kinds = {kind(x) for x in parts} or {"humbucker"}
    k = "single-coil" if kinds == {"single-coil"} and "+" not in pickup else (
        "single-coils together" if kinds == {"single-coil"} else sorted(kinds)[0])
    short = prof["name"].split(" (")[0].split(" with ")[0]
    return f"the {short} {pickup} pickup" + (f" ({', '.join(parts)})" if parts else ""), pos, k


def move(recipe: dict, src: str, src_pickup: str | None, dst: str, dst_pickup: str | None = None
         ) -> tuple[dict, list[str], list[str]]:
    """Recipe set up for guitar `src` -> the same tone on guitar `dst`.

    Returns (recipe for dst, changes made, notes on what the new guitar can't do). The result is
    marked adapted_for dst, so device writers don't adapt it again.
    """
    notes: list[str] = []
    if src != REFERENCE:
        prof = profile(src)
        src_pickup, note = closest_position(src, src_pickup)
        if note:
            notes.append(note)
    dprof = profile(dst)
    want = dst_pickup or src_pickup
    dst_pickup, note = closest_position(dst, want)
    if note and want:
        notes.append(note)
    src_words, a, src_kind = describe_position(src, src_pickup)
    dst_words, b, dst_kind = describe_position(dst, dst_pickup)
    rules = PROFILES["rules"]
    r = copy.deepcopy(recipe)
    r.pop("adapted_for", None)
    r["guitar"] = {"profile": dst, "pickup": dst_pickup}
    changes: list[str] = []

    # 1. Gain stages follow the difference in output.
    diff = b["output_db"] - a["output_db"]
    delta = -diff * rules["gain_points_per_db"]
    stuck = []
    if delta:
        for blk in r["chain"]:
            st = blk.get("settings", {})
            if blk["type"] in GAIN_TYPES and "gain" in st:
                want_v = st["gain"] + delta
                new = _clamp(want_v)
                if new != st["gain"]:
                    changes.append(f"{blk['id']} gain {st['gain']:g} -> {new}: {dst_words} is {abs(diff):g} dB "
                                   f"{'hotter' if diff > 0 else 'weaker'} than {src_words}")
                    st["gain"] = new
                if want_v != new:
                    stuck.append(blk["id"])
    if stuck and diff < 0:
        notes.append(f"{', '.join(stuck)} is already at full gain and still short of what {src_words} gave it: "
                     f"put a boost or overdrive in front, or raise the amp's gain on the device")
    elif stuck:
        notes.append(f"{', '.join(stuck)} can't go lower; if it breaks up too much, turn the guitar's volume down a "
                     f"little")

    # 2. EQ: take off the old pickup's corrections, put on the new one's.
    corr = [{"freq_hz": e["freq_hz"], "gain_db": -e["gain_db"]} for e in a["eq"]] + [dict(e) for e in b["eq"]]
    corr = _merge_bands([], corr)
    if corr:
        eq = next((blk for blk in r["chain"] if blk["type"] in EQ_TYPES), None)
        if eq is None:
            eq = {"id": "guitar-eq", "type": "graphic-eq", "importance": "optional", "settings": {"bands": []},
                  "why": f"Corrects for {dst_words}."}
            after = max((i for i, blk in enumerate(r["chain"]) if blk["type"] in ("amp", "cab")),
                        default=len(r["chain"]) - 1)
            r["chain"].insert(after + 1, eq)
        st = eq.setdefault("settings", {})
        st["bands"] = _merge_bands(st.get("bands", []), corr)
        moves = ", ".join(f"{e['gain_db']:+g} dB at {e['freq_hz']:g} Hz" for e in corr)
        changes.append(f"{eq['id']}: {moves}" + (f": {b['why']}" if b.get("why") else ""))

    # 3. Noise.
    step = rules["gate_points_by_noise"][b["noise"]] - rules["gate_points_by_noise"][a["noise"]]
    gates = [blk for blk in r["chain"] if blk["type"] == "noise-gate"]
    for g in gates:
        st = g.setdefault("settings", {})
        if step and "threshold" in st:
            new = _clamp(st["threshold"] + step)
            if new != st["threshold"]:
                changes.append(f"{g['id']} threshold {st['threshold']:g} -> {new}: {dst_words} is "
                               f"{'noisier' if step > 0 else 'quieter'}")
                st["threshold"] = new
    amp_gain = max((blk.get("match", {}).get("gain", 0) for blk in r["chain"] if blk["type"] == "amp"), default=0)
    if not gates and b["noise"] == "high" and amp_gain >= 2:
        r["chain"].insert(0, {"id": "guitar-gate", "type": "noise-gate", "importance": "optional",
                              "settings": {"threshold": 25}, "why": "Single-coil hum into a driven amp."})
        changes.append("added guitar-gate (threshold 25): single-coil hum gets loud with this much gain")

    # 4. What a patch can't change: the pickup's own character.
    if src_kind != dst_kind:
        if dst_kind.startswith("single"):
            notes.append(f"{dst_words} has less output and sustain than {src_words}. The patch makes up the level, "
                         f"but high-gain parts will feel looser and hum more"
                         + ("; a boost or overdrive in front tightens it" if amp_gain >= 3 else "") + ".")
        elif src_kind.startswith("single"):
            notes.append(f"The {src_kind} sparkle and twang of {src_words} can't be EQ'd into {dst_words}: expect a "
                         f"thicker, smoother sound. Brighter amp settings or the guitar's tone knob fully up get "
                         f"closest.")
        if dst_kind == "active humbucker" and amp_gain <= 1:
            notes.append(f"Clean tone with active pickups: the amp gain was lowered, but if it still breaks up, "
                         f"lower the amp's gain or the guitar's volume a little.")
    lost = sorted(set(a.get("voicing", [])) - set(b.get("voicing", [])))
    gained = sorted(set(b.get("voicing", [])) - set(a.get("voicing", [])))
    if lost or gained:
        notes.append("Pickup character: " + "; ".join(
            x for x in (f"less {', '.join(lost)}" if lost else "", f"more {', '.join(gained)}" if gained else "") if x)
            + " than before.")
    if not changes:
        changes.append(f"no setting changes: {src_words} and {dst_words} are treated alike")
    r["adapted_for"] = {"profile": dst, "pickup": dst_pickup, "changes": changes}
    return r, changes, notes


def main(args: list[str]) -> int:
    out = None
    if "-o" in args:
        i = args.index("-o")
        out, args = args[i + 1], args[:i] + args[i + 2:]
    recipe = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    if "--move" in args:
        i = args.index("--move")
        (sp, _, spu), (dp, _, dpu) = args[i + 1].partition(":"), args[i + 2].partition(":")
        moved, changes, notes = move(recipe, sp, spu or None, dp, dpu or None)
        print(f"{recipe['name']} -> {profile(dp)['name']}, {moved['guitar']['pickup']} pickup")
        for c in changes:
            print(f"  - {c}")
        for n in notes:
            print(f"  note: {n}")
        if out:
            Path(out).write_text(json.dumps(moved, indent=1, ensure_ascii=False), encoding="utf-8")
        return 0
    adapted, changes = adapt(recipe, args[1] if len(args) > 1 else None)
    g = adapted["adapted_for"]
    print(f"{recipe['name']} -> {profile(g['profile'])['name']}, {g['pickup']} pickup")
    for c in changes or ["no changes"]:
        print(f"  - {c}")
    if out:
        Path(out).write_text(json.dumps(adapted, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
