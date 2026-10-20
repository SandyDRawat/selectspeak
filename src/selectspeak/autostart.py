"""Start selectspeak at login: a LaunchAgent on macOS, XDG autostart on Linux, the Startup folder on Windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path

LABEL = "io.github.selectspeak"


def _python() -> str:
    # On Windows prefer pythonw.exe so no console window stays open.
    if sys.platform == "win32":
        pyw = Path(sys.executable).with_name("pythonw.exe")
        if pyw.exists():
            return str(pyw)
    return sys.executable


def _path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/selectspeak.cmd"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart/selectspeak.desktop"


def _content() -> str:
    py = _python()
    if sys.platform == "darwin":
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array><string>{py}</string><string>-m</string><string>selectspeak</string><string>run</string></array>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Interactive</string>
</dict></plist>
"""
    if sys.platform == "win32":
        return f'@echo off\r\nstart "" "{py}" -m selectspeak run\r\n'
    return f"""[Desktop Entry]
Type=Application
Name=selectspeak
Comment=Read selected text aloud
Exec="{py}" -m selectspeak run
X-GNOME-Autostart-enabled=true
"""


def enable() -> Path:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_content(), encoding="utf-8")
    return path


def disable() -> None:
    _path().unlink(missing_ok=True)


def is_enabled() -> bool:
    return _path().exists()
