#!/bin/bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# Build a macOS .dmg installer for MiniSkydive (native Swift app + relocatable
# Python 3.12 for the host architecture + bundled runtime assets).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ROOT="$(cd "$APP_DIR/.." && pwd)"

ARCH="$(uname -m)"
VOL_NAME="${SKYDIVE_VOL_NAME:-MiniSkydive}"
APP_NAME="${SKYDIVE_APP_NAME:-MiniSkydive.app}"
OUT_DIR="$ROOT/dist"
DMG_NAME="${SKYDIVE_DMG_NAME:-MiniSkydive-macOS-${ARCH}.dmg}"
DMG_PATH="$OUT_DIR/$DMG_NAME"

source "$ROOT/scripts/package_assets.sh"

# Only use an explicit Apple Developer ID if provided via SKYDIVE_SIGN_ID;
# otherwise ad-hoc sign (`-`). Public distribution still needs Developer ID signing and notarization.
SIGN_ID="${SKYDIVE_SIGN_ID:-}"

echo "==> Step 1/5: Building Release app bundle"
"$SCRIPT_DIR/bundle.sh"

mkdir -p "$OUT_DIR"
STAGE="$(make_work_dir miniskydive-dmg)"
trap 'rm -rf "$STAGE"' EXIT

DMG_ROOT="$STAGE/dmg"
mkdir -p "$DMG_ROOT"

echo "==> Step 2/5: Staging $APP_NAME with self-contained relocatable Python 3.12 runtime"
DEST_APP="$DMG_ROOT/$APP_NAME"
cp -R "$APP_DIR/build/MiniSkydive.app" "$DEST_APP"

BACKEND_DIR="$DEST_APP/Contents/Resources/backend"
mkdir -p "$BACKEND_DIR"
stage_config "$BACKEND_DIR"

stage_assets "$BACKEND_DIR"
fetch_pinned "python-macos-$ARCH" "$STAGE/python-runtime.tar.gz"

tar -xzf "$STAGE/python-runtime.tar.gz" -C "$BACKEND_DIR"
EMBED_PY="$BACKEND_DIR/python/bin/python3"

# Build & install clean non-editable skydive_agent + runtime wheels into bundled site-packages
PKG_SRC="$STAGE/pkg_src"
mkdir -p "$PKG_SRC"
cp "$ROOT/LICENSE" "$PKG_SRC/"
stage_sources "$PKG_SRC"
assert_clean_package "$PKG_SRC"

PYPI_FALLBACK="https://pypi.tuna.tsinghua.edu.cn/simple"
"$EMBED_PY" -m pip install --quiet --disable-pip-version-check "$PKG_SRC" \
  || "$EMBED_PY" -m pip install --quiet --disable-pip-version-check -i "$PYPI_FALLBACK" "$PKG_SRC"

# Strip build-only packages, headers, Tcl/Tk, tests, and non-relocatable CLI script wrappers
"$EMBED_PY" -m pip uninstall -y --quiet pip setuptools wheel 2>/dev/null || true
rm -rf \
  "$BACKEND_DIR/python/include" \
  "$BACKEND_DIR/python/share/man" \
  "$BACKEND_DIR/python/lib/pkgconfig" \
  "$BACKEND_DIR/python/lib/tcl"* \
  "$BACKEND_DIR/python/lib/tk"* \
  "$BACKEND_DIR/python/lib/itcl"* \
  "$BACKEND_DIR/python/lib/thread"* \
  "$BACKEND_DIR/python/lib/libtcl"* \
  "$BACKEND_DIR/python/lib/libtk"* \
  "$BACKEND_DIR/python/lib/python3.12/tkinter" \
  "$BACKEND_DIR/python/lib/python3.12/idlelib" \
  "$BACKEND_DIR/python/lib/python3.12/turtledemo" \
  "$BACKEND_DIR/python/lib/python3.12/test" \
  "$BACKEND_DIR/python/lib/python3.12/ensurepip" \
  "$BACKEND_DIR/python/lib/python3.12/lib2to3" \
  "$BACKEND_DIR/python/lib/python3.12/config-"*

# Keep ONLY python3.12 binary and relative symlinks python3 / python in bin/ (no hardcoded shebang scripts)
find "$BACKEND_DIR/python/bin" -mindepth 1 -maxdepth 1 ! -name 'python*' -exec rm -f {} +
find "$BACKEND_DIR/python" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$BACKEND_DIR/python" -name '*.pyc' -delete
find "$BACKEND_DIR/python" -name '*.a' -delete
find "$BACKEND_DIR/python" -name 'direct_url.json' -delete
# The sounddevice macOS wheel also carries Windows DLLs, including optional ASIO builds.
find "$BACKEND_DIR/python" -path '*/_sounddevice_data/portaudio-binaries/*.dll' -delete

# Pre-compile deterministic relative .pyc bytecode BEFORE codesign so startup is instant
# and runtime (-B / PYTHONDONTWRITEBYTECODE=1) never mutates the signed .app bundle!
"$EMBED_PY" -m compileall -q -f -s "$BACKEND_DIR/python/lib/python3.12" "$BACKEND_DIR/python/lib/python3.12" || true

