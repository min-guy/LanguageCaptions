#!/bin/sh
# Launcher referenced by the native messaging manifest (Chrome starts it with a minimal env).
ENGINE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ENGINE_DIR" || exit 1
if [ -x .venv/bin/python ]; then exec .venv/bin/python -m app.native_host run; fi
exec uv run --offline python -m app.native_host run
