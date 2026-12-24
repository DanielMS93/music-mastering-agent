"""Mastering processing stages. Each stage is fn(x, sr, params) -> (y, report)."""
from __future__ import annotations

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

from . import dsp, reference

# ---------------------------------------------------------------- helpers


def _on_channel(x: np.ndarray, channel: str, fn):
    """Apply fn (taking/returning [n, k]) to stereo, mid, side, left or right."""
    if channel == "stereo":
        return fn(x)
    if channel in ("mid", "side"):
        m, s = dsp.ms_encode(x)
        if channel == "mid":
            m = fn(m[:, None])[:, 0]
        else:
            s = fn(s[:, None])[:, 0]
        return dsp.ms_decode(m, s)
    if channel in ("left", "right"):
        y = x.copy()
        i = 0 if channel == "left" else 1
        y[:, i] = fn(x[:, i:i + 1])[:, 0]
        return y
    raise ValueError(f"unknown channel {channel!r} (stereo|mid|side|left|right)")


def _oversampled(x, sr, fn):
    os_ = dsp.oversample_factor(sr)
    return signal.resample_poly(fn(dsp.upsample(x, sr)), 1, os_, axis=0)[: x.shape[0]]


# ---------------------------------------------------------------- simple stages

def gain(x, sr, p):
    return x * dsp.lin(p["db"]), {}


def dc_remove(x, sr, p):
    off = x.mean(axis=0)
    return x - off, {"removed_dbfs": [round(float(dsp.db(o)), 1) for o in off]}


EQ_BAND_DEFAULTS = {"type": "bell", "freq": None, "gain_db": 0.0, "q": None, "channel": "stereo", "slope": 12}


