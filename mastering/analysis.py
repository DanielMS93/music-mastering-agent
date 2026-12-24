"""Objective measurements of a mix or master. These are the agent's 'ears'."""
from __future__ import annotations

import numpy as np
from scipy import signal

from . import dsp

BANDS = [
    ("sub", 20, 60),
    ("bass", 60, 200),
    ("low_mid", 200, 500),
    ("mid", 500, 2000),
    ("upper_mid", 2000, 5000),
    ("presence", 5000, 10000),
    ("air", 10000, 20000),
]


def _r(v, nd=2):
    """JSON-safe rounded float (None for non-finite)."""
    v = float(v)
    return round(v, nd) if np.isfinite(v) else None


def _flat_top_runs(x: np.ndarray, min_run: int = 3) -> int:
    """Count runs of >= min_run consecutive samples pinned at the peak value
    (a signature of clipping, at any level)."""
    total = 0
    for c in range(x.shape[1]):
        a = np.abs(x[:, c])
        pk = a.max()
        if pk < 1e-4:
            continue
        near = np.concatenate([[False], a >= pk * (1 - 2e-6), [False]])
        edges = np.flatnonzero(np.diff(near.astype(np.int8)))
        total += int(np.sum((edges[1::2] - edges[0::2]) >= min_run))
    return total


def _band_table(x: np.ndarray, sr: int) -> dict:
    n = x.shape[0]
    nper = int(min(n, 16384 if sr < 80000 else 32768))
    l, r = x[:, 0], x[:, 1]
    f, pll = signal.welch(l, sr, nperseg=nper)
    _, prr = signal.welch(r, sr, nperseg=nper)
    _, plr = signal.csd(l, r, sr, nperseg=nper)
    plr = np.real(plr)
    total = np.sum(pll + prr) + dsp.EPS ** 2
    out = {}
    for name, lo, hi in BANDS:
        k = (f >= lo) & (f < min(hi, sr / 2))
        if not k.any():
            continue
        sll, srr, slr = pll[k].sum(), prr[k].sum(), plr[k].sum()
        mid, side = (sll + srr + 2 * slr) / 4, (sll + srr - 2 * slr) / 4
        out[name] = {
            "range_hz": [lo, hi],
            "level_db": _r(dsp.pdb((sll + srr) / total)),
            "correlation": _r(slr / (np.sqrt(sll * srr) + dsp.EPS ** 2)),
            "side_minus_mid_db": _r(dsp.pdb(side) - dsp.pdb(mid)) if mid > 0 else None,
        }
    return out


def _windowed_correlation_p05(x: np.ndarray, sr: int) -> float:
    w = int(0.4 * sr)
    nb = x.shape[0] // w
    if nb < 2:
        return float("nan")
    l = x[: nb * w, 0].reshape(nb, w)
    r = x[: nb * w, 1].reshape(nb, w)
    pl, pr, plr = (l * l).sum(1), (r * r).sum(1), (l * r).sum(1)
    loud = (pl + pr) / (2 * w) > 10 ** (-50 / 10)
    if not loud.any():
        return float("nan")
    c = plr[loud] / (np.sqrt(pl[loud] * pr[loud]) + dsp.EPS ** 2)
    return float(np.percentile(c, 5))


