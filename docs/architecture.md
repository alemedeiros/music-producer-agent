# `music-producer-agent` Architecture

`music-producer-agent` is a **macOS + Logic Pro** focused agent using a three-layer hybrid architecture grounded in empirical read-only inspection of Logic Pro `13.0.1` (`Darwin arm64`). See the supporting research reports:
- [logicx-bundle-format.md](research/logicx-bundle-format.md)
- [audio-units-and-midi.md](research/audio-units-and-midi.md)
- [automation-and-ax.md](research/automation-and-ax.md)

## 1. Design Principles

1. **Zero raw `ProjectData` mutation**: Logic Pro `13.0.1` `ProjectData` (`ver=199122`, new `ktSU` chunk, `MetaData Version=4`) has no spec, no TOC, and drifts across versions. `project.py` `MUST` inspect `ProjectData` strictly read-only.
2. **Zero redistributed `.logicx` binaries**: No Apple or commercial `.logicx` bundles are committed in git. Default template cloning resolves the user's local Logic Pro `Quickstart.logicx` (or an explicit `--template <path.logicx>`), with a clear actionable error when Logic Pro is absent.
3. **Zero `.sdef` / `.dawproject` / VST assumptions**: Logic Pro `13.0.1` exposes no AppleScript object model, no `.dawproject` support, and no VST/VST3 support. Use AUv2/AUv3 (`AudioToolbox`), SMF Type 1 (`.mid`), `.aupreset`, `.patch`/`.cst`, and minimal AX/CGEvent automation.
4. **Headless-first staging + gated live execution**: Produce deterministic offline artifacts before touching Logic Pro GUI. Execution against the live GUI `MUST` gate on `AXIsProcessTrusted()`, assumes the **English Logic Pro UI locale**, and returns structured remediation (exit code `2`) when TCC is absent.
5. **Zero third-party Python dependencies**: Core Python modules use pure Python 3 stdlib only (`requires-python >=3.10`). Native macOS capabilities compile cleanly with `/usr/bin/swiftc -O -swift-version 6` (Command Line Tools only).

## 2. Three-Layer Hybrid Pipeline

```mermaid
flowchart LR
    Plan["ProjectPlan JSON (schema_version: 1)"] --> Layer1["Layer 1: HEADLESS-SAFE"]
    Plan --> Layer2["Layer 2: HEADLESS-STAGED"]
    Layer1 --> Bundle["Cloned .logicx (local Quickstart.logicx or --template)"]
    Layer1 --> Org["staged/organization.json"]
    Layer2 --> Mid["staged/<project>.mid (SMF Type 1)"]
    Layer2 --> Presets["staged/presets/*.aupreset (au-inspector)"]
    Layer2 --> AXPlan["staged/ax_plan.json"]
    Bundle --> Layer3["Layer 3: GUI-REQUIRED (build/logic-ax)"]
    Mid --> Layer3
    Presets --> Layer3
    Org --> Layer3
    AXPlan --> Layer3
    Layer3 --> Logic["Logic Pro 13.0.1 (TCC-gated, English UI)"]
```

| Layer | Classification | Responsibilities | Key Modules |
| :--- | :--- | :--- | :--- |
| **Layer 1** | `[HEADLESS-SAFE]` | Validate `ProjectPlan`, clone local Logic Pro `Quickstart.logicx` (or `--template`), update `ProjectInformation.plist` (`VariantNames["0"]`), read plists & walk `ProjectData` chunks read-only, compute naming/96-color/icon/Track Stack plans. | `models.py`, `project.py`, `organization.py` |
| **Layer 2** | `[HEADLESS-STAGED]` | Compile SMF Type 1 `.mid` (tempo `FF 51`, time sig `FF 58`, markers `FF 06`, track names `FF 03`, drums/notes/chords/CC), enumerate/inspect AUs without instantiation (`list`), export validated XML `.aupreset` plists (`inspect`/`export-preset`), emit deterministic `ax_plan.json`. | `midi.py`, `plugins.py`, `swift/au-inspector.swift` |
| **Layer 3** | `[GUI-REQUIRED]` | TCC preflight (`--check-permissions`), dry-run validation (`--dry-run`), and TCC-gated live execution (`--execute`) via `AXUIElement` menu invocation + `CGEvent` + minimal Cocoa `open`/`activate`. | `driver.py`, `swift/logic-ax.swift`, `scripts/logic-open.applescript` |

