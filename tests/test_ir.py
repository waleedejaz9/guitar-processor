"""Tests for IR conversion (ir/convert.py, #17). Run: python tests/test_ir.py"""
from __future__ import annotations

import base64
import io
import math
import random
import struct
import sys
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ir"))
sys.path.insert(0, str(ROOT / "web"))
import convert as C  # noqa: E402
from server import handle_api  # noqa: E402


def make_wav(chans: list[list[float]], rate: int, bits: int = 24, fmt: str = "pcm", extensible: bool = False) -> bytes:
    n, frames = len(chans), len(chans[0])
    raw = bytearray()
    for i in range(frames):
        for c in chans:
            v = c[i]
            if fmt == "float":
                raw += struct.pack("<f" if bits == 32 else "<d", v)
            elif bits == 8:
                raw.append(int(round(v * 127)) + 128)
            else:
                raw += int(round(v * ((1 << (bits - 1)) - 1))).to_bytes(bits // 8, "little", signed=True)
    tag = 3 if fmt == "float" else 1
    align = n * bits // 8
    if extensible:
        f = struct.pack("<HHIIHH", 0xFFFE, n, rate, rate * align, align, bits) + struct.pack("<HHI", 22, bits, 0) \
            + struct.pack("<H", tag) + bytes(14)
    else:
        f = struct.pack("<HHIIHH", tag, n, rate, rate * align, align, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(f)) + f + b"LIST" + struct.pack("<I", 4) + b"INFO" \
        + b"data" + struct.pack("<I", len(raw)) + bytes(raw)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def cab(rate: int, ms: float, seed: int = 1, delay: int = 0) -> list[float]:
    rnd = random.Random(seed)
    n = int(rate * ms / 1000)
    a = math.exp(-2 * math.pi * 5000 / rate)
    y, prev = [], 0.0
    for i in range(n):
        prev = rnd.gauss(0, 1) * math.exp(-i / rate / 0.004) * (1 - a) + prev * a
        y.append(prev)
    peak = max(abs(v) for v in y)
    return [0.0] * delay + [0.7 * v / peak for v in y]


def check_output(data: bytes) -> list[float]:
    w = wave.open(io.BytesIO(data))
    assert (w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()) == (1, 44100, 3, 1024)
    raw = w.readframes(1024)
    return [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8388607 for i in range(0, len(raw), 3)]


def test_every_input_format_gives_the_ampero_format():
    x = cab(48000, 100)
    for bits, fmt, ext in ((8, "pcm", False), (16, "pcm", False), (24, "pcm", False), (32, "pcm", False),
                           (32, "float", False), (64, "float", False), (24, "pcm", True), (32, "float", True)):
        r = C.convert(make_wav([x], 48000, bits, fmt, ext), "cab.wav")
        y = check_output(r.data)
        assert abs(max(abs(v) for v in y) - 10 ** (-1 / 20)) < 1e-3, (bits, fmt)


def test_rates_and_channels():
    for rate in (22050, 44100, 48000, 88200, 96000, 192000):
        r = C.convert(make_wav([cab(rate, 50), cab(rate, 50)], rate), f"cab {rate}.wav")
        check_output(r.data)
        assert any("mixed 2 channels" in c for c in r.changes)
        assert (rate == 44100) != any("resampled" in c for c in r.changes)


def test_resampling_keeps_a_sine():
    rate = 96000
    x = [math.sin(2 * math.pi * 1000 * i / rate) for i in range(rate // 10)]
    y = C.resample(x, rate, 44100, 1024)
    err = max(abs(y[i] - math.sin(2 * math.pi * 1000 * i / 44100)) for i in range(100, 1024))
    assert err < 1e-3, err
    # nothing above the new Nyquist survives: a 30 kHz tone at 96 kHz comes out near silent
    x = [math.sin(2 * math.pi * 30000 * i / rate) for i in range(rate // 10)]
    y = C.resample(x, rate, 44100, 1024)
    assert max(abs(v) for v in y[100:]) < 0.01


def test_leading_silence_trimmed_or_kept():
    x = cab(44100, 50, delay=300)
    r = C.convert(make_wav([x], 44100), "late.wav")
    y = check_output(r.data)
    assert any("silence" in c for c in r.changes)
    assert max(range(20), key=lambda i: abs(y[i])) < 20          # the sound starts right away
    r = C.convert(make_wav([x], 44100), "late.wav", keep_delay=True)
    y = check_output(r.data)
    assert max(abs(v) for v in y[:290]) == 0


def test_tail_loss_reported_and_fade():
    short = C.convert(make_wav([cab(44100, 20)], 44100), "short.wav")
    assert short.tail_lost < 0.02 and not short.warnings
    roomy = cab(44100, 20) + [0.2 * math.sin(i) * math.exp(-i / 20000) for i in range(30000)]
    r = C.convert(make_wav([roomy], 44100), "room.wav")
    assert r.tail_lost > 0.5 and any("lost" in w for w in r.warnings)
    y = check_output(r.data)
    assert abs(y[-1]) < 1e-4                                        # faded to zero at the cut


def test_two_different_mics_warn():
    r = C.convert(make_wav([cab(48000, 50, 1), cab(48000, 50, 2)], 48000), "two.wav")
    assert any("two mics" in w for w in r.warnings)
    r = C.convert(make_wav([cab(48000, 50, 1), cab(48000, 50, 2)], 48000), "two.wav", channel="right")
    assert any("right channel" in c for c in r.changes) and not r.warnings


def test_names():
    assert C.safe_name("Mesa 4x12 V30 SM57 cap edge 1in – very long name.wav") == "Mesa 4x12 V30 SM57 cap edge.wav"
    assert len(C.safe_name("x" * 80 + ".wav")) <= 32
    assert C.safe_name("Ünïcødé.wav").isascii()
    rs, _ = C.convert_many([("a.wav", make_wav([cab(44100, 20)], 44100)), ("A.WAV", make_wav([cab(44100, 20)], 44100))])
    assert rs[0].name.lower() != rs[1].name.lower()


def test_bad_inputs():
    for data in (b"", b"RIFF0000WAVE", b"hello", make_wav([[0.0] * 100], 44100)):
        try:
            C.convert(data, "bad.wav")
        except (ValueError, struct.error):
            pass
        else:
            raise AssertionError(data[:12])
    rs, errs = C.convert_many([("bad.wav", b"nope"), ("ok.wav", make_wav([cab(44100, 20)], 44100))])
    assert len(rs) == 1 and len(errs) == 1


def test_zip_packs():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Pack/V30 57.wav", make_wav([cab(48000, 30)], 48000))
        z.writestr("Pack/Greenback 121.wav", make_wav([cab(96000, 30)], 96000, 32, "float"))
        z.writestr("__MACOSX/Pack/._V30 57.wav", b"junk")
        z.writestr("Pack/readme.txt", "hi")
    found = C.from_zip(buf.getvalue())
    assert sorted(n for n, _ in found) == ["Greenback 121.wav", "V30 57.wav"]
    rs, errs = C.convert_many(found)
    out = zipfile.ZipFile(io.BytesIO(C.zip_results(rs, C.report(rs, errs))))
    assert sorted(out.namelist()) == ["Greenback 121.wav", "V30 57.wav", "converted.txt"]


def test_api():
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    wav = make_wav([cab(48000, 40), cab(48000, 40)], 48000)
    status, r = handle_api("/api/ir/convert", {"files": [{"name": "cab.wav", "data": b64(wav)},
                                                         {"name": "notes.txt", "data": b64(b"x")}]})
    assert status == 200 and len(r["results"]) == 1 and len(r["errors"]) == 1 and r["zip"], r
    check_output(base64.b64decode(r["results"][0]["data"]))
    status, r = handle_api("/api/ir/convert", {"files": [{"name": "..\\\\evil\\\\x.wav", "data": b64(wav)}]})
    assert status == 200 and r["results"][0]["name"] == "x.wav"
    for bad in ({}, {"files": []}, {"files": [{"name": "a.wav", "data": "!!"}]}, {"files": ["x"]},
                {"files": [{"name": "a.wav", "data": b64(wav)}], "channel": "middle"}):
        assert handle_api("/api/ir/convert", bad)[0] == 400, bad
    status, r = handle_api("/api/ir/convert", {"files": [{"name": "p.zip", "data": b64(b"not a zip")}]})
    assert status == 200 and not r["results"] and r["errors"] and r["zip"] is None


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
