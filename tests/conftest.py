import numpy as np
import pytest

from selectspeak.engines import Engine, Voice


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Never read or write the real user's config and state."""
    monkeypatch.setenv("SELECTSPEAK_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SELECTSPEAK_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")  # never touch the real keychain
    from selectspeak.engines.presets import PRESETS

    for spec in PRESETS.values():  # a developer's real API keys must not switch providers on in tests
        monkeypatch.delenv(spec.get("api_key_env", ""), raising=False)


class FakeEngine(Engine):
    name = "fake"
    label = "Fake"

    def __init__(self, config=None, data_dir=None):
        super().__init__(config or {}, data_dir)
        self.calls = []

    def voices(self):
        return [Voice("one", "One"), Voice("two", "Two")]

    def synthesize(self, text, voice, speed):
        self.calls.append((text, voice, speed))
        return np.zeros(2400, np.float32), 24000


class FakeStream:
    def __init__(self, sr, written):
        self.written = written

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, samples):
        self.written.append(len(samples))


@pytest.fixture
def fake_engine():
    return FakeEngine()


@pytest.fixture
def written():
    return []


@pytest.fixture
def fake_output(written):
    return lambda sr: FakeStream(sr, written)