## 3. Repository Layout

```text
music-producer-agent/
├── .github/workflows/ci.yml          # macOS CI workflow (headless build & tests)
├── .gitignore
├── AGENTS.md
├── CONTRIBUTING.md
├── GEMINI.md
├── LICENSE                           # MIT License
├── QUICKSTART.md
├── README.md
├── SECURITY.md
├── plugin.json                       # optional Antigravity plugin manifest
├── pyproject.toml
├── bin/
│   ├── music-producer-agent          # primary CLI entrypoint (PYTHONPATH=src)
│   └── logic-agent                   # backwards-compatible CLI alias
├── skills/
│   ├── logic-pro-agent/
│   │   └── SKILL.md                  # Logic Pro workflow & safety contract
│   ├── daw-project-organization/
│   │   ├── SKILL.md                  # DAW-portable track order, stacks & template hygiene
│   │   └── references/               # logic-pro-mapping.md, hybrid-rig-patterns.md
│   ├── obs-studio-agent/
│   │   └── SKILL.md                  # OBS Studio vertical 9:16 & WebSocket v5 contract
│   ├── reels-video-agent/
│   │   └── SKILL.md                  # Reels ffmpeg analysis/sync/collage contract
│   └── mvave-tankb-agent/
│       └── SKILL.md                  # M-VAVE TANK-B (Bass) IR/bank-map/MIDI contract
├── src/logic_pro_agent/
│   ├── __init__.py                   # package version (0.2.0)
│   ├── models.py                     # ProjectPlan schema_version 1 dataclasses & validation
│   ├── midi.py                       # pure-stdlib SMF Type 1 encoder/decoder + pattern DSL
│   ├── project.py                    # .logicx inspector, read-only ProjectData walker, cloner
│   ├── plugins.py                    # AU resolver, VST->AU guidance, .aupreset/.patch staging
│   ├── organization.py               # naming, CATEGORY_ORDER, 96-color map, icons, stacks, warnings
│   ├── obs.py                        # RFC 6455 obs-websocket v5, CoreAudio mapper, 9:16 profiles, scrcpy
│   ├── reels.py                      # ffprobe/ffmpeg take analyzer, optional numpy FFT sync, loudnorm, collages
│   ├── tankb.py                      # M-VAVE TANK-B probe, IR PCM24 validate/convert, bank-map, MIDI PC wrapper
│   ├── driver.py                     # hybrid orchestrator (staging + logic-ax invocation)
│   └── cli.py                        # CLI dispatch
├── swift/
│   ├── au-inspector.swift            # AudioToolbox enumeration, inspect, .aupreset export
│   ├── logic-ax.swift                # AXUIElement + CGEvent automation & TCC preflight
│   └── midi-bridge.swift             # CoreMIDI list, read-only monitor, gated 2-byte PC sender
├── scripts/
│   ├── build-swift.sh                # compiles swift/*.swift -> build/{au-inspector,logic-ax,midi-bridge}
│   ├── logic-open.applescript        # minimal Cocoa activate/open helper
│   ├── run-tests.sh                  # headless unit + integration + swift test runner
│   └── run-e2e-gui-tests.sh          # TCC-gated live Logic Pro E2E runner
├── templates/
│   └── README.md                     # template policy (no .logicx binaries in git)
├── tests/
│   ├── fixtures/
│   │   ├── sample_plan.json          # canonical plan (stock Apple AUs)
│   │   └── sample_drums_bass.mid
│   ├── unit/                         # synthetic .logicx fixtures built in temp dirs
│   ├── integration/
│   ├── swift/
│   └── e2e_gui/
└── docs/
    ├── research/
    │   ├── logicx-bundle-format.md
    │   ├── audio-units-and-midi.md
    │   └── automation-and-ax.md
    ├── architecture.md
    └── human-handoff.md
```

