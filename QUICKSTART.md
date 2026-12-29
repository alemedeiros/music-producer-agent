# Quickstart

Run all headless workflows from a repo clone with zero TCC grants, zero third-party Python packages, and without touching `~/Music/Logic/`. Temporary outputs go to `$HOME/tmp/mpa-demo`.

Both `./bin/music-producer-agent` (primary) and `./bin/logic-agent` (backwards-compatible alias) run the same CLI.

> **Optional Antigravity plugin install**: If you also install this repo under `~/.gemini/config/plugins/music-producer-agent`, `music-producer-agent` / `logic-agent` can be invoked via `PATH` from any workspace.

## 1. Check Environment & Build

```bash
./scripts/build-swift.sh
./bin/music-producer-agent doctor --json
```

Expected: `logic_pro.version` (e.g., `"13.0.1"`), `tools.au_inspector_built: true`, `tools.logic_ax_built: true`, `audio_units.source: "au-inspector"`.

## 2. Run Headless Verification Suite

```bash
./scripts/run-tests.sh
```

Expected: builds Swift bridges and passes `56` unit + `7` integration + `16` swift + `18` tankb/midi-bridge tests (`97` headless total) using stock Apple AUs and synthetic fixtures (no paid/third-party plug-ins required).

## 3. Discover Audio Units & Export a Preset

```bash
mkdir -p "$HOME/tmp/mpa-demo"

# List installed AU instruments without instantiation
./bin/music-producer-agent plugins list --type aumu --json

# Resolve a VST3 request to a stock Apple AU (returns AU guidance in `explanation`)
./bin/music-producer-agent plugins resolve "AUDynamicsProcessor.vst3" --json

# Export a built-in Apple AU effect preset as validated XML .aupreset
./bin/music-producer-agent preset export \
  --query "AUDynamicsProcessor" \
  --type aufx \
  --out "$HOME/tmp/mpa-demo/dyn.aupreset" \
  --name "Starter" \
  --json
```

Note: `plugins resolve` exits `0` if resolved, `1` if unresolved.

## 4. Compile & Inspect SMF Type 1 MIDI

```bash
./bin/music-producer-agent midi compile tests/fixtures/sample_plan.json \
  --out "$HOME/tmp/mpa-demo/sketch.mid" --json

./bin/music-producer-agent midi inspect "$HOME/tmp/mpa-demo/sketch.mid" --json
```

## 5. Preview, Scaffold & Dry-Run a Multi-Track Project

No `.logicx` templates are redistributed in git. By default, `scaffold` and `apply` clone your installed Logic Pro's `Quickstart.logicx` template — or pass `--template <path.logicx>` to use your own clean starter project.

```bash
# Preview organization, AU resolutions, and AX steps (no disk writes)
./bin/music-producer-agent plan tests/fixtures/sample_plan.json --json

# Stage .logicx clone + .mid + organization.json + ax_plan.json
./bin/music-producer-agent scaffold tests/fixtures/sample_plan.json \
  --out-dir "$HOME/tmp/mpa-demo/project" --json

# Read-only inspection of the cloned .logicx bundle
./bin/music-producer-agent inspect "$HOME/tmp/mpa-demo/project/synthwave-sketch.logicx" --json

# Scaffold + validate ax_plan.json via build/logic-ax (defaults to --dry-run)
./bin/music-producer-agent apply tests/fixtures/sample_plan.json \
  --out-dir "$HOME/tmp/mpa-demo/project" --dry-run --json
```

## 6. (Optional) Live Logic Pro GUI Execution

Live execution requires macOS Accessibility (`kTCCServiceAccessibility`), PostEvent, and Automation permissions, plus Logic Pro set to the **English UI locale**. Follow [docs/human-handoff.md](docs/human-handoff.md), then verify:

```bash
./build/logic-ax --check-permissions
```

Only when `"accessibility_trusted": true`:

```bash
./bin/music-producer-agent apply tests/fixtures/sample_plan.json \
  --out-dir "$HOME/tmp/mpa-demo/project" --execute --json

./scripts/run-e2e-gui-tests.sh
```

Without Accessibility permission, `--execute` exits `2` with structured JSON remediation.

## 7. OBS Studio & Reels Helpers (Headless Preview)

```bash
# OBS CoreAudio channel mapping & vertical 9:16 configs (.pre-agent.bak preserved)
./bin/music-producer-agent obs map-channels --device "USB Audio Interface" --channels 1,2 --json
./bin/music-producer-agent obs generate-profile --out "$HOME/tmp/mpa-demo/obs/basic.ini" --json
./bin/music-producer-agent obs generate-scenes --name "Vertical Studio" --out "$HOME/tmp/mpa-demo/obs/scenes.json" --json
./bin/music-producer-agent obs scrcpy-cmd --orientation 90 --json

# OBS WebSocket v5 (password via env var; never hardcode)
# export OBS_WEBSOCKET_PASSWORD="<password>"
# ./bin/music-producer-agent obs scenes list --json

# Reels analysis, sync, normalize, 9:16 crop & collages (--dry-run previews ffmpeg cmds)
./bin/music-producer-agent reels crop --input in.mp4 --out "$HOME/tmp/mpa-demo/vert.mp4" --dry-run --json
./bin/music-producer-agent reels collage --layout 3-up --inputs a.mp4 b.mp4 c.mp4 --out "$HOME/tmp/mpa-demo/trio.mp4" --dry-run --json
./bin/music-producer-agent reels sync --video cam.mp4 --audio master.wav --out "$HOME/tmp/mpa-demo/synced.mp4" --offset-ms 120 --dry-run --json

# M-VAVE TANK-B (Bass) read-only probe, IR validate, bank-map validate & dry-run PC
./bin/music-producer-agent tankb doctor --json
./bin/music-producer-agent tankb midi-list --json
./bin/music-producer-agent tankb midi-pc --slot 1A --channel 1 --json
./bin/music-producer-agent tankb ir validate "/path/to/IRs" --json
./bin/music-producer-agent tankb bank-map validate "/path/to/preset_bank_map.json" --json
```

## 8. Clean Up

```bash
rm -rf "$HOME/tmp/mpa-demo"
```
