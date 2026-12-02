#!/bin/bash
export KMP_DUPLICATE_LIB_OK="TRUE"
export OMP_NUM_THREADS="1"

# Model is configured in ~/.jarvis/config.json ("model") and editable via the
# in-app Settings UI. (There is intentionally no GROQ_MODEL override here — the
# code reads the model from config, so an env var would be silently ignored.)

# Prefer the project venv if present, otherwise fall back to system python3.
if [ -x "$(dirname "$0")/venv/bin/python" ]; then
    exec "$(dirname "$0")/venv/bin/python" -m jarvis.main
else
    exec python3 -m jarvis.main
fi
