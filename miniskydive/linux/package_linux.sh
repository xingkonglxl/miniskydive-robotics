#!/usr/bin/env bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# Build credential-free Linux x86_64 distributions with pinned assets:
#   1) dist/MiniSkydive-Linux-x86_64.tar.gz (portable archive)
#   2) dist/MiniSkydive-Linux-x86_64.run    (one-click self-extracting installer + .desktop launcher)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="$ROOT/dist"
TAR_NAME="${SKYDIVE_LINUX_TAR_NAME:-MiniSkydive-Linux-x86_64.tar.gz}"
TAR_PATH="$OUT_DIR/$TAR_NAME"
RUN_NAME="${SKYDIVE_LINUX_RUN_NAME:-MiniSkydive-Linux-x86_64.run}"
RUN_PATH="$OUT_DIR/$RUN_NAME"

source "$ROOT/scripts/package_assets.sh"

mkdir -p "$OUT_DIR"
STAGE="$(make_work_dir miniskydive-linux)"
trap 'rm -rf "$STAGE"' EXIT

PKG="$STAGE/MiniSkydive-Linux"
mkdir -p "$PKG/assets" "$PKG/runtime" "$PKG/linux"

# 1. Copy clean source and the credential-free template (never the developer's config.toml)
stage_config "$PKG"
stage_sources "$PKG" plugin
cp "$ROOT/linux/miniskydive_linux.py" "$PKG/linux/miniskydive_linux.py"
cp "$ROOT/linux/install_linux.sh" "$PKG/linux/install_linux.sh"
cp "$ROOT/linux/start_linux.sh" "$PKG/linux/start_linux.sh"
chmod +x "$PKG/linux/install_linux.sh" "$PKG/linux/start_linux.sh"

stage_assets "$PKG"

# Bundle a specific uv release for first launch.
fetch_pinned uv-linux-x86_64 "$STAGE/uv-linux.tar.gz"
tar -xzf "$STAGE/uv-linux.tar.gz" -C "$PKG/runtime"

cp "$ROOT/app/Resources/BrandMark.png" "$PKG/assets/miniskydive.png"

# 4. Self-bootstrapping Linux runtime provisioner
cat > "$PKG/runtime/bootstrap.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV_PY="$ROOT/.venv/bin/python"
READY_STAMP="$ROOT/.venv/.miniskydive_linux_ready"

if [ -f "$READY_STAMP" ] && [ -x "$VENV_PY" ] \
  && "$VENV_PY" -c 'import skydive_agent, mss' >/dev/null 2>&1; then
  exit 0
fi
rm -f "$READY_STAMP"

echo "==> MiniSkydive first-launch setup (Linux x86_64)..."

UV_BIN="$(find "$ROOT/runtime" -type f -name uv -perm -111 2>/dev/null | head -n 1 || true)"
if [ -z "$UV_BIN" ] && command -v uv >/dev/null 2>&1; then
  UV_BIN="$(command -v uv)"
fi

SYS_PY=""
for cand in python3.12 python3.11 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys, tkinter; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      SYS_PY="$cand"
      break
    fi
  fi
done

if [ -n "$SYS_PY" ] && "$SYS_PY" -m venv --help >/dev/null 2>&1 && [ -z "$UV_BIN" ]; then
  "$SYS_PY" -m venv "$ROOT/.venv"
  "$VENV_PY" -m pip install --timeout 20 --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" --upgrade pip || true
  "$VENV_PY" -m pip install --timeout 25 --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" -e "$ROOT" mss \
    || "$VENV_PY" -m pip install --timeout 30 -e "$ROOT" mss
