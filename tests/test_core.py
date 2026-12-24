import numpy as np
import pyloudnorm
import pytest
from scipy import signal

from mastering import analysis, chain, dsp, stages

SR = 48000


def music_like(seconds=12, sr=SR, seed=0):
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    x = signal.sosfilt(signal.butter(1, 800, "low", fs=sr, output="sos"), rng.standard_normal((n, 2)), axis=0)
    x *= (0.4 + 0.6 * (np.sin(2 * np.pi * 2 * t) > 0))[:, None]          # pulsing dynamics
    x /= np.sqrt(np.mean(x ** 2))
    x[:: sr // 4] += rng.choice([-5, 5], size=(len(x[:: sr // 4]), 2))    # sharp transients
    return 0.25 * x / np.max(np.abs(x))


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_integrated_loudness_matches_pyloudnorm(sr):
    x = music_like(sr=sr)
    assert dsp.integrated_lufs(x, sr) == pytest.approx(pyloudnorm.Meter(sr).integrated_loudness(x), abs=0.1)


def test_loudness_reference_sine():
    # BS.1770: a 997 Hz sine at -23 dBFS in both channels reads about -23 + 3.01 - ... = -20 LKFS? No:
    # one channel at 0 dBFS peak reads -3.01 LKFS; two equal channels add 3.01 dB.
    t = np.arange(SR * 10) / SR
    s = 10 ** (-23 / 20) * np.sin(2 * np.pi * 997 * t)
    assert dsp.integrated_lufs(np.stack([s, s], 1), SR) == pytest.approx(-23.0, abs=0.1)


def test_true_peak_sees_intersample_peaks():
    # fs/4 sine sampled at 45 degrees: samples peak at 0.707 but the waveform peaks at 1.0
    n = np.arange(SR)
    s = np.sin(2 * np.pi * n / 4 + np.pi / 4) * np.minimum(1, np.minimum(n, n[::-1]) / 2000)  # faded edges
    x = np.stack([s, s], 1)
    assert dsp.db(np.max(np.abs(x))) == pytest.approx(-3.01, abs=0.01)
    assert dsp.true_peak_db(x, SR) == pytest.approx(0.0, abs=0.03)


def test_band_split_reconstructs_exactly():
    x = music_like(3)
    bands = dsp.split_bands(x, SR, [120, 2000, 8000])
    assert len(bands) == 4
    assert np.max(np.abs(sum(bands) - x)) < 1e-9


@pytest.mark.parametrize("gain,ceiling", [(13, -1.0), (16, -1.0), (22, -0.3), (30, -2.0)])
def test_limiter_never_exceeds_true_peak_ceiling(gain, ceiling):
    x = music_like()
    p = {**stages.STAGES["limiter"][1], "gain_db": gain, "ceiling_dbtp": ceiling}
    y, rep = stages.limiter(x, SR, p)
    assert dsp.true_peak_db(y, SR) <= ceiling + 0.01
    assert rep["safety_trim_db"] > -0.5        # the gain computer, not the trim, does the work
    assert rep["max_gr_db"] > 0


def test_limiter_is_transparent_below_ceiling():
    x = music_like()
    y, rep = stages.limiter(x, SR, {**stages.STAGES["limiter"][1]})
    assert rep["max_gr_db"] == 0
    assert np.allclose(y, x)


def test_chain_hits_lufs_target_and_ceiling():
    x = music_like()
    ch = {"target": {"lufs": -14.0}, "stages": [
        {"type": "eq", "bands": [{"type": "highpass", "freq": 30}, {"type": "bell", "freq": 3000, "gain_db": 1.5}]},
        {"type": "compressor", "threshold_db": -24, "ratio": 2},
        {"type": "limiter", "ceiling_dbtp": -1.0}]}
    y, reports, warns = chain.run_chain(x, SR, ch)
    assert dsp.integrated_lufs(y, SR) == pytest.approx(-14.0, abs=0.15)
    assert dsp.true_peak_db(y, SR) <= -0.99


def test_eq_bell_gain_is_what_was_asked():
    for phase in ("minimum", "zero"):
        t = np.arange(SR * 2) / SR
        s = 0.1 * np.sin(2 * np.pi * 1000 * t)
        y, _ = stages.eq(np.stack([s, s], 1), SR, {"phase": phase, "bands": [{"freq": 1000, "gain_db": 4.0, "q": 1.0}]})
        mid = slice(SR // 2, SR + SR // 2)
        assert dsp.db(np.max(np.abs(y[mid]))) - dsp.db(0.1) == pytest.approx(4.0, abs=0.05)


def test_compressor_static_curve():
    t = np.arange(SR * 3) / SR
    s = 10 ** (-6 / 20) * np.sin(2 * np.pi * 1000 * t)
    p = {**stages.STAGES["compressor"][1], "threshold_db": -29.0, "ratio": 2.0, "knee_db": 0.0, "detector": "rms"}
    y, rep = stages.compressor(np.stack([s, s], 1), SR, p)
    # sine at -6 dBFS peak = -9 dBFS RMS, 20 dB over threshold, ratio 2 -> 10 dB reduction
    assert rep["max_gr_db"] == pytest.approx(10.0, abs=0.2)


def test_mono_below_makes_low_end_mono():
    t = np.arange(SR * 4) / SR
    x = np.stack([np.sin(2 * np.pi * 50 * t), -np.sin(2 * np.pi * 50 * t)], 1) * 0.2
    x += 0.1 * np.stack([np.sin(2 * np.pi * 3000 * t), np.sin(2 * np.pi * 3100 * t)], 1)
    y, _ = stages.stereo(x, SR, {**stages.STAGES["stereo"][1], "mono_below_hz": 120})
    a = analysis.analyze(y, SR)
    assert a["bands"]["sub"]["level_db"] < -30         # out-of-phase sub cancelled, not passed through
    assert a["bands"]["upper_mid"]["correlation"] < 0.5  # highs keep their width


def test_chain_validation_rejects_typos():
    with pytest.raises(chain.ChainError):
        chain.validate({"stages": [{"type": "limiter", "cieling_dbtp": -1}]})
    with pytest.raises(chain.ChainError):
        chain.validate({"stages": [{"type": "limitr"}]})


def test_flat_top_detection():
    t = np.arange(SR * 2) / SR
    s = np.sin(2 * np.pi * 50 * t)
    clean = np.stack([s, s], 1) * 0.5
    clipped = np.clip(clean * 3, -1, 1) * 0.5
    assert analysis.analyze(clean, SR)["peaks"]["flat_top_runs"] == 0
    assert analysis.analyze(clipped, SR)["peaks"]["flat_top_runs"] > 50
