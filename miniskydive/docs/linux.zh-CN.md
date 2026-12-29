# MiniSkydive Linux (x86_64) 使用指南

> 本指南由 MiniSkydive Robotics Lab 基于 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5`（[Apache-2.0](../LICENSE)）修改；改动及选择性 `dcd095a` 同步范围见 [`UPSTREAMS.md`](../../UPSTREAMS.md)。本仓库不发布预编译 Linux 安装包，上游 `.run`/`.tar.gz` 不包含这些改动。

## 从源码运行

需要 Linux `x86_64`（X11、Wayland 或 Xvfb）、`curl`，依赖或模型无缓存时还需联网。安装脚本优先使用 Python 3.11+ 与 `venv`，否则自动引导 `uv`。Ubuntu/Debian 依赖：

```bash
# X11
sudo apt install -y python3 python3-venv python3-tk xdotool xclip libportaudio2 curl
# Wayland
sudo apt install -y python3 python3-venv python3-tk ydotool wtype wl-clipboard grim libportaudio2 curl
```

Wayland 还需授予桌面截屏权限并配置 `ydotool`/uinput；XWayland 混合窗口的输入与截图能力可能受限。

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
./linux/install_linux.sh
./linux/start_linux.sh
```

`start_linux.sh` 默认演练；给脚本或安装后的启动器传入 `--live` 才启用真实操作。安装脚本使用 `miniskydive/.venv`；首次本地 ASR 可能下载 SenseVoice。Silero VAD 为可选后端，缺失或加载失败会退化为 `energy`，不保证纯离线或固定 `20 ms` 延迟。

在 **`⚙`** 或 `.env.local` 配置视觉服务。设置以本机**明文**保存于 `$XDG_CONFIG_HOME/miniskydive/settings.json`（默认 `~/.config/miniskydive/settings.json`）；更换视觉 URL 或远程 ASR 地址会清除对应的旧密钥。

可选 [`linux/package_linux.sh`](../linux/package_linux.sh) 需要 Bash、Python 3、Go、`rsync`、`tar`、`curl`、`shasum` 及联网；构建时会直接打包随附 PNG 图标。自构建包首次启动也可能联网安装 Python 或依赖，`dist/` 产物未签名。