## 4. Interface Contracts

### 4.1 `ProjectPlan` JSON Schema (`schema_version: 1`)

Top-level keys: `schema_version` (`1`), `project_name`, `bpm`, `time_signature` (`[num, den]`), `key`, `mode`, `sample_rate`, `ppq` (`480`, range `24..3840`), `template` (default `"minimal.logicx"`, which resolves to the local Logic Pro `Quickstart.logicx` bundle when no repo template file is present), `markers` (`[{"bar", "name", "beat"?}]`), `stacks` (`[{"name", "kind": "summing"|"folder", "color", "category", "track_ids"}]`), `tracks` (`[{"id", "name", "category", "kind", "midi_channel", "color", "icon", "volume_db"?, "pan"?, "muted"?, "solo"?, "program"?, "plugin": {"query", "type", "preset_name", "aupreset_path", "preset_number"?, "inserts"?}, "pattern": {"bars", "drum_grid"|"notes"|"chords"|"arpeggio"|"cc", ...}}]`).

Canonical fixture: [sample_plan.json](../tests/fixtures/sample_plan.json).

### 4.2 `build/au-inspector` Contract

- `au-inspector list [--type aumu|aufx|aumf|aumi]` -> JSON `{ "count": N, "units": [{ "type", "subtype", "manufacturer", "type_code", "subtype_code", "manufacturer_code", "name", "manufacturer_name", "plugin_name", "version", "is_v3", "sandbox_safe" }] }`. **Safety**: `MUST NOT` instantiate any AU.
- `au-inspector inspect --type <4cc> --subtype <4cc> --manufacturer <4cc>` -> JSON `{ "unit": {...}, "factory_presets": [...], "parameters": [...], "error": null }`. Instantiates only the requested AU.
- `au-inspector export-preset --type <4cc> --subtype <4cc> --manufacturer <4cc> --out <path.aupreset> [--preset-number <n>] [--name <label>]` -> writes valid XML `.aupreset` plist, emits `{ "ok": true, "out": "...", "bytes": N }`.

### 4.3 `build/logic-ax` Contract

- `logic-ax --check-permissions` -> exits `0`, emits `{ "accessibility_trusted", "post_event_access", "logic_running", "logic_pid", "logic_bundle_id", "logic_version", "remediation" }`.
- `logic-ax --inspect-ui` -> exits `2` with `{"error": "accessibility_not_trusted", ...}` if untrusted; emits AX window/menu/track summary JSON if trusted.
- `logic-ax --dry-run --plan <ax_plan.json>` -> validates plan and emits `{ "dry_run": true, "steps": [...], "step_count": N }`, exits `0` without TCC. Note: `apply --dry-run` returns `fallback: "python-dry-run"` (exit `0`) when `build/logic-ax` is not compiled; invalid CLI usage emits exit `1` with `error` in `{"conflicting_modes", "missing_plan", "missing_mode", "unknown_flag"}`.
- `logic-ax --execute --plan <ax_plan.json>` -> checks `AXIsProcessTrusted()` first; exits `2` with remediation JSON if false, otherwise executes steps against Logic Pro (English UI locale required for menu/AX label matching). Live-verified actions: `activate`, `open_project`, `wait`, `wait_for_window`, `menu_press`, `keystroke`, `type_text`, `select_track`, `create_tracks` (`software_instrument`, `audio`, `external_midi`, `drummer`), `import_midi`, `load_patch` (Channel Strip `aumu`/`aufx` `slot_index` menu + live `.aupreset` loading via AU `AXPopUpButton` -> `Load` -> `open-panel`, plus `au_type: "logic_builtin"` / explicit `menu_path` for Logic built-ins like `["Drum Machine Designer"]` with `AXPress` + position-based `AXMenu` detection fallback), `goto_bar` (deterministic Transport Display `Playhead Position` `AXSlider` stepping via `AXIncrement`/`AXDecrement` coarse +/-10 bar jumps and `.`/`,` +/-1 bar fine steps with read-back verification, falling back to `Navigate > Go To > Position…`), `split_at_playhead` (Tracks area local `Edit > Split > Regions at Playhead`, falling back to `Cmd+T`), `rename_track`, `color_track` (96-swatch Color panel), `create_track_stack` (Summing/Folder), `save_project` (optional `title_contains` front-window guard), and `close_project` (optional `title_contains`, `discard_changes`, `timeout_ms`). `driver.py` also resolves `plugin.inserts` (`aufx`) and emits `create_tracks(kind="audio")` + `load_patch(au_type="aufx", slot_index)` steps.

