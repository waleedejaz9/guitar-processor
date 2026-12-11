"""Convert cab IRs (impulse responses) to the format the Ampero loads (#17).

The Ampero takes 24-bit / 44.1 kHz mono WAV files, 1024 points long (manual, V4.0 and V4.1
specifications), into 20 User IR slots. Most IRs you download aren't that: 48 or 96 kHz, stereo,
32-bit float, or 200-500 ms long. This converts any of them, and says what it changed.

Usage:
  python ir/convert.py IR.wav [more.wav | pack.zip | folder ...] [-o out_dir]
         [--channel mix|left|right] [--keep-delay] [--normalize peak|none] [--fade 64]

Steps, per file:
  1. Read the WAV: 8/16/24/32-bit PCM or 32/64-bit float, any rate, mono or multi-channel
     (WAVE_FORMAT_EXTENSIBLE too). Only the standard library is used.
  2. Make it mono. Default "mix" averages the channels; when they're clearly different
     (two mics), the report says so, and --channel left/right keeps one instead.
  3. Remove silence before the first sound (--keep-delay turns this off). A delay at the
     start wastes points of a 1024-point IR and adds latency.
  4. Resample to 44.1 kHz with a windowed-sinc filter (only the 1024 output points are computed).
  5. Cut to 1024 points (23.2 ms) with a short fade at the end, so the cut doesn't click.
     The report gives how much of the IR's energy was past the cut: cab IRs keep nearly all
     of it, while IRs with room or reverb lose their tail.
  6. Normalize the peak to -1 dBFS (--normalize none keeps the level), then write 24-bit PCM.

Names: the Ampero keeps a User IR's name in 32 bytes, so file names are cut to 28 characters
plus .wav, and anything outside plain ASCII is replaced.
"""
from __future__ import annotations

import io
import math
import re
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

RATE = 44100
POINTS = 1024
BITS = 24
NAME_MAX = 28            # + ".wav" fits the 32-byte name field
PEAK_DB = -1.0
SILENCE_DB = -60.0       # leading samples quieter than this (vs the peak) are silence
PRE_ROLL = 2             # keep this many samples before the first sound
TAPS = 32                # sinc zero-crossings each side of the resampling filter
MAX_FILE = 20 * 1024 * 1024
MAX_FILES = 500

PCM, FLOAT, EXTENSIBLE = 1, 3, 0xFFFE


@dataclass
class Wav:
    rate: int
    channels: list[list[float]]    # samples in -1..1, one list per channel
    bits: int
    fmt: str                       # "PCM" or "float"


@dataclass
class Converted:
    name: str                      # output file name
    data: bytes                    # the 24-bit / 44.1 kHz / mono / 1024-point WAV
    source: str                    # what the input was, in words
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tail_lost: float = 0.0         # share of energy past the 1024th point (0-1)

    def as_dict(self) -> dict:
        return {"name": self.name, "source": self.source, "changes": self.changes,
                "warnings": self.warnings, "tail_lost_pct": round(100 * self.tail_lost, 2)}


# --- reading --------------------------------------------------------------------
def read_wav(data: bytes) -> Wav:
    if len(data) < 12 or data[:4] not in (b"RIFF", b"RF64") or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = body
        elif cid == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if fmt is None or raw is None or len(fmt) < 16:
        raise ValueError("WAV file has no fmt or data chunk")
    tag, nch, rate, _, align, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == EXTENSIBLE and len(fmt) >= 26:
        tag = struct.unpack_from("<H", fmt, 24)[0]   # first 2 bytes of the sub-format GUID
    if nch < 1 or rate < 8000 or rate > 768000 or align < 1:
        raise ValueError("WAV header doesn't make sense")
    width = bits // 8
    if tag == PCM and bits in (8, 16, 24, 32):
        def sample(b: bytes) -> float:
            if width == 1:
                return (b[0] - 128) / 128
            v = int.from_bytes(b, "little", signed=True)
            return v / float(1 << (bits - 1))
        kind = "PCM"
    elif tag == FLOAT and bits in (32, 64):
        code = "<f" if bits == 32 else "<d"
        sample = lambda b: struct.unpack(code, b)[0]  # noqa: E731
        kind = "float"
    else:
        raise ValueError(f"unsupported WAV encoding (format {tag}, {bits}-bit)")
    frames = len(raw) // align
    if frames == 0:
        raise ValueError("WAV file has no samples")
    chans = [[0.0] * frames for _ in range(nch)]
    for i in range(frames):
        o = i * align
        for c in range(nch):
            s = sample(raw[o + c * width:o + (c + 1) * width])
            chans[c][i] = s if math.isfinite(s) else 0.0
    return Wav(rate, chans, bits, kind)


# --- processing -----------------------------------------------------------------
def correlation(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b), 4096)
    sab = sum(a[i] * b[i] for i in range(n))
    saa = sum(x * x for x in a[:n])
    sbb = sum(x * x for x in b[:n])
    return sab / math.sqrt(saa * sbb) if saa and sbb else 1.0


