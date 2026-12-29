# Shared release helpers and pinned build assets. SenseVoice checksums live in
# src/skydive_agent/audio/sensevoice.py because runtime downloads share them.

fail() {
  echo "[ERR] $*" >&2
  exit 1
}

if [ -n "${SKYDIVE_BUILD_CACHE:-}" ]; then
  CACHE_DIR="$SKYDIVE_BUILD_CACHE"
  CACHE_ROOT="$(dirname "$CACHE_DIR")"
elif [ -n "${XDG_CACHE_HOME:-}" ]; then
  CACHE_ROOT="$XDG_CACHE_HOME"
  CACHE_DIR="$CACHE_ROOT/miniskydive-build"
elif [ -n "${HOME:-}" ]; then
  CACHE_ROOT="$HOME/.cache"
  CACHE_DIR="$CACHE_ROOT/miniskydive-build"
else
  fail "Set HOME, XDG_CACHE_HOME, or SKYDIVE_BUILD_CACHE for build staging"
fi

make_work_dir() {
  local prefix="$1" base="${SKYDIVE_BUILD_TMP:-$CACHE_DIR/tmp}"
  mkdir -p "$base" || fail "Unable to create build staging directory: $base"
  mktemp -d "$base/${prefix}.XXXXXXXX" || fail "Unable to reserve a build staging directory"
}

# Only promote verified downloads into the cache.
fetch_checked() (
  file="$1" url="$2" sha="$3" candidate="$1"
  if [ ! -s "$file" ]; then
    candidate="$(mktemp "$file.part.XXXXXXXX")"
    trap 'rm -f "$candidate"' EXIT
    curl -fL --retry 3 --connect-timeout 15 --max-time 600 -o "$candidate" "$url" || exit 1
  fi
  if ! printf '%s  %s\n' "$sha" "$candidate" | shasum -a 256 -c -; then
    fail "SHA-256 mismatch for $file. Remove or restore the file."
  fi
  if [ "$candidate" != "$file" ]; then
    mv "$candidate" "$file"
  fi
)

# Use one manifest for all four platform builds.
fetch_pinned() {
  local key="$1" url sha cache
  case "$key" in
    silero-vad)
      cache="$CACHE_DIR/silero-v6.2.1.onnx"
      url="https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/src/silero_vad/data/silero_vad.onnx"
      sha="1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3" ;;
    uv-linux-x86_64)
      cache="$CACHE_DIR/uv-0.14.0-x86_64-unknown-linux-gnu.tar.gz"
      url="https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz"
      sha="5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9" ;;
    uv-windows-x86_64)
      cache="$CACHE_DIR/uv-0.14.0-x86_64-pc-windows-msvc.zip"
      url="https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
      sha="4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f" ;;
    python-macos-arm64)
      cache="$CACHE_DIR/cpython-3.12.16+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
      url="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
      sha="608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255" ;;
    python-macos-x86_64)
      cache="$CACHE_DIR/cpython-3.12.16+20261215-x86_64-apple-darwin-install_only_stripped.tar.gz"
      url="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-apple-darwin-install_only_stripped.tar.gz"
      sha="c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995" ;;
    sherpa-onnx-android)
      cache="$CACHE_DIR/sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
      url="https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
      sha="0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087" ;;
    *) fail "Unknown pinned asset: $key" ;;
  esac
  mkdir -p "$CACHE_DIR"
  fetch_checked "$cache" "$url" "$sha"
  cp "$cache" "$2"
}

# Reject literal secrets in the template, including quoted, dotted or inline TOML keys.
stage_config() {
  local file="$ROOT/config.example.toml"
  [ -s "$file" ] && [ ! -L "$file" ] || fail "Missing or linked clean config template"
  if grep -Eiq "(^|[^[:alnum:]_])((fallback_)?api_key(_value)?|token|access_token|secret|password|client_secret|auth_token)[\"']?[[:space:]]*=" "$file"; then
    fail "config.example.toml must not contain literal secret fields"
  fi
  cp "$file" "$1/config.toml"
}

