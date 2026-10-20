import json
import time
import urllib.error
import urllib.request

import pytest

from selectspeak import config
from selectspeak.player import Reader
from selectspeak.server import App, make_server, serve_in_thread


def make_app(engine, output):
    state = config.State.load(config.load_config())
    state.engine = "fake"
    return App({"fake": engine}, {"kokoro": "model not downloaded"}, state, Reader({"fake": engine}, state, output))


def test_reader_speaks_every_chunk(fake_engine, fake_output, written):
    app = make_app(fake_engine, fake_output)
    app.reader.speak("First sentence is long enough to be a chunk. Second sentence is also long enough here.")
    app.reader.wait(5)
    assert not app.reader.speaking
    assert len(fake_engine.calls) == 2
    assert fake_engine.calls[0][1] == "one"  # saved voice "af_heart" is unknown, so it falls back
    assert sum(written) == 2 * 2400


def test_reader_stop_is_immediate(fake_engine, written):
    class SlowStream:
        def __init__(self, sr):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def write(self, s):
            written.append(len(s))
            time.sleep(0.05)

    app = make_app(fake_engine, SlowStream)
    app.reader.speak("A long passage. " * 200)
    time.sleep(0.2)
    app.reader.stop()
    assert not app.reader.speaking
    n = len(written)
    time.sleep(0.3)
    assert len(written) <= n + 1


@pytest.fixture
def server(fake_engine, fake_output):
    app = make_app(fake_engine, fake_output)
    srv = make_server(app, "127.0.0.1", 0)
    serve_in_thread(srv)
    yield app, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def call(url, path, body=None, headers=None):
    h = {"X-SelectSpeak": "1", **(headers or {})}
    req = urllib.request.Request(
        url + path,
        data=json.dumps(body).encode() if body is not None else None,
        method="POST" if body is not None else "GET",
        headers=h,
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read()


def test_state_lists_engines_and_unavailable(server):
    app, url = server
    status, body = call(url, "/api/state")
    st = json.loads(body)
    assert status == 200
    assert st["engines"][0]["name"] == "fake" and len(st["engines"][0]["voices"]) == 2
    assert st["unavailable"] == {"kokoro": "model not downloaded"}
    assert st["settings"]["voice"] == "one"


def test_settings_update_persists(server):
    app, url = server
    _, body = call(url, "/api/settings", {"voice": "two", "speed": 2.5, "auto_read": True})
    s = json.loads(body)["settings"]
    assert (s["voice"], s["speed"], s["auto_read"]) == ("two", 2.5, True)
    assert json.loads(config.state_path().read_text())["voice"] == "two"


def test_speak_endpoint(server, fake_engine):
    app, url = server
    call(url, "/api/speak", {"text": "Hello there, this is a test sentence."})
    app.reader.wait(5)
    assert fake_engine.calls


def test_panel_served(server):
    _, url = server
    status, body = call(url, "/")
    assert status == 200 and b"selectspeak" in body


@pytest.mark.parametrize("headers", [{"X-SelectSpeak": ""}, {"Host": "evil.example:5111"}])
def test_rejects_cross_site_and_rebinding(server, headers):
    _, url = server
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, "/api/stop", {}, headers)
    assert e.value.code == 403


def test_rejects_non_object_body(server):
    _, url = server
    req = urllib.request.Request(url + "/api/speak", data=b"[1]", method="POST", headers={"X-SelectSpeak": "1"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 400
