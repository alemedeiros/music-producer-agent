# Agent Instructions (`music-producer-agent`)

Repo-specific operational contract for AI coding and automation agents working in `music-producer-agent` (currently implemented as a **macOS + Logic Pro** focused agent).

## Hard Invariants

- **Read-only `ProjectData`**: `MUST NOT` mutate raw `ProjectData` chunks (`ver=199122`). Always clone from the user's installed Logic Pro `Quickstart.logicx` (resolved via `project.py` when `template="minimal.logicx"` / `"Quickstart.logicx"`) or an explicit user `--template` via `scaffold_project` / `clone_template`. `MUST NOT` commit Apple or commercial `.logicx` bundles to git.
- **Platform truth (`Logic Pro 13.0.1`)**: `MUST NOT` assume AppleScript `.sdef`, `.dawproject`, or VST/VST3 support. Target AUv2/AUv3 (`AudioToolbox`), SMF Type 1 (`.mid`), `.aupreset`, and AX/CGEvent (`build/logic-ax`).
- **English UI locale (GUI/AX only)**: Live GUI automation (`build/logic-ax --execute`) matches English Logic Pro menu and Accessibility labels. Headless MIDI, AU discovery, and `.aupreset` commands work regardless of locale.
- **Zero third-party Python deps**: Core modules in `src/logic_pro_agent/` `MUST` use Python 3 stdlib only (`requires-python >=3.10`). Native bridges in `swift/` compile with `/usr/bin/swiftc -O -swift-version 6` (CLT only; no Xcode required).
- **Host safety**: `MUST NOT` run `sudo`, `brew`, or inline `python3 -c`. `MUST NOT` touch `~/Music/Logic/` or quit Logic Pro. Put scratch/test outputs in `$HOME/tmp/` and clean them up.
- **No blanket AU instantiation**: `build/au-inspector list` `MUST NOT` call `AudioComponentInstanceNew`. Only `inspect` and `export-preset` may instantiate the single requested AU.
- **Portable stock-AU tests**: Default fixtures and required tests `MUST` rely only on stock Apple AUs (`DLSMusicDevice`, `AUSampler`, `AUDynamicsProcessor`) and synthetic `.logicx` fixtures in temp directories so `./scripts/run-tests.sh` passes on any clean Mac (and `.github/workflows/ci.yml` runs headlessly on `macos-15`).
- **TCC gate**: Any live GUI/AX action (`logic-ax --execute`, `--inspect-ui`, `apply --execute`) `MUST` check `AXIsProcessTrusted()` first and exit `2` with JSON remediation when untrusted.
- **Dual-surface docs**: After code, CLI, template, or script changes, update both human docs (`README.md`, `QUICKSTART.md`, `docs/`) and agent docs (`AGENTS.md`, `GEMINI.md`, `skills/*/SKILL.md`).
- **No secrets or personal identifiers**: `MUST NOT` commit personal paths, device serials, WebSocket passwords, emails, or Drive/Sheet IDs. Parameterize all credentials/IDs (`OBS_WEBSOCKET_PASSWORD`, `--serial`, etc.).

## Key Entrypoints & Layout

