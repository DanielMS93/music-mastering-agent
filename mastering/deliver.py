"""Build the release package from an approved master."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import soundfile as sf
import soxr

from . import analysis, audio_io, dsp, qc


def _sr_tag(sr: int) -> str:
    return f"{sr / 1000:g}k".replace(".", "_")


def _fit_ceiling(x, sr, ceiling):
    """Scalar trim so the true peak respects the ceiling (resampling can raise peaks)."""
    tp = dsp.true_peak_db(x, sr)
    trim = min(0.0, ceiling - 0.02 - tp) if tp > ceiling else 0.0
    return x * dsp.lin(trim), trim


def _write_mp3(path, wav_path, x, sr):
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav_path, "-c:a", "libmp3lame", "-b:a", "320k", path],
                           capture_output=True)
        if r.returncode == 0:
            return True
    try:
        with sf.SoundFile(path, "w", samplerate=sr, channels=x.shape[1], format="MP3", subtype="MPEG_LAYER_III") as f:
            for i in range(0, len(x), 65536):
                f.write(x[i:i + 65536])
        return True
    except Exception:
        return False


def _report_md(name, sidecar, a, q, outputs, notes) -> str:
    ld, p = a["loudness"], a["peaks"]
    L = [f"# Mastering report: {name}", ""]
    if sidecar:
        ch = sidecar["chain"]
        b = sidecar["before"]
        L += [f"**Chain:** {ch.get('name', '')}  ", f"**Intent:** {ch.get('intent', '')}", "",
              "## Before and after", "", "| | Mix | Master |", "|---|---|---|",
              f"| Integrated loudness | {b['loudness']['integrated_lufs']} LUFS | {ld['integrated_lufs']} LUFS |",
              f"| True peak | {b['peaks']['true_peak_dbtp']} dBTP | {p['true_peak_dbtp']} dBTP |",
              f"| PLR | {b['peaks']['plr_db']} dB | {p['plr_db']} dB |",
              f"| Loudness range | {b['loudness']['lra_lu']} LU | {ld['lra_lu']} LU |",
              f"| Stereo correlation | {b['stereo']['correlation']} | {a['stereo']['correlation']} |",
              f"| Spectral tilt | {b['tone']['tilt_db_per_oct_100_10k']} dB/oct | {a['tone']['tilt_db_per_oct_100_10k']} dB/oct |",
              "", "## What was done and why", ""]
        for i, s in enumerate(sidecar["stages"], 1):
            L.append(f"{i}. **{s['type']}**: {s.get('note') or 'no rationale recorded'}")
            params = {k: v for k, v in s["params"].items() if k != "references"}
            L.append(f"   - settings: `{json.dumps(params)}`")
            if s["report"]:
                L.append(f"   - measured: `{json.dumps(s['report'])}`")
        if sidecar.get("warnings"):
            L += ["", "**Render warnings:**"] + [f"- {w}" for w in sidecar["warnings"]]
    else:
        L += [f"Integrated loudness {ld['integrated_lufs']} LUFS, true peak {p['true_peak_dbtp']} dBTP, PLR {p['plr_db']} dB."]
    L += ["", "## Quality control", "", "```", qc.format_qc(q), "```", "", "## Files", ""]
    L += [f"- `{os.path.basename(o['file'])}`: {o['what']}" for o in outputs]
    if notes:
        L += ["", "## Notes", ""] + [f"- {n}" for n in notes]
    return "\n".join(L) + "\n"


def deliver(master_path: str, out_dir: str, name: str, ceiling: float = -1.0) -> dict:
    x, sr, meta = audio_io.load(master_path)
    os.makedirs(out_dir, exist_ok=True)
    a = analysis.analyze(x, sr, meta)
    q = qc.run_qc(x, sr, a, ceiling)
    sidecar_path = os.path.splitext(master_path)[0] + ".render.json"
    sidecar = json.load(open(sidecar_path)) if os.path.exists(sidecar_path) else None
    outputs, notes = [], []

    hi = os.path.join(out_dir, f"{name}_master_24bit_{_sr_tag(sr)}.wav")
    audio_io.save(hi, x, sr, 24)
    outputs.append({"file": hi, "what": f"primary master, 24-bit / {sr} Hz WAV (upload this where 24-bit is accepted)"})

    y = x if sr == 44100 else soxr.resample(x, sr, 44100, quality="VHQ")
    y, trim = _fit_ceiling(y, 44100, ceiling)
    if trim < 0:
        notes.append(f"16-bit/44.1 kHz version trimmed {trim:.2f} dB after sample-rate conversion to keep the true-peak ceiling")
    cd = os.path.join(out_dir, f"{name}_master_16bit_44_1k.wav")
    audio_io.save(cd, y, 44100, 16, dither=True)
    outputs.append({"file": cd, "what": "16-bit / 44.1 kHz WAV, TPDF dithered (CD and distributors that require 16/44.1)"})

    mp3 = os.path.join(out_dir, f"{name}_preview_320.mp3")
    if _write_mp3(mp3, cd, y, 44100):
        outputs.append({"file": mp3, "what": "MP3 preview for sharing (not for distribution upload)"})

    with open(os.path.join(out_dir, f"{name}_qc.json"), "w") as f:
        json.dump({"analysis": a, "qc": q}, f, indent=2)
    report = os.path.join(out_dir, f"{name}_mastering_report.md")
    with open(report, "w") as f:
        f.write(_report_md(name, sidecar, a, q, outputs, notes))
    return {"outputs": outputs, "report": report, "qc": q, "notes": notes}
