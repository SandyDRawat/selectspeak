# Third-party software and models

selectspeak's own code is MIT licensed. It does not bundle any model files; `selectspeak download` fetches them from their publishers. Their licenses apply when you download and use them.

| Component | Used for | License |
|---|---|---|
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) model and voices | Default voices | Apache-2.0 |
| [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) | Runs Kokoro | MIT |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng) (bundled by kokoro-onnx and piper-tts; optional system engine on Linux) | Phonemes, Linux system voices | GPL-3.0-or-later |
| [piper-tts](https://github.com/OHF-Voice/piper1-gpl) (optional `piper` extra) | Piper engine | GPL-3.0-or-later |
| [Piper voices](https://huggingface.co/rhasspy/piper-voices) | Piper voices | Varies per voice; see each voice's model card |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | Model inference | MIT |
| [sounddevice](https://github.com/spatialaudio/python-sounddevice) / PortAudio | Audio output | MIT |
| [pynput](https://github.com/moses-palmer/pynput) | Global hotkeys, mouse | LGPL-3.0 |
| [pystray](https://github.com/moses-palmer/pystray) | Tray icon | LGPL-3.0 |
| [pywebview](https://github.com/r0x0r/pywebview) | Panel window | BSD-3-Clause |
| [pyperclip](https://github.com/asweigart/pyperclip) | Clipboard | BSD-3-Clause |
| [keyring](https://github.com/jaraco/keyring) | Storing API keys in the OS keychain | MIT |
| [platformdirs](https://github.com/tox-dev/platformdirs) | Config and data folders | MIT |
| [NumPy](https://numpy.org) | Audio arrays | BSD-3-Clause |
| [Pillow](https://python-pillow.org) | Tray icon image | MIT-CMU |

Cloud providers are third-party services with their own terms and pricing; selectspeak only sends them requests with your key.

If you redistribute selectspeak together with the optional GPL components, for example in a bundled installer, the combined distribution must meet the GPL's terms.
