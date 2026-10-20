"""Pitch-preserving time stretch (WSOLA) for engines whose own speed control tops out too early."""

from __future__ import annotations

import numpy as np


def time_stretch(x: np.ndarray, rate: float, sr: int) -> np.ndarray:
    """Play `x` `rate` times faster without changing pitch. rate > 1 shortens the audio.

    WSOLA: overlap-add short windows, nudging each one by up to 10 ms so it lines up with the
    waveform of the previous window. That avoids the warbling of plain overlap-add.
    """
    if abs(rate - 1.0) < 1e-3 or len(x) == 0:
        return x.astype(np.float32)
    frame = int(sr * 0.03) & ~1
    hop_out = frame // 2
    hop_in = hop_out * rate
    tol = int(sr * 0.01)
    window = np.hanning(frame).astype(np.float32)
    padded = np.concatenate([np.zeros(tol, np.float32), x.astype(np.float32), np.zeros(frame + 2 * tol, np.float32)])

    n_frames = int((len(x) - frame) / hop_in) + 1 if len(x) > frame else 1
    out = np.zeros(n_frames * hop_out + frame, np.float32)
    norm = np.zeros_like(out)
    prev = tol  # input position (in `padded`) of the previous window
    for k in range(n_frames):
        ideal = tol + int(round(k * hop_in))
        if k == 0:
            pos = ideal
        else:
            template = padded[prev + hop_out : prev + hop_out + frame]
            region = padded[ideal - tol : ideal + tol + frame]
            pos = ideal - tol + int(np.argmax(np.correlate(region, template, mode="valid")))
        o = k * hop_out
        out[o : o + frame] += padded[pos : pos + frame] * window
        norm[o : o + frame] += window
        prev = pos
    out /= np.maximum(norm, 1e-3)
    return out[: int(len(x) / rate)]
