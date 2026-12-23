# Contributing to `music-producer-agent`

Thanks for your interest in contributing. This is a small, personal-first toolkit built with minimal dependencies, so contributions should stay focused, portable, and easy to review.

## Development Setup (macOS)

1. Install **Xcode Command Line Tools** (`xcode-select --install`) and **Python 3.10+**. Full Xcode and Homebrew are not required.
2. Clone the repository and build the native Swift 6 helpers:
   ```bash
   git clone https://github.com/alemedeiros/music-producer-agent.git
   cd music-producer-agent
   ./scripts/build-swift.sh
   ```
3. Run the headless test suite before opening a PR:
   ```bash
   ./scripts/run-tests.sh
   ```
   Optional live GUI tests require macOS Accessibility permission (see [docs/human-handoff.md](docs/human-handoff.md)) and Logic Pro set to the English UI locale:
   ```bash
   ./scripts/run-e2e-gui-tests.sh
   ```

## Hard Boundaries for Pull Requests

- **No Apple or commercial binaries**: Never commit `.logicx` bundles, Apple `Quickstart.logicx` copies, commercial plug-in presets/states (`.aupreset`, `.cst`, `.patch`), or personal audio/MIDI media. Unit tests must build synthetic fixtures in temporary directories.
- **No personal data or machine paths**: Avoid hardcoded home directories, emails, hostnames, or hardware-specific assumptions in code, tests, and docs.
- **Stock Apple AUs in defaults**: Default fixtures and required tests must run on a clean macOS installation without paid or third-party plug-ins (use `DLSMusicDevice`, `AUSampler`, `AUDynamicsProcessor`, or skip cleanly when an optional plug-in is absent).
- **Zero third-party Python dependencies**: Keep `src/logic_pro_agent/` pure Python 3 stdlib only (`requires-python >=3.10`), and keep `swift/` compiling with `/usr/bin/swiftc -O -swift-version 6` using Command Line Tools only.
- **Read-only `ProjectData`**: Never mutate raw Logic Pro `ProjectData` binary chunks.
- **Dual-surface docs**: When changing CLI flags, behavior, templates, or scripts, update both human docs (`README.md`, `QUICKSTART.md`, `docs/`) and agent docs (`AGENTS.md`, `GEMINI.md`, `skills/logic-pro-agent/SKILL.md`).

## Branch & Pull Request Workflow

1. Fork the repository and create a feature branch from `main`.
2. Make focused commits and ensure `./scripts/run-tests.sh` passes locally.
3. Open a Pull Request describing the change, how you tested it, and whether it touches headless or live GUI/AX behavior.
4. Keep PRs small and avoid unrelated formatting churn.

All contributions are licensed under the [MIT License](LICENSE).