def onset(x: list[float]) -> int:
    peak = max((abs(v) for v in x), default=0.0)
    if peak == 0:
        return 0
    floor = peak * 10 ** (SILENCE_DB / 20)
    first = next(i for i, v in enumerate(x) if abs(v) >= floor)
    return max(0, first - PRE_ROLL)


def _kernel(t: float, cutoff: float) -> float:
    """Windowed sinc (Blackman), t in input samples, cutoff as a fraction of the input rate."""
    if abs(t) >= TAPS / (2 * cutoff):
        return 0.0
    w = 0.42 + 0.5 * math.cos(math.pi * t * 2 * cutoff / TAPS) + 0.08 * math.cos(2 * math.pi * t * 2 * cutoff / TAPS)
    arg = 2 * cutoff * t
    return 2 * cutoff * w * (1.0 if arg == 0 else math.sin(math.pi * arg) / (math.pi * arg))


def resample(x: list[float], src: int, dst: int, count: int) -> list[float]:
    """The first `count` samples of x resampled from src to dst Hz (band-limited)."""
    if src == dst:
        return (x + [0.0] * count)[:count]
    ratio = src / dst
    cutoff = 0.5 * min(1.0, dst / src) * 0.95          # of the input rate
    half = int(math.ceil(TAPS / (2 * cutoff)))
    out = []
    n = len(x)
    for k in range(count):
        t = k * ratio
        c = int(t)
        acc = 0.0
        for i in range(max(0, c - half), min(n, c + half + 1)):
            acc += x[i] * _kernel(t - i, cutoff)
        out.append(acc)
    return out


def safe_name(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[^A-Za-z0-9 _.()+-]", "_", stem).strip(" ._") or "IR"
    return stem[:NAME_MAX].rstrip(" ._") + ".wav"


def write_wav(x: list[float], rate: int = RATE) -> bytes:
    frames = bytearray()
    top = (1 << (BITS - 1)) - 1
    for v in x:
        frames += int(max(-top - 1, min(top, round(v * top)))).to_bytes(3, "little", signed=True)
    fmt = struct.pack("<HHIIHH", PCM, 1, rate, rate * 3, 3, BITS)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(frames)) + frames
    return b"RIFF" + struct.pack("<I", len(body)) + body


def convert(data: bytes, name: str, channel: str = "mix", keep_delay: bool = False,
            normalize: str = "peak", fade: int = 64) -> Converted:
    if len(data) > MAX_FILE:
        raise ValueError(f"{name}: file is too big for an IR")
    w = read_wav(data)
    dur_ms = 1000 * len(w.channels[0]) / w.rate
    nch = len(w.channels)
    source = (f"{w.rate / 1000:g} kHz, {w.bits}-bit {w.fmt}, {'mono' if nch == 1 else f'{nch} channels'}, "
              f"{len(w.channels[0])} points ({dur_ms:.1f} ms)")
    res = Converted(safe_name(name), b"", source)
    if res.name != Path(name).name:
        res.changes.append(f"renamed to {res.name} (the Ampero keeps 32 characters, plain ASCII)")

    # 1. mono
    if nch == 1:
        x = w.channels[0]
    elif channel in ("left", "right"):
        x = w.channels[0 if channel == "left" else 1]
        res.changes.append(f"kept the {channel} channel")
    else:
        x = [sum(c[i] for c in w.channels) / nch for i in range(len(w.channels[0]))]
        res.changes.append(f"mixed {nch} channels to mono")
        if nch >= 2 and correlation(w.channels[0], w.channels[1]) < 0.9:
            res.warnings.append("left and right are different (two mics?): mixing them can thin the sound; "
                                "try keeping only the left or the right channel and compare")
    if max((abs(v) for v in x), default=0) == 0:
        raise ValueError(f"{name}: the IR is silent")

    # 2. leading silence
    if not keep_delay:
        start = onset(x)
        if start:
            res.changes.append(f"removed {1000 * start / w.rate:.2f} ms of silence before the sound")
            x = x[start:]

    # 3. resample + 4. cut, measuring what the cut loses
    need = int(math.ceil(POINTS * w.rate / RATE)) + 1
    energy = sum(v * v for v in x)
    kept = sum(v * v for v in x[:need])
    res.tail_lost = 0.0 if energy == 0 else max(0.0, 1 - kept / energy)
    y = resample(x, w.rate, RATE, POINTS)
    if w.rate != RATE:
        res.changes.append(f"resampled {w.rate / 1000:g} kHz -> 44.1 kHz")
    out_ms = 1000 * POINTS / RATE
    if len(x) * RATE / w.rate > POINTS:
        res.changes.append(f"cut to {POINTS} points ({out_ms:.1f} ms) with a {fade}-point fade-out")
        for i in range(fade):
            y[POINTS - fade + i] *= 0.5 * (1 + math.cos(math.pi * (i + 1) / fade))
    elif len(x) * RATE / w.rate < POINTS:
        res.changes.append(f"padded with silence to {POINTS} points")
    if res.tail_lost > 0.02:
        res.warnings.append(f"{100 * res.tail_lost:.1f}% of the IR's energy is after {out_ms:.1f} ms and is lost: "
                            f"it has room sound or a long tail, which 1024 points can't hold")

    # 5. level
    peak = max(abs(v) for v in y)
    if normalize == "peak" and peak > 0:
        gain = 10 ** (PEAK_DB / 20) / peak
        if abs(20 * math.log10(gain)) >= 0.1:
            res.changes.append(f"level {20 * math.log10(gain):+.1f} dB (peak at {PEAK_DB:g} dBFS)")
        y = [v * gain for v in y]
    elif peak > 1:
        y = [v / peak for v in y]
        res.changes.append("scaled down to avoid clipping")
    if w.bits != BITS or w.fmt != "PCM":
        res.changes.append(f"written as 24-bit PCM (was {w.bits}-bit {w.fmt})")
    res.data = write_wav(y)
    return res


