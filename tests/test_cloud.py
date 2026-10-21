"""Cloud providers against a local mock server: request shape, auth, decoding, voices, errors, cache."""

import base64
import io
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import numpy as np
import pytest

from selectspeak import config, keys
from selectspeak.engines import EngineUnavailable, load_engines
from selectspeak.engines.cloud import CloudEngine, load_providers, resolve_spec
from selectspeak.engines.presets import PRESETS

SR = 16000
TONE = (0.3 * np.sin(np.arange(SR // 2) * 2 * np.pi * 300 / SR) * 32767).astype("<i2").tobytes()


def wav_bytes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(TONE)
    return buf.getvalue()


@pytest.fixture
def mock():
    seen = []
    state = {"fail": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, body, ctype="application/octet-stream", code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(("GET", self.path, dict(self.headers), b""))
            voices = {
                "voices": [
                    {"voice_id": "v1", "name": "Ada", "lang": "en-US"},
                    {"voice_id": "v2", "name": "Bo", "lang": "de-DE"},
                ]
            }
            self.reply(json.dumps(voices).encode(), "application/json")

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(("POST", self.path, dict(self.headers), body))
            path = urlsplit(self.path).path
            if state["fail"]:
                state["fail"] -= 1
                return self.reply(b'{"error":"busy"}', "application/json", 503)
            if path == "/denied":
                return self.reply(b'{"error":"bad key secret-123"}', "application/json", 401)
            if path == "/wav":
                return self.reply(wav_bytes(), "audio/wav")
            if path == "/pcm":
                return self.reply(TONE, "audio/pcm")
            if path == "/json":
                payload = {"data": [{"audio": base64.b64encode(TONE).decode()}]}
                return self.reply(json.dumps(payload).encode(), "application/json")
            self.reply(b"", code=404)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", seen, state
    srv.shutdown()


def spec(url, **kw):
    return {"url": url, "needs_key": False, "voices": ["v1"], **kw}


def test_json_body_placeholders_headers_and_wav(mock):
    base, seen, _ = mock
    eng = CloudEngine(
        "t",
        spec(
            f"{base}/wav",
            needs_key=True,
            api_key_env="T_KEY",
            headers={"Authorization": "Bearer {api_key}"},
            body={"input": "{text}", "voice": "{voice}", "model": "{model}", "speed": "{speed}"},
            vars={"model": "m1"},
        ),
    )
    samples, sr = eng.synthesize('Quote " and ünïcode', "v1", 1.0)
    method, path, headers, body = seen[-1]
    assert headers["Authorization"] == "Bearer env-key"
    assert json.loads(body) == {"input": 'Quote " and ünïcode', "voice": "v1", "model": "m1", "speed": 1.0}
    assert sr == SR and len(samples) == SR // 2 and samples.dtype == np.float32


@pytest.fixture(autouse=True)
def env_key(monkeypatch):
    monkeypatch.setenv("T_KEY", "env-key")


def test_pcm_with_voice_in_url_and_query(mock):
    base, seen, _ = mock
    eng = CloudEngine("t", spec(base + "/pcm?x=1", audio_format="pcm16", sample_rate=SR, query={"v": "{voice}"}))
    eng.synthesize("hi", "a b/c", 1.0)
    assert seen[-1][1] == "/pcm?x=1&v=a+b%2Fc"
    eng2 = CloudEngine("t", spec(base + "/{voice}", audio_format="pcm16", sample_rate=SR))
    _, sr = eng2.synthesize("hi", "pcm", 1.0)
    assert seen[-1][1] == "/pcm" and sr == SR


def test_json_response_base64_path(mock):
    base, _, _ = mock
    eng = CloudEngine(
        "t",
        spec(
            f"{base}/json",
            response="json",
            audio_path="data.0.audio",
            audio_format="pcm16",
            sample_rate=SR,
            body={"t": "{text}"},
        ),
    )
    samples, _ = eng.synthesize("hi", "v1", 1.0)
    assert len(samples) == SR // 2


def test_ssml_template_is_xml_escaped(mock):
    base, seen, _ = mock
    eng = CloudEngine(
        "t",
        spec(
            f"{base}/wav",
            body_template="<speak><voice name='{voice}'>{text}</voice></speak>",
            content_type="application/ssml+xml",
            escape="xml",
        ),
    )
    eng.synthesize("Tom & Jerry <3", "v1", 1.0)
    _, _, headers, body = seen[-1]
    assert body == b"<speak><voice name='v1'>Tom &amp; Jerry &lt;3</voice></speak>"
    assert headers["Content-Type"] == "application/ssml+xml"


def test_local_speed_stretch_and_cache(mock):
    base, seen, _ = mock
    eng = CloudEngine("t", spec(f"{base}/wav", body={"t": "{text}"}))
    fast, _ = eng.synthesize("same sentence", "v1", 2.0)
    n = len(seen)
    again, _ = eng.synthesize("same sentence", "v1", 3.0)
    assert len(seen) == n  # speed change re-uses the cached audio, no second paid request
    assert abs(len(fast) - SR // 4) <= 2 and len(again) < len(fast)


def test_native_speed_is_clamped_and_sent(mock):
    base, seen, _ = mock
    eng = CloudEngine("t", spec(f"{base}/wav", body={"speed": "{speed}"}, native_speed=True, speed_range=[0.5, 2.0]))
    eng.synthesize("x", "v1", 3.0)
    assert json.loads(seen[-1][3]) == {"speed": 2.0}


def test_voices_listed_filtered_and_labelled(mock):
    base, seen, _ = mock
    eng = CloudEngine(
        "t",
        spec(
            f"{base}/wav",
            voices_url=f"{base}/voices",
            voices_path="voices",
            voice_id_field="voice_id",
            voices_filter={"field": "lang", "prefix": "en"},
        ),
    )
    assert [(v.id, v.label) for v in eng.voices()] == [("v1", "Ada · v1")]


def test_errors_are_readable_and_redacted(mock, monkeypatch):
    base, _, _ = mock
    monkeypatch.setenv("T_KEY", "secret-123")
    eng = CloudEngine("t", spec(f"{base}/denied", needs_key=True, api_key_env="T_KEY", body={}))
    with pytest.raises(RuntimeError) as e:
        eng.synthesize("x", "v1", 1.0)
    assert "HTTP 401" in str(e.value) and "secret-123" not in str(e.value)


def test_retries_transient_errors(mock):
    base, seen, state = mock
    state["fail"] = 1
    eng = CloudEngine("t", spec(f"{base}/wav", body={}))
    eng.synthesize("x", "v1", 1.0)
    assert sum(1 for s in seen if s[0] == "POST") == 2


def test_missing_key_explains_fix():
    with pytest.raises(EngineUnavailable, match="selectspeak key set t"):
        CloudEngine("t", {"url": "http://x", "api_key_env": "NOPE_KEY", "voices": ["a"]})


def test_presets_need_a_key_to_appear_but_configured_ones_report_why(tmp_path, monkeypatch):
    for p in PRESETS.values():
        if p.get("api_key_env"):
            monkeypatch.delenv(p["api_key_env"], raising=False)
    engines, errors = load_providers({}, tmp_path)
    assert engines == {} and errors == {}
    cfg = {"providers": {"mine": {"url": "http://127.0.0.1:9/x", "api_key_env": "NOPE_KEY", "voices": ["a"]}}}
    engines, errors = load_providers(cfg, tmp_path)
    assert "selectspeak key set mine" in errors["mine"]


def test_custom_provider_via_config_file_end_to_end(mock, tmp_path):
    base, _, _ = mock
    p = tmp_path / "config.toml"
    p.write_text(
        f'[providers.mytts]\nlabel = "My TTS"\nurl = "{base}/wav"\nneeds_key = false\n'
        'voices = [{ id = "v1", label = "Voice One" }]\nbody = { text = "{text}" }\n'
        "[engines.kokoro]\nenabled = false\n[engines.piper]\nenabled = false\n[engines.system]\nenabled = false\n"
    )
    engines, errors = load_engines(config.load_config(p), tmp_path)
    assert list(engines) == ["mytts"] and engines["mytts"].label == "My TTS"
    samples, _ = engines["mytts"].synthesize("hello", "v1", 1.0)
    assert len(samples) > 0


def test_resolve_spec_layers_user_over_preset():
    presets = {"base": {"url": "u", "vars": {"model": "a", "region": "r"}, "headers": {"A": "1"}}}
    s = resolve_spec("x", {"preset": "base", "vars": {"model": "b"}, "label": "X"}, presets)
    assert s["vars"] == {"model": "b", "region": "r"} and s["headers"] == {"A": "1"} and s["label"] == "X"


def test_key_lookup_prefers_env(monkeypatch):
    monkeypatch.setenv("SOME_KEY", "from-env")
    assert keys.get("whatever", "SOME_KEY") == "from-env"
    assert keys.get("whatever", None) is None


def _nest(path, value):
    out = value
    for part in reversed(path.split(".")):
        out = [out] if part.isdigit() else {part: out}
    return out


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_every_preset_builds_a_request_and_decodes_its_reply(name, monkeypatch):
    """Point each preset at a local server and answer in the format it asked for."""
    seen, reply = [], {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.path, dict(self.headers), body))
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply["bytes"])))
            self.end_headers()
            self.wfile.write(reply["bytes"])

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        spec = resolve_spec(name, {}, PRESETS)
        spec["url"] = f"http://127.0.0.1:{srv.server_address[1]}/" + spec["url"].split("/", 3)[3]
        spec.pop("voices_url", None)  # voice listing is covered by test_voices_listed_filtered_and_labelled
        spec.setdefault("voices", ["test-voice"])
        monkeypatch.setenv(spec["api_key_env"], "k-123")
        audio = wav_bytes() if spec.get("audio_format") == "wav" else TONE
        if spec.get("response") == "json":
            audio = json.dumps(_nest(spec["audio_path"], base64.b64encode(audio).decode())).encode()
        reply["bytes"] = audio
        eng = CloudEngine(name, spec)
        voice = eng.voices()[0].id
        samples, sr = eng.synthesize("Hello <world> & friends.", voice, 1.0)
    finally:
        srv.shutdown()

    path, headers, body = seen[-1]
    assert sr in (SR, 24000) and len(samples) > 1000
    assert "k-123" in path or "k-123" in " ".join(headers.values())  # the key went somewhere sensible
    assert "Hello" in body.decode()
    if spec.get("escape") == "xml":
        assert "&lt;world&gt; &amp;" in body.decode()
    else:
        json.loads(body)
