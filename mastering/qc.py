"""Release quality control: technical checks, lossy-codec overshoot, platform normalization."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

import soundfile as sf

from . import audio_io, dsp

# (name, playback reference LUFS, policy). Platform behaviour changes; treat as approximate.
PLATFORMS = [
    ("Spotify", -14.0, "up_and_down"),
    ("Apple Music", -16.0, "up_and_down"),
    ("YouTube", -14.0, "down_only"),
    ("Tidal", -14.0, "down_only"),
    ("Amazon Music", -14.0, "down_only"),
    ("Deezer", -15.0, "down_only"),
]


def platform_projection(lufs: float, tp: float) -> list[dict]:
    """Gain each platform's loudness normalization would apply on playback."""
    out = []
    for name, ref, policy in PLATFORMS:
        g = ref - lufs
        if g > 0:
            g = 0.0 if policy == "down_only" else min(g, max(0.0, -1.0 - tp))
        out.append({"platform": name, "reference_lufs": ref, "gain_db": round(g, 1),
                    "plays_at_lufs": round(lufs + g, 1)})
    return out


def _roundtrip_aac(x, sr, td):
    if not shutil.which("afconvert"):
        return None
    src, enc, dec = (os.path.join(td, n) for n in ("src.wav", "enc.m4a", "dec.wav"))
    audio_io.save(src, x, sr, 24, dither=False)
    a = subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "256000", "-q", "127", src, enc],
                       capture_output=True)
    b = subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEF32", enc, dec], capture_output=True)
    if a.returncode or b.returncode:
        return None
    return sf.read(dec, dtype="float64", always_2d=True)[0]


def _roundtrip_sf(x, sr, td, fmt, subtype, ext):
    path = os.path.join(td, f"enc.{ext}")
    try:
        # write in chunks: libsndfile's Vorbis encoder crashes on very large single writes
        with sf.SoundFile(path, "w", samplerate=sr, channels=x.shape[1], format=fmt, subtype=subtype) as f:
            for i in range(0, len(x), 65536):
                f.write(x[i:i + 65536])
        return sf.read(path, dtype="float64", always_2d=True)[0]
    except Exception:
        return None


def codec_check(x, sr) -> list[dict]:
    """Encode/decode through lossy codecs and measure the true peak of the result."""
    out = []
    with tempfile.TemporaryDirectory() as td:
        for name, y in (
            ("AAC 256k (Apple encoder)", _roundtrip_aac(x, sr, td)),
            ("Ogg Vorbis", _roundtrip_sf(x, sr, td, "OGG", "VORBIS", "ogg")),
            ("MP3", _roundtrip_sf(x, sr, td, "MP3", "MPEG_LAYER_III", "mp3")),
        ):
            if y is not None and y.size:
                out.append({"codec": name, "true_peak_dbtp": round(dsp.true_peak_db(y, sr), 2)})
    return out


def run_qc(x, sr, a: dict, ceiling_dbtp: float = -1.0, codecs: bool = True) -> dict:
    """a is analysis.analyze(x, sr). Returns {'checks': [...], 'platforms': [...], 'verdict': ...}."""
    checks = []

    def add(name, status, value, detail=""):
        checks.append({"check": name, "status": status, "value": value, "detail": detail})

    ld, p, st, e, f_ = a["loudness"], a["peaks"], a["stereo"], a["edges"], a["file"]
    if ld["integrated_lufs"] is None:
        return {"checks": [{"check": "signal", "status": "fail", "value": None, "detail": "file is silent"}],
                "platforms": [], "verdict": "fail"}
    tp = p["true_peak_dbtp"]
    add("true peak", "pass" if tp <= ceiling_dbtp + 0.05 else "fail", f"{tp:+.2f} dBTP", f"ceiling {ceiling_dbtp:+.1f} dBTP")
    add("clipping", "pass" if p["flat_top_runs"] == 0 else "warn", f"{p['flat_top_runs']} flat-top runs",
        "" if p["flat_top_runs"] == 0 else "clipped peaks present (may come from the source mix)")
    lufs = ld["integrated_lufs"]
    add("integrated loudness", "pass" if -20 <= lufs <= -6 else "warn", f"{lufs:.1f} LUFS",
        "" if -20 <= lufs <= -6 else "outside the usual -20..-6 LUFS range for released music")
    plr = p["plr_db"]
    add("dynamics (PLR)", "pass" if plr >= 8 else "warn", f"{plr:.1f} dB",
        "" if plr >= 8 else "very dense; streaming normalization will turn it down with no loudness benefit")
    dc = max(v for v in p["dc_offset_db"] if v is not None)
    add("DC offset", "pass" if dc <= -60 else "warn", f"{dc:.0f} dBFS")
    add("sample rate", "pass" if f_["sample_rate"] >= 44100 else "fail", f"{f_['sample_rate']} Hz")
    if st["is_mono"]:
        add("stereo", "warn", "mono", "both channels identical; fine if intended")
    else:
        c05 = st["correlation_p05"]
        add("phase correlation", "pass" if c05 is None or c05 >= 0 else "warn", f"p05 {c05}",
            "" if c05 is None or c05 >= 0 else "sections go out of phase")
        ml = st["mono_fold_loss_lu"]
        add("mono compatibility", "pass" if ml >= -3 else "warn", f"{ml:+.1f} LU when summed to mono")
        low = min((a["bands"][b]["correlation"] for b in ("sub", "bass")
                   if a["bands"].get(b, {}).get("correlation") is not None), default=1.0)
        add("low-end mono", "pass" if low >= 0.6 else "warn", f"min correlation {low:.2f} below 200 Hz")
        bal = st["balance_r_minus_l_db"]
        add("L/R balance", "pass" if abs(bal) <= 1.5 else "warn", f"{bal:+.2f} dB (R-L)")
    lead = e["lead_silence_s"] or 0.0
    hard = e["first_sample_dbfs"] is not None and e["first_sample_dbfs"] > -60
    add("start", "warn" if lead > 0.5 or hard else "pass", f"{lead:.3f} s lead-in",
        "hard start at sample 0: add a short fade-in" if hard else ("long silence before the music" if lead > 0.5 else ""))
    add("ending", "pass" if e["end_rms_dbfs"] is None or e["end_rms_dbfs"] <= -50 else "warn",
        f"ends at {e['end_rms_dbfs']} dBFS", "" if (e["end_rms_dbfs"] or -99) <= -50 else "tail is cut, not faded")
    if codecs:
        for c in codec_check(x, sr):
            v = c["true_peak_dbtp"]
            status = "fail" if v > 0.0 else ("warn" if v > -0.3 else "pass")
            add(f"codec: {c['codec']}", status, f"{v:+.2f} dBTP after decode",
                "" if status == "pass" else "lossy encode overshoots; lower the limiter ceiling")
    statuses = {c["status"] for c in checks}
    return {"checks": checks, "platforms": platform_projection(lufs, tp),
            "verdict": "fail" if "fail" in statuses else ("pass_with_warnings" if "warn" in statuses else "pass")}


def format_qc(q: dict) -> str:
    mark = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
    lines = [f"QC verdict: {q['verdict'].upper()}"]
    for c in q["checks"]:
        lines.append(f"  [{mark[c['status']]}] {c['check']:<28} {c['value']}" + (f"  ({c['detail']})" if c["detail"] else ""))
    if q["platforms"]:
        lines.append("  Playback after loudness normalization (approximate):")
        for p in q["platforms"]:
            lines.append(f"    {p['platform']:<13} {p['gain_db']:+5.1f} dB -> {p['plays_at_lufs']:.1f} LUFS")
    return "\n".join(lines)
