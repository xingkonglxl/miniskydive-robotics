#!/bin/bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
# Build credential-free Windows 10/11 App distributions (`dist/MiniSkydive-Windows-x64.zip`).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="$ROOT/dist"
ZIP_NAME="${SKYDIVE_WIN_ZIP_NAME:-MiniSkydive-Windows-x64.zip}"
ZIP_PATH="$OUT_DIR/$ZIP_NAME"
EXE_NAME="${SKYDIVE_WIN_EXE_NAME:-MiniSkydive-Windows-x64-Setup.exe}"
EXE_PATH="$OUT_DIR/$EXE_NAME"
PYTHON_BIN="${PYTHON_BIN:-}"
source "$ROOT/scripts/package_assets.sh"
if [ -z "$PYTHON_BIN" ]; then
  for candidate in "$ROOT/.venv/bin/python" python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import pathlib' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi
if [ -z "$PYTHON_BIN" ]; then
  echo "[ERR] Python 3 is required to normalize Windows package scripts" >&2
  exit 1
fi


mkdir -p "$OUT_DIR"
STAGE="$(make_work_dir miniskydive-win)"
trap 'rm -rf "$STAGE"' EXIT

PKG="$STAGE/MiniSkydive-Windows"
mkdir -p "$PKG/assets" "$PKG/runtime" "$PKG/windows"

# Copy clean source and the credential-free template (never the developer's config.toml)
stage_config "$PKG"
stage_sources "$PKG" plugin
cp "$ROOT/windows/miniskydive_win.py" "$PKG/windows/miniskydive_win.py"
cp "$ROOT/windows/install_windows.bat" "$PKG/windows/install_windows.bat"
cp "$ROOT/windows/start_windows.bat" "$PKG/windows/start_windows.bat"
cp "$ROOT/windows/build_exe.bat" "$PKG/build_exe.bat"

stage_assets "$PKG"

# Bundle a specific uv release for first launch.
fetch_pinned uv-windows-x86_64 "$STAGE/uv-windows.zip"
unzip -qo "$STAGE/uv-windows.zip" -d "$PKG/runtime"

"$PYTHON_BIN" - "$ROOT/app/Resources/BrandMark.png" "$PKG/assets/MiniSkydive.ico" <<'PY'
import struct
import sys
from pathlib import Path

png = Path(sys.argv[1]).read_bytes()
width, height = struct.unpack(">II", png[16:24])
if png[:8] != b"\x89PNG\r\n\x1a\n" or (width, height) != (256, 256):
    raise SystemExit("BrandMark.png must be a 256x256 PNG")
# ICO supports a PNG image directly on Windows Vista and newer.
header = struct.pack("<HHH", 0, 1, 1)
entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
Path(sys.argv[2]).write_bytes(header + entry + png)
PY

# Self-bootstrapping PowerShell runtime provisioner (system Python 3.11+ or Python 3.12 via uv)
cat > "$PKG/runtime/bootstrap.ps1" <<'PS1'
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$ReadyStamp = Join-Path $Root ".venv\.miniskydive_win_ready"

$RuntimeReady = $false
if ((Test-Path $ReadyStamp) -and (Test-Path $VenvPy)) {
    try {
        & $VenvPy -c "import skydive_agent, mss" | Out-Null
        $RuntimeReady = ($LASTEXITCODE -eq 0)
    } catch { $RuntimeReady = $false }
}
if ($RuntimeReady) { exit 0 }
Remove-Item $ReadyStamp -Force -ErrorAction SilentlyContinue

Write-Host "==> MiniSkydive first-launch setup (Windows 10/11)..." -ForegroundColor Cyan
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Fail([string]$Message) {
    [Console]::Error.WriteLine("[ERR] $Message")
    exit 1
}

# Fast path: if Python 3.11+ is already installed on Windows, build .venv directly without needing GitHub access
$SysPy = $null
foreach ($cand in @("py -3.12", "py -3.11", "python")) {
    try {
        $ver = Invoke-Expression "$cand -c `"import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}' if sys.version_info >= (3,11) else '')`"" 2>$null
        if ($ver) { $SysPy = $cand; break }
    } catch {}
}

