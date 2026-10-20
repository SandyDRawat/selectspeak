"""Reads text aloud: synthesizes sentence by sentence ahead of playback, stops instantly."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable

import numpy as np

from selectspeak.config import State
from selectspeak.engines import Engine
from selectspeak.text import chunks

log = logging.getLogger(__name__)
BLOCK_SECONDS = 0.1  # playback granularity, which is also the worst-case stop latency


def sounddevice_output(samplerate: int):
    import sounddevice as sd

    return sd.OutputStream(samplerate=samplerate, channels=1, dtype="float32")


class Reader:
    def __init__(self, engines: dict[str, Engine], state: State, output: Callable = sounddevice_output):
        self.engines = engines
        self.state = state
        self.output = output
        self._gen = 0
        self._busy: int | None = None
        self._lock = threading.Lock()
        self.last_error = ""

    @property
    def speaking(self) -> bool:
        return self._busy is not None

    def resolve(self) -> tuple[Engine, str]:
        """The engine and voice to use now, falling back to the first available if the saved one is gone."""
        if not self.engines:
            raise RuntimeError("no engines available; run `selectspeak doctor`")
        engine = self.engines.get(self.state.engine) or next(iter(self.engines.values()))
        ids = [v.id for v in engine.voices()]
        return engine, self.state.voice if self.state.voice in ids else ids[0]

    def stop(self) -> int:
        with self._lock:
            self._gen += 1
            self._busy = None
            return self._gen

    def speak(self, text: str) -> None:
        gen = self.stop()
        if not text or not text.strip():
            return
        with self._lock:
            self._busy = gen
        threading.Thread(target=self._run, args=(text, gen), daemon=True, name="selectspeak-reader").start()

    def wait(self, timeout: float | None = None) -> None:
        """Block until the current reading finishes (used by the CLI and tests)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.speaking and (deadline is None or time.monotonic() < deadline):
            time.sleep(0.05)

    def _run(self, text: str, gen: int) -> None:
        engine, voice = self.resolve()
        speed = self.state.speed
        q: queue.Queue = queue.Queue(maxsize=3)  # synthesis runs up to 3 chunks ahead of playback
        self.last_error = ""

        def put(item) -> bool:
            # Never block forever: after a stop the consumer is gone and the queue may stay full.
            while gen == self._gen:
                try:
                    q.put(item, timeout=0.2)
                    return True
                except queue.Full:
                    pass
            return False

        def produce():
            try:
                for chunk in chunks(text):
                    if gen != self._gen or not put(engine.synthesize(chunk, voice, speed)):
                        return
            except Exception as e:
                log.exception("synthesis failed")
                self.last_error = f"{engine.name}: {e}"
            put(None)

        threading.Thread(target=produce, daemon=True, name="selectspeak-synth").start()
        try:
            stream, rate = None, None
            while (item := q.get()) is not None:
                samples, sr = item
                if gen != self._gen:
                    break
                if stream is None or sr != rate:
                    if stream is not None:
                        stream.__exit__(None, None, None)
                    stream, rate = self.output(sr), sr
                    stream.__enter__()
                block = max(1, int(sr * BLOCK_SECONDS))
                samples = np.clip(samples, -1.0, 1.0).astype(np.float32)
                for i in range(0, len(samples), block):
                    if gen != self._gen:
                        break
                    stream.write(samples[i : i + block])
            if stream is not None:
                stream.__exit__(None, None, None)
        except Exception as e:
            log.exception("playback failed")
            self.last_error = f"audio output: {e}"
        finally:
            with self._lock:
                if self._busy == gen:
                    self._busy = None
