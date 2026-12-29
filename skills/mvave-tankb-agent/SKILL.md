---
name: mvave-tankb-agent
description: Headless automation skill for M-VAVE TANK-B (Bass) inside music-producer-agent. Validates and converts 44.1 kHz / 24-bit / mono / 1024-sample cabinet IR .wav files, audits backing tracks via reels.py, validates 36-slot preset_bank_map.json and renders Markdown cheat sheets, probes USB/CoreAudio/CoreMIDI with redacted serials, passively monitors CoreMIDI/SysEx, and sends strictly gated 2-byte Program Change (PC 0..35, slots 1A..9D) over USB-MIDI.
---

# M-VAVE TANK-B (Bass) Agent Skill

Automate M-VAVE TANK-B (Bass) preparation, validation, discovery, and gated Program Change switching via `./bin/music-producer-agent tankb ...` (backed by pure Python 3 stdlib `src/logic_pro_agent/tankb.py` and Swift 6 `build/midi-bridge`).

## Hard Safety Gates

- **Zero firmware flashing**: `MUST NOT` invoke `M-UPGRADE`, `M-EFCS` `upgrade_core`, or `M-Flasher.app` on Tank-B. `/Applications/M-Flasher.app` is strictly for **FM-1 / SMK-37 Pro / Elite only**.
- **Zero blind SysEx / OTA / BLE writes**: `build/midi-bridge` contains zero SysEx transmit, zero CoreBluetooth/BLE, and zero IOKit/OTA (`ae00`–`ae02`) write paths.
- **PID collision guard**: `0x4C4A:0xC755` (`Jieli Technology` / `USB Composite Device`) is shared across multiple M-VAVE pedals. `midi-pc` defaults to `--dry-run` and `MUST` refuse `--execute` when `--uid` is missing, offline, ambiguous, or non-matching (exit `1`).
- **Offline stale-endpoint filter**: macOS CoreMIDI may cache stale offline `Jieli Technology` entries (`offline: true`). Always filter `offline == false`.
- **Serial redaction**: `tankb doctor` redacts raw USB serial numbers and strips raw `UsbDeviceSignature` blobs. `MUST NOT` commit real serial numbers, personal paths, or emails.
- **No `sudo` / `brew` / inline `python3 -c`**: Core Python is stdlib-only (`requires-python >=3.10`); Swift bridge compiles with `/usr/bin/swiftc -O -swift-version 6`.

## Tank-B vs. Tank-G Anti-Contamination Checklist

- **Amp/Cab generations**: Tank-B ships two official bank tables — **Gen A** (`TANK-B_en.pdf`, AM4 / `V100` line: `1AgDb750_BS`..`9Mar50_BS`, `1Agula410`..`8OgOBC212`) and **Gen B** (`TANK-B-Z.pdf` p. 6: `Alembic F-1X 686`..`Sansamp RBI`, `Jensen 10 4050`..`Fender Bassman`). Confirm your unit's generation inside `M-EFCS` before matching slot names.
- **COMP module**: `ATTACK` and `SUSTAIN` (Tank-G lacks these).
- **MOD module (`MOD FX2` zones)**: `OFF`, `Chorus`, `Phaser`, `Pitch` — **never** `Tremolo`.
- **SPACE module (`SPACE MIX` zones)**: `OFF`, `Delay`, `Reverb`, `Delay+Reverb` — **never** `Room`, `Spring`, or `Cloud`.
- **No looper / no `GND/LIFT` / no `Aux In`**: Do not assume Tank-G or Tank PRO hardware controls exist.
- **Post-IR BT/USB summing**: Bluetooth and USB playback enter post-IR and bypass `MASTER`. Keep `USB Loopback = OFF` inside `M-EFCS` when Logic Pro / OBS / an audio interface owns routing.
- **Preset backup format**: `M-EFCS` uses `"Share current preset"` / `"Share all presets"` (`.tkb` extension), not Tank-G `.tkg` (incompatible 21-byte layout).
- **IR specification**: Uncompressed RIFF/WAVE integer PCM, `44100 Hz`, `24-bit` (`pcm_s24le`), `1 ch` mono, `1024` samples.

## Tier 1 / 2 / 3 Routing

| Tier | Workflow | Command / Owner |
| :--- | :--- | :--- |
| **Tier 1 — Headless** | Probe USB/CoreAudio/CoreMIDI/apps (serial redacted) | `tankb doctor --json`, `tankb midi-list --json` |
| **Tier 1 — Headless** | IR `.wav` validation & `ffmpeg` conversion | `tankb ir validate`, `tankb ir convert` |
| **Tier 1 — Headless** | Backing-track QA (`44.1 kHz`, stereo, `TP <= -1.0 dBTP`) | `tankb backing-check` |
| **Tier 1 — Headless** | 36-slot bank map validation & cheat-sheet render | `tankb bank-map validate`, `tankb bank-map render` |
| **Tier 1 — Gated** | 2-byte Program Change (`PC 0..35`, `1A..9D`) | `tankb midi-pc --slot 1A [--uid <id> --execute]` |
| **Tier 2 — Passive** | Read-only MIDI/SysEx capture while human uses `M-EFCS` | `tankb midi-monitor --uid <id> --seconds 15 --json` |
| **Tier 3 — Human** | IR upload into CAB `1–8`, `Loopback` toggle, footswitches, BT pairing (`B+C`), firmware updates | Manual only (hard-blocked in agent CLI) |

## Path Resolution & CLI Examples

```bash
MPA_ROOT="${MUSIC_PRODUCER_AGENT_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
MPA_CLI="${MPA_CLI:-$(command -v music-producer-agent || command -v logic-agent || echo "${MPA_ROOT}/bin/music-producer-agent")}"

# Read-only discovery (CI-portable even with no Tank-B attached)
"$MPA_CLI" tankb doctor --json
"$MPA_CLI" tankb midi-list --json

# Dry-run Program Change (default; transmits zero bytes)
"$MPA_CLI" tankb midi-pc --slot 1A --channel 1 --json

# Live 2-byte Program Change (requires exact online UID + --execute)
"$MPA_CLI" tankb midi-pc --slot 1A --channel 1 --uid "<online-uid>" --execute --json

# Read-only passive MIDI/SysEx capture
"$MPA_CLI" tankb midi-monitor --uid "<online-source-uid>" --seconds 15 --json

# IR validation & conversion (never overwrites source)
"$MPA_CLI" tankb ir validate "/path/to/IRs" --json
"$MPA_CLI" tankb ir convert "/path/to/src.wav" --out "$HOME/tmp/out_ir.wav" --json

# Backing-track QA
"$MPA_CLI" tankb backing-check "/path/to/Backing-Tracks" --json

# Bank map validation & cheat-sheet rendering
"$MPA_CLI" tankb bank-map validate "/path/to/preset_bank_map.json" --json
"$MPA_CLI" tankb bank-map render "/path/to/preset_bank_map.json" --out "$HOME/tmp/TankB_Bank_CheatSheet.md" --json
```

## References

- [docs/architecture.md](../../docs/architecture.md)
- [skills/logic-pro-agent/SKILL.md](../logic-pro-agent/SKILL.md)
- [skills/obs-studio-agent/SKILL.md](../obs-studio-agent/SKILL.md)
- [skills/reels-video-agent/SKILL.md](../reels-video-agent/SKILL.md)
