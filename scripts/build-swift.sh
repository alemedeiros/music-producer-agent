#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUILD_DIR="${REPO_ROOT}/build"
SWIFTC="/usr/bin/swiftc"

if [[ ! -x "${SWIFTC}" ]]; then
  echo "error: ${SWIFTC} not found" >&2
  exit 1
fi

mkdir -p "${BUILD_DIR}"

"${SWIFTC}" -O -swift-version 6 \
  "${REPO_ROOT}/swift/au-inspector.swift" \
  -o "${BUILD_DIR}/au-inspector" \
  -framework AudioToolbox \
  -framework CoreFoundation \
  -framework Foundation

"${SWIFTC}" -O -swift-version 6 \
  "${REPO_ROOT}/swift/logic-ax.swift" \
  -o "${BUILD_DIR}/logic-ax" \
  -framework AppKit \
  -framework ApplicationServices \
  -framework CoreGraphics \
  -framework Foundation

"${SWIFTC}" -O -swift-version 6 \
  "${REPO_ROOT}/swift/midi-bridge.swift" \
  -o "${BUILD_DIR}/midi-bridge" \
  -framework CoreMIDI \
  -framework Foundation

chmod +x "${BUILD_DIR}/au-inspector" "${BUILD_DIR}/logic-ax" "${BUILD_DIR}/midi-bridge"

echo "Built:"
ls -lh "${BUILD_DIR}/au-inspector" "${BUILD_DIR}/logic-ax" "${BUILD_DIR}/midi-bridge"
