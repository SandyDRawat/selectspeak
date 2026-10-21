"""Command-line entry point: `selectspeak <command>`."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from selectspeak import __version__, config

log = logging.getLogger("selectspeak")


# --- helpers -------------------------------------------------------------------------------------
def _url(cfg: dict) -> str:
    return f"http://{cfg['server']['host']}:{cfg['server']['port']}"


def _api(cfg: dict, path: str, body: dict | None = None, timeout: float = 3) -> dict:
    req = urllib.request.Request(
        _url(cfg) + path,
        method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-SelectSpeak": "1", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _running(cfg: dict) -> bool:
    try:
        _api(cfg, "/api/state", timeout=1)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _download(url: str, dest: Path, sha256: str | None = None) -> None:
    if dest.exists() and (sha256 is None or _sha256(dest) == sha256):
        print(f"  have {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {dest.name} ...", flush=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp, urllib.request.urlopen(url) as r:
        shutil.copyfileobj(r, tmp, 1 << 20)
    if sha256 and _sha256(Path(tmp.name)) != sha256:
        os.unlink(tmp.name)
        raise SystemExit(f"checksum mismatch for {dest.name}; download aborted")
    os.replace(tmp.name, dest)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _build_app(cfg: dict):
    from selectspeak.engines import load_engines
    from selectspeak.player import Reader
    from selectspeak.server import App

    engines, errors = load_engines(cfg, config.data_dir())
    for name, err in errors.items():
        log.warning("engine %s unavailable: %s", name, err)
    state = config.State.load(cfg)
    return App(engines, errors, state, Reader(engines, state))


# --- commands ------------------------------------------------------------------------------------
def cmd_run(args, cfg) -> int:
    from selectspeak.server import make_server, serve_in_thread

    if _running(cfg):
        print(f"selectspeak is already running at {_url(cfg)}")
        return 0
    app = _build_app(cfg)
    if not app.engines:
        print("No engines available. Run `selectspeak doctor` to see why.", file=sys.stderr)
    server = make_server(app, cfg["server"]["host"], cfg["server"]["port"])
    serve_in_thread(server)
    print(f"selectspeak {__version__} listening on {_url(cfg)}")
    try:
        if args.command == "serve":
            threading.Event().wait()
        else:
            from selectspeak.desktop import run_forever

            run_forever(app, cfg, _url(cfg), tray=not args.no_tray)
    except KeyboardInterrupt:
        pass
    finally:
        app.reader.stop()
        server.shutdown()
    return 0


def cmd_panel(args, cfg) -> int:
    url = args.url or _url(cfg)
    try:
        import webview
    except ImportError:
        webview = None
    if webview is None or args.browser:
        import webbrowser

        webbrowser.open(url)
        return 0
    webview.create_window("selectspeak", url, width=340, height=640, on_top=True, resizable=True)
    webview.start()
    return 0


def cmd_speak(args, cfg) -> int:
    text = sys.stdin.read() if args.text in (None, "-") else " ".join(args.text)
    if _running(cfg):
        _api(cfg, "/api/speak", {"text": text})
        return 0
    app = _build_app(cfg)  # no background app: speak in this process and wait
    if not app.engines:
        print("No engines available. Run `selectspeak doctor`.", file=sys.stderr)
        return 1
    app.reader.speak(text)
    app.reader.wait()
    if app.reader.last_error:
        print(app.reader.last_error, file=sys.stderr)
        return 1
    return 0


def cmd_read(args, cfg) -> int:
    import pyperclip

    from selectspeak.selection import primary_selection

    text = primary_selection() or pyperclip.paste()
    if not text or not text.strip():
        print("Nothing selected or on the clipboard.", file=sys.stderr)
        return 1
    args.text = [text]
    return cmd_speak(args, cfg)


def cmd_stop(args, cfg) -> int:
    if _running(cfg):
        _api(cfg, "/api/stop", {})
    return 0


def cmd_voices(args, cfg) -> int:
    app = _build_app(cfg)
    for name, engine in app.engines.items():
        if args.engine and name != args.engine:
            continue
        print(f"{engine.label} [{name}]")
        for v in engine.voices():
            print(f"  {v.id:<34} {v.label}")
    for name, err in app.errors.items():
        print(f"{name}: unavailable ({err})")
    return 0


def cmd_set(args, cfg) -> int:
    patch = {k: v for k, v in (("engine", args.engine), ("voice", args.voice), ("speed", args.speed)) if v is not None}
    if _running(cfg):
        print(json.dumps(_api(cfg, "/api/settings", patch)["settings"]))
        return 0
    state = config.State.load(cfg)
    for k, v in patch.items():
        setattr(state, k, config.clamp_speed(v) if k == "speed" else v)
    state.save()
    print(json.dumps(state.__dict__))
    return 0


def cmd_download(args, cfg) -> int:
    data = config.data_dir()
    if args.what == "kokoro":
        from selectspeak.engines.kokoro import FILES, RELEASE, model_dir

        for name, digest in FILES.items():
            _download(f"{RELEASE}/{name}", model_dir(data) / name, digest)
    else:
        from selectspeak.engines.piper import voice_urls, voices_dir

        if not args.names:
            print("Name one or more voices, e.g. en_US-lessac-medium. Browse: https://rhasspy.github.io/piper-samples/")
            return 2
        target = voices_dir(cfg["engines"].get("piper", {}), data)
        for name in args.names:
            onnx, js = voice_urls(name)
            _download(js, target / f"{name}.onnx.json")
            _download(onnx, target / f"{name}.onnx")
    print("Done. Restart selectspeak to pick up new voices.")
    return 0


def cmd_config(args, cfg) -> int:
    path = config.init_config() if args.init or args.edit else config.config_path()
    if args.edit:
        opener = {"darwin": ["open", "-t"], "win32": ["notepad"]}.get(sys.platform, ["xdg-open"])
        subprocess.Popen([*opener, str(path)])
    print(path)
    return 0


def cmd_key(args, cfg) -> int:
    import getpass

    from selectspeak import keys

    if args.action == "delete":
        print("Deleted." if keys.delete(args.provider) else "No stored key.")
        return 0
    # Prompt without echo; piping is supported so scripts never need the key on the command line.
    key = getpass.getpass(f"API key for {args.provider}: ") if sys.stdin.isatty() else sys.stdin.readline()
    if not key.strip():
        print("No key entered.", file=sys.stderr)
        return 1
    try:
        keys.set(args.provider, key)
    except Exception as e:
        print(f"Could not store the key in the OS keychain ({e}). Use the environment variable instead.")
        return 1
    print(f"Stored in the OS keychain. Restart selectspeak to use {args.provider}.")
    return 0


def cmd_providers(args, cfg) -> int:
    from selectspeak import keys
    from selectspeak.engines.cloud import resolve_spec
    from selectspeak.engines.presets import PRESETS

    configured = cfg.get("providers") or {}
    print(f"{'provider':<14} {'key':<5} {'env var':<24} description")
    for name in [*PRESETS, *(n for n in configured if n not in PRESETS)]:
        spec = resolve_spec(name, configured.get(name, {}), PRESETS)
        needs = spec.get("needs_key", True)
        has = "n/a" if not needs else ("yes" if keys.get(name, spec.get("api_key_env")) else "no")
        origin = "" if name in PRESETS else " (custom)"
        print(f"{name:<14} {has:<5} {spec.get('api_key_env') or '-':<24} {spec.get('label', name)}{origin}")
    print("\nAdd a key: selectspeak key set <provider>. Custom providers: see docs/providers.md.")
    return 0


def cmd_autostart(args, cfg) -> int:
    from selectspeak import autostart

    if args.action == "on":
        print(f"Enabled: {autostart.enable()}")
    elif args.action == "off":
        autostart.disable()
        print("Disabled.")
    else:
        print("on" if autostart.is_enabled() else "off")
    return 0


def cmd_doctor(args, cfg) -> int:
    print(f"selectspeak {__version__} on {sys.platform}, Python {sys.version.split()[0]}")
    print(f"config: {config.config_path()} ({'exists' if config.config_path().exists() else 'defaults'})")
    print(f"data:   {config.data_dir()}")
    ok = True
    try:
        import sounddevice as sd

        print(f"audio:  {sd.query_devices(kind='output')['name']}")
    except Exception as e:
        ok = False
        print(f"audio:  PROBLEM {e} (Linux: `sudo apt install libportaudio2`)")
    app = _build_app(cfg)
    for name, engine in app.engines.items():
        print(f"engine {name}: ok, {len(engine.voices())} voices")
    for name, err in app.errors.items():
        print(f"engine {name}: unavailable, {err}")
    if not app.engines:
        ok = False
    if sys.platform == "linux" and os.environ.get("WAYLAND_DISPLAY"):
        print("note:   Wayland blocks global hotkeys; bind `selectspeak read` to a shortcut in your desktop settings.")
    if sys.platform == "darwin":
        print("note:   macOS asks for Accessibility and Input Monitoring permission for hotkeys and auto-read.")
    print(f"server: {'running' if _running(cfg) else 'not running'} at {_url(cfg)}")
    return 0 if ok else 1


# --- parser --------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="selectspeak", description="Select text anywhere and hear it read aloud.")
    p.add_argument("--version", action="version", version=f"selectspeak {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("run", help="start the app: hotkeys, auto-read, tray icon and local server")
    s.add_argument("--no-tray", action="store_true", help="run without a tray icon")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("serve", help="start only the local server (no hotkeys or tray)")
    s.set_defaults(fn=cmd_run, no_tray=True)
    s = sub.add_parser("panel", help="open the control panel window")
    s.add_argument("--url", help=argparse.SUPPRESS)
    s.add_argument("--browser", action="store_true", help="open in the web browser instead of a window")
    s.set_defaults(fn=cmd_panel)
    s = sub.add_parser("speak", help="read text aloud (arguments, or stdin with -)")
    s.add_argument("text", nargs="*")
    s.set_defaults(fn=cmd_speak)
    sub.add_parser(
        "read", help="read the current selection (Linux) or clipboard; bind this to a shortcut"
    ).set_defaults(fn=cmd_read)
    sub.add_parser("stop", help="stop reading").set_defaults(fn=cmd_stop)
    s = sub.add_parser("voices", help="list voices")
    s.add_argument("--engine")
    s.set_defaults(fn=cmd_voices)
    s = sub.add_parser("set", help="change engine, voice or speed")
    s.add_argument("--engine")
    s.add_argument("--voice")
    s.add_argument("--speed", type=float)
    s.set_defaults(fn=cmd_set)
    s = sub.add_parser("download", help="download Kokoro model files or Piper voices")
    s.add_argument("what", choices=["kokoro", "piper"])
    s.add_argument("names", nargs="*", help="Piper voice names, e.g. en_US-lessac-medium")
    s.set_defaults(fn=cmd_download)
    s = sub.add_parser("config", help="print the config file path")
    s.add_argument("--init", action="store_true", help="write a commented default config if none exists")
    s.add_argument("--edit", action="store_true", help="create if needed and open in an editor")
    s.set_defaults(fn=cmd_config)
    s = sub.add_parser("key", help="store or delete a cloud provider's API key in the OS keychain")
    s.add_argument("action", choices=["set", "delete"])
    s.add_argument("provider", help="provider name, e.g. openai (see `selectspeak providers`)")
    s.set_defaults(fn=cmd_key)
    sub.add_parser("providers", help="list cloud providers and whether each has a key").set_defaults(fn=cmd_providers)
    s = sub.add_parser("autostart", help="start selectspeak when you log in")
    s.add_argument("action", choices=["on", "off", "status"])
    s.set_defaults(fn=cmd_autostart)
    sub.add_parser("doctor", help="check audio, engines and permissions").set_defaults(fn=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    cfg = config.load_config()
    if args.command == "speak" and not args.text:
        args.text = None
    return args.fn(args, cfg)
