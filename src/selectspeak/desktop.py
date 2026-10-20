"""Global hotkeys, auto-read on select, and the tray icon. Needs a graphical session."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from selectspeak.config import step_speed
from selectspeak.selection import selected_text
from selectspeak.server import App

log = logging.getLogger(__name__)
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="selectspeak-action")


def open_panel(url: str) -> None:
    """Open the control panel in its own process (GUI toolkits want the main thread)."""
    subprocess.Popen([sys.executable, "-m", "selectspeak", "panel", "--url", url])


class Desktop:
    def __init__(self, app: App, config: dict, url: str):
        from pynput import keyboard, mouse

        self.app, self.url = app, url
        self._kb, self._mouse = keyboard, mouse
        self._held: set = set()
        self._down = None
        self._last_up = (0.0, None)
        self._last_auto = ""
        self.icon = None

        actions = {
            "read": self.read_selection,
            "stop": app.reader.stop,
            "toggle_auto": lambda: self.set_auto(not app.state.auto_read),
            "faster": lambda: app.update({"speed": step_speed(app.state.speed, 1)}),
            "slower": lambda: app.update({"speed": step_speed(app.state.speed, -1)}),
            "panel": lambda: open_panel(url),
        }
        self.hotkeys = []
        for name, combo in config.get("hotkeys", {}).items():
            if name in actions and combo:
                try:
                    keys = keyboard.HotKey.parse(combo)
                except ValueError as e:
                    log.error("invalid hotkey %s = %r: %s", name, combo, e)
                    continue
                self.hotkeys.append(keyboard.HotKey(keys, lambda fn=actions[name]: _worker.submit(fn)))

        self.kb_listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.mouse_listener = mouse.Listener(on_click=self._click)
        app.on_auto_change = lambda on: self._refresh_tray()

    # keyboard ---------------------------------------------------------------
    def _press(self, key):
        k = self.kb_listener.canonical(key)
        self._held.add(k)
        for hk in self.hotkeys:
            hk.press(k)

    def _release(self, key):
        k = self.kb_listener.canonical(key)
        self._held.discard(k)
        for hk in self.hotkeys:
            hk.release(k)

    def _wait_for_keys_up(self, timeout: float = 1.5) -> None:
        # Sending Cmd/Ctrl+C while the hotkey's modifiers are still held would send a different shortcut.
        deadline = time.monotonic() + timeout
        while self._held and time.monotonic() < deadline:
            time.sleep(0.02)

    def read_selection(self) -> None:
        self._wait_for_keys_up()
        text = selected_text()
        if text and text.strip():
            self.app.reader.speak(text)

    # auto-read --------------------------------------------------------------
    def _click(self, x, y, button, pressed):
        if button != self._mouse.Button.left or not self.app.state.auto_read:
            return
        now = time.monotonic()
        if pressed:
            self._down = (x, y)
            return
        dragged = self._down is not None and abs(x - self._down[0]) + abs(y - self._down[1]) > 8
        t, pos = self._last_up
        double = pos is not None and now - t < 0.45 and abs(x - pos[0]) + abs(y - pos[1]) < 6
        self._last_up = (now, (x, y))
        if dragged or double:
            _worker.submit(self._auto_read)

    def _auto_read(self):
        time.sleep(0.08)  # let the app finish updating its selection
        text = selected_text()
        if text and len(text.strip()) > 2 and text != self._last_auto:
            self._last_auto = text
            self.app.reader.speak(text)

    def set_auto(self, on: bool) -> None:
        self._last_auto = ""
        self.app.update({"auto_read": on})

    # tray -------------------------------------------------------------------
    def _refresh_tray(self):
        if self.icon is not None:
            self.icon.update_menu()

    def _tray_image(self):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.polygon([(8, 24), (20, 24), (34, 10), (34, 54), (20, 40), (8, 40)], fill=(10, 132, 255, 255))
        for r in (10, 18):
            d.arc((34 - r, 32 - r, 34 + r + 6, 32 + r), -50, 50, fill=(10, 132, 255, 255), width=5)
        return img

    def run_tray(self) -> None:
        """Blocks on the main thread until Quit."""
        import pystray

        state = self.app.state
        menu = pystray.Menu(
            pystray.MenuItem("Open panel", lambda: open_panel(self.url), default=True),
            pystray.MenuItem("Read selection", lambda: _worker.submit(self.read_selection)),
            pystray.MenuItem("Stop", lambda: self.app.reader.stop()),
            pystray.MenuItem(
                "Auto-read on select", lambda: self.set_auto(not state.auto_read), checked=lambda item: state.auto_read
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda icon: icon.stop()),
        )
        self.icon = pystray.Icon("selectspeak", self._tray_image(), "selectspeak", menu)
        self.icon.run()

    def start(self) -> None:
        self.kb_listener.start()
        self.mouse_listener.start()

    def stop(self) -> None:
        self.kb_listener.stop()
        self.mouse_listener.stop()


def run_forever(app: App, config: dict, url: str, tray: bool = True) -> None:
    desktop = Desktop(app, config, url)
    desktop.start()
    try:
        if tray:
            desktop.run_tray()
        else:
            threading.Event().wait()
    finally:
        desktop.stop()
