# MiniSkydive for Linux (x86_64)

> Modified by MiniSkydive Robotics Lab from [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5` ([Apache-2.0](../LICENSE)); local changes and selective `dcd095a` syncs are listed in [`UPSTREAMS.md`](../../UPSTREAMS.md). This repository publishes no prebuilt installer; upstream `.run`/`.tar.gz` builds do not contain these changes.

## Run from source

Requires Linux `x86_64` (X11, Wayland, or Xvfb), `curl`, and network access when dependencies or models are not cached. The installer uses Python 3.11+ with `venv` when present, otherwise it bootstraps `uv`. On Ubuntu/Debian:

```bash
# X11
sudo apt install -y python3 python3-venv python3-tk xdotool xclip libportaudio2 curl
# Wayland
sudo apt install -y python3 python3-venv python3-tk ydotool wtype wl-clipboard grim libportaudio2 curl
```

Wayland also requires compositor screen-capture permission and a configured `ydotool`/uinput backend; mixed XWayland windows may have limited input or capture support.

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
./linux/install_linux.sh
./linux/start_linux.sh
```

`start_linux.sh` defaults to rehearsal; pass `--live` to the script or installed launcher for real input. Installation uses `miniskydive/.venv`; first local ASR use may download SenseVoice. Silero VAD is optional and falls back to `energy`; pure offline use and fixed `20 ms` latency are not guaranteed.

Configure the vision service in **`⚙`** or `.env.local`. Settings are local **plaintext** in `$XDG_CONFIG_HOME/miniskydive/settings.json` (default `~/.config/miniskydive/settings.json`); changing the vision or ASR endpoint clears the corresponding key.

Optional [`linux/package_linux.sh`](../linux/package_linux.sh) requires Bash, Python 3, Go, `rsync`, `tar`, `curl`, `shasum`, and network access. It packages the bundled PNG icon directly. First launch of a self-built package may download Python or dependencies, and `dist/` artifacts are unsigned.
