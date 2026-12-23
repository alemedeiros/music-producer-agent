# Logic Pro 13.0.1 macOS Automation, Accessibility (AX), and TCC

Research verified read-only on `Darwin arm64`, macOS `26.6.2` (`25G83`), Apple Swift `6.3.3` (`arm64-apple-macosx26.0`, CommandLineTools active), Logic Pro `13.0.1` (`com.apple.logic10`, `CFBundleVersion = 7801.111.1`, `LSMinimumSystemVersion = 26.1`).

## 1. Scripting Surface & Key Commands

### 1.1 AppleScript / JXA / App Intents

| Check | Hard Evidence | Implication |
| :--- | :--- | :--- |
| `Info.plist` `NSAppleScriptEnabled` | `True` | Supports baseline Cocoa Apple Events only (`activate`, `open`, `quit`). |
| `Info.plist` `OSAScriptingDefinition` | Absent | No `.sdef` scripting dictionary. |
| `.sdef` / `.scriptSuite` / `.scriptTerminology` / `.rsrc` | Zero matches inside `Contents/` | No object model for tracks, regions, plug-ins, mixer, colors, or Track Stacks. |
| `sdef "/Applications/Logic Pro.app"` | `tool 'sdef' requires Xcode` (CLT active) | Do not rely on `sdef` CLI on CLT-only hosts. |
| `AppIntents` / `*.actionsdata` / Siri metadata | Zero matches (`find -maxdepth 4`) | No Shortcuts / App Intents actions bundled. |
| `CFBundleURLTypes` | `applelogicpro`, `logicpro` | URL schemes available; `.logicx` (`Editor/Owner`), `.midi`/`.mid`/`.smf`/`.kar` (`Editor/Default`), `.patch` (2 entries: `Logic Pro Patch` `Viewer/Owner`, `MainStage Patch` `Editor/Default`). |
| Codesign sandbox | `com.apple.security.app-sandbox: false` | Non-sandboxed binary with `com.apple.security.temporary-exception.files.absolute-path.read-write: ["//"]`. |
| `MAAccessibility.framework` | Present (`en.lproj/Localizable.strings` includes musical/drum/time AX strings) | Confirms partial AX instrumentation. |
| `Contents/PlugIns/` | QuickLook/Thumbnail `.appex` + `16` MIDI Device Plug-in bundles | No scripting extensions. |
| `Contents/Helpers/` | `Impulse Response Utility.app` | No CLI helper binary bundled. |

Direct AppleScript/JXA (`scripts/logic-open.applescript`) `MUST` be restricted to process lifecycle (`activate`, `open POSIX file "..."`). All in-app actions require `AXUIElement` / `CGEvent` or headless pre-staging.

### 1.2 Key Commands Files (`.logikcs`)

`/Applications/Logic Pro.app/Contents/Resources/Key Commands/` contains 10 `.logikcs` files (`Default`, `U.S.`, `• Pro Tools`, and 7 localized presets):

| File | Plist `Version` | Plist `Content` | `LogicBinaryPreferences` Size | `TouchBarAssignments` | Extra Plist Keys |
| :--- | :--- | :--- | ---: | :--- | :--- |
| `Default.logikcs` | `10.1.0` | `com.apple.logic.keycommand` | `51490 B` | none | none |
| `U.S..logikcs` (+ 6 other `13.0.0` localized presets: French, German, Italian, Japanese, Simplified Chinese, Spanish) | `13.0.0` | `com.apple.logic.keycommand` | `43170 B` | `294 B` zlib (`30000 B` decompressed) | `KeyCommandColors`, `KeyCommandShortNames` |
| `Swedish.logikcs` | `10.5.0.1` | `com.apple.logic.keycommand` | `51508 B` | `294 B` zlib (`30000 B` decompressed) | `KeyCommandColors`, `KeyCommandShortNames` |
| `• Pro Tools.logikcs` | `9.1.8` | `com.apple.logic.keycommand` | `51490 B` | none | none |

`.logikcs` files wrap an **opaque binary `LogicBinaryPreferences` struct**. Agents `MUST NOT` attempt to parse or generate `.logikcs` programmatically. User key command overrides live in `~/Music/Audio Music Apps/Key Commands/` (currently empty). Because active user bindings were not inspected, prefer AX menu-bar actions (`AXPress`) over raw keystrokes.

### 1.3 Verified `QuickHelp.plist` Command IDs

