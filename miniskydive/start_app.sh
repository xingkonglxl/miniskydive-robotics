#!/bin/bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$ROOT/app/build/MiniSkydive.app"
CONFIG_FILE="${SKYDIVE_CONFIG_FILE:-$ROOT/config.toml}"
PORT_BRAIN="${PORT_BRAIN:-}"

[[ "$CONFIG_FILE" == "~/"* ]] && CONFIG_FILE="$HOME/${CONFIG_FILE#\~/}"
[[ "$CONFIG_FILE" == /* ]] || CONFIG_FILE="$PWD/$CONFIG_FILE"

usage() {
  cat <<'EOF'
Usage:
  ./start_app.sh [app]
  ./start_app.sh {brain|phone} [--dry-run | --live]
  ./start_phone.sh [--dry-run | --live]   # alias for phone mode
  ./start_app.sh {doctor|stop|help}

Commands:
  app     Build if needed and open MiniSkydive.app; Swift owns the backend and Drive switch.
  brain   Run the Python backend in the foreground (default: --dry-run).
  phone   Run the Android-target backend in the foreground (default: --dry-run).
          Open the printed /phone path on the loopback server to use it.
  doctor  Check local config, VAD, and permissions without network calls or secret output.
  stop    Quit this repository's MiniSkydive.app; Swift stops only the backend it owns.
          Stop foreground brain/phone processes with Ctrl+C.
  help    Show this help.

Flags:
  --dry-run  Disable real device actions (default).
  --live     Enable real device actions; brain and phone only.

Environment:
  SKYDIVE_CONFIG_FILE  Config path for brain, phone, and doctor.
  PORT_BRAIN           Optional loopback port override for brain/phone; config.toml otherwise decides.
EOF
}

fail() {
  local code="$1"
  shift
  echo "[ERR] $*" >&2
  [[ "$code" != 2 ]] || echo "Run '$0 --help' for usage." >&2
  exit "$code"
}

need_venv() {
  [[ -x "$ROOT/.venv/bin/python" && -x "$ROOT/.venv/bin/skydive-agent" ]] ||
    fail 1 "Python environment not installed yet. Run: ./install.sh"
}

need_config() {
  [[ -f "$CONFIG_FILE" && -r "$CONFIG_FILE" ]] ||
    fail 2 "Config file not found or unreadable: $CONFIG_FILE"
}

validate_port() {
  [[ -z "$PORT_BRAIN" ]] && return 0
  if [[ ! "$PORT_BRAIN" =~ ^[0-9]{1,5}$ ]] || ((10#$PORT_BRAIN < 1 || 10#$PORT_BRAIN > 65535)); then
    fail 2 "PORT_BRAIN must be an integer from 1 to 65535."
  fi
}

run_backend() {
  local target="$1" display="backend" flag="--dry-run"
  shift
  [[ $# -le 1 ]] || fail 2 "Specify at most one of --dry-run or --live."
  case "${1:-}" in
    "") ;;
    --dry-run|--live) flag="$1" ;;
    *) fail 2 "Unsupported $target option: $1" ;;
  esac
  [[ "$target" == "phone" ]] && display="Android backend"

  need_venv
  need_config
  validate_port
  cd "$ROOT"

  local -a args=(serve --config "$CONFIG_FILE" --host 127.0.0.1)
  [[ -n "$PORT_BRAIN" ]] && args+=(--port "$PORT_BRAIN")
  [[ "$target" == "phone" ]] && args+=(--target android)
  echo "[..] Starting $display in ${flag#--} mode on loopback."
  [[ "$target" == "phone" ]] && echo "[..] Phone console path: /phone"
  exec "$ROOT/.venv/bin/skydive-agent" "${args[@]}" "$flag"
}

run_doctor() {
  [[ $# -eq 0 ]] || fail 2 "doctor accepts no arguments."
  need_venv
  need_config
  cd "$ROOT"
  "$ROOT/.venv/bin/python" - "$CONFIG_FILE" <<'PY'
import sys
from skydive_agent.actions.executor import check_macos_permissions
from skydive_agent.audio.vad import make_vad
from skydive_agent.config import load_config

cfg = load_config(sys.argv[1])
def state(value: object) -> str:
    return "present" if value else "missing"

print("Launcher default: dry-run (use --live to enable real actions)")
print("Config dry_run:", cfg.agent.dry_run)
print("LLM:", cfg.llm.dialect, cfg.llm.model, f"key={state(cfg.llm.api_key())}",
      f"fallback_configured={bool(cfg.llm.fallback_base_url)}")
print("ASR:", cfg.asr.mode, cfg.asr.model, f"key={state(cfg.asr.api_key())}")
print("Local VAD:", make_vad(cfg.vad).backend_name)
perms = check_macos_permissions()
print("Permissions:", f"screen_recording={perms.get('screen_recording')}",
      f"accessibility={perms.get('accessibility')}", f"quartz_available={perms.get('quartz_available')}")
PY
}

run_stop() {
  [[ $# -eq 0 ]] || fail 2 "stop accepts no arguments."
  need_venv
  cd "$ROOT"
  "$ROOT/.venv/bin/python" - "$APP" <<'PY'
import sys
from pathlib import Path
try:
    from AppKit import NSRunningApplication
except Exception as exc:
    print(f"[ERR] PyObjC AppKit is unavailable ({exc}); quit MiniSkydive from its menu.", file=sys.stderr)
    raise SystemExit(1)

target = Path(sys.argv[1]).resolve()
apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_("ai.miniskydive.app")
matches = [app for app in apps if app.bundleURL() and Path(app.bundleURL().path()).resolve() == target]
if not matches:
    print("[INFO] This repository's MiniSkydive.app is not running.")
    raise SystemExit(0)
results = [app.terminate() for app in matches]
if not all(results):
    print("[WARN] macOS did not accept the quit request; quit MiniSkydive from its menu.", file=sys.stderr)
    raise SystemExit(1)
print("[OK] Requested this repository's MiniSkydive.app to quit.")
PY
}

[[ $# -gt 0 ]] || set -- app
MODE="$1"
shift

if [[ $# -eq 1 && ( "$1" == "-h" || "$1" == "--help" ) ]]; then
  case "$MODE" in app|brain|phone|doctor|stop) usage; exit 0 ;; esac
fi

case "$MODE" in
  -h|--help|help)
    [[ $# -eq 0 ]] || fail 2 "help accepts no arguments."
    usage
    ;;
  app)
    [[ $# -eq 0 ]] || fail 2 "app accepts no flags; use the Drive switch in MiniSkydive.app."
    [[ -z "${SKYDIVE_CONFIG_FILE:-}" ]] ||
      fail 2 "app uses saved app settings; SKYDIVE_CONFIG_FILE applies to brain, phone, and doctor."
    need_venv
    need_config
    if [[ ! -d "$APP" ]]; then
      echo "[..] Building MiniSkydive.app..."
      "$ROOT/app/scripts/bundle.sh"
    fi
    echo "[OK] Opening MiniSkydive.app; Swift will manage its backend and saved settings."
    open "$APP"
    ;;
  brain|phone) run_backend "$MODE" "$@" ;;
  doctor) run_doctor "$@" ;;
  stop) run_stop "$@" ;;
  *) fail 2 "Unknown command: $MODE" ;;
esac
