# Audio Units, MIDI (SMF Type 1 & CoreMIDI), and Lua MIDI Device Scripts

Research verified on `Darwin arm64`, macOS `26.6.2` (`25G83`), Apple Swift `6.3.3` (`arm64-apple-macosx26.0`), `/usr/bin/auval 1.10.0`, Logic Pro `13.0.1`.

## 1. Audio Units (AUv2 / AUv3) vs VST / VST3

### 1.1 Format Support Matrix

| Format | Extension / Container | Logic Pro 13.0.1 | Host Inventory |
| :--- | :--- | :--- | :--- |
| **AUv2** | `.component` (in-process) | Supported (primary macOS format) | `36` third-party in `/Library/Audio/Plug-Ins/Components/`, `0` in `~/Library/Audio/Plug-Ins/Components/` (+ `25` Apple AUs in `CoreAudio.component` + `1` `AUSoundIsolation` [`aufx vois appl`] in `AudioDSP.component`) |
| **AUv3** | `.appex` (sandboxed, out-of-process) | Supported | `0` installed (`kAudioComponentFlag_IsV3AudioUnit` unset on all `62` units) |
| **VST2** | `.vst` | **NOT supported** | `31` in `/Library/Audio/Plug-Ins/VST/` (ignored by Logic Pro) |
| **VST3** | `.vst3` | **NOT supported** | `36` in `/Library/Audio/Plug-Ins/VST3/` (1:1 name parity with AU components; ignored by Logic Pro) |

`/Applications/Logic Pro.app/Contents/Info.plist` declares zero `.vst`, `.vst3`, or `.dawproject` document types.

### 1.2 Verified CoreAudio SDK Constants

From CommandLineTools SDK `AudioToolbox.framework/Headers/`:

| Constant | FourCC / Value | Meaning | Header |
| :--- | :--- | :--- | :--- |
| `kAudioUnitType_MusicDevice` | `'aumu'` | Software Instrument | `AUComponent.h:194` |
| `kAudioUnitType_MusicEffect` | `'aumf'` | Effect receiving MIDI (e.g. `TONE3000`) | `AUComponent.h:195` |
| `kAudioUnitType_Effect` | `'aufx'` | Audio Effect | `AUComponent.h:197` |
| `kAudioUnitType_MIDIProcessor` | `'aumi'` | MIDI-in / MIDI-out processor | `AUComponent.h:202` |
| `kAudioComponentFlag_IsV3AudioUnit` | `4` (`0x4`) | AUv3 component flag | `AudioComponent.h:212` |
| `kAudioComponentFlag_SandboxSafe` | `2` (`0x2`) | Sandbox-safe component flag | `AudioComponent.h:211` |

`aumf` (`MusicEffect`) and `aumi` (`MIDIProcessor`) `MUST NOT` be swapped.

### 1.3 Live Host AU Enumeration (`auval -l` Parity)

- `aumu`: `36` (`33` third-party + `3` Apple: `DLSMusicDevice`, `AUMIDISynth`, `AUSampler`).
- `aufx`: `25` (`2` third-party: `Gateway`, `Surge XT Effects` + `23` Apple system effects).
- `aumf`: `1` (`TONE3000` [`T3K0 TFTF`]).
- `aumi`: `0`.
- Total: `62` Audio Units (`36` non-Apple, `0` AUv3).

### 1.4 Headless Metadata & `.aupreset` Export / Round-Trip

Verified via `AudioComponentInstanceNew` -> `AudioUnitInitialize` -> `AudioUnitGetProperty`:

