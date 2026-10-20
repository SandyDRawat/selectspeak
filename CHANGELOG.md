# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-10-20

### Added
- Read the selected text in any app with a global hotkey, or automatically on select.
- Kokoro engine with 28 English voices, other languages by config, and custom blended voices.
- Optional Piper engine: download voices by name or drop in voice files.
- System voices engine: `say` on macOS, SAPI on Windows, espeak-ng on Linux.
- Speeds from 0.75x to 4x, with pitch-preserving time stretch past each engine's own limit.
- Control panel window and tray icon.
- CLI: `run`, `serve`, `panel`, `speak`, `read`, `stop`, `voices`, `set`, `download`, `config`, `autostart`, `doctor`.
- Engine plugins through the `selectspeak.engines` entry-point group.
- Start at login on macOS, Windows and Linux.

[Unreleased]: https://github.com/SandyDRawat/selectspeak/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/SandyDRawat/selectspeak/releases/tag/v0.1.0