def eq(x, sr, p):
    """Parametric EQ. Bands are grouped by channel target and applied in order."""
    zero = p["phase"] == "zero"
    if p["phase"] not in ("minimum", "zero"):
        raise ValueError("eq.phase must be 'minimum' or 'zero'")
    y = x
    for raw in p["bands"]:
        unknown = set(raw) - set(EQ_BAND_DEFAULTS)
        if unknown:
            raise ValueError(f"eq band has unknown keys {sorted(unknown)}; allowed {sorted(EQ_BAND_DEFAULTS)}")
        b = {**EQ_BAND_DEFAULTS, **raw}
        if b["freq"] is None or not (5 <= b["freq"] < sr / 2):
            raise ValueError(f"eq band needs a freq between 5 Hz and Nyquist, got {b['freq']}")
        kind = b["type"]
        if kind in ("bell", "low_shelf", "high_shelf"):
            q = b["q"] if b["q"] is not None else (1.0 if kind == "bell" else 0.7071)
            g = b["gain_db"] / 2 if zero else b["gain_db"]
            sos = dsp.biquad(kind, sr, b["freq"], g, q)[None, :]
        elif kind in ("highpass", "lowpass"):
            order = max(1, int(round(b["slope"] / 6)))
            if zero:
                order = max(1, order // 2)
            sos = signal.butter(order, b["freq"], kind, fs=sr, output="sos")
        else:
            raise ValueError(f"unknown eq band type {kind!r} (bell|low_shelf|high_shelf|highpass|lowpass)")
        f = (lambda v, sos=sos: signal.sosfiltfilt(sos, v, axis=0)) if zero else \
            (lambda v, sos=sos: signal.sosfilt(sos, v, axis=0))
        y = _on_channel(y, b["channel"], f)
    return y, {"bands": len(p["bands"])}


def match_eq(x, sr, p):
    """Linear-phase EQ that moves the tonal balance a fraction of the way toward
    the average of the reference tracks."""
    if not p["references"]:
        raise ValueError("match_eq needs 'references': [paths]")
    c, delta, _ = reference.tonal_delta(x, sr, p["references"])
    lo, hi = p["range_hz"]
    # fade the correction to zero outside the trusted range (half-octave tapers)
    w = np.clip(np.log2(c / lo) * 2 + 1, 0, 1) * np.clip(np.log2(hi / c) * 2 + 1, 0, 1)
    curve = np.clip(delta * p["amount"] * w, -p["max_cut_db"], p["max_boost_db"])
    nyq = sr / 2
    freqs = np.concatenate([[0.0], c[c < nyq * 0.98], [nyq]])
    gains = dsp.lin(np.concatenate([[curve[0]], curve[c < nyq * 0.98], [0.0]]))
    taps = signal.firwin2(int(2 ** np.ceil(np.log2(sr / 3))) + 1, freqs, gains, fs=sr)
    y = signal.fftconvolve(x, taps[:, None], mode="same", axes=0)
    pts = {f"{int(round(f))}": round(float(g), 2) for f, g in zip(c[::3], curve[::3])}
    return y, {"applied_curve_db": pts, "max_boost_db": round(float(curve.max()), 2),
               "max_cut_db": round(float(curve.min()), 2)}


# ---------------------------------------------------------------- dynamics

COMP_DEFAULTS = {
    "threshold_db": -18.0, "ratio": 1.5, "attack_ms": 30.0, "release_ms": 200.0, "knee_db": 6.0,
    "makeup_db": 0.0, "mix": 1.0, "sidechain_hpf_hz": 0.0, "detector": "rms", "rms_ms": 10.0,
}


def _gain_reduction(x, sr, p) -> np.ndarray:
    """Linked gain reduction in dB (>= 0) at audio rate, computed at ~3 kHz control rate."""
    det = x
    if p["sidechain_hpf_hz"] and p["sidechain_hpf_hz"] > 0:
        det = signal.sosfilt(signal.butter(2, p["sidechain_hpf_hz"], "high", fs=sr, output="sos"), x, axis=0)
    n = x.shape[0]
    hop = max(1, sr // 3000)
    nb = int(np.ceil(n / hop))
    if p["detector"] == "rms":
        pw = uniform_filter1d(np.mean(det ** 2, axis=1), max(1, int(sr * p["rms_ms"] / 1000)), mode="nearest")
        lvl = dsp.pdb(np.pad(pw, (0, nb * hop - n)).reshape(nb, hop).mean(axis=1))
    elif p["detector"] == "peak":
        pk = np.max(np.abs(det), axis=1)
        lvl = dsp.db(np.pad(pk, (0, nb * hop - n)).reshape(nb, hop).max(axis=1))
    else:
        raise ValueError("detector must be 'rms' or 'peak'")
    over = lvl - p["threshold_db"]
    slope = 1.0 - 1.0 / max(p["ratio"], 1.0)
    knee = max(p["knee_db"], 1e-6)
    gr = np.where(2 * over < -knee, 0.0,
                  np.where(2 * over > knee, over * slope, slope * (over + knee / 2) ** 2 / (2 * knee)))
    csr = sr / hop
    aa = float(np.exp(-1.0 / max(p["attack_ms"] * 1e-3 * csr, 1e-9)))
    ar = float(np.exp(-1.0 / max(p["release_ms"] * 1e-3 * csr, 1e-9)))
    out, y = [0.0] * nb, 0.0
    for i, g in enumerate(gr.tolist()):
        y = aa * y + (1 - aa) * g if g > y else ar * y + (1 - ar) * g
        out[i] = y
    return np.interp(np.arange(n), (np.arange(nb) + 0.5) * hop, np.asarray(out))


def _gr_report(gr: np.ndarray) -> dict:
    active = gr > 0.1
    return {"max_gr_db": round(float(gr.max()), 2),
            "mean_gr_db_when_active": round(float(gr[active].mean()), 2) if active.any() else 0.0,
            "active_pct": round(100.0 * float(active.mean()), 1)}


def _compress(x, sr, p):
    gr = _gain_reduction(x, sr, p)
    wet = x * dsp.lin(p["makeup_db"] - gr)[:, None]
    return p["mix"] * wet + (1 - p["mix"]) * x, _gr_report(gr)


def compressor(x, sr, p):
    """Stereo-linked feed-forward compressor (or mid-only / side-only)."""
    rep = {}

    def fn(v):
        y, r = _compress(v, sr, p)
        rep.update(r)
        return y

    return _on_channel(x, p["channel"], fn), rep


def multiband(x, sr, p):
    """Zero-phase multiband compressor. bands has len(crossovers_hz)+1 entries;
    each takes compressor params plus gain_db. Omitted params mean 'no compression'."""
    xo = p["crossovers_hz"]
    if len(p["bands"]) != len(xo) + 1:
        raise ValueError(f"multiband needs {len(xo) + 1} bands for {len(xo)} crossovers, got {len(p['bands'])}")
    allowed = set(COMP_DEFAULTS) | {"gain_db"}
    out, rep = np.zeros_like(x), []
    edges = [0] + list(sorted(xo)) + [sr // 2]
    for i, (band, bp) in enumerate(zip(dsp.split_bands(x, sr, xo), p["bands"])):
        unknown = set(bp) - allowed
        if unknown:
            raise ValueError(f"multiband band {i} has unknown keys {sorted(unknown)}")
        cp = {**COMP_DEFAULTS, "ratio": 1.0, **bp}
        y, r = _compress(band, sr, cp)
        out += y * dsp.lin(bp.get("gain_db", 0.0))
        rep.append({"band_hz": [edges[i], edges[i + 1]], **r})
    return out, {"bands": rep}


def saturate(x, sr, p):
    """Gentle tanh saturation (oversampled). Unity gain for small signals."""
    g = float(dsp.lin(p["drive_db"]))
    wet = _oversampled(x, sr, lambda v: np.tanh(v * g) / g)
    return p["mix"] * wet + (1 - p["mix"]) * x, {}


def clip(x, sr, p):
    """Oversampled soft clipper: linear below the knee, saturating to the ceiling.
    Shaves short transients so the limiter works less."""
    c = float(dsp.lin(p["ceiling_db"]))
    t = c * (1.0 - float(np.clip(p["softness"], 0.01, 1.0)))

    def fn(v):
        a = np.abs(v)
        return np.where(a <= t, v, np.sign(v) * (t + (c - t) * np.tanh((a - t) / (c - t))))

    before = dsp.peak_envelope(x, sr)
    y = _oversampled(x, sr, fn)
    return y, {"samples_clipped_pct": round(100.0 * float(np.mean(before > t)), 3),
               "max_reduction_db": round(float(dsp.db(before.max()) - dsp.db(np.max(np.abs(y)))), 2)}


# ---------------------------------------------------------------- limiter

def limiter_core(x, sr, pk, gain_db, ceiling_db, lookahead_ms, release_ms):
    """Apply gain then true-peak limit. pk is dsp.peak_envelope(x) at unity gain.
    Returns (y, gain_reduction_db_per_sample)."""
    g_in = float(dsp.lin(gain_db))
    req = np.minimum(0.0, ceiling_db - dsp.db(pk * g_in))          # dB of gain allowed at each sample
    la = max(2, int(lookahead_ms * 1e-3 * sr))
    m = minimum_filter1d(req, size=2 * la + 1, mode="nearest")      # look ahead (and hold) la samples
    rate = 8.686 / max(release_ms * 1e-3 * sr, 1.0)                 # dB/sample recovery (1 neper per release)
    k = np.arange(m.size) * rate
    m = np.minimum.accumulate(m - k) + k                            # instant attack, linear-dB release
    h = max(1, la // 2)
    s = uniform_filter1d(uniform_filter1d(m, h, mode="nearest"), h, mode="nearest")  # smooth within lookahead
    return x * (g_in * dsp.lin(s))[:, None], -s


def limiter(x, sr, p, pk=None):
    """Look-ahead true-peak limiter with input gain."""
    pk = dsp.peak_envelope(x, sr) if pk is None else pk
    y, gr = limiter_core(x, sr, pk, p["gain_db"], p["ceiling_dbtp"], p["lookahead_ms"], p["release_ms"])
    tp = dsp.true_peak_db(y, sr)
    trim = min(0.0, p["ceiling_dbtp"] - tp)
    if trim < 0:
        y = y * dsp.lin(trim)
    rep = _gr_report(gr)
    rep.update({"gain_db": round(float(p["gain_db"]), 2), "safety_trim_db": round(float(trim), 3),
                "gr_over_3db_pct": round(100.0 * float(np.mean(gr > 3.0)), 2),
                "true_peak_out_dbtp": round(min(tp, p["ceiling_dbtp"]), 2)})
    return y, rep


# ---------------------------------------------------------------- stereo / edges / plugins

def stereo(x, sr, p):
    """Width, mono-below, and balance. width 1.0 = unchanged."""
    m, s = dsp.ms_encode(x)
    if p["mono_below_hz"] and p["mono_below_hz"] > 0:
        s = dsp.split_bands(s[:, None], sr, [p["mono_below_hz"]], order=4)[1][:, 0]
    if p["width_above_hz"] and p["width_above_hz"] > 0:
        lo, hi = dsp.split_bands(s[:, None], sr, [p["width_above_hz"]])
        s = lo[:, 0] + hi[:, 0] * p["width"]
    else:
        s = s * p["width"]
    y = dsp.ms_decode(m, s)
    if p["balance_db"]:
        y = y * dsp.lin([-p["balance_db"] / 2, p["balance_db"] / 2])[None, :]
    return y, {}


def edges(x, sr, p):
    """Trim silence, leave a lead-in and tail, apply fades. Put after the limiter."""
    thr = float(dsp.lin(p["threshold_db"]))
    idx = np.flatnonzero(np.max(np.abs(x), axis=1) > thr)
    if idx.size == 0:
        return x, {"note": "silent; untouched"}
    a, b = 0, x.shape[0]
    if p["trim_start"]:
        a = max(0, idx[0] - int(p["lead_in_ms"] * 1e-3 * sr))
    if p["trim_end"]:
        b = min(x.shape[0], idx[-1] + 1 + int(p["tail_ms"] * 1e-3 * sr))
    y = x[a:b].copy()
    fi, fo = int(p["fade_in_ms"] * 1e-3 * sr), int(p["fade_out_ms"] * 1e-3 * sr)
    if 0 < fi <= len(y):
        y[:fi] *= (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fi)))[:, None]
    if 0 < fo <= len(y):
        y[-fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fo)))[:, None]
    return y, {"trimmed_start_s": round(a / sr, 3), "trimmed_end_s": round((x.shape[0] - b) / sr, 3)}


