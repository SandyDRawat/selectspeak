"""The operating system's own voices: `say` on macOS, espeak-ng on Linux, SAPI on Windows."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

from selectspeak.engines import Engine, EngineUnavailable, Voice

# macOS novelty voices that are no use for reading.
MAC_NOVELTY = {
    "Albert",
    "Bad News",
    "Bahh",
    "Bells",
    "Boing",
    "Bubbles",
    "Cellos",
    "Good News",
    "Jester",
    "Junior",
    "Organ",
    "Superstar",
    "Trinoids",
    "Whisper",
    "Wobble",
    "Zarvox",
    "Ralph",
    "Kathy",
    "Fred",
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

PS_VOICES = (
    "Add-Type -AssemblyName System.Speech;"
    "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |"
    " Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }"
)
# Text, voice and output path arrive through environment variables, never through the script string.
PS_SPEAK = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.SelectVoice($env:SS_VOICE); $s.Rate = [int]$env:SS_RATE;"
    "$s.SetOutputToWaveFile($env:SS_OUT); $s.Speak([IO.File]::ReadAllText($env:SS_TEXT)); $s.Dispose()"
)


def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, check=True, timeout=120, creationflags=NO_WINDOW, **kw)


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as w:
        sr, ch, width, frames = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"unsupported sample width {width}")
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    return (samples.reshape(-1, ch).mean(axis=1) if ch > 1 else samples), sr


class SystemEngine(Engine):
    name = "system"
    label = "System"

    def __init__(self, config: dict, data_dir: Path):
        super().__init__(config, data_dir)
        if sys.platform == "darwin":
            self.backend = "say"
        elif sys.platform == "win32":
            self.backend = "sapi"
        else:
            self.backend = shutil.which("espeak-ng") or shutil.which("espeak")
            if not self.backend:
                raise EngineUnavailable("install espeak-ng (e.g. `sudo apt install espeak-ng`)")
        self._voices = self._list()

    def _list(self) -> list[Voice]:
        if self.backend == "say":
            out = _run(["say", "-v", "?"], text=True).stdout
            seen: dict[str, Voice] = {}
            for line in out.splitlines():
                m = re.match(r"^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#", line)
                if m and m[2].startswith("en_") and m[1] not in MAC_NOVELTY:
                    seen.setdefault(m[1], Voice(m[1], f"{m[1]} · {m[2]}" if "(" not in m[1] else m[1]))
            return list(seen.values())
        if self.backend == "sapi":
            out = _run(["powershell", "-NoProfile", "-Command", PS_VOICES], text=True).stdout
            return [Voice(n, f"{n} · {c}") for n, _, c in (ln.partition("|") for ln in out.splitlines() if ln.strip())]
        out = _run([self.backend, "--voices=en"], text=True).stdout
        voices = []
        for line in out.splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 5:  # Pty Language Age/Gender VoiceName File
                voices.append(Voice(cols[4], f"{cols[3].replace('_', ' ')} · {cols[1]}"))
        return voices

    def voices(self) -> list[Voice]:
        return self._voices

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        if self.backend == "say":
            with tempfile.TemporaryDirectory() as d:
                out = os.path.join(d, "out.wav")
                _run(
                    ["say", "-v", voice, "-r", str(int(185 * speed)), "--data-format=LEI16@22050", "-o", out],
                    input=text.encode(),
                )
                return read_wav(Path(out).read_bytes())
        if self.backend == "sapi":
            rate = round((speed - 1) * 5 if speed >= 1 else (speed - 1) * 10)  # SAPI: -10..10, +10 is ~3x
            with tempfile.TemporaryDirectory() as d:
                txt, out = os.path.join(d, "in.txt"), os.path.join(d, "out.wav")
                Path(txt).write_text(text, encoding="utf-8")
                env = {
                    **os.environ,
                    "SS_VOICE": voice,
                    "SS_RATE": str(max(-10, min(10, rate))),
                    "SS_OUT": out,
                    "SS_TEXT": txt,
                }
                _run(["powershell", "-NoProfile", "-Command", PS_SPEAK], env=env)
                return read_wav(Path(out).read_bytes())
        return read_wav(
            _run([self.backend, "-v", voice, "-s", str(int(175 * speed)), "--stdout"], input=text.encode()).stdout
        )
