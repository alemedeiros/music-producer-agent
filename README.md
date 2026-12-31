# `music-producer-agent`

A **macOS + Logic Pro** focused music-production agent and headless-first automation toolkit (currently tested with **Logic Pro `13.0.1`**, `com.apple.logic10`).

- **Headless tooling** (`.logicx` inspection/cloning, SMF Type 1 MIDI compilation, Audio Unit discovery, XML `.aupreset` export) runs with zero GUI, zero TCC grants, zero third-party Python packages, and zero Homebrew dependencies.
- **Optional GUI/AX automation** (`build/logic-ax --execute`) requires macOS Accessibility permission and an **English Logic Pro UI locale**.

---

## Why This Exists

This is a **personal helper built for my own musical projects**.

Let me be clear about one thing: **no level of automation will ever replace the nuanced knowledge, ear, taste, and expertise of a real human** musician or producer.

This project exists mostly because **I am autistic and want to focus on the music part, without having to learn and juggle all the technical production details (at least not right now)**. Turning repetitive setup work — scaffolding projects, compiling MIDI sketches, organizing tracks/colors/stacks, and inspecting Audio Units — into simple declarative plans frees up energy for actually making music.

---

## Install (3 Steps)

### 1. Prerequisites

- **macOS** (Apple Silicon or Intel)
- **Xcode Command Line Tools**: `xcode-select --install` (full Xcode and Homebrew are not required)
- **Python `3.10+`** (stdlib only — no `pip install` needed)
- **Logic Pro** (for local template cloning and optional live GUI/AX actions)

### 2. Clone & Build

```bash
git clone https://github.com/alemedeiros/music-producer-agent.git
cd music-producer-agent
./scripts/build-swift.sh
```

### 3. Verify

```bash
./bin/music-producer-agent doctor --json
./scripts/run-tests.sh   # 56 unit + 7 integration + 16 swift + 18 tankb/midi-bridge (97 headless tests)
```

Both `./bin/music-producer-agent` (primary) and `./bin/logic-agent` (backwards-compatible alias) invoke the same CLI.

> **Templates note**: No Apple or commercial `.logicx` bundles are redistributed in this repository. By default, `music-producer-agent` clones cleanly from your own installed Logic Pro's `Quickstart.logicx` template — or any `--template <path.logicx>` you supply.

> **Accessibility (TCC) note**: All headless commands work out of the box with zero macOS permissions. Live GUI/AX actions (`--execute` / `--inspect-ui`) are opt-in and require granting Accessibility (and Automation for `osascript`) first — see [docs/human-handoff.md](docs/human-handoff.md). When untrusted, live commands exit `2` with JSON remediation instead of failing silently.

> **Optional: Install as an AI Agent / Antigravity Plugin**
>
> You can use this toolkit directly from a git clone, or optionally copy/symlink it into your Antigravity plugins directory (for example, `~/.gemini/config/plugins/music-producer-agent`) alongside [plugin.json](plugin.json) and [skills/logic-pro-agent/SKILL.md](skills/logic-pro-agent/SKILL.md).

---

## Capabilities & Architecture

Logic Pro `13.0.1` has no AppleScript `.sdef` dictionary, no `.dawproject` support, no VST/VST3 hosting, and an undocumented `ProjectData` binary format (`ver=199122`). `music-producer-agent` therefore uses a three-layer hybrid pipeline:

| Layer | Classification | Behavior | Primary Modules |
| :--- | :--- | :--- | :--- |
| **1** | `[HEADLESS-SAFE]` | Validate `ProjectPlan` (`schema_version: 1`), clone your local Logic Pro `Quickstart.logicx` (or `--template`), inspect `.logicx` read-only, build `staged/organization.json`. | `models.py`, `project.py`, `organization.py` |
| **2** | `[HEADLESS-STAGED]` | Compile SMF Type 1 `.mid`, discover/inspect AUv2/AUv3 without blanket instantiation, export XML `.aupreset`, emit `staged/ax_plan.json`. | `midi.py`, `plugins.py`, `swift/au-inspector.swift` |
| **3** | `[GUI-REQUIRED]` | TCC preflight (`--check-permissions`), dry-run validation (`--dry-run`), and TCC-gated live AX/CGEvent execution (`--execute`, English UI locale). | `driver.py`, `swift/logic-ax.swift`, `scripts/logic-open.applescript` |

