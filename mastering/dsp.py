"""Core DSP primitives: loudness (BS.1770), true peak, filters, M/S, band splitting."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy import signal

EPS = 1e-12


def db(x):
    return 20.0 * np.log10(np.maximum(np.abs(x), EPS))


def pdb(p):
    """Power to dB."""
    return 10.0 * np.log10(np.maximum(p, EPS * EPS))


def lin(d):
    return 10.0 ** (np.asarray(d, dtype=float) / 20.0)


def ms_encode(x):
    return (x[:, 0] + x[:, 1]) * 0.5, (x[:, 0] - x[:, 1]) * 0.5


def ms_decode(m, s):
    return np.stack([m + s, m - s], axis=1)


# ---------------------------------------------------------------- loudness

def k_weight_sos(sr: float) -> np.ndarray:
    """BS.1770 K-weighting as two biquads, valid at any sample rate."""
    # Stage 1: high shelf (head model)
    f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = np.tan(np.pi * f0 / sr)
    vh = 10.0 ** (g / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    s1 = [(vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
          1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0]
    # Stage 2: high-pass (RLB)
    f0, q = 38.13547087602444, 0.5003270373238773
    k = np.tan(np.pi * f0 / sr)
    a0 = 1.0 + k / q + k * k
    s2 = [1.0, -2.0, 1.0, 1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0]
    return np.array([s1, s2])


def _block_powers(xk: np.ndarray, sr: int, win_s: float, hop_s: float) -> np.ndarray:
    """Summed-channel mean square of sliding blocks over K-weighted audio."""
    n, ch = xk.shape
    w, h = int(round(win_s * sr)), max(1, int(round(hop_s * sr)))
    if n == 0:
        return np.zeros(0)
    if n < w:
        return np.array([np.sum(np.mean(xk ** 2, axis=0))])
    cs = np.concatenate([np.zeros((1, ch)), np.cumsum(xk ** 2, axis=0)])
    starts = np.arange(0, n - w + 1, h)
    return ((cs[starts + w] - cs[starts]) / w).sum(axis=1)


def _lk(p):
    return -0.691 + pdb(p)


def _gated(p: np.ndarray, rel_gate_lu: float):
    """Return blocks surviving absolute (-70) and relative gating, or None."""
    if p.size == 0:
        return None
    l = _lk(p)
    a = l > -70.0
    if not a.any():
        return None
    rel = _lk(np.mean(p[a])) + rel_gate_lu
    keep = a & (l > rel)
    return p[keep] if keep.any() else None


def integrated_lufs(x: np.ndarray, sr: int) -> float:
    xk = signal.sosfilt(k_weight_sos(sr), x, axis=0)
    g = _gated(_block_powers(xk, sr, 0.4, 0.1), -10.0)
    return float(_lk(np.mean(g))) if g is not None else float("-inf")


def loudness_stats(x: np.ndarray, sr: int) -> dict:
    """Integrated / short-term max / momentary max / LRA (EBU R128, Tech 3342)."""
    xk = signal.sosfilt(k_weight_sos(sr), x, axis=0)
    pm = _block_powers(xk, sr, 0.4, 0.1)
    ps = _block_powers(xk, sr, 3.0, 0.1)
    gi = _gated(pm, -10.0)
    out = {
        "integrated": float(_lk(np.mean(gi))) if gi is not None else float("-inf"),
        "momentary_max": float(_lk(pm.max())) if pm.size else float("-inf"),
        "short_term_max": float(_lk(ps.max())) if ps.size else float("-inf"),
        "lra": 0.0,
    }
    gs = _gated(ps, -20.0)
    if gs is not None and gs.size > 1:
        ls = _lk(gs)
        out["lra"] = float(np.percentile(ls, 95) - np.percentile(ls, 10))
    return out


def short_term_timeline(x: np.ndarray, sr: int, win_s: float = 3.0, hop_s: float = 0.5):
    xk = signal.sosfilt(k_weight_sos(sr), x, axis=0)
    p = _block_powers(xk, sr, win_s, hop_s)
    t = np.arange(p.size) * hop_s + win_s / 2
    return t, _lk(p)


# ---------------------------------------------------------------- peaks

def oversample_factor(sr: int) -> int:
    return 4 if sr < 80000 else 2


@lru_cache(maxsize=4)
def _os_taps(os_: int) -> np.ndarray:
    """Interpolation filter for oversampling: flat passband (<0.01 dB ripple)."""
    return signal.firwin(48 * os_ + 1, 1.0 / os_, window=("kaiser", 10.0))


def upsample(x: np.ndarray, sr: int) -> np.ndarray:
    os_ = oversample_factor(sr)
    return signal.resample_poly(x, os_, 1, axis=0, window=_os_taps(os_).copy())  # scipy scales by `up`


def true_peak_db(x: np.ndarray, sr: int) -> float:
    """Inter-sample (true) peak in dBTP via polyphase oversampling."""
    if x.size == 0:
        return float("-inf")
    y = upsample(x, sr)
    return float(db(max(np.max(np.abs(y)), np.max(np.abs(x)))))


def peak_envelope(x: np.ndarray, sr: int) -> np.ndarray:
    """Per-sample linked true-peak envelope at the base rate (max over channels
    and over the oversampled points around each sample)."""
    from scipy.ndimage import maximum_filter1d

    n = x.shape[0]
    os_ = oversample_factor(sr)
    y = upsample(x, sr)
    pk = np.max(np.abs(y), axis=1)[: n * os_].reshape(n, os_).max(axis=1)
    pk = np.maximum(pk, np.max(np.abs(x), axis=1))
    return maximum_filter1d(pk, 3, mode="nearest")


# ---------------------------------------------------------------- filters

def biquad(kind: str, sr: int, f: float, gain_db: float = 0.0, q: float = 0.7071) -> np.ndarray:
    """RBJ cookbook biquad as one SOS row. kind: bell | low_shelf | high_shelf."""
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * np.pi * f / sr
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2.0 * q)
    if kind == "bell":
        b = [1 + alpha * a, -2 * cw, 1 - alpha * a]
        d = [1 + alpha / a, -2 * cw, 1 - alpha / a]
    elif kind == "low_shelf":
        r = 2 * np.sqrt(a) * alpha
        b = [a * ((a + 1) - (a - 1) * cw + r), 2 * a * ((a - 1) - (a + 1) * cw), a * ((a + 1) - (a - 1) * cw - r)]
        d = [(a + 1) + (a - 1) * cw + r, -2 * ((a - 1) + (a + 1) * cw), (a + 1) + (a - 1) * cw - r]
    elif kind == "high_shelf":
        r = 2 * np.sqrt(a) * alpha
        b = [a * ((a + 1) + (a - 1) * cw + r), -2 * a * ((a - 1) + (a + 1) * cw), a * ((a + 1) + (a - 1) * cw - r)]
        d = [(a + 1) - (a - 1) * cw + r, 2 * ((a - 1) - (a + 1) * cw), (a + 1) - (a - 1) * cw - r]
    else:
        raise ValueError(f"unknown biquad kind {kind!r}")
    return np.array([b[0] / d[0], b[1] / d[0], b[2] / d[0], 1.0, d[1] / d[0], d[2] / d[0]])


def split_bands(x: np.ndarray, sr: int, freqs: list[float], order: int = 2) -> list[np.ndarray]:
    """Zero-phase band split with perfect reconstruction (sum(bands) == x).

    Each low band is a forward-backward Butterworth low-pass (order 2 gives
    24 dB/oct, Linkwitz-Riley magnitude); the remainder is its complement.
    """
    bands, rest = [], x
    for f in sorted(freqs):
        sos = signal.butter(order, f, "low", fs=sr, output="sos")
        low = signal.sosfiltfilt(sos, rest, axis=0)
        bands.append(low)
        rest = rest - low
    bands.append(rest)
    return bands


# ---------------------------------------------------------------- spectrum

def fractional_octave_spectrum(x: np.ndarray, sr: int, frac: int = 6, fmin: float = 20.0, fmax: float = 20000.0):
    """Long-term average spectrum in 1/frac-octave bands (power dB per band,
    channels averaged). Returns (centres_hz, level_db)."""
    n = x.shape[0]
    nper = int(min(n, 2 ** int(round(np.log2(sr * 1.365)))))
    f, p = signal.welch(x, sr, nperseg=nper, axis=0)
    p = p.mean(axis=1)
    cum = np.concatenate([[0.0], np.cumsum(p) * (f[1] - f[0])])
    fe = np.concatenate([f, [f[-1] + (f[1] - f[0])]]) - (f[1] - f[0]) / 2
    fmax = min(fmax, sr / 2 * 0.95)
    k = np.arange(0, int(np.floor(frac * np.log2(fmax / fmin))) + 1)
    centres = fmin * 2.0 ** (k / frac)
    lo, hi = centres * 2.0 ** (-0.5 / frac), centres * 2.0 ** (0.5 / frac)
    power = np.interp(hi, fe, cum) - np.interp(lo, fe, cum)
    return centres, pdb(power)
