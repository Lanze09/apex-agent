#!/usr/bin/env bash
# Apex Agent — setup and start script
# Usage: bash start.sh [--port 8766] [--debug]

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV="$SCRIPT_DIR/.venv"

# ── Create venv if missing ─────────────────────────────────────────────────
if [[ ! -f "$VENV/bin/python" ]]; then
  echo "[apex-agent] Creating virtual environment..."
  python3 -m venv "$VENV" || python3 -m venv --without-pip "$VENV"

  if [[ ! -f "$VENV/bin/pip" ]]; then
    echo "[apex-agent] Bootstrapping pip..."
    curl -sSf https://bootstrap.pypa.io/get-pip.py | "$VENV/bin/python"
  fi
fi

PY="$VENV/bin/python"
PIP="$VENV/bin/pip"

# ── Install / upgrade dependencies ────────────────────────────────────────
echo "[apex-agent] Installing dependencies..."
"$PIP" install --quiet -r "$SCRIPT_DIR/requirements.txt"

# ── Start server ───────────────────────────────────────────────────────────
# PYTHONPATH includes the project root so apex_mcp/ (bundled at root) is importable.
# Python auto-adds src/ to sys.path when running src/server.py.
echo "[apex-agent] Starting server..."
PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" "$SCRIPT_DIR/src/server.py" "$@"
