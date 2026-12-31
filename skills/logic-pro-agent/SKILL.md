---
name: logic-pro-agent
description: Headless-first macOS + Logic Pro 13.0.1 automation skill for music-producer-agent. Enables creating multi-track projects, compiling/inspecting SMF Type 1 MIDI patterns, discovering Audio Units and handling VST->AU resolution with .aupreset staging, and naming/coloring/categorizing/stacking tracks via music-producer-agent (alias logic-agent), au-inspector, and logic-ax.
---

# Music Producer Agent Skill (macOS + Logic Pro)

Automate Logic Pro `13.0.1` (`com.apple.logic10`) headless-first through a three-layer pipeline:
1. **`[HEADLESS-SAFE]`**: Validate `ProjectPlan` (`schema_version: 1`), clone the user's installed Logic Pro `Quickstart.logicx` template (or an explicit `--template <path.logicx>`), inspect `.logicx` bundles read-only, build `staged/organization.json`.
2. **`[HEADLESS-STAGED]`**: Compile SMF Type 1 `.mid`, discover/inspect AUv2/AUv3 plug-ins, export XML `.aupreset` files, emit `staged/ax_plan.json`.
3. **`[GUI-REQUIRED]`**: Run TCC-gated AX/CGEvent automation via `build/logic-ax --execute --plan <ax_plan.json>` (only after user grants macOS Accessibility permission and runs Logic Pro in the **English UI locale**; live-verified actions: `select_track`, `create_tracks`, `import_midi`, `load_patch` including `au_type: "logic_builtin"` / `menu_path` for built-ins like `["Drum Machine Designer"]`, `goto_bar`, `split_at_playhead`, `rename_track`, `color_track`, `create_track_stack`, `save_project` with `title_contains`, and `close_project`).

## Hard Safety Rules

- `MUST NOT` mutate raw `ProjectData` bytes (`ver=199122`). Use `inspect` strictly read-only and clone via `scaffold` (no `.logicx` templates are redistributed in git).
- `MUST NOT` assume AppleScript `.sdef`, `.dawproject`, or VST/VST3 support in Logic Pro `13.0.1`. Logic Pro hosts AUv2/AUv3 only.
- `MUST NOT` touch `~/Music/Logic/` or quit Logic Pro. Stage test/demo outputs in `$HOME/tmp/` and clean them up.
- `MUST NOT` run `sudo`, `brew`, or inline `python3 -c`.
- `MUST` preflight host readiness (`doctor --json`) before live GUI execution and stop cleanly with remediation on exit code `2` (TCC untrusted).
- `MUST` assume **English UI locale** only for live GUI/AX actions; headless MIDI, AU, and `.aupreset` workflows work regardless of UI locale.

## Path Resolution & Preflight

Primary usage runs directly from the cloned `music-producer-agent` repository root (optional Antigravity plugin install: `~/.gemini/config/plugins/music-producer-agent`):

```bash
MPA_ROOT="${MUSIC_PRODUCER_AGENT_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
MPA_CLI="${MPA_CLI:-$(command -v music-producer-agent || command -v logic-agent || echo "${MPA_ROOT}/bin/music-producer-agent")}"
"$MPA_CLI" doctor --json
"${MPA_ROOT}/build/logic-ax" --check-permissions
```

(`./bin/logic-agent` remains available as a backwards-compatible alias.)

Confirm:
- `tools.au_inspector_built: true` and `tools.logic_ax_built: true` (build via `"${MPA_ROOT}/scripts/build-swift.sh"` if `false`).
- `permissions.accessibility_trusted: true` before invoking `apply --execute` or `logic-ax --execute`.

## Task 1: Multi-Track Project Creation

1. Author a `ProjectPlan` JSON (`schema_version: 1`). Minimal skeleton using stock Apple AUs (canonical example: `tests/fixtures/sample_plan.json`):