if ($SysPy -and !(Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "[..] Using system Python ($SysPy) to create isolated environment..."
    Invoke-Expression "$SysPy -m venv `"$Root\.venv`""
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $VenvPy)) {
        Fail "Unable to create the isolated Python environment"
    }
    & $VenvPy -m pip install --timeout 15 --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" --upgrade pip
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[..] pip upgrade skipped; continuing with the installed pip version." -ForegroundColor Yellow
    }
    & $VenvPy -m pip install --timeout 20 --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" -e $Root mss
    if ($LASTEXITCODE -ne 0) {
        & $VenvPy -m pip install --timeout 25 -e $Root mss
        if ($LASTEXITCODE -ne 0) {
            Fail "Failed to install MiniSkydive Python dependencies"
        }
    }
} else {
    $env:UV_HTTP_TIMEOUT = "25"
    $FoundUv = Get-ChildItem -Path (Join-Path $Root "runtime") -Recurse -Filter "uv.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!(Get-Command uv -ErrorAction SilentlyContinue) -and !$FoundUv) {
        Fail "uv is missing from the bundled runtime"
    }
    $UvCmd = if ($FoundUv) { $FoundUv.FullName } else { "uv" }

    & $UvCmd venv --allow-existing --python 3.12 (Join-Path $Root ".venv")
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $VenvPy)) {
        $env:UV_PYTHON_INSTALL_MIRROR = "https://gh-proxy.com/https://github.com/astral-sh/python-build-standalone/releases/download"
        & $UvCmd venv --allow-existing --python 3.12 (Join-Path $Root ".venv")
        if ($LASTEXITCODE -ne 0 -or !(Test-Path $VenvPy)) {
            Fail "Failed to create Python 3.12 with uv"
        }
    }
    & $UvCmd pip install --python $VenvPy --index-url "https://pypi.tuna.tsinghua.edu.cn/simple" -e $Root mss
    if ($LASTEXITCODE -ne 0) {
        & $UvCmd pip install --python $VenvPy -e $Root mss
        if ($LASTEXITCODE -ne 0) {
            Fail "Failed to install MiniSkydive Python dependencies"
        }
    }
}

$ImportOk = $false
try {
    & $VenvPy -c "import skydive_agent, mss" | Out-Null
    $ImportOk = ($LASTEXITCODE -eq 0)
} catch { $ImportOk = $false }
if (!$ImportOk) {
    Fail "MiniSkydive runtime did not import after installation"
}
Set-Content -Path $ReadyStamp -Value (Get-Date -Format o)
Write-Host "[OK] MiniSkydive runtime ready!" -ForegroundColor Green
PS1

# Windowless double-click GUI App launcher (`MiniSkydive.vbs`)
cat > "$PKG/MiniSkydive.vbs" <<'VBS'
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root

modeFlag = " --dry-run"
phoneMode = False
seenMode = False
If WScript.Arguments.Named.Count > 0 Then ShowUsage
For Each arg In WScript.Arguments
    Select Case LCase(arg)
        Case "--live", "--dry-run"
            If seenMode Then ShowUsage
            seenMode = True
            modeFlag = " " & LCase(arg)
        Case "--phone"
            If phoneMode Then ShowUsage
            phoneMode = True
        Case Else
            ShowUsage
    End Select
Next

readyStamp = root & "\.venv\.miniskydive_win_ready"
pyw = root & "\.venv\Scripts\pythonw.exe"
py = root & "\.venv\Scripts\python.exe"
probeCmd = """" & py & """ -c ""from skydive_agent.actions.client_safety import probe_backend_port; raise SystemExit(probe_backend_port(8790))"""

hidden = 0
If Not fso.FileExists(readyStamp) Or Not fso.FileExists(py) Then hidden = 1
rc = sh.Run("powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & root & "\runtime\bootstrap.ps1""", hidden, True)
If rc <> 0 Then
    MsgBox "MiniSkydive runtime setup failed (exit " & rc & "). Check the connection or run windows\install_windows.bat.", 16, "MiniSkydive"
    WScript.Quit 1
End If

target = "windows"
If phoneMode Then target = "android"
freshFlag = ""
ownsFlag = ""
clientTarget = ""
If phoneMode Then clientTarget = " --target android"

For attempt = 0 To 40
    portState = sh.Run(probeCmd, 0, True)
    If portState = 0 Then Exit For
    If portState = 20 Then
        MsgBox "Port 8790 is occupied by a service that is not a ready MiniSkydive backend.", 16, "MiniSkydive"
        WScript.Quit 1
    ElseIf portState <> 10 Then
        MsgBox "Could not inspect port 8790 (exit " & portState & ").", 16, "MiniSkydive"
        WScript.Quit 1
    End If
    If attempt = 0 Then
        sh.Run """" & pyw & """ -m skydive_agent.cli serve --config """ & root & "\config.toml"" --target " & target & " --host 127.0.0.1 --port 8790" & modeFlag, 0, False
        freshFlag = " --fresh-backend"
        If Not phoneMode Then ownsFlag = " --owns-backend"
    End If
    WScript.Sleep 500
Next
If portState <> 0 Then
    MsgBox "MiniSkydive local backend did not become ready on 127.0.0.1:8790.", 16, "MiniSkydive"
    WScript.Quit 1
End If

' Launch floating companion bar + click-through overlay
sh.Run """" & pyw & """ """ & root & "\windows\miniskydive_win.py"" --url ws://127.0.0.1:8790/v1/session" & freshFlag & ownsFlag & clientTarget & modeFlag, 0, False
WScript.Quit 0

Sub ShowUsage
    MsgBox "Usage: MiniSkydive.vbs [--dry-run | --live] [--phone]", 48, "MiniSkydive"
    WScript.Quit 2
End Sub
VBS

# 1-click Desktop Shortcut creator with MiniSkydive.ico
cat > "$PKG/Create Desktop Shortcut.vbs" <<'SC'
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
desktop = sh.SpecialFolders("Desktop")
Set lnk = sh.CreateShortcut(desktop & "\MiniSkydive.lnk")
If fso.FileExists(root & "\MiniSkydive.exe") Then
    lnk.TargetPath = root & "\MiniSkydive.exe"
Else
    lnk.TargetPath = "wscript.exe"
    lnk.Arguments = """" & root & "\MiniSkydive.vbs"""
End If
lnk.WorkingDirectory = root
lnk.IconLocation = root & "\assets\MiniSkydive.ico,0"
lnk.Description = "MiniSkydive — Real-Time Voice & Vision Desktop + Phone Agent"
lnk.Save
MsgBox "Desktop shortcut 'MiniSkydive' created!", 64, "MiniSkydive"
SC

# 1-click Android Phone Mode launcher on Windows
cat > "$PKG/Start Phone Mode (Android ADB).bat" <<'PH'
@echo off
setlocal
cd /d "%~dp0"

set "MODE=--dry-run"
if not "%~2"=="" goto usage
if /I "%~1"=="--live" set "MODE=--live"
if not "%~1"=="" if /I not "%~1"=="%MODE%" goto usage

if not exist "MiniSkydive.exe" goto vbs_launch
"MiniSkydive.exe" --phone %MODE%
exit /b %ERRORLEVEL%
:vbs_launch
wscript.exe //nologo "MiniSkydive.vbs" --phone %MODE%
if errorlevel 1 exit /b %ERRORLEVEL%
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8790/phone"
exit /b 0

:usage
echo Usage: Start Phone Mode ^(Android ADB^).bat [--dry-run ^| --live]
exit /b 2
PH

cat > "$PKG/Quick Start (Windows & Phone).txt" <<'TXT'
MiniSkydive for Windows 10/11 & Android Phone
=============================================

1. Double-click "MiniSkydive.vbs" to launch MiniSkydive!
   - Setup uses an installed Python 3.11+ if detected and uv is not on PATH. Otherwise uv finds or downloads
     Python 3.12. Both paths create an isolated .venv and may require network access for dependencies.
   - Double-click "Create Desktop Shortcut.vbs" anytime to pin MiniSkydive to your Desktop.
2. Click the "⚙" Settings button on the bottom Floating Bar to configure:
   - Your OpenAI-compatible Vision LLM Base URL, Model ID, and API Key
   - Speech Recognition: Local SenseVoice-Small int8 (bundled by default; if omitted, it may download on first use) or Remote ASR API
   - Control Target: Windows Desktop OR Android Phone (USB / Wi-Fi ADB)
3. To control an Android Phone directly:
   - Enable "USB Debugging" on your Android phone and connect by USB.
   - For wireless ADB on Android 11+, open Wireless debugging on the phone, then run
     `adb pair <ip>:<pairing-port>` followed by `adb connect <ip>:<debug-port>`,
     using the ports shown on that screen and approving the debugging prompt.
   - On older Android versions, enable TCP/IP ADB on a port configured for your device,
     then run `adb connect <ip>:<port>` with that same port.
   - Switch Control Target to "Android Phone (ADB)" in Settings (or run "Start Phone Mode (Android ADB).bat").
4. Optional: Run "build_exe.bat" after setup to build a PyInstaller bundle of the Python companion at dist\MiniSkydive.exe.
   This client-only bundle requires a running backend and does not replace the full native MiniSkydive.exe launcher,
   which starts both the backend and client.
5. Launchers start in rehearsal mode. For real desktop control, run `wscript "MiniSkydive.vbs" --live`;
   for phone control, run "Start Phone Mode (Android ADB).bat" with `--live`.
TXT

# Convert .bat/.vbs/.ps1/.txt to Windows CRLF line endings
"$PYTHON_BIN" - "$PKG" <<'PY'
import sys
from pathlib import Path
pkg = Path(sys.argv[1])
for ext in ("*.bat", "*.vbs", "*.ps1", "Quick Start*.txt"):
    for p in pkg.rglob(ext):
        data = p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        p.write_bytes(data)
PY

# Cross-compile native Windows x86-64 GUI executable `MiniSkydive.exe` (windowless subsystem)
if command -v go >/dev/null 2>&1; then
  echo "==> Cross-compiling native Windows x86-64 GUI launcher MiniSkydive.exe ..."
  (
    cd "$SCRIPT_DIR/launcher"
    CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -trimpath -ldflags="-s -w -H=windowsgui" -o "$PKG/MiniSkydive.exe" ./cmd/launcher
  )
fi
verify_desktop_package "$PKG"
assert_clean_package "$PKG"

rm -f "$ZIP_PATH"
(
  cd "$STAGE"
  zip -qry "$ZIP_PATH" "MiniSkydive-Windows"
)

SIZE="$(du -h "$ZIP_PATH" | awk '{print $1}')"
SHA="$(shasum -a 256 "$ZIP_PATH" | awk '{print $1}')"
echo "==> Windows portable zip ready: $ZIP_PATH ($SIZE)"
echo "    SHA-256: $SHA"

# Cross-compile single-file self-extracting native Windows x86-64 installer `MiniSkydive-Windows-x64-Setup.exe`
if command -v go >/dev/null 2>&1; then
  PAYLOAD_EMBED="$SCRIPT_DIR/launcher/cmd/installer/payload.zip"
  cp "$ZIP_PATH" "$PAYLOAD_EMBED"
  trap 'rm -f "$PAYLOAD_EMBED"; rm -rf "$STAGE"' EXIT
  (
    cd "$SCRIPT_DIR/launcher"
    CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -tags embed_payload -trimpath -ldflags="-s -w" -o "$EXE_PATH" ./cmd/installer
    # Build host-native twin of the exact same installer binary and execute real extraction smoke test!
    CGO_ENABLED=0 go build -tags embed_payload -o "$STAGE/verify_installer_host" ./cmd/installer
  )
  VERIFY_DIR="$STAGE/extracted_verify"
  "$STAGE/verify_installer_host" --extract-to "$VERIFY_DIR"
  test -f "$VERIFY_DIR/MiniSkydive.exe"
  test -f "$VERIFY_DIR/windows/miniskydive_win.py"
  test -f "$VERIFY_DIR/assets/MiniSkydive.ico"
  verify_desktop_package "$VERIFY_DIR"
  rm -f "$PAYLOAD_EMBED"

  EXE_SIZE="$(du -h "$EXE_PATH" | awk '{print $1}')"
  EXE_SHA="$(shasum -a 256 "$EXE_PATH" | awk '{print $1}')"
  echo "==> Windows standalone Setup.exe ready: $EXE_PATH ($EXE_SIZE)"
  echo "    SHA-256: $EXE_SHA"
fi
