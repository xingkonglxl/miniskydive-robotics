@echo off
rem Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
setlocal
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERR] Virtual environment not found. Run windows\install_windows.bat first.
    exit /b 1
)

if not defined PORT_BRAIN set PORT_BRAIN=8790

set "MODE=--dry-run"
set "FRESH_FLAGS="
if not "%~2"=="" goto usage
if /I "%~1"=="--live" set "MODE=--live"
if not "%~1"=="" if /I not "%~1"=="%MODE%" goto usage

set "WAIT_COUNT=0"
:probe_port
".venv\Scripts\python.exe" -c "import sys; from skydive_agent.actions.client_safety import probe_backend_port; raise SystemExit(probe_backend_port(int(sys.argv[1])))" "%PORT_BRAIN%" >nul 2>&1
set "PORT_STATE=%ERRORLEVEL%"
if "%PORT_STATE%"=="0" goto launch_client
if "%PORT_STATE%"=="20" goto port_conflict
if not "%PORT_STATE%"=="10" (
    echo [ERR] Could not inspect port %PORT_BRAIN%.
    exit /b 1
)
if defined FRESH_FLAGS goto wait_for_backend

echo [MiniSkydive] Starting MiniSkydive Brain on http://127.0.0.1:%PORT_BRAIN% ...
start "MiniSkydive-Brain" /min ".venv\Scripts\python.exe" -m skydive_agent.cli serve --config config.toml --target windows --host 127.0.0.1 %MODE% --port %PORT_BRAIN%
set "FRESH_FLAGS=--owns-backend --fresh-backend"

:wait_for_backend
set /a WAIT_COUNT+=1
if %WAIT_COUNT% GTR 30 (
    echo [ERR] MiniSkydive local runtime did not become ready on 127.0.0.1:%PORT_BRAIN% after 30 attempts.
    exit /b 1
)
timeout /t 1 /nobreak >nul
goto probe_port

:port_conflict
echo [ERR] Port %PORT_BRAIN% is already in use by a service that is not a ready MiniSkydive backend.
exit /b 1

:launch_client
echo [MiniSkydive] Launching MiniSkydive Windows Floating Companion...
".venv\Scripts\python.exe" windows\miniskydive_win.py --url ws://127.0.0.1:%PORT_BRAIN%/v1/session %FRESH_FLAGS% %MODE%
exit /b %ERRORLEVEL%

:usage
echo Usage: start_windows.bat [--dry-run ^| --live]
exit /b 2
