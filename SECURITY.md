# Security Policy

## Scope & Trust Model

`music-producer-agent` is a local macOS automation toolkit for Logic Pro. It makes no network calls and requires no elevated privileges.

- **Zero `sudo` / package-manager execution**: Runtime code and scripts never invoke `sudo`, `su`, `brew`, or modify system-level settings.
- **macOS TCC permissions (opt-in only)**:
  - **Headless commands** (`doctor`, `inspect`, `plugins`, `midi`, `preset export`, `scaffold`, `plan`, `apply --dry-run`) require **no** Accessibility, Input Monitoring, or Automation permissions.
  - **Live GUI/AX commands** (`build/logic-ax --inspect-ui`, `--execute`, `apply --execute`) check `AXIsProcessTrusted()` before performing any UI interaction and exit `2` with structured JSON remediation when untrusted.
  - See [docs/human-handoff.md](docs/human-handoff.md) for exact grant and rollback steps (`tccutil reset`).
- **Audio Unit safety**: `build/au-inspector list` enumerates Audio Units strictly via `AudioToolbox` metadata APIs and never calls `AudioComponentInstanceNew`. Only explicit single-unit `inspect` and `export-preset` commands instantiate the requested plug-in.
- **Project safety**:
  - Raw `ProjectData` chunks in `.logicx` bundles are strictly read-only.
  - The toolkit does not modify `~/Music/Logic/` by default or quit Logic Pro automatically; scratch outputs should stay in a dedicated temporary directory such as `$HOME/tmp/`.
- **Minimal AppleScript**: `scripts/logic-open.applescript` is restricted to Cocoa `activate` and `open` with absolute POSIX paths.

## Reporting a Vulnerability

Please do **not** open public GitHub issues for security vulnerabilities or suspected safety boundary bypasses (for example, TCC gate bypass, unsafe path handling, arbitrary command execution, or unintended mutation of user `.logicx` projects).

Instead, report vulnerabilities privately through **GitHub Security Advisories**:

- <https://github.com/alemedeiros/music-producer-agent/security/advisories/new>

Include:
1. A clear description of the issue and affected command/file.
2. Minimal reproduction steps on macOS (without attaching personal `.logicx` projects, commercial plug-in states, or TCC databases).
3. Expected vs. actual behavior and impact.

You should receive an initial acknowledgment on a best-effort basis (this is a personal open-source project). Fixes for confirmed issues will be released on `main` with a matching advisory update.