else
  if [ -z "$UV_BIN" ]; then
    echo "[ERR] uv is missing from the bundled runtime" >&2
    exit 1
  fi
  export UV_HTTP_TIMEOUT=25
  if [ -n "$SYS_PY" ]; then
    "$UV_BIN" venv --allow-existing --python "$SYS_PY" "$ROOT/.venv" \
      || "$UV_BIN" venv --allow-existing --python-preference only-managed --python 3.12 "$ROOT/.venv"
  else
    "$UV_BIN" venv --allow-existing --python-preference only-managed --python 3.12 "$ROOT/.venv" || {
      export UV_PYTHON_INSTALL_MIRROR="https://gh-proxy.com/https://github.com/astral-sh/python-build-standalone/releases/download"
      "$UV_BIN" venv --allow-existing --python-preference only-managed --python 3.12 "$ROOT/.venv"
    }
  fi
  if ! "$UV_BIN" pip install --python "$VENV_PY" --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" -e "$ROOT" mss; then
    "$UV_BIN" pip install --python "$VENV_PY" -e "$ROOT" mss
  fi
fi

"$VENV_PY" -c 'import skydive_agent, mss'
date -Iseconds > "$READY_STAMP"
echo "[OK] MiniSkydive Linux runtime ready!"
SH
chmod +x "$PKG/runtime/bootstrap.sh"

# 5. Cross-compile static native Linux x86_64 ELF launcher `MiniSkydive`
echo "==> Cross-compiling native Linux x86_64 launcher MiniSkydive ..."
(
  cd "$ROOT/linux/launcher"
  CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o "$PKG/MiniSkydive" ./cmd/launcher
)
chmod +x "$PKG/MiniSkydive"
verify_desktop_package "$PKG"
assert_clean_package "$PKG"

# 6. Build portable .tar.gz archive
rm -f "$TAR_PATH" "$RUN_PATH"
COPYFILE_DISABLE=1 tar -C "$STAGE" -czf "$TAR_PATH" "MiniSkydive-Linux"
TAR_SHA="$(shasum -a 256 "$TAR_PATH" | awk '{print $1}')"
echo "==> Linux portable archive ready: $TAR_PATH ($(du -h "$TAR_PATH" | awk '{print $1}'))"
echo "    SHA-256: $TAR_SHA"

# 7. Build single-file self-extracting `.run` installer (`MiniSkydive-Linux-x86_64.run`)
cat > "$STAGE/installer_header.sh" <<EOF
#!/usr/bin/env bash
# MiniSkydive Self-Extracting Linux x86_64 Installer
set -euo pipefail

EXPECTED_SHA256="$TAR_SHA"
INSTALL_DIR="\${MINISKYDIVE_INSTALL_DIR:-}"
NO_LAUNCH=0

while [ \$# -gt 0 ]; do
  case "\$1" in
    --target)
      [ \$# -ge 2 ] || { echo "[ERROR] --target requires a directory." >&2; exit 2; }
      INSTALL_DIR="\$2"
      shift 2
      ;;
    --no-launch)
      NO_LAUNCH=1
      shift
      ;;
    --help|-h)
      echo "Usage: \$0 [--target <install_dir>] [--no-launch]"
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: \$1" >&2
      echo "Usage: \$0 [--target <install_dir>] [--no-launch]" >&2
      exit 2
      ;;
  esac
done

if [ -z "\$INSTALL_DIR" ]; then
  if [ -n "\${XDG_DATA_HOME:-}" ]; then
    INSTALL_DIR="\$XDG_DATA_HOME/MiniSkydive"
  elif [ -n "\${HOME:-}" ]; then
    INSTALL_DIR="\$HOME/.local/share/MiniSkydive"
  else
    echo "[ERROR] Set HOME or XDG_DATA_HOME, or pass --target <install_dir>." >&2
    exit 2
  fi
fi

INSTALL_PARENT="\$(dirname "\$INSTALL_DIR")"
mkdir -p "\$INSTALL_PARENT"
INSTALL_PARENT="\$(cd "\$INSTALL_PARENT" && pwd -P)"
INSTALL_DIR="\$INSTALL_PARENT/\$(basename "\$INSTALL_DIR")"
ARCHIVE_LINE="\$(awk '/^__MINISKYDIVE_PAYLOAD_BELOW__\$/ {print NR + 1; exit 0;}' "\$0")"
TMP_WORK="\$(mktemp -d "\$INSTALL_PARENT/.miniskydive-install.XXXXXXXX")"
trap 'rm -rf "\$TMP_WORK"' EXIT
TMP_TGZ="\$TMP_WORK/payload.tar.gz"

