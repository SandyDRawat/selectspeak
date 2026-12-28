"""Local HTTP API and control panel page. Binds to localhost only.

GET  /             control panel (HTML)
GET  /api/state    current settings, speaking flag, engines and voices
POST /api/speak    {"text": "..."}
POST /api/read-clipboard
POST /api/stop
POST /api/settings {"engine"?, "voice"?, "speed"?, "auto_read"?}

POST requests must carry the header `X-SelectSpeak: 1`. Browsers cannot send a custom header
cross-origin without a CORS preflight, which this server never approves, so web pages you visit
cannot drive it.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from selectspeak.config import State, clamp_speed
from selectspeak.engines import Engine
from selectspeak.player import Reader

log = logging.getLogger(__name__)
MAX_BODY = 2_000_000
HEADER = "X-SelectSpeak"


class App:
    """Everything the server and desktop integration share."""

    def __init__(self, engines: dict[str, Engine], errors: dict[str, str], state: State, reader: Reader):
        self.engines, self.errors, self.state, self.reader = engines, errors, state, reader
        self.on_auto_change: Callable[[bool], None] = lambda on: None

    def snapshot(self) -> dict:
        engine, voice = self.reader.resolve() if self.engines else (None, "")
        return {
            "settings": {**asdict(self.state), "engine": engine.name if engine else "", "voice": voice},
            "speaking": self.reader.speaking,
            "error": self.reader.last_error,
            "engines": [
                {"name": n, "label": e.label, "voices": [{"id": v.id, "label": v.label} for v in e.voices()]}
                for n, e in self.engines.items()
            ],
            "unavailable": self.errors,
        }

    def update(self, patch: dict) -> None:
        s = self.state
        if patch.get("engine") in self.engines and patch["engine"] != s.engine:
            s.engine = patch["engine"]
            s.voice = self.engines[s.engine].voices()[0].id
        if "voice" in patch:
            s.voice = str(patch["voice"])
        if "speed" in patch:
            s.speed = clamp_speed(patch["speed"])
        if "auto_read" in patch and bool(patch["auto_read"]) != s.auto_read:
            s.auto_read = bool(patch["auto_read"])
            self.on_auto_change(s.auto_read)
        if "square_corners" in patch and bool(patch["square_corners"]) != s.square_corners:
            s.square_corners = bool(patch["square_corners"])
        s.save()


def make_server(app: App, host: str, port: int) -> ThreadingHTTPServer:
    panel = files("selectspeak").joinpath("panel.html").read_bytes()
    allowed_hosts: set[str] = set()  # filled in once the real port is known (port 0 picks a free one)

    class Handler(BaseHTTPRequestHandler):
        server_version = "selectspeak"

        def log_message(self, format, *args):  # noqa: A002 - signature fixed by the base class
            log.debug("%s - " + format, self.address_string(), *args)

        def send(self, body, status=200, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def host_ok(self) -> bool:
            # Rejects DNS-rebinding attacks, where a hostile domain resolves to 127.0.0.1.
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            if not self.host_ok():
                return self.send({"error": "bad host"}, 403)
            if self.path == "/api/state":
                return self.send(app.snapshot())
            if self.path == "/favicon.ico":
                return self.send(b"", 204, "image/x-icon")
            if self.path in ("/", "/index.html"):
                return self.send(panel, ctype="text/html; charset=utf-8")
            self.send({"error": "not found"}, 404)

        def do_POST(self):
            if not self.host_ok() or self.headers.get(HEADER) != "1":
                return self.send({"error": "forbidden"}, 403)
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self.send({"error": "too large"}, 413)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.send({"error": "body must be a JSON object"}, 400)
            if self.path == "/api/speak":
                app.reader.speak(str(body.get("text", "")))
            elif self.path == "/api/read-clipboard":
                import pyperclip

                app.reader.speak(pyperclip.paste() or "")
            elif self.path == "/api/stop":
                app.reader.stop()
            elif self.path == "/api/settings":
                app.update(body)
            else:
                return self.send({"error": "not found"}, 404)
            self.send(app.snapshot())

    server = ThreadingHTTPServer((host, port), Handler)
    bound = server.server_address[1]
    allowed_hosts.update(f"{h}:{bound}" for h in ("127.0.0.1", "localhost", host))
    return server


def serve_in_thread(server: ThreadingHTTPServer) -> threading.Thread:
    t = threading.Thread(target=server.serve_forever, daemon=True, name="selectspeak-http")
    t.start()
    return t
