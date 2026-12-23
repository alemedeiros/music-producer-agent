---
name: reels-video-agent
description: Vertical 9:16 Reels video production skill for music-producer-agent. Analyzes takes via ffprobe/ffmpeg (volumedetect, astats L/R balance, ebur128 LUFS & True Peak, silent-floor check), syncs studio master audio to camera video (optional numpy FFT), normalizes to -14 LUFS / -1.0 dBTP CFR, and builds 9:16 crop and collage (2-up/3-up/2x2) renders.
---

# Reels Video Agent Skill

Produce vertical `9:16` (`1080x1920 @ 30fps` CFR, `48 kHz` stereo AAC) performance Reels using `./bin/music-producer-agent reels ...` (backed by pure-stdlib `src/logic_pro_agent/reels.py` + `ffmpeg`/`ffprobe`).

## Hard Safety Rules

- `MUST NOT` run `sudo` or `brew`; when `ffmpeg`/`ffprobe` is missing, report the error from `MissingBinaryError` and stop.
- `MUST NOT` hardcode personal paths or device IDs. Stage scratch renders under `$HOME/tmp/` and clean them up.
- `numpy` is strictly optional and imported lazily only for FFT cross-correlation sync. Without `numpy`, pass `--offset-ms` explicitly to bypass FFT.
- Sign convention for sync: positive `estimated_offset_ms` means camera scratch audio lags behind master audio. Align via head-trim only (never pad leading silence onto master audio).

## Path Resolution

```bash
MPA_ROOT="${MUSIC_PRODUCER_AGENT_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
MPA_CLI="${MPA_CLI:-$(command -v music-producer-agent || command -v logic-agent || echo "${MPA_ROOT}/bin/music-producer-agent")}"
```

## 1. Take Analysis

Runs `ffprobe` (codec, resolution, `r_frame_rate` vs `avg_frame_rate` CFR check, duration) plus `ffmpeg` filters (`volumedetect`, `astats` L/R stereo balance, `ebur128` Integrated LUFS & True Peak, silent-floor check):

```bash
"$MPA_CLI" reels analyze "$HOME/tmp/take.mp4" --silence-floor-db -60.0 --json
```

Inspect `warnings` for silent audio (`max_volume_db <= silence_floor_db`) or stereo L/R imbalance (`|lr_balance_db| > 3.0`).

## 2. Audio-to-Video Sync & `-14 LUFS` / `-1.0 dBTP` Normalization

With optional `numpy` installed (automatic FFT 300–4000 Hz cross-correlation):

```bash
"$MPA_CLI" reels sync --video "$HOME/tmp/phone.mp4" --audio "$HOME/tmp/master.wav" \
  --out "$HOME/tmp/synced.mp4" --target-lufs -14.0 --true-peak -1.0 --fps 30 --json
```

Without `numpy` (or to preview commands offline):

```bash
"$MPA_CLI" reels sync --video "$HOME/tmp/phone.mp4" --audio "$HOME/tmp/master.wav" \
  --out "$HOME/tmp/synced.mp4" --offset-ms 125.0 --dry-run --json
```

Standalone two-pass EBU R128 normalize (optional audio swap):

```bash
"$MPA_CLI" reels normalize --input "$HOME/tmp/take.mp4" --out "$HOME/tmp/norm.mp4" \
  --target-lufs -14.0 --true-peak -1.0 --fps 30 --json
```

## 3. Vertical `9:16` Crop & Multi-Angle Collages

Center-fill crops avoid distortion (`setsar=1`, `yuv420p`, CFR, `+faststart`). Supported collage layouts:
- `2-up`: 2 inputs stacked vertically (`1080x960` each)
- `3-up`: 3 inputs (top `1080x960`, bottom `540x960` × 2)
- `2x2`: 4 inputs (`540x960` each)

```bash
"$MPA_CLI" reels crop --input "$HOME/tmp/landscape.mp4" --out "$HOME/tmp/vertical.mp4" --anchor center --json
"$MPA_CLI" reels collage --layout 2-up --inputs "$HOME/tmp/cam1.mp4" "$HOME/tmp/cam2.mp4" --out "$HOME/tmp/duo.mp4" --json
"$MPA_CLI" reels collage --layout 3-up --inputs "$HOME/tmp/a.mp4" "$HOME/tmp/b.mp4" "$HOME/tmp/c.mp4" --out "$HOME/tmp/trio.mp4" --json
"$MPA_CLI" reels collage --layout 2x2 --inputs "$HOME/tmp/a.mp4" "$HOME/tmp/b.mp4" "$HOME/tmp/c.mp4" "$HOME/tmp/d.mp4" --out "$HOME/tmp/quad.mp4" --json
```

Add `--dry-run` to preview the exact `ffmpeg` command array without invoking `ffmpeg`.

## References

- [docs/architecture.md](../../docs/architecture.md)
- [skills/logic-pro-agent/SKILL.md](../logic-pro-agent/SKILL.md)
- [skills/obs-studio-agent/SKILL.md](../obs-studio-agent/SKILL.md)