# Transfer only Python sources and an explicit plugin allowlist.
stage_sources() {
  local dest="$1"
  local rel
  cp "$ROOT/pyproject.toml" "$ROOT/README.md" "$dest/"
  mkdir -p "$dest/src"
  rsync -r --prune-empty-dirs --exclude='.*' --exclude='__pycache__' --exclude='*.egg-info' \
    --include='*/' --include='*.py' --include='effort.html' --exclude='*' \
    "$ROOT/src/skydive_agent" "$dest/src/"
  [ "${2:-}" = plugin ] || return 0
  for rel in \
    install_plugin.sh install_plugin.ps1 \
    skydive-computer-use/plugin.json skydive-computer-use/mcp_config.json \
    skydive-computer-use/README.md skydive-computer-use/assets/logo.png \
    skydive-computer-use/rules/AGENTS.md \
    skydive-computer-use/skills/skydive-computer-use/SKILL.md
  do
    [ -f "$ROOT/plugin/$rel" ] && [ ! -L "$ROOT/plugin/$rel" ] || fail "Missing or linked plugin file: $rel"
    mkdir -p "$dest/plugin/$(dirname "$rel")"
    cp "$ROOT/plugin/$rel" "$dest/plugin/$rel"
  done
}

# Reject local state anywhere in an app-owned release tree. Installed Python
# packages are excluded by callers because their metadata and CA bundles vary.
assert_clean_package() {
  local hit
  local -a args=("$1")
  [ -z "${2:-}" ] || args+=(-path "$2" -prune -o)
  hit="$(find "${args[@]}" \( -type d \( -name .git -o -name .venv -o -name .ssh -o -name .aws -o -name .gnupg -o -name .cache -o -name keys -o -name secrets \) -o \
    -type f \( -name '.env*' -o -name '.netrc' -o -name '.pypirc' -o -name '.npmrc' -o \
      -name 'bridge*.json' -o -name 'bridge-token*' -o -name 'credentials*' -o -name 'settings.*' -o \
      -name 'secrets.*' -o -name '*.local.*' -o -name 'id_rsa*' -o -name 'id_ed25519*' -o \
      -name authorized_keys -o -name known_hosts -o -name '*.key' -o -name '*.pem' -o \
      -name '*.crt' -o -name '*.cer' -o -name '*.p12' -o -name '*.pfx' -o -name '*.jks' -o -name '*.kdbx' \) \) -print -quit)"
  [ -z "$hit" ] || fail "Refusing to package private/local file: ${hit#"$1"/}"
}

stage_assets() {
  local folder="$1" notices="${2:-$1}" license
  mkdir -p "$folder/models"
  mkdir -p "$notices/licenses"
  cp "$ROOT/LICENSE" "$ROOT/THIRD_PARTY_NOTICES.md" "$ROOT/../UPSTREAMS.md" "$notices/"
  for license in \
    Go-LICENSE.txt Go-PATENTS.txt ONNX-Runtime-LICENSE.txt PortAudio-LICENSE.txt \
    Python-3.12-LICENSE.txt SenseVoice-Model-LICENSE.md Silero-VAD-LICENSE.txt \
    sounddevice-LICENSE.txt uv-LICENSE-MIT.txt
  do
    [ -s "$ROOT/licenses/$license" ] && [ ! -L "$ROOT/licenses/$license" ] \
      || fail "Missing or linked license file: $license"
    cp "$ROOT/licenses/$license" "$notices/licenses/"
  done
  fetch_pinned silero-vad "$folder/models/silero_vad.onnx"
  if [ "${SKYDIVE_BUNDLE_SENSEVOICE:-1}" = 1 ]; then
    "${PYTHON_BIN:-python3}" "$ROOT/src/skydive_agent/audio/sensevoice.py" \
      "$CACHE_DIR/sensevoice" "$folder/models/sensevoice"
  fi
}

verify_desktop_package() {
  local folder="$1" file
  for file in \
    config.toml LICENSE README.md UPSTREAMS.md THIRD_PARTY_NOTICES.md \
    licenses/PortAudio-LICENSE.txt licenses/Go-LICENSE.txt models/silero_vad.onnx
  do
    test -s "$folder/$file" || fail "Desktop package is missing required file: $file"
  done
  if [ "${SKYDIVE_BUNDLE_SENSEVOICE:-1}" = 1 ]; then
    for file in models/sensevoice/model.int8.onnx models/sensevoice/tokens.txt; do
      test -s "$folder/$file" || fail "Desktop package is missing SenseVoice model: $file"
    done
  fi
}
