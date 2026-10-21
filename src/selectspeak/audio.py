"""Audio helpers: decoding provider responses, and a pitch-preserving time stretch (WSOLA)."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave

import numpy as np


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """16-bit PCM WAV bytes -> (mono float32, sample rate)."""
    with wave.open(io.BytesIO(data)) as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"unsupported WAV sample width {width * 8} bits; use 16-bit")
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    return (samples.reshape(-1, ch).mean(axis=1) if ch > 1 else samples), sr


def read_pcm16(data: bytes) -> np.ndarray:
    """Raw little-endian 16-bit mono PCM -> float32."""
    return np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0


def decode_with_ffmpeg(data: bytes, sr: int = 24000) -> tuple[np.ndarray, int]:
    """Any compressed format (mp3, ogg, ...) -> float32, using ffmpeg if it is installed."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("this provider returns compressed audio; install ffmpeg or request wav/pcm output")
    out = subprocess.run(
        [ffmpeg, "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(sr), "pipe:1"],
        input=data,
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout
    return read_pcm16(out), sr


def decode(data: bytes, fmt: str, sample_rate: int = 24000) -> tuple[np.ndarray, int]:
    """Decode audio bytes. `fmt` is wav, pcm16, or anything ffmpeg understands (mp3, ogg...)."""
    if data[:4] == b"RIFF" or fmt == "wav":  # a WAV header wins over the declared format
        return read_wav(data)
    if fmt == "pcm16":
        return read_pcm16(data), sample_rate
    return decode_with_ffmpeg(data, sample_rate)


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
