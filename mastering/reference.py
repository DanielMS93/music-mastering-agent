"""Reference-track comparison: loudness-normalized tonal balance deltas."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import audio_io, dsp

FRAC = 6


def normalized_spectrum(x: np.ndarray, sr: int):
    """1/6-octave long-term spectrum with integrated loudness removed, so that
    two tracks can be compared tonally regardless of level."""
    c, s = dsp.fractional_octave_spectrum(x, sr, FRAC)
    l = dsp.integrated_lufs(x, sr)
    return c, s - (l if np.isfinite(l) else 0.0)


@lru_cache(maxsize=16)
def _file_spectrum(path: str):
    x, sr, _ = audio_io.load(path)
    return normalized_spectrum(x, sr)


def reference_curve(paths: list[str]):
    """Mean and spread (std) of the reference spectra on a common grid."""
    specs = [_file_spectrum(str(p)) for p in paths]
    n = min(len(c) for c, _ in specs)
    centres = specs[0][0][:n]
    stack = np.stack([s[:n] for _, s in specs])
    return centres, stack.mean(axis=0), stack.std(axis=0)


def smooth(v: np.ndarray, width: int = 3) -> np.ndarray:
    if width <= 1:
        return v
    pad = width // 2
    vp = np.pad(v, pad, mode="edge")
    return np.convolve(vp, np.ones(width) / width, mode="valid")[: len(v)]


def tonal_delta(x: np.ndarray, sr: int, ref_paths: list[str]):
    """Return (centres, delta_db, spread_db): what to ADD to x to match the
    references' average tonal balance (1/3-octave smoothed)."""
    c, s = normalized_spectrum(x, sr)
    rc, rmean, rstd = reference_curve(ref_paths)
    n = min(len(c), len(rc))
    return c[:n], smooth(rmean[:n] - s[:n], 3), rstd[:n]


def delta_table(centres, delta, spread) -> str:
    """Compact per-octave-ish text table of the tonal delta."""
    lines = ["  tonal delta vs references (reference minus track, loudness-normalized, dB)",
             "     freq    delta   ref-spread"]
    for i in range(0, len(centres), 3):  # every half octave
        lines.append(f"   {centres[i]:7.0f}  {delta[i]:+6.1f}   {spread[i]:5.1f}")
    return "\n".join(lines)
