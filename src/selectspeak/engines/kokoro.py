"""Kokoro-82M via kokoro-onnx: natural voices, fast on CPU. Model: Apache-2.0."""

from __future__ import annotations

import fnmatch
from pathlib import Path

import numpy as np

from selectspeak.audio import time_stretch
from selectspeak.engines import Engine, EngineUnavailable, Voice

MIN_SPEED, MAX_SPEED = 0.5, 2.0

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
FILES = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
# First letter of a Kokoro voice id is its language, second its gender.
LANGS = {
    "a": ("en-us", "US English"),
    "b": ("en-gb", "UK English"),
    "e": ("es", "Spanish"),
    "f": ("fr-fr", "French"),
    "h": ("hi", "Hindi"),
    "i": ("it", "Italian"),
    "j": ("ja", "Japanese"),
    "p": ("pt-br", "Portuguese"),
    "z": ("cmn", "Chinese"),
}
GENDER = {"f": "female", "m": "male"}


def model_dir(data_dir: Path) -> Path:
    return data_dir / "kokoro"


class KokoroEngine(Engine):
    name = "kokoro"
    label = "Kokoro"

    def __init__(self, config: dict, data_dir: Path):
        super().__init__(config, data_dir)
        model = Path(config.get("model") or model_dir(data_dir) / "kokoro-v1.0.onnx").expanduser()
        voices = Path(config.get("voices_file") or model_dir(data_dir) / "voices-v1.0.bin").expanduser()
        if not model.exists() or not voices.exists():
            raise EngineUnavailable("model not downloaded; run `selectspeak download kokoro`")
        from kokoro_onnx import Kokoro

        self.tts = Kokoro(str(model), str(voices))
        patterns = config.get("voices") or ["*"]
        self.builtin = [v for v in sorted(self.tts.get_voices()) if any(fnmatch.fnmatch(v, p) for p in patterns)]
        self.blends = {name: self._blend(name, w) for name, w in (config.get("blends") or {}).items()}

    def _blend(self, name: str, weights: dict) -> np.ndarray:
        total = sum(weights.values())
        if not weights or total <= 0:
            raise EngineUnavailable(f"blend {name!r} needs positive weights")
        return np.sum([self.tts.get_voice_style(v) * (w / total) for v, w in weights.items()], axis=0)

    def voices(self) -> list[Voice]:
        out = []
        for v in self.builtin:
            lang = LANGS.get(v[0], ("", v[0]))[1]
            out.append(Voice(v, f"{v[3:].replace('_', ' ').title()} · {lang} {GENDER.get(v[1], '')}".strip()))
        out += [Voice(name, f"{name} · custom blend") for name in self.blends]
        return out

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        if voice in self.blends:
            style, first = self.blends[voice], next(iter(self.config["blends"][voice]))
        else:
            style = first = voice
        lang = LANGS.get(first[0], ("en-us",))[0]
        # Kokoro accepts 0.5x-2x; faster than that is a pitch-preserving stretch of the 2x output.
        native = min(max(speed, MIN_SPEED), MAX_SPEED)
        samples, sr = self.tts.create(text, voice=style, speed=native, lang=lang)
        samples = np.asarray(samples, dtype=np.float32)
        return (time_stretch(samples, speed / native, sr) if speed > native else samples), sr
