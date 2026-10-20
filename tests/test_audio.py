import numpy as np
import pytest

from selectspeak.audio import time_stretch


def dominant_hz(x, sr):
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / sr)[np.argmax(spectrum)]


@pytest.mark.parametrize("rate", [1.25, 1.5, 2.0])
def test_time_stretch_shortens_but_keeps_pitch(rate):
    sr = 24000
    t = np.arange(sr * 2) / sr
    x = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    y = time_stretch(x, rate, sr)
    assert abs(len(y) - len(x) / rate) <= 1
    assert abs(dominant_hz(y[2000:-2000], sr) - 220) < 5
    assert np.abs(y).max() <= 0.6


def test_time_stretch_noop_and_empty():
    x = np.ones(100, np.float32)
    assert np.array_equal(time_stretch(x, 1.0, 24000), x)
    assert len(time_stretch(np.zeros(0, np.float32), 2.0, 24000)) == 0
