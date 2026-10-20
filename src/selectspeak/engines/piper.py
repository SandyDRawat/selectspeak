"""Piper voices (optional, `pip install selectspeak[piper]`). piper-tts is GPL-3.0-or-later.

Any `<name>.onnx` file with a matching `<name>.onnx.json` in the voices directory becomes a voice.
Hundreds of voices: https://huggingface.co/rhasspy/piper-voices
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from selectspeak.audio import time_stretch
from selectspeak.engines import Engine, EngineUnavailable, Voice

HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def voices_dir(config: dict, data_dir: Path) -> Path:
    return Path(config.get("voices_dir") or data_dir / "piper").expanduser()


def voice_urls(name: str) -> tuple[str, str]:
    """`en_US-lessac-medium` -> URLs of its .onnx and .onnx.json on Hugging Face."""
    try:
        locale, speaker, quality = name.split("-")
        family = locale.split("_")[0]
    except ValueError:
        raise ValueError(f"expected a name like en_US-lessac-medium, got {name!r}") from None
    base = f"{HF}/{family}/{locale}/{speaker}/{quality}/{name}.onnx"
    return base, base + ".json"


class PiperEngine(Engine):
    name = "piper"
    label = "Piper"

    def __init__(self, config: dict, data_dir: Path):
        super().__init__(config, data_dir)
        try:
            import piper  # noqa: F401
        except ImportError:
            raise EngineUnavailable("not installed; run `pip install 'selectspeak[piper]'`") from None
        self.dir = voices_dir(config, data_dir)
        self.paths = {p.stem: p for p in sorted(self.dir.glob("*.onnx")) if p.with_suffix(".onnx.json").exists()}
        if not self.paths:
            raise EngineUnavailable(f"no voices in {self.dir}; run `selectspeak download piper en_US-lessac-medium`")
        self._loaded: dict = {}

    def voices(self) -> list[Voice]:
        return [Voice(name, name.replace("-", " · ")) for name in self.paths]

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        from piper import PiperVoice, SynthesisConfig

        if voice not in self._loaded:
            self._loaded[voice] = PiperVoice.load(self.paths[voice])
        pv = self._loaded[voice]
        # Piper's length_scale stops speeding up past ~2x, so stretch the rest without changing pitch.
        native = min(speed, 2.0)
        audio = [c.audio_float_array for c in pv.synthesize(text, SynthesisConfig(length_scale=1.0 / native))]
        samples = np.concatenate(audio).astype(np.float32) if audio else np.zeros(0, np.float32)
        sr = pv.config.sample_rate
        return (time_stretch(samples, speed / native, sr) if speed > native else samples), sr