| AU (`type sub manu`) | Version | Factory Presets | Parameters | ClassInfo Keys | `.aupreset` Bytes / `plutil -lint` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `aumu dls  appl` (`DLSMusicDevice`) | `1.6.0` | Unavailable (`OSStatus -10879`) | `3` | `Bank`, `cpu-load`, `data`, `disk-streaming`, `element-name`, `file-references`, `manufacturer`, `name`, `render-quality`, `subtype`, `type`, `use-internal-reverb`, `version` | `1666 B` / `OK` |
| `aufx dcmp appl` (`AUDynamicsProcessor`) | `1.6.0` | `6` (`[0] Fast and Smooth` .. `[5] Hard Gate`) | `10` | `ThresholdOK`, `data`, `manufacturer`, `name`, `subtype`, `type`, `version` | `612 B` / `OK` |
| `aumu SgXT VmbA` (`Surge XT`) | `1.3.4` | `1` (`[0] Untitled`) | `775` | `data` (`6212 B`), `element-name`, `jucePluginState` (`50328 B`), `manufacturer`, `name`, `subtype`, `type`, `version` | `78401 B` / `OK` |
| `aumu Dexd DGSB` (`Dexed`) | `1.0.1` | `32` (`[0] Say Again.` ..) | `156` | `data` (`1260 B`), `element-name`, `jucePluginState` (`6110 B`), `manufacturer`, `name`, `subtype`, `type`, `version` | `10745 B` / `OK` |

Round-trip verification on `Dexed`:
1. Switched preset via `kAudioUnitProperty_PresentPreset` to `[5] "Lavitar  Y"` (`status=0`).
2. Loaded exported `.aupreset` via `kAudioUnitProperty_ClassInfo` (`status=0`).
3. Read back `PresentPreset`: `number=0 name="Say Again."`; `ClassInfo`: `dataBytes=1260 juceBytes=6110`.
4. Re-serialized modified plist (`name="RoundTrip Test"`): `10751 B`, `plutil -lint: OK`.

Required `.aupreset` XML plist keys: `type`, `subtype`, `manufacturer` (big-endian `OSType` as decimal `<integer>`), `version` (`<integer>`), `name` (`<string>`), `data` (`<data>`). Optional framework keys include `jucePluginState`, `Bank`, `file-references`, and `element-name`.

User preset directories:
- Standard AU presets: `~/Library/Audio/Presets/<Manufacturer>/<PluginName>/<Preset>.aupreset`.
- Logic-native plug-in settings: `~/Music/Audio Music Apps/Plug-In Settings/<PluginName>/*.pst` (separate proprietary format).

### 1.5 Swift 6.3.3 Safety Rules

- `au-inspector list` `MUST NOT` instantiate AUs. Enumerate solely via `AudioComponentFindNext`, `AudioComponentCopyName`, `AudioComponentGetDescription`, and `AudioComponentGetVersion`.
- Copy `AudioUnitParameterInfo.name` tuple to a local `let` before `withUnsafePointer(to:)` to satisfy Swift 6 exclusivity checks.
- Release `kAudioUnitProperty_FactoryPresets` `+1` retained `CFArray` via `Unmanaged<CFArray>.takeRetainedValue()`. Check `kAudioUnitParameterFlag_CFNameRelease` before releasing `cfNameString`.
- Do NOT blindly instantiate commercial AUs (e.g., Arturia) in unattended loops; license/auth dialogs can block execution.

## 2. SMF Type 1 (`.mid`) & CoreMIDI

### 2.1 Registered Document Type

`/Applications/Logic Pro.app/Contents/Info.plist` registers `Standard MIDI File` (`role=Editor`, extensions `midi`, `mid`, `smf`, `kar`, UTI `public.midi-audio`).

### 2.2 `File > Open` vs `File > Import > MIDI File`

| Meta-Event / Feature | `File > Open` (new project) | `File > Import > MIDI File` (existing project) | Notes |
| :--- | :--- | :--- | :--- |
| `FF 51` Set Tempo | Imported into Global Tempo Track | Prompted (*import tempo information?*); skipped if *Keep Project Tempo* or prompt suppressed | May trigger Smart Tempo dialog |
| `FF 58` Time Signature | Imported into Global Signature Track | Ignored (existing meter retained) | — |
| `FF 06` Marker | Imported into Global Marker Track | Usually dropped / ignored | Supported on `File > Open` |
| `FF 03` Track Name | Imported as track header name | Imported per created track | — |
| Channels 1–16 | Separate track per chunk; channel preserved | Track per SMF track/channel | Holding `Option` while opening creates External MIDI tracks |
| Channel 10 Drums | Software Instrument track | Same | Assign GM/drum kit patch |

