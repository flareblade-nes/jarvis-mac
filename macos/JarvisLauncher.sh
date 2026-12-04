#!/bin/bash
set -euo pipefail

export KMP_DUPLICATE_LIB_OK="TRUE"
export OMP_NUM_THREADS="1"

project_root="$(cd "$(dirname "$0")/../../../.." && pwd)"

# This Apple Event asks macOS to show Jarvis's Automation permission prompt.
osascript -e 'tell application "System Events" to get name' >/dev/null 2>&1 || true

if [ -x "$project_root/venv/bin/python" ]; then
    exec "$project_root/venv/bin/python" -m jarvis.main
else
    exec python3 -m jarvis.main
fi