See [docs/architecture.md](docs/architecture.md) for diagrams and interface contracts.

---

## CLI Reference

### `./bin/music-producer-agent` (alias: `./bin/logic-agent`)

| Command | Description |
| :--- | :--- |
| `doctor [--json]` | Inspect host OS, Python, Logic Pro, Swift bridges, templates, AU count, and TCC state. |
| `inspect <project.logicx> [--chunks] [--json]` | Read-only inspection of `.logicx` metadata and `ProjectData` chunks. |
| `plugins list [--type aumu\|aufx\|aumf\|aumi] [--query <text>] [--json]` | List installed Audio Units (never instantiates AUs). |
| `plugins resolve <query> [--type aumu\|aufx\|aumf\|aumi] [--json]` | Resolve query to an installed AU with VST/VST3 -> AU guidance. Exit `1` if unresolved. |
| `midi compile <plan.json> --out <out.mid> [--json]` | Compile a `ProjectPlan` JSON into an SMF Type 1 `.mid` file. |
| `midi inspect <file.mid> [--json]` | Summarize SMF format, PPQ, tempos, time/key signatures, markers, and tracks. |
| `preset export --query <plugin> --out <out.aupreset> [--type aumu\|aufx\|aumf\|aumi] [--preset-number <n>] [--name <label>] [--json]` | Export a validated XML `.aupreset` via `build/au-inspector`. |
| `scaffold <plan.json> --out-dir <dir> [--template <name>] [--json]` | Stage `.logicx` clone, `.mid`, `organization.json`, `presets/`, and `ax_plan.json` headlessly. |
| `plan <plan.json> [--json]` | Preview organization, plug-in resolutions, and AX steps without writing disk. |
| `apply <plan.json> --out-dir <dir> [--template <name>] [--dry-run \| --execute] [--json]` | Scaffold project and invoke `build/logic-ax` (defaults to `--dry-run`; falls back to `fallback: "python-dry-run"` with exit `0` when `build/logic-ax` is uncompiled). |
| `obs scenes list\|switch` / `obs input mute-get\|mute-set\|monitor-get` / `obs transform` / `obs record start\|stop` | Pure-stdlib RFC 6455 `obs-websocket` v5 client (SHA-256 auth via `--password` or `OBS_WEBSOCKET_PASSWORD`). |
| `obs map-channels --device <name> --channels 1,2 [--device-id <id>] [--json]` | Build exact macOS CoreAudio `output-<sanitized>-<1-based-ch>` keys with `enable_downmix: false`. |
| `obs generate-profile --out <basic.ini>` / `obs generate-scenes --name <name> --out <scenes.json>` | Generate vertical `9:16` (`1080x1920 @ 30fps`, `vt_h264_hw`, `hybrid_mov`, `48000 Hz`) profile & multi-scene JSON with `.pre-agent.bak` backups. |
| `obs scrcpy-cmd [--serial <serial>] [--orientation 90] [--json]` | Build parameterized `scrcpy` Android USB vertical camera command (`--video-source=camera --capture-orientation=90 --no-audio`). |
| `reels analyze <media> [--silence-floor-db -60.0] [--json]` | Inspect media via `ffprobe` + `ffmpeg` (`volumedetect`, `astats` L/R balance, `ebur128` LUFS & True Peak, silent-floor check). |
| `reels sync --video <mp4> --audio <wav> [--out <mp4>] [--offset-ms <ms>] [--dry-run] [--json]` | Align audio/video (optional `numpy` FFT or explicit `--offset-ms`) with head-trim alignment and two-pass `-14 LUFS` / `-1.0 dBTP` normalization. |
| `reels normalize --input <media> --out <media> [--audio <wav>] [--dry-run] [--json]` | Two-pass EBU R128 `-14 LUFS` / `-1.0 dBTP` CFR normalizer with optional audio swap. |
| `reels crop --input <mp4> --out <mp4> [--anchor center] [--dry-run] [--json]` | Center-fill (or anchored) vertical `9:16` CFR crop/scale. |
| `reels collage --layout 2-up\|3-up\|2x2 --inputs <...> --out <mp4> [--dry-run] [--json]` | Render multi-angle vertical `9:16` collages (`2-up`, `3-up`, `2x2`). |
| `tankb doctor [--json]` | Read-only USB (`0x4C4A:0xC755`), CoreAudio, CoreMIDI, `M-EFCS` / `M-Flasher` probe (serial & signature redacted; flags `M-Flasher.app` as non-Tank-B). |
| `tankb midi-list [--json]` / `tankb midi-monitor --uid <id> [--seconds N] [--json]` | Enumerate CoreMIDI devices/endpoints (with `offline` flag) and run read-only MIDI/SysEx capture via `build/midi-bridge`. |
| `tankb midi-pc --slot 1A..9D [--channel 1] [--uid <id>] [--execute] [--json]` | Dry-run-default 2-byte Program Change (`PC 0..35`). Refuses `--execute` if `--uid` is missing, offline, ambiguous, or non-matching (exit `1`). Zero SysEx/OTA/BLE writes. |
| `tankb ir validate <path-or-dir> [--json]` / `tankb ir convert <src.wav> --out <dst.wav> [--trim-db 0.0] [--json]` | Validate/convert cabinet IR `.wav` files (`44100 Hz / 24-bit PCM / mono / 1024 samples`). Refuses in-place overwrite. |
| `tankb backing-check <dir> [--json]` | Audit backing tracks via `reels.py` (`44.1 kHz`, stereo, `TP <= -1.0 dBTP`, zero clipping). |
| `tankb bank-map validate <preset_bank_map.json> [--json]` / `tankb bank-map render <json> --out <md> [--json]` | Validate 36-slot Tank-B bank maps (rejects Tank-G tokens `tremolo`/`room`/`spring`/`cloud`) and render Markdown cheat sheets. |

