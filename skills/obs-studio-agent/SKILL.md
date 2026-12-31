---
name: obs-studio-agent
description: Pure-stdlib OBS Studio automation skill for music-producer-agent. Controls obs-websocket v5 over RFC 6455 (SHA-256 auth), maps macOS CoreAudio multi-channel keys, generates vertical 9:16 (1080x1920 @ 30fps, vt_h264_hw, hybrid_mov) basic.ini and multi-scene JSON with .pre-agent.bak backups, and builds scrcpy Android USB vertical camera commands.
---

# OBS Studio Agent Skill

Automate OBS Studio vertical `9:16` recording setups using `./bin/music-producer-agent obs ...` (backed by pure Python 3 stdlib `src/logic_pro_agent/obs.py`).

## Hard Safety Rules

- `MUST NOT` hardcode WebSocket passwords, device serials, or personal paths in code, plans, or logs. Pass `--password` or set `OBS_WEBSOCKET_PASSWORD` in the environment; pass `--serial` explicitly when targeting a specific Android device.
- `MUST` preserve existing OBS configs via `.pre-agent.bak` (handled automatically by `write_with_backup` in `generate-profile` and `generate-scenes`).
- `MUST NOT` run `sudo` or `brew`; if `scrcpy` is absent, report the command and ask the user to install it.

## Path Resolution

```bash
MPA_ROOT="${MUSIC_PRODUCER_AGENT_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
MPA_CLI="${MPA_CLI:-$(command -v music-producer-agent || command -v logic-agent || echo "${MPA_ROOT}/bin/music-producer-agent")}"
```

## 1. CoreAudio Multi-Channel Mapping

OBS macOS sanitizes CoreAudio device names with this exact rule:
1. Take the last 64 characters of the device name.
2. Keep alphanumeric characters (`str.isalnum`).
3. Replace `-`, `_`, `:`, and ` ` (space) with `_`.
4. Drop all other characters (punctuation such as commas/parens, etc.).
5. Emit keys `output-<sanitized>-<1-based-ch>` with `enable_downmix: false`.

```bash
"$MPA_CLI" obs map-channels --device "USB Audio Interface" --channels 1,2 --json
```

## 2. Vertical 9:16 Profile & Multi-Scene Generation

Defaults: `1080x1920 @ 30fps`, `vt_h264_hw`, `hybrid_mov`, `48000 Hz` `Stereo`. Existing target files are copied once to `<filename>.pre-agent.bak` before atomic overwrite.

```bash
"$MPA_CLI" obs generate-profile --out "$HOME/tmp/obs/basic.ini" --rec-path "$HOME/tmp/obs/recordings" --json
"$MPA_CLI" obs generate-scenes --name "Vertical Studio" --out "$HOME/tmp/obs/scenes.json" \
  --camera-source "Camera" --audio-source "Audio Interface" --audio-channels 1,2 --json
```

## 3. Android USB Vertical Camera (`scrcpy`)

Builds a parameterized command with `--video-source=camera --capture-orientation=90 --no-audio`:

```bash
"$MPA_CLI" obs scrcpy-cmd --facing back --size 1920x1080 --fps 30 --orientation 90 --json
# Optional specific device serial:
"$MPA_CLI" obs scrcpy-cmd --serial "<device-serial>" --json
```

Check `scrcpy_installed` in the JSON output before executing.

## 4. `obs-websocket` v5 Control (RFC 6455, pure stdlib)

Export the password instead of passing secrets on the command line:

```bash
export OBS_WEBSOCKET_PASSWORD="<your-ws-password>"
"$MPA_CLI" obs scenes list --host 127.0.0.1 --port 4455 --json
"$MPA_CLI" obs scenes switch --name "Full Camera" --json
"$MPA_CLI" obs input mute-get --name "Audio Interface" --json
"$MPA_CLI" obs input mute-set --name "Audio Interface" --muted false --json
"$MPA_CLI" obs input monitor-get --name "Audio Interface" --json
"$MPA_CLI" obs transform --scene "Full Camera" --item-id 1 --transform-json '{"positionX": 0, "positionY": 0, "scaleX": 1.0, "scaleY": 1.0}' --json
"$MPA_CLI" obs record start --json
"$MPA_CLI" obs record stop --json
```

## References

- [docs/architecture.md](../../docs/architecture.md)
- [skills/logic-pro-agent/SKILL.md](../logic-pro-agent/SKILL.md)
- [skills/reels-video-agent/SKILL.md](../reels-video-agent/SKILL.md)
