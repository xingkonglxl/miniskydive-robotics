#!/usr/bin/env bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# Start MiniSkydive local brain & native Linux Floating Companion.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

if [ -x "$ROOT/MiniSkydive" ] && [ "$(uname -s)" = "Linux" ]; then
  exec "$ROOT/MiniSkydive" "$@"
fi

RUN_MODE=""
for arg in "$@"; do
  case "$arg" in
    --live|--dry-run)
      if [[ -n "$RUN_MODE" && "$RUN_MODE" != "$arg" ]]; then
        echo "[ERROR] Choose only one of --dry-run or --live." >&2
        exit 2
      fi
      RUN_MODE="$arg" ;;
  esac
done

if [ ! -x "$ROOT/.venv/bin/python" ]; then
  bash "$ROOT/linux/install_linux.sh"
fi

PORT="${SKYDIVE_PORT:-8790}"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1

FRESH_FLAGS=""
BRAIN_PID=""
while :; do
  PORT_STATE=0
  "$ROOT/.venv/bin/python" -c \
    'import sys; from skydive_agent.actions.client_safety import probe_backend_port; raise SystemExit(probe_backend_port(int(sys.argv[1])))' \
    "$PORT" || PORT_STATE=$?
  case "$PORT_STATE" in
    0) break ;;
    10) ;;
    20) echo "[ERROR] Port ${PORT} is occupied by a service that is not a ready MiniSkydive backend." >&2; exit 1 ;;
    *) echo "[ERROR] Could not inspect port ${PORT}." >&2; exit 1 ;;
  esac
  if [ -n "$BRAIN_PID" ]; then
    if (( SECONDS >= DEADLINE )) || ! kill -0 "$BRAIN_PID" 2>/dev/null; then
      echo "[ERROR] MiniSkydive brain failed to start on 127.0.0.1:${PORT}. Recent log:" >&2
      tail -n 25 "$ROOT/runs/brain.log" >&2 || true
      exit 1
    fi
    sleep 0.25
    continue
  fi

  umask 077
  mkdir -p "$ROOT/runs"
  nohup "$ROOT/.venv/bin/python" -m skydive_agent.cli serve \
    --config "$ROOT/config.toml" --target linux "${RUN_MODE:---dry-run}" --host 127.0.0.1 --port "$PORT" \
    >>"$ROOT/runs/brain.log" 2>&1 &
  BRAIN_PID=$!
  trap 'kill "$BRAIN_PID" 2>/dev/null || true' EXIT
  DEADLINE=$((SECONDS + 30))
  FRESH_FLAGS="--owns-backend --fresh-backend"
done

exec "$ROOT/.venv/bin/python" "$ROOT/linux/miniskydive_linux.py" \
  --url "ws://127.0.0.1:${PORT}/v1/session" $FRESH_FLAGS "$@"
