"""Audio file loading and saving (with TPDF dither for fixed-point output)."""
from __future__ import annotations

import os
import subprocess
import tempfile

import numpy as np
import soundfile as sf


def load(path: str):
    """Return (x float64 [n, 2], sr, meta). Mono is duplicated to dual-mono."""
    path = str(path)
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    try:
        info = sf.info(path)
        x, sr = sf.read(path, dtype="float64", always_2d=True)
        meta = {"format": info.format, "subtype": info.subtype}
    except Exception:
        with tempfile.TemporaryDirectory() as td:
            tmp = os.path.join(td, "decoded.wav")
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-c:a", "pcm_f32le", tmp],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"cannot decode {path}: {r.stderr.strip()}")
            x, sr = sf.read(tmp, dtype="float64", always_2d=True)
        meta = {"format": os.path.splitext(path)[1].lstrip(".").upper(), "subtype": "decoded via ffmpeg"}
    meta["source_channels"] = x.shape[1]
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    elif x.shape[1] != 2:
        raise ValueError(f"{path}: {x.shape[1]} channels; only mono/stereo are supported")
    meta["path"] = path
    return x, int(sr), meta


def quantize(x: np.ndarray, bits: int, dither: bool = True, seed: int = 0) -> np.ndarray:
    """Quantize float audio to `bits` with TPDF dither. Returns int32, left-justified."""
    scale = float(2 ** (bits - 1))
    y = x * scale
    if dither:
        rng = np.random.default_rng(seed)
        y = y + rng.random(y.shape) - rng.random(y.shape)  # TPDF, +/-1 LSB
    q = np.clip(np.round(y), -scale, scale - 1).astype(np.int64)
    return (q << (32 - bits)).astype(np.int32)


def save(path: str, x: np.ndarray, sr: int, bits: int | str = 24, dither: bool = True) -> None:
    """Write WAV/FLAC/AIFF. bits: 16, 24 or 'float' (32-bit float, no dither)."""
    path = str(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if bits == "float":
        sf.write(path, x.astype(np.float32), sr, subtype="FLOAT")
    elif bits in (16, 24):
        sf.write(path, quantize(x, bits, dither), sr, subtype=f"PCM_{bits}")
    else:
        raise ValueError("bits must be 16, 24 or 'float'")
