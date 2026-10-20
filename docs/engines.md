# Writing an engine

An engine turns a sentence into audio. selectspeak handles everything else: chunking, prefetching, playback, stop, the panel and hotkeys. Engines are discovered through Python entry points, so you can ship one as a separate package without changing selectspeak.

## The interface

```python
import numpy as np
from selectspeak.engines import Engine, EngineUnavailable, Voice


class MyEngine(Engine):
    name = "mytts"  # config table is [engines.mytts]
    label = "My TTS"  # shown in the panel

    def __init__(self, config: dict, data_dir):
        super().__init__(config, data_dir)
        try:
            import mytts
        except ImportError:
            raise EngineUnavailable("run `pip install mytts`") from None
        self.model = mytts.load(config.get("model", "default"))

    def voices(self) -> list[Voice]:
        return [Voice(id=v, label=v.title()) for v in self.model.speakers]

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        audio = self.model.tts(text, speaker=voice, rate=speed)
        return audio.astype(np.float32), self.model.sample_rate
```

Rules:

- `__init__` receives the engine's `[engines.<name>]` config table, or an empty dict, and the app's data directory. Raise `EngineUnavailable` with a fix-it message when a dependency or model file is missing. It is shown in the panel and in `selectspeak doctor`.
- `voices()` must be cheap; it is called on every panel refresh. Compute the list once in `__init__`.
- `synthesize()` is called from a background thread, one sentence at a time, and must return mono float32 samples in `[-1, 1]` and the sample rate. Keep the sample rate the same for a given voice.
- `speed` is 1.0 for normal pace and goes up to 4.0. If your engine's own speed control has a lower ceiling, call `selectspeak.audio.time_stretch(samples, extra_rate, sr)` for the rest. It changes tempo without changing pitch.
- Load heavy models lazily if you can. Startup time matters for an app that runs at login.

## Registering it

In your package's `pyproject.toml`:

```toml
[project.entry-points."selectspeak.engines"]
mytts = "my_package.engine:MyEngine"
```

Install your package into the same environment as selectspeak, for example `uv tool install selectspeak --with my-package`, and it appears in the panel. Users can disable it with `enabled = false` under `[engines.mytts]`.

## Adding an engine to selectspeak itself

Engines with permissive licenses and small dependencies are welcome in this repository. Put the module in `src/selectspeak/engines/`, add the entry point to `pyproject.toml`, add an optional extra if it needs new dependencies, and add a test to `tests/test_engines.py` that skips when the engine is unavailable. Heavy or GPU-only engines are better as separate packages.
