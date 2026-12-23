#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOGIC_AX="${REPO_ROOT}/build/logic-ax"

cd "${REPO_ROOT}"

if [[ ! -x "${LOGIC_AX}" ]]; then
  echo "==> build/logic-ax missing; building Swift bridges"
  "${SCRIPT_DIR}/build-swift.sh"
fi

PERM_JSON="$("${LOGIC_AX}" --check-permissions)"
echo "==> TCC preflight:"
echo "${PERM_JSON}"

TRUSTED="$(
  PERM_JSON="${PERM_JSON}" python3 <<'EOF'
import json, os
data = json.loads(os.environ["PERM_JSON"])
print("true" if data.get("accessibility_trusted") else "false")
EOF
)"

if [[ "${TRUSTED}" != "true" ]]; then
  cat <<'EOF'

SKIPPED: Live Logic Pro E2E GUI tests require macOS Accessibility permission.
Remediation:
  1. Open System Settings > Privacy & Security > Accessibility.
  2. Enable your terminal host or the stable built runner (build/logic-ax).
  3. Under Privacy & Security > Automation, allow control of Logic Pro and System Events.
  4. Re-run: ./scripts/run-e2e-gui-tests.sh
EOF
  exit 0
fi

export PYTHONPATH="${REPO_ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
echo "==> Running live E2E GUI tests (tests/e2e_gui)"
python3 -m unittest discover -s tests/e2e_gui -p 'test_*.py' -v