### `./build/au-inspector`

- `list [--type aumu|aufx|aumf|aumi]` — Enumerate Audio Units safely without instantiation.
- `inspect --type <4cc> --subtype <4cc> --manufacturer <4cc>` — Inspect factory presets & parameters of one AU.
- `export-preset --type <4cc> --subtype <4cc> --manufacturer <4cc> --out <path.aupreset> [--preset-number <n>] [--name <label>]` — Export XML `.aupreset` plist.
- `--help` / `-h` / `help`

### `./build/logic-ax`

Single mutually exclusive mode per invocation:
- `--check-permissions` — Report `accessibility_trusted`, `post_event_access`, Logic Pro state, and remediation (exit `0`).
- `--inspect-ui` — Inspect Logic Pro windows, menus, and track hints (exit `2` if TCC untrusted).
- `--dry-run --plan <ax_plan.json>` — Validate plan offline without TCC (exit `0`).
- `--execute --plan <ax_plan.json>` — Execute steps against Logic Pro in English UI locale (exit `2` if TCC untrusted). Live-verified actions: `activate`, `open_project`, `wait`, `wait_for_window`, `menu_press`, `keystroke`, `type_text`, `select_track`, `create_tracks` (`software_instrument`, `audio`, `external_midi`, `drummer`), `import_midi`, `load_patch` (`aumu`/`aufx` with `slot_index` and live `.aupreset` loading via AU header `Load…`, plus `logic_builtin` / explicit `menu_path` for built-ins like `Drum Machine Designer`), `goto_bar`, `split_at_playhead`, `rename_track`, `color_track`, `create_track_stack`, `save_project`, `close_project`.
- `--help` / `-h`

### `./build/midi-bridge`

- `list [--json]` — Enumerate CoreMIDI devices, entities, sources, and destinations (`uid`, `name`, `manufacturer`, `model`, `offline`).
- `monitor --uid <id> [--seconds N] [--json]` — Read-only incoming MIDI/SysEx listener (zero transmit calls).
- `pc [--uid <id>] --channel <1..16> --program <0..35> [--execute] [--json]` — Dry-run default; transmits strictly 2-byte Program Change `[0xC0 | (ch-1), program]` only when `--execute` and an exact online `--uid` match. Zero SysEx/OTA/BLE/firmware write paths.
- `--help` / `-h` / `help`

### Exit Codes

