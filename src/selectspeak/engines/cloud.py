"""Cloud text-to-speech providers, described by data instead of code.

Every provider, built-in or your own, is a spec: where to send the request, how to authenticate,
the request body, and how to read the audio back. Built-in presets live in `presets.py`. Users add
or override providers in config under [providers.<name>]; see docs/providers.md.

Spec keys
  label            name shown in the panel
  preset           start from this built-in preset (defaults to the provider's own name)
  url              request URL; placeholders allowed
  method           default POST
  headers          dict; placeholders allowed, e.g. { Authorization = "Bearer {api_key}" }
  query            dict of query parameters; placeholders allowed
  body             JSON body (dict); every string in it may contain placeholders
  body_template    raw body string instead of JSON, e.g. SSML
  content_type     Content-Type for body_template (JSON bodies use application/json)
  escape           "xml" to XML-escape values inserted into body_template
  response         "audio" (the body is audio) or "json" (audio is base64 inside JSON)
  audio_path       dotted path to the base64 audio for response = "json", e.g. "data.0.audio"
  audio_format     "wav", "pcm16" (raw 16-bit mono) or a compressed format such as "mp3" (needs ffmpeg)
  sample_rate      sample rate of pcm16 audio
  voices           static list of voice ids, or of { id = "...", label = "..." }
  voices_url       URL that lists voices (GET, same headers); used instead of the static list when it works
  voices_path      dotted path to the list in that response ("" = the response is the list)
  voice_id_field / voice_label_field   fields of each listed voice (dotted paths allowed)
  voices_filter    { field = "...", prefix = "en" } keeps only matching voices
  default_voice    voice to select first
  api_key_env      environment variable holding the key
  needs_key        false for providers that need no key (e.g. a local server)
  vars             extra placeholders, e.g. { model = "tts-1", region = "eastus" }
  native_speed     true to send {speed} to the provider instead of time-stretching locally
  speed_range      [min, max] the provider accepts for native speed
  enabled          false to hide the provider

Placeholders: {text}, {voice}, {speed}, {api_key} and every key in `vars`.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import numpy as np

from selectspeak import keys
from selectspeak.audio import decode, time_stretch
from selectspeak.engines import Engine, EngineUnavailable, Voice

log = logging.getLogger(__name__)
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
RETRY_STATUS = {429, 500, 502, 503, 504}
CACHE_SIZE = 128
TIMEOUT = 30


def _fill(s: str, values: dict, transform=lambda v: v) -> str:
    return _PLACEHOLDER.sub(lambda m: transform(str(values[m[1]])) if m[1] in values else m[0], s)


def _fill_tree(obj, values: dict):
    """Fill placeholders in every string of a JSON-like structure. Numbers in vars stay numbers."""
    if isinstance(obj, dict):
        return {k: _fill_tree(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fill_tree(v, values) for v in obj]
    if isinstance(obj, str):
        whole = _PLACEHOLDER.fullmatch(obj)
        if whole and whole[1] in values:
            return values[whole[1]]  # "{speed}" -> 1.5, not "1.5"
        return _fill(obj, values)
    return obj


def _dig(obj, path: str):
    for part in filter(None, path.split(".")):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


class CloudEngine(Engine):
    def __init__(self, name: str, spec: dict, data_dir: Path | None = None):
        super().__init__(spec, data_dir)
        self.name, self.spec = name, spec
        self.label = spec.get("label") or name
        self.api_key = None
        if spec.get("needs_key", True):
            self.api_key = keys.get(name, spec.get("api_key_env"))
            if not self.api_key:
                env = spec.get("api_key_env")
                hint = f" or set {env}" if env else ""
                raise EngineUnavailable(f"no API key; run `selectspeak key set {name}`{hint}")
        if not spec.get("url"):
            raise EngineUnavailable("provider spec has no url")
        self._cache: OrderedDict = OrderedDict()
        self._voices = self._load_voices()

    # --- requests ---------------------------------------------------------------------------------
    def _values(self, **extra) -> dict:
        return {**(self.spec.get("vars") or {}), "api_key": self.api_key or "", **extra}

    def _request(self, url: str, method: str, headers: dict, data: bytes | None) -> bytes:
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                detail = e.read(400).decode("utf-8", "replace")
                if e.code in RETRY_STATUS and attempt < 2:
                    time.sleep(0.5 * 3**attempt)
                    continue
                raise RuntimeError(self._redact(f"HTTP {e.code}: {detail.strip()}")) from None
            except urllib.error.URLError as e:
                if attempt < 2:
                    time.sleep(0.5 * 3**attempt)
                    continue
                raise RuntimeError(f"cannot reach {urllib.parse.urlsplit(url).netloc}: {e.reason}") from None
        raise AssertionError("unreachable")

    def _redact(self, msg: str) -> str:
        return msg.replace(self.api_key, "***") if self.api_key else msg

    def _url(self, url: str, values: dict, query: dict | None) -> str:
        url = _fill(url, values, transform=lambda v: urllib.parse.quote(v, safe=""))
        if query:
            q = {k: v for k, v in _fill_tree(query, values).items() if v not in (None, "")}
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(q)
        return url

    # --- voices -----------------------------------------------------------------------------------
    def _load_voices(self) -> list[Voice]:
        static = [
            Voice(v, v) if isinstance(v, str) else Voice(v["id"], v.get("label", v["id"]))
            for v in self.spec.get("voices") or []
        ]
        if not self.spec.get("voices_url"):
            return static
        values = self._values()
        try:
            url = self._url(self.spec["voices_url"], values, self.spec.get("voices_query"))
            headers = _fill_tree(self.spec.get("headers") or {}, values)
            items = _dig(json.loads(self._request(url, "GET", headers, None)), self.spec.get("voices_path", ""))
        except Exception as e:
            if static:
                log.warning("%s: could not list voices (%s); using the built-in list", self.name, e)
                return static
            raise EngineUnavailable(f"could not list voices: {e}") from None
        flt = self.spec.get("voices_filter") or {}
        id_f, label_f = self.spec.get("voice_id_field", "id"), self.spec.get("voice_label_field", "name")
        out = []
        for item in items:
            if flt and not str(_dig(item, flt["field"])).startswith(flt.get("prefix", "")):
                continue
            vid = str(_dig(item, id_f))
            try:
                label = str(_dig(item, label_f))
            except (KeyError, IndexError, TypeError):
                label = vid
            out.append(Voice(vid, label if label == vid else f"{label} · {vid}"))
        return sorted(out, key=lambda v: v.label.lower()) or static

    def voices(self) -> list[Voice]:
        default = self.spec.get("default_voice")
        return sorted(self._voices, key=lambda v: v.id != default)  # default first, order otherwise kept

    # --- synthesis --------------------------------------------------------------------------------
    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        native = 1.0
        if self.spec.get("native_speed"):
            lo, hi = self.spec.get("speed_range") or [0.5, 2.0]
            native = min(max(speed, lo), hi)
        key = (text, voice, native)
        if key in self._cache:  # re-reading the same sentence costs nothing
            self._cache.move_to_end(key)
            samples, sr = self._cache[key]
        else:
            samples, sr = self._synthesize(text, voice, native)
            self._cache[key] = (samples, sr)
            if len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return (time_stretch(samples, speed / native, sr) if abs(speed - native) > 1e-3 else samples), sr

    def _synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        spec = self.spec
        values = self._values(text=text, voice=voice, speed=speed)
        headers = _fill_tree(spec.get("headers") or {}, values)
        if spec.get("body_template") is not None:
            esc = xml_escape if spec.get("escape") == "xml" else (lambda v: v)
            data = _fill(spec["body_template"], values, transform=esc).encode()
            headers.setdefault("Content-Type", spec.get("content_type", "text/plain"))
        elif spec.get("body") is not None:
            data = json.dumps(_fill_tree(spec["body"], values)).encode()
            headers.setdefault("Content-Type", "application/json")
        else:
            data = None
        raw = self._request(
            self._url(spec["url"], values, spec.get("query")), spec.get("method", "POST"), headers, data
        )
        if spec.get("response", "audio") == "json":
            raw = base64.b64decode(_dig(json.loads(raw), spec["audio_path"]))
        samples, sr = decode(raw, spec.get("audio_format", "wav"), int(spec.get("sample_rate", 24000)))
        return np.clip(samples, -1.0, 1.0).astype(np.float32), sr


def resolve_spec(name: str, user: dict, presets: dict) -> dict:
    """A user's [providers.<name>] table layered over the preset it names (or shares a name with)."""
    base = copy.deepcopy(presets.get(user.get("preset", name), {}))
    for k, v in user.items():
        base[k] = {**base[k], **v} if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def load_providers(config: dict, data_dir: Path) -> tuple[dict[str, Engine], dict[str, str]]:
    """Built-in presets turn on by themselves once their API key exists; configured ones always load."""
    from selectspeak.engines.presets import PRESETS

    configured = config.get("providers") or {}
    engines: dict[str, Engine] = {}
    errors: dict[str, str] = {}
    for name in [*PRESETS, *(n for n in configured if n not in PRESETS)]:
        user = configured.get(name)
        spec = resolve_spec(name, user or {}, PRESETS)
        if not spec.get("enabled", True):
            continue
        if user is None and not keys.get(name, spec.get("api_key_env")):
            continue  # unconfigured preset with no key: stay out of the way
        try:
            engines[name] = CloudEngine(name, spec, data_dir)
        except EngineUnavailable as e:
            errors[name] = str(e)
        except Exception as e:
            log.exception("provider %s failed to load", name)
            errors[name] = f"{type(e).__name__}: {e}"
    return engines, errors
