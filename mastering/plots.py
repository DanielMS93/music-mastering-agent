"""Analysis dashboard PNG so the agent (and the human) can look at the audio."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from . import dsp

COLORS = ["#8a8a8a", "#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#e377c2"]


def dashboard(tracks: list[dict], out_png: str) -> str:
    """tracks: [{'label', 'x', 'sr', 'analysis'}]. The first track is the comparison baseline."""
    fig, ax = plt.subplots(2, 2, figsize=(15, 9), dpi=110)
    (a_spec, a_diff), (a_loud, a_st) = ax
    base = None
    names = [n for n in tracks[0]["analysis"]["bands"]]
    for i, t in enumerate(tracks):
        col = COLORS[i % len(COLORS)]
        f = np.array(t["analysis"]["spectrum"]["freqs_hz"])
        s = np.array(t["analysis"]["spectrum"]["db_loudness_normalized"])
        a_spec.semilogx(f, s, color=col, lw=1.8, label=t["label"])
        if base is None:
            base = (f, s)
        else:
            n = min(len(f), len(base[0]))
            a_diff.semilogx(f[:n], s[:n] - base[1][:n], color=col, lw=1.8, label=f"{t['label']} minus {tracks[0]['label']}")
        tt, ll = dsp.short_term_timeline(t["x"], t["sr"])
        a_loud.plot(tt, ll, color=col, lw=1.5,
                    label=f"{t['label']} ({t['analysis']['loudness']['integrated_lufs']} LUFS)")
        w = 0.8 / len(tracks)
        corr = [t["analysis"]["bands"].get(n, {}).get("correlation") or 0 for n in names]
        a_st.bar(np.arange(len(names)) + i * w - 0.4 + w / 2, corr, w, color=col, label=t["label"])
    for a in (a_spec, a_diff):
        a.set_xlim(20, 20000)
        a.set_xticks([20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000])
        a.set_xticklabels(["20", "50", "100", "200", "500", "1k", "2k", "5k", "10k", "20k"])
        a.grid(True, which="both", alpha=0.25)
        a.set_xlabel("Hz")
    a_spec.set_title("Tonal balance (1/6-octave, loudness-normalized)")
    a_spec.set_ylabel("dB")
    a_spec.legend(fontsize=8)
    a_diff.set_title("Tonal difference vs first track")
    a_diff.axhline(0, color="k", lw=0.8)
    a_diff.set_ylabel("dB")
    if len(tracks) > 1:
        a_diff.legend(fontsize=8)
        a_diff.set_ylim(-9, 9)
    a_loud.set_title("Short-term loudness (3 s)")
    a_loud.set_xlabel("seconds")
    a_loud.set_ylabel("LUFS")
    lo = [t["analysis"]["loudness"]["integrated_lufs"] or -40 for t in tracks]
    a_loud.set_ylim(min(lo) - 22, max(lo) + 8)
    a_loud.grid(True, alpha=0.25)
    a_loud.legend(fontsize=8)
    a_st.set_title("Stereo correlation per band (1 = mono, 0 = wide, <0 = out of phase)")
    a_st.set_xticks(np.arange(len(names)))
    a_st.set_xticklabels(names)
    a_st.set_ylim(-1, 1.05)
    a_st.axhline(0, color="k", lw=0.8)
    a_st.grid(True, axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(out_png)
    plt.close(fig)
    return out_png
