#!/usr/bin/env bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# One-step setup for MiniSkydive on Linux (Ubuntu / Debian / Fedora / Arch).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

if [ -f "$ROOT/runtime/bootstrap.sh" ]; then
  exec bash "$ROOT/runtime/bootstrap.sh"
fi

echo "==> Setting up MiniSkydive Linux virtual environment..."
PYTHON_BIN=""
for cand in python3.12 python3.11 python3; do
  if "$cand" -c 'import ensurepip, sys, venv; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PYTHON_BIN="$cand"
    break
  fi
done

if [ -n "$PYTHON_BIN" ]; then
  "$PYTHON_BIN" -m venv "$ROOT/.venv"
  "$ROOT/.venv/bin/python" -m pip install --upgrade pip
  "$ROOT/.venv/bin/python" -m pip install -e "$ROOT" mss
elif command -v uv >/dev/null 2>&1; then
  uv venv --python 3.12 "$ROOT/.venv"
  uv pip install --python "$ROOT/.venv/bin/python" -e "$ROOT" mss
else
  echo "[ERR] Install Python 3.11+ with venv (python3-venv on Debian/Ubuntu) or install uv, then rerun this script." >&2
  exit 1
fi

date -Iseconds > "$ROOT/.venv/.miniskydive_linux_ready"
echo "[OK] MiniSkydive Linux environment ready."