### 4.4 CLI Subcommands (`./bin/music-producer-agent` / `./bin/logic-agent`)

- `doctor [--json]`
- `inspect <project.logicx> [--chunks] [--json]`
- `plugins list [--type aumu|aufx|aumf|aumi] [--query <text>] [--json]`
- `plugins resolve <query> [--type aumu|aufx|aumf|aumi] [--json]`
- `midi compile <plan.json> --out <out.mid> [--json]`
- `midi inspect <file.mid> [--json]`
- `preset export --query <plugin> --out <out.aupreset> [--type aumu|aufx|aumf|aumi] [--preset-number <n>] [--name <label>] [--json]`
- `scaffold <plan.json> --out-dir <dir> [--template <name>] [--json]`
- `plan <plan.json> [--json]`
- `apply <plan.json> --out-dir <dir> [--template <name>] [--dry-run | --execute] [--json]`
- `obs scenes list|switch`, `obs input mute-get|mute-set|monitor-get`, `obs transform`, `obs record start|stop` (RFC 6455 `obs-websocket` v5)
- `obs map-channels`, `obs generate-profile`, `obs generate-scenes`, `obs scrcpy-cmd`
- `reels analyze`, `reels sync`, `reels normalize`, `reels crop`, `reels collage` (`2-up`/`3-up`/`2x2`)
- `tankb doctor`, `tankb midi-list`, `tankb midi-pc` (dry-run default, gated 2-byte PC), `tankb midi-monitor` (read-only), `tankb ir validate|convert`, `tankb backing-check`, `tankb bank-map validate|render`

### 4.5 `build/midi-bridge` Contract

- `midi-bridge list [--json]` -> JSON `{ "ok": true, "device_count", "source_count", "destination_count", "devices", "sources", "destinations" }` with `offline` bool on each device/endpoint.
- `midi-bridge monitor --uid <id> [--seconds N] [--json]` -> read-only CoreMIDI capture of incoming MIDI/SysEx packets (zero transmit calls); refuses missing/offline/ambiguous UID (exit `1`).
- `midi-bridge pc [--uid <id>] --channel <1..16> --program <0..35> [--execute] [--json]` -> dry-run default; sends strictly 2-byte `[0xC0 | (ch-1), program]` only on `--execute` with an exact online `--uid`. Zero SysEx/OTA/BLE/firmware write code paths.

## 5. Template & Fixture Provenance

- **No redistributed `.logicx` bundles**: See [templates/README.md](../templates/README.md). At runtime, `project.py` resolves default template aliases (`"minimal.logicx"`, `"Quickstart.logicx"`, `"quickstart"`) directly from `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Projects/Templates/Quickstart.logicx`, or clones any user-supplied `--template <path.logicx>`. Unit tests generate synthetic `.logicx` bundles in temporary directories so CI runs cleanly even without Logic Pro installed.
- `tests/fixtures/sample_drums_bass.mid` is a pre-built SMF Type 1 fixture (`901 B`, `480 PPQ`, `3` tracks, `118 BPM`, `4/4`, `Intro`/`Drop` markers, `key_signatures: []`, GM drums ch.10, A-minor synth bass ch.1, `max_tick: 7680`). Compiling `tests/fixtures/sample_plan.json` via `./bin/music-producer-agent midi compile` produces `905 B` with matching track note counts and `max_tick: 7680`, plus the 6-byte `FF 59` key signature meta event (`A minor`, `sf=0`, `minor=true`) on Track 0.
