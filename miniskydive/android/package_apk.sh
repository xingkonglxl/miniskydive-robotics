#!/bin/bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# Build and unit-test the self-contained standalone Android debug APK
# (dist/MiniSkydive-Android-debug.apk) with bundled offline Silero VAD +
# SenseVoice-Small int8 + sherpa-onnx ARM64 JNI (zero runtime download).
# Production release signing must be configured externally by the distributor.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="$ROOT/dist"
APK_OUT="$OUT_DIR/MiniSkydive-Android-debug.apk"

source "$ROOT/scripts/package_assets.sh"
TOOLCHAIN_DIR="${SKYDIVE_ANDROID_TOOLCHAIN:-$CACHE_ROOT/miniskydive-android-toolchain}"

if [ -d "$TOOLCHAIN_DIR/jdk17" ]; then
  export JAVA_HOME="$TOOLCHAIN_DIR/jdk17"
  export PATH="$JAVA_HOME/bin:$PATH"
fi
if [ -d "$TOOLCHAIN_DIR/android-sdk" ]; then
  export ANDROID_HOME="$TOOLCHAIN_DIR/android-sdk"
  export ANDROID_SDK_ROOT="$ANDROID_HOME"
fi

GRADLE_BIN="${GRADLE_BIN:-$TOOLCHAIN_DIR/gradle-8.7/bin/gradle}"
if ! command -v "$GRADLE_BIN" >/dev/null 2>&1; then
  GRADLE_BIN="gradle"
fi

mkdir -p "$OUT_DIR" "$SCRIPT_DIR/app/libs"

echo "==> Step 1/3: Staging sherpa-onnx 2.0.4 ARM64 AAR & offline SenseVoice-Small + Silero VAD models"
fetch_pinned sherpa-onnx-android \
  "$SCRIPT_DIR/app/libs/sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
ASSETS="$SCRIPT_DIR/app/src/main/assets"
SKYDIVE_BUNDLE_SENSEVOICE=1 stage_assets "$ASSETS" "$ASSETS/models"
assert_clean_package "$ASSETS"

test -s "$SCRIPT_DIR/app/src/main/assets/models/silero_vad.onnx"
test -s "$SCRIPT_DIR/app/src/main/assets/models/sensevoice/model.int8.onnx"
test -s "$SCRIPT_DIR/app/src/main/assets/models/sensevoice/tokens.txt"

echo "==> Step 2/3: Running Android unit tests & packaging Debug APK"
(
  cd "$SCRIPT_DIR"
  "$GRADLE_BIN" --no-daemon testDebugUnitTest assembleDebug
)

BUILT_APK="$SCRIPT_DIR/app/build/outputs/apk/debug/app-debug.apk"
cp "$BUILT_APK" "$APK_OUT"

echo "==> Step 3/3: Verifying debug APK signature & bundled offline speech models"
APKSIGNER="${ANDROID_HOME:-$TOOLCHAIN_DIR/android-sdk}/build-tools/34.0.0/apksigner"
if [ -x "$APKSIGNER" ]; then
  "$APKSIGNER" verify --verbose "$APK_OUT"
fi

# Assert bundled native ARM64 JNI + offline ONNX models exist inside the final debug APK
APK_TOC="$(unzip -l "$APK_OUT")"
grep -q "lib/arm64-v8a/libsherpa-onnx-jni.so" <<<"$APK_TOC"
grep -q "assets/models/silero_vad.onnx" <<<"$APK_TOC"
grep -q "assets/models/sensevoice/model.int8.onnx" <<<"$APK_TOC"
grep -q "assets/models/sensevoice/tokens.txt" <<<"$APK_TOC"
grep -q "assets/models/THIRD_PARTY_NOTICES.md" <<<"$APK_TOC"
grep -q "assets/models/licenses/SenseVoice-Model-LICENSE.md" <<<"$APK_TOC"

SIZE="$(du -h "$APK_OUT" | awk '{print $1}')"
SHA="$(shasum -a 256 "$APK_OUT" | awk '{print $1}')"
echo "==> Standalone Android debug APK ready (testing only; release signing is external): $APK_OUT ($SIZE)"
echo "    SHA-256: $SHA"
