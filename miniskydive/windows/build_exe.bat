@echo off
rem Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
setlocal
cd /d "%~dp0"

echo [MiniSkydive] Building the client-only Windows companion bundle with PyInstaller...
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else if exist "..\.venv\Scripts\python.exe" (
    set "PY=..\.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

set "ICON_ARG="
if exist "assets\MiniSkydive.ico" set "ICON_ARG=--icon=assets\MiniSkydive.ico"

if exist "windows\miniskydive_win.py" (
    set "ENTRY=windows\miniskydive_win.py"
) else (
    set "ENTRY=miniskydive_win.py"
)

if not exist "%ENTRY%" (
    echo [ERR] Windows client entry point not found: %ENTRY%
    exit /b 1
)

"%PY%" -m pip install pyinstaller mss
if not "%ERRORLEVEL%"=="0" (
    echo [ERR] Failed to install PyInstaller and mss. Check pip and network access.
    exit /b 1
)

rem Only replace the last successful build after checking the new output.
set "STAGE=dist\client-%RANDOM%-%RANDOM%"
mkdir "%STAGE%" || exit /b 1
"%PY%" -m PyInstaller --noconfirm --clean --noconsole --onefile --distpath "%STAGE%" --name MiniSkydive %ICON_ARG% "%ENTRY%"
if not "%ERRORLEVEL%"=="0" (
    echo [ERR] PyInstaller failed to build dist\MiniSkydive.exe.
    exit /b 1
)
"%PY%" -c "from pathlib import Path; import sys; p=Path(sys.argv[1]); sys.exit(not (p.is_file() and p.stat().st_size))" "%STAGE%\MiniSkydive.exe"
if not "%ERRORLEVEL%"=="0" (
    echo [ERR] PyInstaller did not produce a nonempty executable.
    exit /b 1
)
move /y "%STAGE%\MiniSkydive.exe" "dist\MiniSkydive.exe" >nul || exit /b 1
rmdir "%STAGE%"

echo [OK] Client-only Python companion ready at dist\MiniSkydive.exe.
echo      Start the backend separately or use the full MiniSkydive launcher.
exit /b 0