```json
{
  "schema_version": 1,
  "project_name": "demo-track",
  "bpm": 120.0,
  "time_signature": [4, 4],
  "key": "A",
  "mode": "minor",
  "sample_rate": 48000,
  "ppq": 480,
  "template": "minimal.logicx",
  "markers": [{"bar": 1, "name": "Intro"}, {"bar": 5, "name": "Drop"}],
  "stacks": [
    {"name": "Rhythm", "kind": "summing", "color": "orange", "category": "DRUMS", "track_ids": ["drums", "bass"]}
  ],
  "tracks": [
    {"id": "drums", "name": "Drums - Kit", "category": "DRUMS", "kind": "software_instrument", "midi_channel": 10, "color": "orange", "icon": "drums", "plugin": {"query": "DLSMusicDevice", "type": "aumu"}, "pattern": {"bars": 4, "drum_grid": {"steps_per_bar": 16, "hits": {"36": "x...x...x...x...", "38": "....x.......x..."}}}},
    {"id": "bass", "name": "Bass - Sampler", "category": "BASS", "kind": "software_instrument", "midi_channel": 1, "color": "blue", "icon": "synth_bass", "plugin": {"query": "AUSampler", "type": "aumu"}, "pattern": {"bars": 4, "notes": [{"pitch": "A1", "start_beats": 0.0, "duration": 0.5, "velocity": 104}]}}
  ]
}
```

   Note: `"template": "minimal.logicx"` automatically resolves to `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Projects/Templates/Quickstart.logicx` on the user's Mac; pass an explicit `--template <path.logicx>` to override.

   Constraints enforced by `models.py`:
   - `project_name`: non-empty, no `/`, `\`, `..`, and not `"."`
   - `bpm`: `[20, 990]`; `time_signature`: `[1..64, 1|2|4|8|16|32]`; `sample_rate`: `44100|48000|88200|96000|176400|192000`; `ppq`: `[24, 3840]`
   - `key`: `C`, `C#`, `Db`, `D`, `D#`, `Eb`, `E`, `F`, `F#`, `Gb`, `G`, `G#`, `Ab`, `A`, `A#`, `Bb`, `B`
   - `mode`: `major`, `minor`, `natural_minor`, `harmonic_minor`, `melodic_minor`, `dorian`, `phrygian`, `lydian`, `mixolydian`, `locrian`, `pentatonic_major`, `pentatonic_minor`, `blues`
   - `track.kind`: `software_instrument`, `audio`, `external_midi`, `aux`, `summing_stack`, `folder_stack`; `midi_channel`: `1..16`; unique `track.id`
   - `stack.kind`: `summing` or `folder`; `track_ids` must reference existing tracks

2. Preview, stage, and dry-run headlessly:

```bash
"$MPA_CLI" plan "$HOME/tmp/plan.json" --json
"$MPA_CLI" scaffold "$HOME/tmp/plan.json" --out-dir "$HOME/tmp/out" --json
"$MPA_CLI" apply "$HOME/tmp/plan.json" --out-dir "$HOME/tmp/out" --dry-run --json
```

   Outputs under `$HOME/tmp/out/`:
   - `<project_name>.logicx` (cloned template; `ProjectData` byte-identical)
   - `staged/<project_name>.mid` (SMF Type 1)
   - `staged/organization.json`
   - `staged/presets/` (validated `.aupreset` copies when `aupreset_path` is set)
   - `staged/ax_plan.json`

3. Inspect any `.logicx` bundle read-only:

```bash
"$MPA_CLI" inspect "$HOME/tmp/out/demo-track.logicx" --json
"$MPA_CLI" inspect "$HOME/tmp/out/demo-track.logicx" --chunks --json
```

4. Execute against live Logic Pro only when `accessibility_trusted` is `true` and Logic Pro uses the English UI locale:

```bash
"$MPA_CLI" apply "$HOME/tmp/plan.json" --out-dir "$HOME/tmp/out" --execute --json
```

   On exit code `2`, emit the JSON `remediation` field, reference `docs/human-handoff.md`, and stop.

## Task 2: MIDI Patterns (SMF Type 1)