Recommended template + full SMF metadata workflow (from Apple Support documentation; not live-GUI-verified during read-only scout):
1. Open the generated SMF Type 1 `.mid` via `File > Open` (loads `FF 03`, `FF 51`, `FF 58`, `FF 06`) and save to a temporary `.logicx`.
2. Open the target template `.logicx`, open **All Files** browser (`F`), select the temporary `.logicx`, and import Global Tracks (`Tempo`, `Signature`, `Markers`) plus the MIDI tracks.

### 2.3 CoreMIDI Virtual Ports

Verified live on host while Logic Pro `13.0.1` was running:
- `MIDISourceCreateWithProtocol(..., ._1_0, &src)` -> `status=0`.
- `MIDIDestinationCreateWithProtocol(..., ._1_0, &dst)` -> `status=0`.
- Visible endpoints: `IAC Driver Bus 1` (src/dst), `Logic Pro Virtual Out` (src), `Logic Pro Virtual In` (dst).

## 3. MIDI Device Scripts (Lua) & Scripter (JavaScript)

### 3.1 Host Paths

- **Built-in Lua MIDI Device Scripts** (`98` `config.lua` files across `26` manufacturer dirs):
  `/Applications/Logic Pro.app/Contents/Frameworks/MACore.framework/Versions/A/Resources/MIDI Device Scripts/<Manufacturer>/<Model>.device/config.lua`
  (`/Applications/Logic Pro.app/Contents/Resources/MIDI Device Scripts/` does not exist in Logic Pro 13.0.1.)
- **User Lua MIDI Device Scripts**:
  `~/Music/Audio Music Apps/MIDI Device Scripts/` (optional user-installed third-party `<Device>.device/{config.lua, icon.png}` scripts).
- **Built-in MIDI Device Plug-in Bundles** (`16` C/Obj-C bundles):
  `/Applications/Logic Pro.app/Contents/PlugIns/MIDI Device Plug-ins/`.
- **Scripter MIDI FX (JavaScript)**:
  `27` top-level `.pst` files (`26` presets + `#default.pst`) in both `Contents/Resources/Plug-In Settings/Scripter/` and `Library.bundle/Plug-In Settings/Scripter/`, plus `Tutorial Scripts/` (`16` `.pst` in `Resources/`, `15` in `Library.bundle/`). Core library: `MADSP.framework/Versions/A/Resources/MIDIClass.js`.

### 3.2 Lua MDS Surface & `assignments` / `keyCmd` Bridge

Apple publishes no public API docs for Lua MDS. Observed callbacks across all `99` `config.lua` files:
- Lifecycle: `controller_info()`, `controller_initialize(applicationName, deviceNewlyDetected)`, `controller_finalize()`, `controller_timer_trigger()` (with `settriggertimer(ms)`).
- MIDI I/O: `controller_midi_in(midiEvent, portName)`, `controller_midi_out(midiEvent, name, valueString, color)`, `controller_names(channel)`, `controller_note_names(channel)`.
- Patch callbacks: `controller_select_patch(...)`, `controller_select_patch_done(...)`.
- Feedback functions (observed in user-installed third-party MIDI device scripts): `CSFeedback`, `CSFeedbackText`, `CSLabelSize`, `CSLabel`.

Such third-party device scripts can bind MIDI messages to Logic Pro zones (`Tracks`, `Global`, `Transport`, `Functions`, `Display`, `Cycle`), track parameters (`AUVOLUME`, `AUPAN`, `CS_MUTE`, `CS_SOLO`, `CS_RECRDY`, `CS_NAME`, `CS_SELECT`, `CS_TRACKON`, `CS_SMARTCONTROL1`), and numeric `keyCmd` IDs (e.g., `1795` Create Audio Track, `1796` Create Instr Track, `1798` Create MIDI Track, `2279` Toggle Stack, `513` Create Marker, `754` Save, `1151` Bounce). Neither `keyCmd` IDs nor `CSFeedback`/`CSLabel` appear in the `98` built-in Apple scripts. Treat Lua MDS as an optional future experimental extension, not a primary runtime dependency.
