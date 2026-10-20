"""Real-engine checks. Each skips when its engine is not installed, so CI covers what each OS has."""

import pytest

from selectspeak import config
from selectspeak.engines import EngineUnavailable, load_engines
from selectspeak.engines.system import SystemEngine


def test_load_engines_reports_missing_kokoro_model(tmp_path):
    cfg = config.load_config()
    engines, errors = load_engines(cfg, tmp_path)
    assert "kokoro" not in engines
    assert "selectspeak download kokoro" in errors["kokoro"]


def test_disabled_engine_is_skipped(tmp_path):
    cfg = config.load_config()
    for e in cfg["engines"].values():
        e["enabled"] = False
    assert load_engines(cfg, tmp_path) == ({}, {})


def test_system_engine_synthesizes(tmp_path):
    try:
        engine = SystemEngine({}, tmp_path)
    except EngineUnavailable as e:
        pytest.skip(str(e))
    voices = engine.voices()
    if not voices:
        pytest.skip("no English system voices installed")
    samples, sr = engine.synthesize("Hello world.", voices[0].id, 1.5)
    assert sr > 8000
    assert len(samples) > sr * 0.2
    assert samples.dtype.name == "float32" and abs(samples).max() <= 1.0