Supported `track.pattern` keys compiled by `src/logic_pro_agent/midi.py`:
- `bars` (int, default `4`), `velocity` (int, default `100`)
- `humanize`: `{"seed": 0, "timing_ticks": 0, "velocity": 0}` (deterministic RNG)
- `drum_grid`: `{"steps_per_bar": 16, "swing": 0.0, "gate": 0.5, "hits": {"36": "X...x...o...g..."}}` (`X`=120, `x`=100, `o`=72, `g`=42; keys accept MIDI int or note name like `"C1"`)
- `notes`: list of `{"note"|"pitch": <int|name>, "start_beats": <float> | ("bar": 1, "beat": 1.0), "duration"|"length": <float beats>, "velocity": <int>, "channel": <1..16>}`
- `chords`: list of `{"notes": [...] | "chord": "Am7", "octave": 3, "inversion": 0, "start_beats" | ("bar", "beat"), "duration": <float>, "velocity": <int>}`
- `arpeggio`: `{"notes" | "chord" | ("root", "mode", "scale_degrees"), "octave": 3, "octaves": 1, "pattern": "up|down|up_down|down_up|random", "bars": 4, "rate_steps_per_bar": 16, "gate": 0.8, "velocity": 100, "seed": 0}`
- `cc`: list of `{"controller"|"cc": 1, "value": 64, "start_beats" | ("bar", "beat")}` or ramps `{"controller": 74, "start_bar": 1, "end_bar": 5, "steps": 16, "start_value": 20, "end_value": 120}`

Note: `audio` tracks are skipped during SMF compilation. Always verify compiled output with `midi inspect`:

```bash
"$MPA_CLI" midi compile "$HOME/tmp/plan.json" --out "$HOME/tmp/demo.mid" --json
"$MPA_CLI" midi inspect "$HOME/tmp/demo.mid" --json
```

## Task 3: AU Discovery, VST->AU Resolution & Presets

Discover installed Audio Units without instantiating them:

```bash
"$MPA_CLI" plugins list --type aumu --json
"$MPA_CLI" plugins list --type aufx --query "Dynamics" --json
"${MPA_ROOT}/build/au-inspector" list --type aumu
```

Resolve a plug-in name or VST/VST3 request to an installed AU (exit `0` if resolved, `1` if unresolved; `explanation` covers VST/VST3 -> AU guidance):

```bash
"$MPA_CLI" plugins resolve "DLSMusicDevice" --type aumu --json
"$MPA_CLI" plugins resolve "AUDynamicsProcessor.vst3" --json
```

Inspect parameters/factory presets (instantiates only the specified AU) and export a validated XML `.aupreset`:

```bash
"${MPA_ROOT}/build/au-inspector" inspect --type <4cc> --subtype <4cc> --manufacturer <4cc>
"$MPA_CLI" preset export --query "AUDynamicsProcessor" --type aufx --out "$HOME/tmp/dyn.aupreset" --name "Gentle" --json
"${MPA_ROOT}/build/au-inspector" export-preset --type <4cc> --subtype <4cc> --manufacturer <4cc> --out "$HOME/tmp/p.aupreset" --preset-number 0 --name "Init"
```

AU type 4CCs: `aumu` (instrument), `aufx` (effect), `aumf` (MIDI-controlled effect), `aumi` (MIDI processor).

To attach an existing `.aupreset` to a track, set `track.plugin.aupreset_path` in the plan JSON; `scaffold` copies and validates it into `staged/presets/` and `logic-ax` (`load_patch`) loads it live via the AU header preset menu (`Load…`). To add `aufx` Audio FX insert chains on `software_instrument` or `audio` tracks, set `track.plugin.inserts` (`[{"query": "AUDynamicsProcessor", "type": "aufx", "aupreset_path": "..."}]`).

## Task 4: Naming, Coloring, Categorizing & Track Stacks

