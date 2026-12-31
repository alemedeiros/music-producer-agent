# `GEMINI.md` (`music-producer-agent`)

Follow [AGENTS.md](AGENTS.md) as the authoritative agent contract for `music-producer-agent` (macOS + Logic Pro focused agent).

## Quick Routing

- **Execute Logic Pro tasks** (project creation, MIDI, AU/VST resolution & presets, track organization/stacks): read and follow [skills/logic-pro-agent/SKILL.md](skills/logic-pro-agent/SKILL.md).
- **Organize or audit DAW project templates** (track order, `[XX]` prefixes, colors, Track Stacks/folders, hybrid hardware+plugin pairings, tracking vs mixing): read and follow [skills/daw-project-organization/SKILL.md](skills/daw-project-organization/SKILL.md).
- **Execute OBS Studio tasks** (`obs-websocket` v5, CoreAudio channel keys, vertical `9:16` profile/scene JSON, `scrcpy`): read and follow [skills/obs-studio-agent/SKILL.md](skills/obs-studio-agent/SKILL.md).
- **Execute Reels video tasks** (`ffprobe`/`ffmpeg` analysis, optional-`numpy` FFT sync, `-14 LUFS`/`-1.0 dBTP` normalize, `9:16` crop/collage): read and follow [skills/reels-video-agent/SKILL.md](skills/reels-video-agent/SKILL.md).
- **Execute M-VAVE TANK-B (Bass) tasks** (serial-redacted USB/CoreAudio/CoreMIDI probe, PCM24 `44.1 kHz / 1024` IR validate/convert, backing-track QA, 36-slot bank map validate/render, gated 2-byte `PC 0..35`): read and follow [skills/mvave-tankb-agent/SKILL.md](skills/mvave-tankb-agent/SKILL.md).
- **Architecture & interface contracts**: [docs/architecture.md](docs/architecture.md).
- **TCC permissions / optional packages**: [docs/human-handoff.md](docs/human-handoff.md) (never run `sudo`/`brew`; emit 5-field handoff if needed).
- **Human docs & governance**: [README.md](README.md), [QUICKSTART.md](QUICKSTART.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [LICENSE](LICENSE).

## Critical Constraints

- Logic Pro `13.0.1` has zero `.sdef`, zero `.dawproject`, zero VST/VST3 support, and undocumented `ProjectData` (`ver=199122`). Never mutate raw `ProjectData` and never commit `.logicx` templates to git; clone the user's installed Logic Pro `Quickstart.logicx` or an explicit `--template`.
- Live GUI/AX actions (`build/logic-ax --execute`) require macOS Accessibility permission and an English Logic Pro UI locale; headless commands work without either.
- Use pure Python 3 stdlib (`requires-python >=3.10`) and `/usr/bin/swiftc -O -swift-version 6` bridges (`build/au-inspector`, `build/logic-ax`, `build/midi-bridge`).
- Use `./bin/music-producer-agent` (primary) or `./bin/logic-agent` (backwards-compatible alias).
- Never touch `~/Music/Logic/`, never quit Logic Pro, never run inline `python3 -c`; stage scratch outputs under `$HOME/tmp/` and clean them up.
- Respect exit codes: `0` ok, `1` validation/unresolved/export/runtime error (or invalid flags on Swift helpers), `2` TCC untrusted (halt & report remediation) or CLI `argparse` syntax error, `127` missing `build/logic-ax`.

## Standard Verification

```bash
./bin/music-producer-agent doctor --json
./scripts/run-tests.sh
```
