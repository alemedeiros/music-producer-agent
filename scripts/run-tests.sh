#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "==> Building Swift bridges"
"${SCRIPT_DIR}/build-swift.sh"

export PYTHONPATH="${REPO_ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"

run_suite() {
  local suite_dir="$1"
  local label="$2"
  if [[ -d "${suite_dir}" ]] && find "${suite_dir}" -maxdepth 2 -name 'test_*.py' | grep -q .; then
    echo "==> Running ${label} (${suite_dir})"
    python3 -m unittest discover -s "${suite_dir}" -p 'test_*.py' -v
  else
    echo "==> Skipping ${label} (no test_*.py found in ${suite_dir})"
  fi
}

run_suite "tests/unit" "unit tests"
run_suite "tests/integration" "integration tests"
run_suite "tests/swift" "swift bridge tests"

TOP_TESTS=()
while IFS= read -r f; do
  TOP_TESTS+=("${f}")
done < <(find "tests" -maxdepth 1 -name 'test_*.py' | sort)
if [[ ${#TOP_TESTS[@]} -gt 0 ]]; then
  echo "==> Running tankb & midi-bridge tests (tests/)"
  python3 -m unittest -v "${TOP_TESTS[@]}"
fi

echo "==> All headless test suites passed."