| Exit | Meaning |
| :--- | :--- |
| `0` | Success (or `BrokenPipeError`). |
| `1` | `PlanValidationError` (JSON on stderr), unresolved `plugins resolve`, failed `preset export`, invalid flags/subcommands on `build/au-inspector` or `build/logic-ax` (`conflicting_modes`, `missing_plan`, `missing_mode`, `unknown_flag`), or runtime error. |
| `2` | Accessibility TCC permission missing (`logic-ax --inspect-ui`, `--execute`, `apply --execute`), OR CLI `argparse` syntax/usage error. |
| `127` | `build/logic-ax` missing on `apply --execute`, or `build/midi-bridge` missing on `tankb midi-pc --execute` (run `./scripts/build-swift.sh`). |

---

## Repository Layout

```text
music-producer-agent/
├── .github/workflows/ci.yml        # macOS CI workflow (headless build & tests)
├── bin/
│   ├── music-producer-agent        # primary CLI executable
│   └── logic-agent                 # backwards-compatible CLI alias
├── build/                          # compiled Swift binaries (au-inspector, logic-ax, midi-bridge)
├── docs/
│   ├── architecture.md
│   ├── human-handoff.md
│   └── research/
│       ├── audio-units-and-midi.md
│       ├── automation-and-ax.md
│       └── logicx-bundle-format.md
├── scripts/
│   ├── build-swift.sh              # compiles swift/*.swift -> build/{au-inspector,logic-ax,midi-bridge}
│   ├── logic-open.applescript      # minimal Cocoa activate/open helper (no .sdef)
│   ├── run-tests.sh                # builds Swift bridges + runs unit/integration/swift suites
│   └── run-e2e-gui-tests.sh        # TCC-gated live Logic Pro E2E test runner
├── skills/
│   ├── logic-pro-agent/SKILL.md           # Logic Pro agent skill definition
│   ├── daw-project-organization/SKILL.md  # DAW-portable track order, stacks & template skill
│   ├── obs-studio-agent/SKILL.md          # OBS Studio vertical 9:16 & WebSocket v5 skill
│   ├── reels-video-agent/SKILL.md         # Reels ffmpeg analysis/sync/collage skill
│   └── mvave-tankb-agent/SKILL.md         # M-VAVE TANK-B (Bass) IR/bank-map/MIDI skill
├── src/logic_pro_agent/            # pure-stdlib Python package
├── swift/                          # native AudioToolbox and AX/CGEvent helpers
├── templates/README.md             # template policy (no .logicx binaries redistributed)
├── tests/                          # synthetic fixtures, unit, integration, swift, e2e_gui
├── AGENTS.md                       # repository rules for AI agents
├── CONTRIBUTING.md
├── GEMINI.md                       # Gemini/Antigravity agent pointer
├── LICENSE                         # MIT License
├── QUICKSTART.md                   # copy-paste walkthrough
├── README.md
├── SECURITY.md
├── plugin.json                     # Antigravity plugin manifest
└── pyproject.toml
```

---

## Safety Constraints

- `ProjectData` is strictly read-only; never patch raw `.logicx` binary chunks.
- Never write demo/test output into `~/Music/Logic/` or quit Logic Pro; stage artifacts under `$HOME/tmp/` (or an explicit scratch directory).
- Live GUI automation is opt-in, assumes English Logic Pro UI labels, and is gated on `AXIsProcessTrusted()` (exit `2` with remediation when absent).

## Docs & Governance

- [QUICKSTART.md](QUICKSTART.md)
- [skills/logic-pro-agent/SKILL.md](skills/logic-pro-agent/SKILL.md)
- [skills/daw-project-organization/SKILL.md](skills/daw-project-organization/SKILL.md)
- [skills/obs-studio-agent/SKILL.md](skills/obs-studio-agent/SKILL.md)
- [skills/reels-video-agent/SKILL.md](skills/reels-video-agent/SKILL.md)
- [skills/mvave-tankb-agent/SKILL.md](skills/mvave-tankb-agent/SKILL.md)
- [docs/architecture.md](docs/architecture.md)
- [docs/human-handoff.md](docs/human-handoff.md)
- [AGENTS.md](AGENTS.md) · [GEMINI.md](GEMINI.md)
- [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [LICENSE](LICENSE) (MIT)
- Research: [logicx-bundle-format.md](docs/research/logicx-bundle-format.md), [audio-units-and-midi.md](docs/research/audio-units-and-midi.md), [automation-and-ax.md](docs/research/automation-and-ax.md)
