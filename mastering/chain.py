"""Chain spec validation and execution, including solving limiter gain for a LUFS target."""
from __future__ import annotations

import json

import numpy as np

from . import dsp
from .stages import COMMON_KEYS, STAGES, limiter

TEMPLATE = {
    "name": "v1",
    "intent": "One sentence: what this master is trying to achieve and for which release context.",
    "target": {"lufs": -10.0},
    "stages": [
        {"type": "dc_remove", "enabled": False},
        {"type": "eq", "note": "why each band exists", "phase": "minimum", "bands": [
            {"type": "highpass", "freq": 25, "slope": 12},
            {"type": "bell", "freq": 300, "gain_db": -1.0, "q": 1.0},
            {"type": "high_shelf", "freq": 9000, "gain_db": 1.0},
        ]},
        {"type": "match_eq", "enabled": False, "references": [], "amount": 0.4},
        {"type": "compressor", "note": "glue", "threshold_db": -18, "ratio": 1.5, "attack_ms": 30,
         "release_ms": 200, "knee_db": 6, "sidechain_hpf_hz": 90},
        {"type": "multiband", "enabled": False, "crossovers_hz": [120, 2000, 8000],
         "bands": [{"threshold_db": -24, "ratio": 2, "attack_ms": 30, "release_ms": 150}, {}, {}, {}]},
        {"type": "stereo", "mono_below_hz": 100, "width": 1.0},
        {"type": "saturate", "enabled": False, "drive_db": 3, "mix": 0.2},
        {"type": "clip", "enabled": False, "ceiling_db": -1.0, "softness": 0.3},
        {"type": "limiter", "ceiling_dbtp": -1.0, "lookahead_ms": 5, "release_ms": 100},
        {"type": "edges", "enabled": False},
    ],
}


class ChainError(ValueError):
    pass


def load_chain(path: str) -> dict:
    with open(path) as f:
        return validate(json.load(f))


def validate(chain: dict) -> dict:
    if not isinstance(chain.get("stages"), list) or not chain["stages"]:
        raise ChainError("chain needs a non-empty 'stages' list")
    unknown = set(chain) - {"name", "intent", "target", "stages"}
    if unknown:
        raise ChainError(f"unknown top-level keys {sorted(unknown)}")
    target = chain.get("target") or {}
    if set(target) - {"lufs"}:
        raise ChainError("target supports only {'lufs': number}; set the ceiling on the limiter stage")
    for i, st in enumerate(chain["stages"]):
        t = st.get("type")
        if t not in STAGES:
            raise ChainError(f"stage {i}: unknown type {t!r}; available: {sorted(STAGES)}")
        bad = set(st) - COMMON_KEYS - set(STAGES[t][1])
        if bad:
            raise ChainError(f"stage {i} ({t}): unknown params {sorted(bad)}; allowed: {sorted(STAGES[t][1])}")
    return chain


def warnings_for(chain: dict) -> list[str]:
    active = [s for s in chain["stages"] if s.get("enabled", True)]
    types = [s["type"] for s in active]
    out = []
    if "limiter" not in types:
        out.append("no limiter: true peak is not controlled and target.lufs is ignored")
    else:
        after = [t for t in types[len(types) - types[::-1].index("limiter"):] if t != "edges"]
        if after:
            out.append(f"stages after the limiter ({', '.join(after)}) can break the true-peak ceiling")
    return out


def _solve_limiter(x, sr, p, target):
    """Find the limiter input gain that lands on the target integrated loudness."""
    pk = dsp.peak_envelope(x, sr)
    base = dsp.integrated_lufs(x, sr)
    if not np.isfinite(base):
        return limiter(x, sr, p, pk)
    g, prev, best = target - base, None, None
    for _ in range(10):
        y, rep = limiter(x, sr, {**p, "gain_db": g}, pk)
        l = dsp.integrated_lufs(y, sr)
        err = target - l
        if best is None or abs(err) < abs(best[0]):
            best = (err, y, rep)
        if abs(err) < 0.05:
            break
        slope = 1.0 if prev is None or abs(g - prev[0]) < 1e-6 else (l - prev[1]) / (g - prev[0])
        prev = (g, l)
        g = min(g + err / float(np.clip(slope, 0.15, 1.0)), 36.0)
    err, y, rep = best
    rep["solved_for_lufs"] = target
    rep["lufs_error"] = round(float(-err), 2)
    return y, rep


def run_chain(x: np.ndarray, sr: int, chain: dict):
    """Run the chain. Returns (y, stage_reports, warnings)."""
    validate(chain)
    warns = warnings_for(chain)
    active = [s for s in chain["stages"] if s.get("enabled", True)]
    target = (chain.get("target") or {}).get("lufs")
    lim_idx = max((i for i, s in enumerate(active) if s["type"] == "limiter"), default=None)
    reports, y = [], x
    for i, st in enumerate(active):
        fn, defaults, _ = STAGES[st["type"]]
        p = {**defaults, **{k: v for k, v in st.items() if k not in COMMON_KEYS}}
        if i == lim_idx and target is not None:
            y, rep = _solve_limiter(y, sr, p, float(target))
            if abs(rep["lufs_error"]) > 0.3:
                warns.append(f"could not reach {target} LUFS (off by {rep['lufs_error']:+.2f} LU)")
        else:
            y, rep = fn(y, sr, p)
        if st["type"] == "limiter":
            if rep["max_gr_db"] > 6:
                warns.append(f"limiter peaks at {rep['max_gr_db']:.1f} dB of gain reduction: expect audible "
                             "distortion/pumping; lower the target or control dynamics earlier in the chain")
            elif rep["gr_over_3db_pct"] > 5:
                warns.append(f"limiter is over 3 dB of reduction {rep['gr_over_3db_pct']:.0f}% of the time: dense, check punch")
        if not np.all(np.isfinite(y)):
            raise ChainError(f"stage {i} ({st['type']}) produced non-finite samples")
        reports.append({"type": st["type"], "note": st.get("note"), "params": p, "report": rep})
    return y, reports, warns


def stage_docs() -> str:
    lines = []
    for name, (_, defaults, doc) in STAGES.items():
        lines.append(f"{name}\n    {doc}\n    defaults: {json.dumps(defaults)}")
    lines.append("\nEvery stage also accepts: enabled (bool), note (string rationale, shown in the report).")
    lines.append("Chain top level: name, intent, target: {lufs}, stages: [...].")
    return "\n".join(lines)