def analyze(x: np.ndarray, sr: int, meta: dict | None = None) -> dict:
    n = x.shape[0]
    l, r = x[:, 0], x[:, 1]
    ld = dsp.loudness_stats(x, sr)
    tp = dsp.true_peak_db(x, sr)
    sample_peak = float(dsp.db(np.max(np.abs(x)))) if n else float("-inf")
    rms = float(dsp.pdb(np.mean(x ** 2))) if n else float("-inf")

    m, s = dsp.ms_encode(x)
    pm_, ps_ = np.mean(m ** 2), np.mean(s ** 2)
    is_mono = ps_ < 1e-14
    corr = float(np.sum(l * r) / (np.sqrt(np.sum(l * l) * np.sum(r * r)) + dsp.EPS ** 2))
    mono = np.stack([m, m], axis=1)
    mono_loss = dsp.integrated_lufs(mono, sr) - ld["integrated"]

    absmax = np.max(np.abs(x), axis=1)
    audible = np.flatnonzero(absmax > 10 ** (-60 / 20))
    lead = audible[0] / sr if audible.size else None
    tail = (n - 1 - audible[-1]) / sr if audible.size else None
    k20 = max(1, int(0.02 * sr))

    centres, spec = dsp.fractional_octave_spectrum(x, sr, 6)
    spec_norm = spec - (ld["integrated"] if np.isfinite(ld["integrated"]) else 0.0)
    sel = (centres >= 100) & (centres <= 10000)
    tilt = float(np.polyfit(np.log2(centres[sel]), spec[sel], 1)[0]) if sel.sum() > 3 else float("nan")

    a = {
        "file": {
            "path": (meta or {}).get("path"),
            "format": (meta or {}).get("format"),
            "subtype": (meta or {}).get("subtype"),
            "source_channels": (meta or {}).get("source_channels", 2),
            "sample_rate": sr,
            "duration_s": _r(n / sr),
        },
        "loudness": {
            "integrated_lufs": _r(ld["integrated"]),
            "short_term_max_lufs": _r(ld["short_term_max"]),
            "momentary_max_lufs": _r(ld["momentary_max"]),
            "lra_lu": _r(ld["lra"]),
        },
        "peaks": {
            "true_peak_dbtp": _r(tp),
            "sample_peak_dbfs": _r(sample_peak),
            "rms_dbfs": _r(rms),
            "crest_factor_db": _r(sample_peak - rms),
            "plr_db": _r(tp - ld["integrated"]),
            "flat_top_runs": _flat_top_runs(x),
            "dc_offset_db": [_r(dsp.db(np.mean(l))), _r(dsp.db(np.mean(r)))],
        },
        "stereo": {
            "is_mono": bool(is_mono),
            "correlation": _r(corr),
            "correlation_p05": _r(_windowed_correlation_p05(x, sr)),
            "side_minus_mid_db": None if is_mono else _r(dsp.pdb(ps_) - dsp.pdb(pm_)),
            "balance_r_minus_l_db": _r(dsp.pdb(np.mean(r * r)) - dsp.pdb(np.mean(l * l))),
            "mono_fold_loss_lu": _r(mono_loss),
        },
        "bands": _band_table(x, sr),
        "tone": {"tilt_db_per_oct_100_10k": _r(tilt)},
        "edges": {
            "lead_silence_s": _r(lead, 3) if lead is not None else None,
            "tail_silence_s": _r(tail, 3) if tail is not None else None,
            "first_sample_dbfs": _r(dsp.db(np.max(np.abs(x[0])))) if n else None,
            "end_rms_dbfs": _r(dsp.pdb(np.mean(x[-k20:] ** 2))),
        },
        "spectrum": {"freqs_hz": [round(float(c), 1) for c in centres],
                     "db_loudness_normalized": [round(float(v), 2) for v in spec_norm]},
    }
    a["flags"] = flags(a)
    return a


