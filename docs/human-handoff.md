# Human Handoff & Host Setup

Headless operations (`doctor`, `inspect`, `plugins`, `midi`, `preset export`, `scaffold`, `plan`, `apply --dry-run`) work with zero extra grants or packages. Perform the steps below only when enabling live Logic Pro GUI/AX automation (`logic-ax --execute` / `scripts/run-e2e-gui-tests.sh`) or optional debugging tools.

> **UI Locale Requirement (Live GUI/AX Only)**: `build/logic-ax` matches English Logic Pro menu and Accessibility labels (such as `"File"`, `"Track"`, `"New Tracks…"`, `"Import"`, `"Tracks header"`, `"Has Focus"`, and `"Color"`). Ensure Logic Pro is running in the **English** UI locale before executing `--execute` or `scripts/run-e2e-gui-tests.sh`.

---

## 1. Required macOS TCC Permissions (Live GUI/AX Execution Only)

> **Stability note**: Recompiling an ad-hoc signed Swift binary changes its CDHash and invalidates macOS TCC grants. Grant TCC either to a stable rebuilt-only-when-changed `build/logic-ax` path or to the parent terminal app running it.

### 1.1 Accessibility (`kTCCServiceAccessibility`)

- **Reason**: Required for `AXUIElementCreateApplication`, reading `AXWindows`/menus/fields, and invoking `AXPress` menu actions against Logic Pro `13.0.1` (without it, macOS returns `kAXErrorAPIDisabled` / `-25211`).
- **Exact Command**: `open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"` (then toggle ON for `build/logic-ax` or your terminal app).
- **System Change**: Adds an entry for the selected binary/terminal in the macOS user/system TCC Accessibility allowlist.
- **Verification Command**: `./build/logic-ax --check-permissions` (confirm `"accessibility_trusted": true`).
- **Rollback Command**: `tccutil reset Accessibility <terminal-bundle-id>` (e.g., `com.apple.Terminal`), or remove the binary entry in **System Settings > Privacy & Security > Accessibility**.

### 1.2 PostEvent / Input Monitoring (`kTCCServicePostEvent`)

- **Reason**: Required for `CGEventPost` synthetic keystrokes and clicks (e.g., `Shift+Cmd+G` file sheets, track rename inline typing, Color Palette selection). On modern macOS this shares the Accessibility toggle in System Settings, while `CGPreflightPostEventAccess()` verifies it separately.
- **Exact Command**: `open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"` (ensure the same runner binary/terminal is enabled; if still `false`, also check `open "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"`).
- **System Change**: Grants `kTCCServicePostEvent` capability to the selected binary/terminal.
- **Verification Command**: `./build/logic-ax --check-permissions` (confirm `"post_event_access": true`).
- **Rollback Command**: Remove the entry in **System Settings > Privacy & Security > Accessibility** (or run `tccutil reset Accessibility <bundle-id>`; if `Privacy_ListenEvent` was toggled, also run `tccutil reset ListenEvent <bundle-id>`).

### 1.3 Automation / Apple Events (`kTCCServiceAppleEvents`)

- **Reason**: Required for `scripts/logic-open.applescript` (`osascript`) to send Cocoa `activate`/`open` Apple Events to `Logic Pro` (`com.apple.logic10`).
- **Exact Command**: `open "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"` (and run `osascript ./scripts/logic-open.applescript` once to trigger the macOS prompt, clicking **Allow** for `Logic Pro`).
- **System Change**: Records per-sender/per-target Apple Events consent entries under TCC `AppleEvents`.
- **Verification Command**: `osascript -e 'tell application "Logic Pro" to get name'` (expected stdout: `Logic Pro`).
- **Rollback Command**: `tccutil reset AppleEvents <terminal-bundle-id>` (e.g., `com.apple.Terminal`), or toggle OFF under **System Settings > Privacy & Security > Automation**.

---

## 2. Optional Packages & Developer Tools (NOT Runtime Dependencies)

Native Swift (`swiftc`, Command Line Tools) and pure-stdlib Python 3 cover every required capability. Install these only if desired for manual debugging or E2E inspection.

### 2.1 `cliclick` (Manual Mouse/Keyboard Smoke Checks)

- **Reason**: Optional CLI utility for manual mouse/keyboard reproduction during GUI debugging (`build/logic-ax` uses native `CGEvent` and does not depend on `cliclick`).
- **Exact Command**: `brew install cliclick`
- **System Change**: Installs the `cliclick` binary under your Homebrew prefix `bin/` directory.
- **Verification Command**: `command -v cliclick && cliclick -V`
- **Rollback Command**: `brew uninstall cliclick`

### 2.2 `midicsv` (Human-Readable `.mid` <-> CSV Inspection)

- **Reason**: Optional CLI tool for round-trip CSV inspection and diffing of SMF Type 1 `.mid` fixtures (`src/logic_pro_agent/midi.py` already provides `music-producer-agent midi inspect`).
- **Exact Command**: `brew install midicsv`
- **System Change**: Installs `midicsv` and `csvmidi` binaries under your Homebrew prefix `bin/` directory.
- **Verification Command**: `command -v midicsv && midicsv tests/fixtures/sample_drums_bass.mid | head -n 10`
- **Rollback Command**: `brew uninstall midicsv`

### 2.3 Xcode (`sdef` CLI Tool)

- **Reason**: Optional only if you want to run `/usr/bin/sdef "/Applications/Logic Pro.app"` yourself (currently fails with `tool 'sdef' requires Xcode` on CommandLineTools-only hosts). Note that `Info.plist` inspection already proves Logic Pro `13.0.1` has no `.sdef` dictionary, so Xcode is NOT needed for `music-producer-agent`.
- **Exact Command**: `open "macappstore://apps.apple.com/app/id497799835"` (install Xcode from the App Store, then run `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer` if switching active developer dir).
- **System Change**: Installs `/Applications/Xcode.app` (~10+ GB) and optionally updates the active developer directory used by `xcrun` / `sdef`.
- **Verification Command**: `xcrun --find sdef && xcode-select -p`
- **Rollback Command**: `sudo xcode-select -s /Library/Developer/CommandLineTools` (and move `/Applications/Xcode.app` to Trash if no longer needed).

---

## 3. Recommended Logic Pro `Opt+K` Key Command Setup (Optional)

Because `.logikcs` files store opaque binary `LogicBinaryPreferences`, `logic-ax` prefers AX menu-bar invocation (`AXPress`). If you run live E2E tests frequently, verify your active preset in **Logic Pro > Key Commands > Edit Assignments (`Opt+K`)** and optionally assign dedicated shortcuts (avoiding conflicts) for:
- `Import MIDI File…` (`GMF_039_ImportMIDIFile`)
- `Create Summing Stack` (`KCE_382_CreateSumStack`)
- `Create Folder Stack` (`KCE_381_CreateFoldStack`)