# --- many files -----------------------------------------------------------------
def gather(paths: list[Path]) -> list[tuple[str, bytes]]:
    """(name, bytes) for every .wav in the given files, folders and zips."""
    out: list[tuple[str, bytes]] = []
    for p in paths:
        if p.is_dir():
            out += [(f.name, f.read_bytes()) for f in sorted(p.rglob("*")) if f.suffix.lower() == ".wav"]
        elif p.suffix.lower() == ".zip":
            out += from_zip(p.read_bytes())
        else:
            out.append((p.name, p.read_bytes()))
    return out


def from_zip(data: bytes) -> list[tuple[str, bytes]]:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".wav")
                 and "__MACOSX" not in i.filename and not Path(i.filename).name.startswith("._")]
        if len(infos) > MAX_FILES:
            raise ValueError(f"the zip holds {len(infos)} WAV files; the limit is {MAX_FILES}")
        for i in infos:
            if i.file_size > MAX_FILE:
                raise ValueError(f"{i.filename} is too big for an IR")
            out.append((Path(i.filename).name, z.read(i)))
    return out


def unique_names(results: list[Converted]) -> None:
    seen: dict[str, int] = {}
    for r in results:
        key = r.name.lower()
        if key in seen:
            seen[key] += 1
            stem = Path(r.name).stem[:NAME_MAX - 3]
            r.name = f"{stem}-{seen[key]}.wav"
            r.changes.append(f"renamed to {r.name}: another IR had the same name")
        else:
            seen[key] = 1


def convert_many(files: list[tuple[str, bytes]], **opts) -> tuple[list[Converted], list[str]]:
    results, errors = [], []
    for name, data in files:
        try:
            results.append(convert(data, name, **opts))
        except (ValueError, struct.error) as e:
            errors.append(f"{name}: {e}" if not str(e).startswith(name) else str(e))
    unique_names(results)
    return results, errors


def zip_results(results: list[Converted], report: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in results:
            z.writestr(r.name, r.data)
        z.writestr("converted.txt", report)
    return buf.getvalue()


def report(results: list[Converted], errors: list[str]) -> str:
    lines = [f"{len(results)} IR(s) converted to 24-bit / 44.1 kHz / mono / {POINTS} points for the Ampero.",
             "Load them with Ampero Editor into User IR slots 1-20, then pick the slot in the CAB block.", ""]
    for r in results:
        lines.append(f"{r.name}  (was {r.source})")
        lines += [f"  - {c}" for c in r.changes]
        lines += [f"  ! {w}" for w in r.warnings]
    if errors:
        lines += ["", "Not converted:"] + [f"  - {e}" for e in errors]
    return "\n".join(lines) + "\n"


def main(args: list[str]) -> int:
    def opt(name, default=None):
        nonlocal args
        if name in args:
            i = args.index(name)
            val, args = args[i + 1], args[:i] + args[i + 2:]
            return val
        return default

    def flag(name):
        nonlocal args
        if name in args:
            args.remove(name)
            return True
        return False

    out = Path(opt("-o", "ir/converted"))
    channel = opt("--channel", "mix")
    normalize = opt("--normalize", "peak")
    fade = int(opt("--fade", "64"))
    keep = flag("--keep-delay")
    if not args or channel not in ("mix", "left", "right") or normalize not in ("peak", "none") or not 0 <= fade <= 512:
        print(__doc__)
        return 2
    results, errors = convert_many(gather([Path(a) for a in args]), channel=channel, keep_delay=keep,
                                   normalize=normalize, fade=fade)
    out.mkdir(parents=True, exist_ok=True)
    for r in results:
        (out / r.name).write_bytes(r.data)
    text = report(results, errors)
    (out / "converted.txt").write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"Written to {out}")
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