def flags(a: dict) -> list[str]:
    """Plain-language observations worth the engineer's attention."""
    out = []
    p, st, ld, e = a["peaks"], a["stereo"], a["loudness"], a["edges"]
    if ld["integrated_lufs"] is None:
        return ["file is silent"]
    if p["true_peak_dbtp"] > 0:
        out.append(f"true peak is over full scale ({p['true_peak_dbtp']:+.2f} dBTP)")
    if p["flat_top_runs"] > 0:
        out.append(f"{p['flat_top_runs']} flat-topped peak runs: source is clipped or hard-limited")
    if p["plr_db"] is not None and p["plr_db"] < 9:
        out.append(f"PLR {p['plr_db']:.1f} dB: already dense/limited, little room for further limiting")
    if max(v for v in p["dc_offset_db"] if v is not None) > -60:
        out.append("DC offset above -60 dBFS")
    if st["is_mono"]:
        out.append("channels are identical (mono content)")
    else:
        if st["correlation_p05"] is not None and st["correlation_p05"] < 0:
            out.append(f"stereo correlation dips negative (p05 {st['correlation_p05']:.2f}): phase problems in mono")
        if st["mono_fold_loss_lu"] is not None and st["mono_fold_loss_lu"] < -3:
            out.append(f"loses {abs(st['mono_fold_loss_lu']):.1f} LU when summed to mono")
        if abs(st["balance_r_minus_l_db"]) > 1.5:
            out.append(f"L/R imbalance {st['balance_r_minus_l_db']:+.1f} dB (R minus L)")
        for b in ("sub", "bass"):
            c = a["bands"].get(b, {}).get("correlation")
            if c is not None and c < 0.6:
                out.append(f"{b} band correlation {c:.2f}: low end is wide/out of phase (weak in mono, club, vinyl)")
    if e["lead_silence_s"] is not None and e["lead_silence_s"] > 0.5:
        out.append(f"{e['lead_silence_s']:.2f} s of silence before the music starts")
    if e["first_sample_dbfs"] is not None and e["first_sample_dbfs"] > -60:
        out.append(f"first sample is at {e['first_sample_dbfs']:.0f} dBFS: hard start, will click (needs a fade-in)")
    if e["end_rms_dbfs"] is not None and e["end_rms_dbfs"] > -50:
        out.append(f"file ends at {e['end_rms_dbfs']:.0f} dBFS: tail is cut off, not faded")
    if a["file"]["sample_rate"] < 44100:
        out.append("sample rate is below 44.1 kHz")
    return out


def _f(v, fmt="{:.1f}"):
    return "n/a" if v is None else fmt.format(v)


def summary(a: dict, title: str | None = None) -> str:
    f_, ld, p, st, e = a["file"], a["loudness"], a["peaks"], a["stereo"], a["edges"]
    lines = [
        f"== {title or f_['path']} ==",
        f"  file      {f_['format']}/{f_['subtype']}  {f_['sample_rate']} Hz  {f_['source_channels']} ch  {_f(f_['duration_s'])} s",
        f"  loudness  {_f(ld['integrated_lufs'])} LUFS integrated | short-term max {_f(ld['short_term_max_lufs'])} | "
        f"momentary max {_f(ld['momentary_max_lufs'])} | LRA {_f(ld['lra_lu'])} LU",
        f"  peaks     true peak {_f(p['true_peak_dbtp'], '{:+.2f}')} dBTP | sample peak {_f(p['sample_peak_dbfs'], '{:+.2f}')} dBFS | "
        f"PLR {_f(p['plr_db'])} dB | crest {_f(p['crest_factor_db'])} dB | flat-top runs {p['flat_top_runs']}",
        f"  stereo    correlation {_f(st['correlation'], '{:.2f}')} (p05 {_f(st['correlation_p05'], '{:.2f}')}) | "
        f"side-mid {_f(st['side_minus_mid_db'])} dB | balance R-L {_f(st['balance_r_minus_l_db'], '{:+.2f}')} dB | "
        f"mono fold {_f(st['mono_fold_loss_lu'], '{:+.1f}')} LU",
        f"  tone      tilt {_f(a['tone']['tilt_db_per_oct_100_10k'], '{:+.2f}')} dB/oct (100 Hz-10 kHz, 1/6-oct bands)",
        f"  edges     lead silence {_f(e['lead_silence_s'], '{:.3f}')} s | tail silence {_f(e['tail_silence_s'], '{:.3f}')} s | "
        f"end level {_f(e['end_rms_dbfs'], '{:.0f}')} dBFS",
        "  bands     name        level   corr   side-mid",
    ]
    for name, b in a["bands"].items():
        lines.append(f"            {name:<10} {_f(b['level_db'], '{:6.1f}')}  {_f(b['correlation'], '{:5.2f}')}  {_f(b['side_minus_mid_db'], '{:7.1f}')}")
    if a["flags"]:
        lines.append("  flags")
        lines += [f"    - {x}" for x in a["flags"]]
    return "\n".join(lines)
