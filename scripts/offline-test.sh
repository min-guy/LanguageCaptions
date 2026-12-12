#!/usr/bin/env bash
# Offline engine test harness (PRODUCTION_PLAN §A13.3).
# Runs the engine test suite inside a network namespace with no network,
# except tests explicitly marked `download` (which are deselected here).
#
# Dependencies are synced *before* entering the namespace, because uv needs
# the network to install them; the tests themselves never get it.
set -euo pipefail

cd "$(dirname "$0")/../engine"
uv sync --frozen 2>/dev/null || uv sync

exec unshare -rn -- bash -c '
  set -euo pipefail
  ip link set lo up 2>/dev/null || true
  # Sanity check: there must be no route out.
  if python3 -c "import socket; socket.create_connection((\"1.1.1.1\", 53), timeout=2)" 2>/dev/null; then
    echo "offline-test: network is reachable inside the namespace, aborting" >&2
    exit 1
  fi
  export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 UV_OFFLINE=1
  uv run --offline --no-sync pytest -m "not download" "$@"
' offline-test "$@"
