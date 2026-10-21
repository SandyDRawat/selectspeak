"""Engine interface and plugin loading.

An engine turns text into audio. To add one, subclass `Engine` and register it under the
`selectspeak.engines` entry-point group in your package's pyproject.toml. See docs/engines.md.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


class EngineUnavailable(RuntimeError):
    """Raised by an engine whose dependencies or model files are missing. The message says how to fix it."""


@dataclass(frozen=True)
class Voice:
    id: str
    label: str


class Engine:
    name: str = ""
    label: str = ""

    def __init__(self, config: dict, data_dir: Path):
        """`config` is this engine's [engines.<name>] table. Raise EngineUnavailable if it cannot run."""
        self.config = config
        self.data_dir = data_dir

    def voices(self) -> list[Voice]:
        raise NotImplementedError

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        """Return (mono float32 samples in [-1, 1], sample rate). `speed` 1.0 is normal pace."""
        raise NotImplementedError


def load_engines(config: dict, data_dir: Path) -> tuple[dict[str, Engine], dict[str, str]]:
    """Instantiate every enabled engine. Returns (engines by name, error message by name)."""
    engines: dict[str, Engine] = {}
    errors: dict[str, str] = {}
    for ep in sorted(entry_points(group="selectspeak.engines"), key=lambda e: e.name):
        cfg = config.get("engines", {}).get(ep.name, {})
        if not cfg.get("enabled", True):
            continue
        try:
            engine = ep.load()(cfg, data_dir)
            if not engine.voices():
                raise EngineUnavailable("no voices found")
            engines[ep.name] = engine
        except EngineUnavailable as e:
            errors[ep.name] = str(e)
        except Exception as e:  # a broken plugin must not take the app down
            log.exception("engine %s failed to load", ep.name)
            errors[ep.name] = f"{type(e).__name__}: {e}"

    from selectspeak.engines.cloud import load_providers

    cloud, cloud_errors = load_providers(config, data_dir)
    for name, engine in cloud.items():
        if name in engines:
            errors[name] = "name clashes with a local engine; rename the provider"
        else:
            engines[name] = engine
    errors.update(cloud_errors)
    return engines, errors
