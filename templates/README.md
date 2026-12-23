# Templates

No Apple or third-party `.logicx` project bundles are redistributed in this repository.

- **Default template (`minimal.logicx` / `quickstart`)**: `src/logic_pro_agent/project.py` resolves Logic Pro's locally installed template directly from:
  `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Projects/Templates/Quickstart.logicx`
- **Custom template**: Pass `--template /path/to/your.logicx` to `scaffold` or `apply` (or set `"template"` in your `ProjectPlan` JSON) to clone any user-owned `.logicx` bundle without mutating its `ProjectData`.
- **Missing Logic Pro**: On hosts without Logic Pro installed (such as CI runners), template-dependent CLI commands exit with an actionable `FileNotFoundError`, and template-dependent tests skip cleanly.
