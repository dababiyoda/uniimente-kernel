#!/usr/bin/env bash
# Turnkey dry-run installer for UNIIMENTE / GREG App (WO-0012).
# Safe by construction: LIVE=false, zero deletion, zero constitutional edits.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${GREG_VENV:-$HOME/.uniimente/venv}"
BODY_DIR="${GREG_HOME:-$HOME/.uniimente/greg}"
PYTHON_BIN="${PYTHON:-python3}"

if [[ "${GREG_LIVE:-false}" != "false" && "${GREG_LIVE:-false}" != "0" && "${GREG_LIVE:-false}" != "" ]]; then
  echo "ERROR: install_greg.sh refuses GREG_LIVE=${GREG_LIVE}; keep dry-run mode (LIVE=false)." >&2
  exit 2
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "ERROR: $PYTHON_BIN not found. Install Python 3.11+ first." >&2
  exit 1
fi

echo "[1/3] Preparing virtual environment at: $VENV_DIR"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

echo "[2/3] Installing Kernel boundary package and runtime dependencies..."
"$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV_DIR/bin/python" -m pip install -e "$REPO_ROOT" -r "$REPO_ROOT/requirements-dev.txt"

echo "[3/3] Ensuring GREG Body directory exists at: $BODY_DIR"
mkdir -p "$BODY_DIR"

echo ""
echo "Install complete (DRY-RUN, LIVE=false)."
echo "Launch the app with:"
echo "  GREG_VENV=\"$VENV_DIR\" GREG_HOME=\"$BODY_DIR\" \"$VENV_DIR/bin/python\" \"$REPO_ROOT/scripts/launch_greg_app.py\""
