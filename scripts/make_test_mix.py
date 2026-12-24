"""Generate a synthetic 'unmastered mix' with deliberate flaws, for testing the pipeline.

Flaws: quiet with lots of headroom, boomy low-mids, dull top, out-of-phase sub layer,
slight DC offset, hard start and cut-off ending.

usage: python scripts/make_test_mix.py out.wav [seconds]
"""
import sys

import numpy as np
import soundfile as sf
from scipy import signal


def make(seconds: float = 24.0, sr: int = 48000, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    beat = 0.5  # 120 bpm
    out = np.zeros((n, 2))

    # kick: pitch-swept sine on every beat
    kn = int(0.35 * sr)
    kt = np.arange(kn) / sr
    kick = np.sin(2 * np.pi * (45 * kt + 60 * (1 - np.exp(-kt * 30)) / 30)) * np.exp(-kt * 9)
    for b in np.arange(0, seconds - 0.4, beat):
        i = int(b * sr)
        out[i:i + kn] += 0.8 * kick[:, None]

    # bass: saw, low-passed, changing note every 2 beats
    notes = [55.0, 55.0, 65.4, 49.0]
    f = np.repeat([notes[i % 4] for i in range(int(seconds / (2 * beat)) + 1)], int(2 * beat * sr))[:n]
    ph = np.cumsum(f) / sr
    bass = signal.sosfilt(signal.butter(4, 400, "low", fs=sr, output="sos"), 2 * (ph % 1) - 1)
    out += 0.3 * bass[:, None]
    # out-of-phase sub layer (the flaw)
    sub = 0.18 * np.sin(2 * np.pi * ph / 2)
    out[:, 0] += sub
    out[:, 1] -= sub

    # pad: detuned stacks, wide, heavy in the low-mids
    for k, fr in enumerate([220.0, 261.6, 329.6, 392.0]):
        for det, pan in ((-0.6, 0.15), (0.7, 0.85)):
            v = np.sin(2 * np.pi * (fr + det) * t + k) + 0.4 * np.sin(2 * np.pi * 2 * (fr + det) * t)
            out[:, 0] += 0.06 * v * (1 - pan)
            out[:, 1] += 0.06 * v * pan
    boom = signal.sosfilt(signal.butter(2, [220, 380], "band", fs=sr, output="sos"), rng.standard_normal(n))
    out += 0.05 * boom[:, None]

    # hats: short, dull noise bursts on the off-beats, panned slightly
    hn = int(0.05 * sr)
    hat = signal.sosfilt(signal.butter(2, [5000, 9000], "band", fs=sr, output="sos"), rng.standard_normal(hn))
    hat *= np.exp(-np.arange(hn) / sr * 80)
    for b in np.arange(beat / 2, seconds - 0.1, beat):
        i = int(b * sr)
        out[i:i + hn, 0] += 0.10 * hat
        out[i:i + hn, 1] += 0.14 * hat

    # a section change: drop the kick+bass for 4 s to give some loudness range
    a, b = int(8 * sr), int(12 * sr)
    out[a:b] *= 0.45
    out += 0.002  # DC offset
    return out * (10 ** (-8 / 20) / np.max(np.abs(out)))  # peak at -8 dBFS


if __name__ == "__main__":
    path = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 24.0
    sf.write(path, make(secs), 48000, subtype="PCM_24")
    print(f"wrote {path}")