tail -n +"\$ARCHIVE_LINE" "\$0" > "\$TMP_TGZ"
if command -v sha256sum >/dev/null 2>&1; then
  ACTUAL_SHA="\$(sha256sum "\$TMP_TGZ" | awk '{print \$1}')"
elif command -v shasum >/dev/null 2>&1; then
  ACTUAL_SHA="\$(shasum -a 256 "\$TMP_TGZ" | awk '{print \$1}')"
else
  echo "[ERROR] Install sha256sum or shasum to verify the installer." >&2
  exit 1
fi

if [ "\$ACTUAL_SHA" != "\$EXPECTED_SHA256" ]; then
  echo "[ERROR] Payload SHA-256 mismatch (\$ACTUAL_SHA != \$EXPECTED_SHA256)" >&2
  exit 1
fi

echo "==> Installing MiniSkydive into \$INSTALL_DIR ..."
mkdir -p "\$INSTALL_DIR"
tar -xzf "\$TMP_TGZ" --strip-components=1 -C "\$INSTALL_DIR"
chmod +x "\$INSTALL_DIR/MiniSkydive" "\$INSTALL_DIR/runtime/bootstrap.sh" "\$INSTALL_DIR/linux/start_linux.sh"

if [ "\$NO_LAUNCH" != "1" ]; then
  [ -n "\${HOME:-}" ] || { echo "[ERROR] Set HOME to install shortcuts, or pass --no-launch." >&2; exit 2; }
  BIN_DIR="\$HOME/.local/bin"
  APP_DIR="\${XDG_DATA_HOME:-\$HOME/.local/share}/applications"
  mkdir -p "\$BIN_DIR" "\$APP_DIR"
  ln -sf "\$INSTALL_DIR/MiniSkydive" "\$BIN_DIR/miniskydive"
  cat > "\$APP_DIR/miniskydive.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=MiniSkydive
Comment=7x24 Full-Duplex Desktop & Mobile AI Companion
Exec="\$INSTALL_DIR/MiniSkydive"
Icon=\$INSTALL_DIR/assets/miniskydive.png
Terminal=false
Categories=Utility;Accessibility;Development;
StartupNotify=false
DESKTOP
  chmod +x "\$APP_DIR/miniskydive.desktop"
  echo "[OK] Installed CLI symlink: \$BIN_DIR/miniskydive"
  echo "[OK] Installed desktop entry: \$APP_DIR/miniskydive.desktop"
  if [ "\$(uname -s)" = "Linux" ]; then
    echo "==> Launching MiniSkydive..."
    "\$INSTALL_DIR/MiniSkydive"
  fi
fi

echo "[OK] MiniSkydive extracted cleanly to \$INSTALL_DIR"
exit 0
__MINISKYDIVE_PAYLOAD_BELOW__
EOF

cat "$STAGE/installer_header.sh" "$TAR_PATH" > "$RUN_PATH"
chmod +x "$RUN_PATH"

# Verify `.run` self-extracting installer integrity right now
VERIFY_DIR="$STAGE/verify_extract"
"$RUN_PATH" --target "$VERIFY_DIR" --no-launch
test -x "$VERIFY_DIR/MiniSkydive"
test -f "$VERIFY_DIR/linux/miniskydive_linux.py"
test -f "$VERIFY_DIR/runtime/bootstrap.sh"
verify_desktop_package "$VERIFY_DIR"

RUN_SHA="$(shasum -a 256 "$RUN_PATH" | awk '{print $1}')"
echo "==> Linux standalone .run installer ready: $RUN_PATH ($(du -h "$RUN_PATH" | awk '{print $1}'))"
echo "    SHA-256: $RUN_SHA"