`organization.py` maps each track to a canonical entry in `staged/organization.json` (see skill `daw-project-organization` for DAW-portable ordering, hybrid-rig Track Stack policy, and tracking-vs-mixing rules):
- **Category prefixes** (`[XX] <name>`, max 48 chars; Rhythm-First `CATEGORY_ORDER` rank `0..21` via `category_rank()`): `DRUMS` (`DR`, orange), `PERC` (`PC`, amber), `BASS` (`BS`, blue), `KEYS` (`KY`, teal), `PIANO` (`PN`, cyan), `SYNTH` (`SY`, purple), `PAD` (`PD`, violet), `LEAD` (`LD`, magenta), `ARP` (`AR`, pink), `GUITAR` (`GT`, green), `STRINGS` (`ST`, yellow), `BRASS` (`BR`, gold), `WOODWIND` (`WW`, lime), `VOCAL` (`VX`, red), `AUDIO` (`AU`, sky), `MIDI` (`MD`, indigo), `FX` (`FX`, rose), `BUS` (`BU`, gray), `AUX` (`AX`, slate), `MIX` (`MX`, charcoal), `REFERENCE` (`REF`, silver), `MASTER` (`MS`, white).
- **Color resolution** (96-color palette, indices `0..95`, 4 rows x 24 hues): accepts integer `0..95`, alias (`orange`, `dark_blue`, `light_teal`, `muted_red`, `gray`, `silver`, `white`, etc.), or `#RRGGBB` hex (nearest swatch).
- **Icons**: logical keys (`drums`, `kick`, `snare`, `percussion`, `bass`, `synth_bass`, `keys`, `piano`, `organ`, `synth`, `pad`, `lead`, `guitar`, `acoustic_guitar`, `strings`, `brass`, `woodwind`, `vocal`, `fx`, `audio`, `midi`, `bus`, `aux`, `mix`, `reference`, `master`, `folder`, `summing`) or integer ID.
- **Track Stacks**: `kind: "summing"` (`KCE_382_CreateSumStack`) or `"folder"` (`KCE_381_CreateFoldStack`). Member `track_ids` `MUST` be unique across stacks and contiguous in `tracks` order for AX stacking; `organization.py` emits duplicate/non-contiguous stack membership as soft diagnostics in `organization_errors` / `validation_errors`, and `organization_warnings()` flags `summing` stacks mixing `audio` with `software_instrument`/`external_midi` tracks in `validation_warnings` (does not fail `scaffold --json` with exit `1`).

## Exit Codes

| Exit | Meaning |
| :--- | :--- |
| `0` | Success (`doctor`, `inspect`, `plugins list`, resolved `plugins resolve`, `midi`, `scaffold`, `plan`, `apply --dry-run`, trusted `--execute`) |
| `1` | Validation error (`plan_validation_error` JSON on stderr), unresolved plug-in, failed `preset export`, invalid flags/subcommands on `au-inspector` or `logic-ax` (`conflicting_modes`, `missing_plan`, `missing_mode`, `unknown_flag`), or runtime error |
| `2` | macOS Accessibility TCC not trusted (`logic-ax --inspect-ui`, `logic-ax --execute --plan <ax_plan.json>`, `apply --execute`; follow `remediation` JSON), OR CLI `argparse` syntax/usage error |
| `127` | `build/logic-ax` missing on `apply --execute` (`apply --dry-run` falls back to `fallback: "python-dry-run"` with exit `0`); run `"${MPA_ROOT}/scripts/build-swift.sh"` |

## Verification

```bash
"${MPA_ROOT}/scripts/run-tests.sh"           # builds Swift helpers + runs unit/integration/swift suites
"${MPA_ROOT}/scripts/run-e2e-gui-tests.sh"   # TCC-gated; skips cleanly with exit 0 when untrusted
```

## References

- [docs/architecture.md](../../docs/architecture.md)
- [docs/human-handoff.md](../../docs/human-handoff.md)
- **Related skill:** `daw-project-organization` (DAW-portable track ordering, hybrid-rig Track Stacks, tracking vs mixing templates)
- [skills/obs-studio-agent/SKILL.md](../obs-studio-agent/SKILL.md)
- [skills/reels-video-agent/SKILL.md](../reels-video-agent/SKILL.md)
- [tests/fixtures/sample_plan.json](../../tests/fixtures/sample_plan.json)