Extracted from `/Applications/Logic Pro.app/Contents/Resources/en.lproj/QuickHelp.plist` (`9960` entries):
- **File**: `GMF_007_Save` (`Save`), `GMF_008_SaveAs` (`Save As`), `GMF_017_SaveCopy` (`Save A Copy As`), `GMF_018_SaveTemplate` (`Save as Template`), `GMF_020_ConsolidateProject` (`Consolidate Project`), `GMF_038_ImportAudioFile` (`Import Audio File`), `GMF_039_ImportMIDIFile` (`Import MIDI File`), `GMF_040_ImportMusicXML` (`Import MusicXML`), `GMF_067_ExportMIDITrackstoFile` (`Export All MIDI Tracks as MIDI File`).
- **Track**: `GMT_001_NewTrack` (`New Tracks`), `GMT_002_NewTrackDup` (`New Track With Duplicate Settings`), `GMT_003_RenameTrack` (`Rename Track`), `GMT_011_NewExtMidi` (`New External MIDI Track`), `GMT_017_CreateTrackStack` (`Create Track Stack`), `GMT_018_FlattenStack` (`Flatten Stack`), `GMT_037_AssignTrackColor` (`Assign Track Color`), `GMT_038_AssignTrackIcon` (`Assign Track Icon`), `GMT_040_ConvertToSummingStack` (`Convert Folder Stack to Summing Stack `), `GMT_041_SearchAndSelectTrack` (`Search and Select Track`).
- **Key Commands**: `KCE_209_NxtPtchPlgnEXS` / `KCE_210_PrvPtchPlgnEXS`, `KCE_213_OpenInstPlugin`, `KCE_214_OpenInsertPlug`, `KCE_261_AppendTrackList`, `KCE_318_OpenCloseStack`, `KCE_381_CreateFoldStack`, `KCE_382_CreateSumStack`, `KCE_409_CycleMixMode`, `GMM_037_SearchAndAddPlugIn`, `GMV_016_Colors`.

## 2. Swift AX / CGEvent Preflight Findings

Verified compiling cleanly with `/usr/bin/swiftc -O` (Swift 6.3.3, macOS 26.0 SDK, `-framework AppKit -framework ApplicationServices -framework CoreGraphics`):
- `AXIsProcessTrusted()` / `AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt: false])`
- `AXUIElementCreateApplication(pid_t)` + `AXUIElementCopyAttributeValue`
- `NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.logic10")`
- `CGEventSource(stateID: .hidSystemState)` + `CGEvent(keyboardEventSource:virtualKey:keyDown:)`
- `CGPreflightPostEventAccess()`

Live host preflight output prior to human TCC grant:
```text
COMPILE_OK
AXIsProcessTrusted=false
AXIsProcessTrustedWithOptions(prompt=false)=false
LogicPro pid=2789 AXTitle err=-25211 value=nil
LogicPro AXWindows err=-25211 count=-1
CGEvent keyboard synthesis API available
CGPreflightPostEventAccess=false
```

`-25211` is `kAXErrorAPIDisabled`. A stable compiled binary path (`build/logic-ax` or signed `.app` bundle) `MUST` be granted Accessibility/PostEvent; ad-hoc ephemeral temp binaries lose TCC grants on every rebuild because CDHash changes.

## 3. Recommended GUI / AX Automation Flows

Prefer `AXPress` on localized menu items over hardcoded screen coordinates or unverified keystrokes:

| Operation | Primary Method (AX / Menu) | Default U.S. Shortcut | Notes / Dialog Handling |
| :--- | :--- | :--- | :--- |
| Open / Create Project | `open -a "Logic Pro" <path.logicx>` or `AXPress` `File > Open…` | `Cmd+N` / `Cmd+O` | Poll `AXWindows` for Tracks window; dismiss startup chooser if shown. |
| Create Track(s) | `AXPress` `Track > New Tracks…` (`GMT_001_NewTrack`) | `Opt+Cmd+N` (`Opt+Cmd+S` SWI, `Opt+Cmd+A` Audio) | Choose track type tile, set count, press `Create`. Alternative: `GMT_002_NewTrackDup`. |
| Import Multi-Track MIDI | `AXPress` `File > Import > MIDI File…` (`GMF_039_ImportMIDIFile`) | Unbound by default | Use `Shift+Cmd+G` in open panel; handle *"Import tempo information?"* prompt via AX tree. |
| Load Patch (Library) | Toggle Library (`Y`), select track, navigate Library | `Y`; `]` / `[` (unverified vs `.logikcs`) | Pair with pre-staged user `.patch` files under `~/Music/Audio Music Apps/Patches/`. Do NOT use `Opt+Cmd+P` (creates Session Player track). |
| Load AU Plug-in | `Ctrl+Cmd+P` (`GMM_037_SearchAndAddPlugIn`) or Inspector/Mixer slot | `Ctrl+Cmd+P`; `KCE_213_OpenInstPlugin` | `QuickHelp.plist` scopes `GMM_037_SearchAndAddPlugIn` to the first empty **Audio Effect** slot; verify Instrument-slot insertion post-TCC. Prefer `.aupreset`/`.cst`/`.patch` staging. |
| Rename Track | `AXPress` `Track > Rename Track` (`GMT_003_RenameTrack`) | `Shift+Return` | Wait 50–150 ms for inline `NSTextField`, type name, press `Return` (`Tab` advances to next track). |
| Color Track | `AXPress` `View > Show/Hide Colors` (`GMV_016_Colors`) or `GMT_037_AssignTrackColor` | `Opt+C` | Color Palette panel swatches require live post-TCC verification for AX child indices vs relative coordinates. |
| Create Track Stack | Select contiguous tracks, `AXPress` `Track > Create Track Stack…` (`GMT_017_CreateTrackStack`) | `Shift+Cmd+D` | Choose `Summing Stack` or `Folder Stack`; optional direct shortcuts: `KCE_381_CreateFoldStack`, `KCE_382_CreateSumStack`. |
| Save `.logicx` | `AXPress` `File > Save` (`GMF_007_Save`) or `Save As…` (`GMF_008_SaveAs`) | `Cmd+S` / `Shift+Cmd+S` | Use `Shift+Cmd+G` for directory, choose `Package`, press `Save`, poll `ProjectData` mtime. |

## 4. TCC Permissions & Optional CLI Tooling

| TCC Service | System Settings Pane | Required For | Verification |
| :--- | :--- | :--- | :--- |
| `kTCCServiceAccessibility` | Privacy & Security > Accessibility | `AXUIElement*`, `AXPress`, `System Events` GUI scripting | `AXIsProcessTrusted() == true` |
| `kTCCServicePostEvent` | Privacy & Security > Accessibility | `CGEventPost` synthetic keystrokes/clicks | `CGPreflightPostEventAccess() == true` |
| `kTCCServiceAppleEvents` | Privacy & Security > Automation | `osascript` Apple Events (`Logic Pro`, `System Events`, `Finder`) | Automation toggle enabled |
| `kTCCServiceScreenCapture` (optional) | Privacy & Security > Screen Recording | E2E screenshots / visual diff fallback | `CGPreflightScreenCaptureAccess()` |

Host CLI tooling requirements:
- Required: `/usr/bin/swiftc` (Swift 6, CommandLineTools), `/usr/bin/osascript`, Python `3.10+` (stdlib only).
- Optional (not runtime dependencies; see [human-handoff.md](../human-handoff.md)): `cliclick`, `midicsv`, Xcode (`sdef`).

### Empirical Logic Pro 13.0.1 AX Findings (Live-Verified)

- **Tracks header (`AXGroup d='Tracks header'`)**: Track rows are `AXLayoutItem`s (`d='Track N “<name>”'`) with child `AXRadioButton d='Has Focus'` (`AXPress` selects; `Shift+Down` extends contiguous selection).
- **Imported MIDI naming**: `File > Import > MIDI File…` appends tracks at the end of the project named by default GM instrument (e.g., `SoCal`, `Studio Grand`) rather than SMF `FF 03`; `logic-ax` tracks `lastImportTrackBaseOffset` across `import_midi` -> `select_track` -> `create_track_stack`.
- **Channel Strip AU slot (`load_patch`)**: Collapsing `id='chevron.right'` (`v='Expanded'`) uncovers the Instrument `AXButton d='list'` (`width <= 26`), and closing auto-opened `AXDialog` plugin windows prevents occlusion of subsequent steps.
- **Color Palette (`AXFloatingWindow t='Color'`)**: Swatch grid exposes `97` children (`[1..96]` map 1:1 to Logic's `0..95` palette via `AXPress`).