- `./bin/music-producer-agent` (primary) and `./bin/logic-agent` (alias) -> `src/logic_pro_agent/cli.py`
  - `models.py`: `ProjectPlan` `schema_version: 1` dataclasses & validation (`PlanValidationError`)
  - `midi.py`: pure-stdlib SMF Type 1 encoder/decoder + pattern DSL (`drum_grid`, `notes`, `chords`, `arpeggio`, `cc`, `humanize`)
  - `project.py`: read-only `.logicx` inspector, `ProjectData` chunk walker, local Logic Pro `Quickstart.logicx` / `--template` cloner
  - `plugins.py`: AU discovery, VST/VST3 -> AU resolution, `.aupreset` / `.patch` / `.cst` staging
  - `organization.py`: `CATEGORY_DEFAULTS` (22 categories incl. `REFERENCE`/`REF`), `CATEGORY_ORDER`, `category_rank`, Logic 96-color palette (`0..95`), icon map, Track Stack validation, `organization_warnings`
  - `obs.py`: pure-stdlib RFC 6455 `obs-websocket` v5 client (SHA-256 auth), macOS CoreAudio `output-<sanitized>-<ch>` mapper, vertical `9:16` `basic.ini`/scene JSON generators (`.pre-agent.bak`), `scrcpy` camera builder
  - `reels.py`: pure-stdlib `ffprobe`/`ffmpeg` take analyzer (`volumedetect`, `astats`, `ebur128`, silent-floor check), optional-`numpy` FFT sync, two-pass `-14 LUFS`/`-1.0 dBTP` loudnorm, `9:16` crop & `2-up`/`3-up`/`2x2` collages
  - `tankb.py`: pure-stdlib M-VAVE TANK-B (Bass) hardware probe (serial/signature redacted), slot <-> PC `1A..9D` <-> `0..35`, RIFF/WAVE PCM24 `44.1 kHz / 24-bit / mono / 1024` IR validator & `ffmpeg` converter, 36-slot bank-map validator (rejects Tank-G tokens) & cheat-sheet renderer, backing-track QA, dry-run-default CoreMIDI bridge wrapper (zero SysEx/OTA/BLE writes)
  - `driver.py`: `doctor`, `build_ax_plan`, `compile_plan_summary`, `scaffold_project`, `apply_plan`, `run_logic_ax`
- `swift/au-inspector.swift` -> `build/au-inspector` (`list`, `inspect`, `export-preset`)
- `swift/logic-ax.swift` -> `build/logic-ax` (`--check-permissions`, `--inspect-ui`, `--dry-run --plan`, `--execute --plan`)
- `swift/midi-bridge.swift` -> `build/midi-bridge` (`list`, read-only `monitor`, dry-run-default 2-byte `pc`; CoreMIDI + Foundation only, zero SysEx/OTA/BLE writes)
- `scripts/build-swift.sh`: builds all three Swift binaries
- `scripts/logic-open.applescript`: minimal Cocoa `activate`/`open` helper (absolute POSIX paths only)
- `templates/README.md`: template policy (no Apple/commercial `.logicx` binaries redistributed in git)
- `tests/fixtures/sample_plan.json`: canonical `ProjectPlan` fixture (stock Apple AUs)
- `.github/workflows/ci.yml`: macOS headless CI workflow

## CLI Exit Codes

- `0`: success (`BrokenPipeError` also returns `0`)
- `1`: `PlanValidationError` (JSON on stderr), unresolved `plugins resolve`, failed `preset export`, invalid flags/subcommands on `build/au-inspector` or `build/logic-ax` (`conflicting_modes`, `missing_plan`, `missing_mode`, `unknown_flag`), or runtime error
- `2`: TCC Accessibility not trusted (`logic-ax --inspect-ui`, `--execute`, `apply --execute`), OR CLI `argparse` syntax/usage error
- `127`: `build/logic-ax` missing on `apply --execute` (`apply --dry-run` falls back to `fallback: "python-dry-run"` with exit `0`), or `build/midi-bridge` missing on `tankb midi-pc --execute`

## Verification Commands

```bash
./bin/music-producer-agent --help
./bin/music-producer-agent doctor --json
./scripts/run-tests.sh           # builds Swift helpers + runs unit/integration/swift suites
./scripts/run-e2e-gui-tests.sh   # TCC-gated; skips cleanly (exit 0) when untrusted
```

## Documentation Map

- Agent skills & plugin manifest: [skills/logic-pro-agent/SKILL.md](skills/logic-pro-agent/SKILL.md), [skills/daw-project-organization/SKILL.md](skills/daw-project-organization/SKILL.md), [skills/obs-studio-agent/SKILL.md](skills/obs-studio-agent/SKILL.md), [skills/reels-video-agent/SKILL.md](skills/reels-video-agent/SKILL.md), [skills/mvave-tankb-agent/SKILL.md](skills/mvave-tankb-agent/SKILL.md), [plugin.json](plugin.json)
- Architecture & contracts: [docs/architecture.md](docs/architecture.md)
- TCC & optional tools handoff: [docs/human-handoff.md](docs/human-handoff.md)
- Human overview & quickstart: [README.md](README.md), [QUICKSTART.md](QUICKSTART.md)
- Governance: [LICENSE](LICENSE), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md)
- Gemini pointer: [GEMINI.md](GEMINI.md)