# Verify relocatability: ZERO Mach-O binary inside backend/python may link against /opt/homebrew, /usr/local, or /Users/*
echo "==> Step 3/5: Auditing Mach-O relocatability & signing nested binaries"
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then
    BAD_LINKS="$(otool -L "$f" | tail -n +2 | awk '{print $1}' | grep -E '^(/opt/homebrew|/usr/local|/Users/|/Library/Frameworks/Python)' || true)"
    if [ -n "$BAD_LINKS" ]; then
      echo "[ERR] Non-relocatable dylib link in $f:" >&2
      echo "$BAD_LINKS" >&2
      exit 1
    fi
    if [ -n "$SIGN_ID" ]; then
      codesign --force --options runtime --timestamp --entitlements "$APP_DIR/Resources/MiniSkydive.entitlements" --sign "$SIGN_ID" "$f"
    else
      codesign --force --entitlements "$APP_DIR/Resources/MiniSkydive.entitlements" --sign - "$f"
    fi
  fi
done < <(find "$BACKEND_DIR/python" -type f -print0)

# Sign the outer .app bundle cleanly and verify strict signature + Info.plist
if [ -n "$SIGN_ID" ]; then
  codesign --force --options runtime --timestamp --entitlements "$APP_DIR/Resources/MiniSkydive.entitlements" --sign "$SIGN_ID" "$DEST_APP"
else
  codesign --force --entitlements "$APP_DIR/Resources/MiniSkydive.entitlements" --sign - "$DEST_APP"
fi
codesign --verify --deep --strict "$DEST_APP"
plutil -lint "$DEST_APP/Contents/Info.plist" >/dev/null
test -s "$BACKEND_DIR/models/silero_vad.onnx"
if [ "${SKYDIVE_BUNDLE_SENSEVOICE:-1}" = "1" ]; then
  test -s "$BACKEND_DIR/models/sensevoice/model.int8.onnx"
  test -s "$BACKEND_DIR/models/sensevoice/tokens.txt"
fi

# Standard macOS DMG layout: App + Applications symlink + Quick Start note
ln -s /Applications "$DMG_ROOT/Applications"
cp "$ROOT/README.md" "$DMG_ROOT/"
cp "$BACKEND_DIR/LICENSE" "$BACKEND_DIR/THIRD_PARTY_NOTICES.md" "$BACKEND_DIR/UPSTREAMS.md" "$DMG_ROOT/"
cp -R "$BACKEND_DIR/licenses" "$DMG_ROOT/"
test -s "$DMG_ROOT/THIRD_PARTY_NOTICES.md"
test -s "$BACKEND_DIR/python/lib/python3.12/LICENSE.txt"

assert_clean_package "$DMG_ROOT" "$BACKEND_DIR/python"

cat > "$DMG_ROOT/Quick Start.txt" <<'TXT'
MiniSkydive — You Speak, I Act (macOS 14+)
===========================================

1. Drag "MiniSkydive.app" into "Applications".
2. Open MiniSkydive from Applications:
   - Self-contained runtime: Python 3.12, Silero VAD, and libraries are bundled
     inside MiniSkydive.app (no Xcode or Python install needed).
   - The bundled Python runtime is trimmed of headers, tests, Tcl/Tk, pip,
     setuptools, wheel, and build-only wrappers; licenses and notices are included.
   - Default builds bundle SenseVoice speech weights; if omitted, local ASR may
     download them on first use.
   - If macOS Gatekeeper prompts on first launch, right-click MiniSkydive.app
     and choose "Open".
3. Grant macOS permissions when prompted:
   - Screen Recording
   - Accessibility
   - Microphone
4. Click "API" in the menu bar (or Settings -> API & Model) to configure your
   OpenAI-compatible Vision LLM Base URL, Model, and API Key.
5. Self-built DMGs use ad-hoc signing unless SKYDIVE_SIGN_ID is provided;
   Apple Developer ID signing and notarization are required for distribution.

Shortcuts:
  Ctrl+Space  Mute / resume 7x24 voice listening
  Opt+Space   Show / hide the floating bar
  Opt+D       Toggle on-screen Metal drawing mode
  Esc         Clear screen ink / stop current task
  Esc x 2     Pause 7x24 session
TXT

if [ -f "$APP_DIR/Resources/AppIcon.icns" ]; then
  cp "$APP_DIR/Resources/AppIcon.icns" "$DMG_ROOT/.VolumeIcon.icns"
  if command -v SetFile >/dev/null 2>&1; then
    SetFile -a C "$DMG_ROOT" || true
  fi
fi

echo "==> Step 4/5: Creating compressed UDZO disk image -> $DMG_PATH"
rm -f "$DMG_PATH"
hdiutil create \
  -volname "$VOL_NAME" \
  -srcfolder "$DMG_ROOT" \
  -ov \
  -format UDZO \
  -imagekey zlib-level=9 \
  "$DMG_PATH"

echo "==> Step 5/5: Verifying disk image integrity"
hdiutil verify "$DMG_PATH"
SIZE="$(du -h "$DMG_PATH" | awk '{print $1}')"
SHA="$(shasum -a 256 "$DMG_PATH" | awk '{print $1}')"
echo "==> All-in-One DMG ready: $DMG_PATH ($SIZE)"
echo "    SHA-256: $SHA"