def plugin(x, sr, p):
    """Host a third-party VST3 / Audio Unit via pedalboard."""
    import pedalboard

    plug = pedalboard.load_plugin(p["path"], plugin_name=p["plugin_name"]) if p["plugin_name"] \
        else pedalboard.load_plugin(p["path"])
    for k, v in p["params"].items():
        if k not in plug.parameters:
            raise ValueError(f"plugin has no parameter {k!r}; available: {sorted(plug.parameters)}")
        setattr(plug, k, v)
    y = plug(x.T.astype(np.float32), sr, reset=True).T.astype(np.float64)
    return y[: x.shape[0]], {"plugin": getattr(plug, "name", p["path"])}


# ---------------------------------------------------------------- registry

STAGES = {
    "gain": (gain, {"db": 0.0}, "Static gain in dB."),
    "dc_remove": (dc_remove, {}, "Remove DC offset."),
    "eq": (eq, {"bands": [], "phase": "minimum"},
           "Parametric EQ. bands: [{type: bell|low_shelf|high_shelf|highpass|lowpass, freq, gain_db, q, "
           "channel: stereo|mid|side|left|right, slope (dB/oct, pass filters)}]. phase: minimum|zero."),
    "match_eq": (match_eq, {"references": [], "amount": 0.5, "max_boost_db": 3.0, "max_cut_db": 3.0,
                            "range_hz": [40.0, 16000.0]},
                 "Linear-phase EQ toward the references' average tonal balance. amount 0..1."),
    "compressor": (compressor, {**COMP_DEFAULTS, "channel": "stereo"},
                   "Linked compressor. channel: stereo|mid|side. mix<1 = parallel. "
                   "sidechain_hpf_hz keeps bass from pumping the mix."),
    "multiband": (multiband, {"crossovers_hz": [120.0, 2000.0, 8000.0], "bands": []},
                  "Zero-phase multiband compressor; one band dict per band (compressor params + gain_db)."),
    "saturate": (saturate, {"drive_db": 3.0, "mix": 0.3}, "Tanh saturation for density/harmonics."),
    "clip": (clip, {"ceiling_db": -1.0, "softness": 0.3}, "Soft clipper to shave transients before limiting."),
    "stereo": (stereo, {"width": 1.0, "width_above_hz": 0.0, "mono_below_hz": 0.0, "balance_db": 0.0},
               "Side gain (width), optional width only above a frequency, mono the low end, L/R balance "
               "(positive balance_db moves level to the right)."),
    "limiter": (limiter, {"ceiling_dbtp": -1.0, "gain_db": 0.0, "lookahead_ms": 5.0, "release_ms": 100.0},
                "True-peak look-ahead limiter. gain_db is solved automatically when the chain has target.lufs."),
    "edges": (edges, {"trim_start": True, "trim_end": True, "lead_in_ms": 20.0, "tail_ms": 300.0,
                      "fade_in_ms": 5.0, "fade_out_ms": 50.0, "threshold_db": -70.0},
              "Trim silence and fade the file's start/end."),
    "plugin": (plugin, {"path": None, "plugin_name": None, "params": {}},
               "Host a VST3/AU plugin by path with named parameters."),
}
COMMON_KEYS = {"type", "enabled", "note"}
