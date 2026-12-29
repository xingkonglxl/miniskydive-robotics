# MiniSkydive for Windows 10/11 (x64)

> Modified by MiniSkydive Robotics Lab from [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5` ([Apache-2.0](../LICENSE)); local changes and selective `dcd095a` syncs are listed in [`UPSTREAMS.md`](../../UPSTREAMS.md). This repository publishes no prebuilt Windows installers; upstream `.exe`/`.zip` downloads do not contain these changes.

## Run from source

From `cmd.exe` on Windows 10/11 (x64), clone the current source:

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
```

```bat
windows\install_windows.bat
windows\start_windows.bat
```

The batch installer requires **Python 3.11+ on `PATH`** (`uv` alone is not accepted) and uses `miniskydive\.venv`. `start_windows.bat` defaults to rehearsal; pass `--live` to the script or installed launcher for real input. First installation may download Python packages and optional Silero VAD; SenseVoice may also download its model on first local ASR use. Missing or unloadable Silero falls back to `energy`; pure offline use and fixed `20 ms` latency are not guaranteed.

Configure an OpenAI-compatible vision service in **`⚙`** or `.env.local`. `%LOCALAPPDATA%\MiniSkydive\settings.json` stores keys as local **plaintext**, not in Windows Credential Manager. Changing the vision or ASR endpoint clears the corresponding key.

Optional packaging via [`windows/package_windows.sh`](../windows/package_windows.sh) needs Bash, Python 3, `rsync`, `zip`/`unzip`, `curl`, `shasum`, network access for pinned assets, and Go for native launchers. The build converts the bundled 256×256 PNG icon with Python's standard library. Self-built packages may download Python or dependencies on first launch; `dist/` outputs are unsigned.
