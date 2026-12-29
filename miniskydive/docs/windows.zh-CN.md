# MiniSkydive Windows 10/11 (x64) 使用指南

> 本指南由 MiniSkydive Robotics Lab 基于 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5`（[Apache-2.0](../LICENSE)）修改；改动及选择性 `dcd095a` 同步范围见 [`UPSTREAMS.md`](../../UPSTREAMS.md)。本仓库不发布预编译 Windows 安装包，上游 `.exe`/`.zip` 不包含这些改动。

## 从源码运行

在 Windows 10/11（x64）的 `cmd.exe` 中克隆当前源码：

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
```

```bat
windows\install_windows.bat
windows\start_windows.bat
```

批处理安装脚本要求 **`PATH` 中已有 Python 3.11+**（仅安装 `uv` 不行），环境位于 `miniskydive\.venv`。`start_windows.bat` 默认演练；给脚本或安装后的启动器传入 `--live` 才启用真实操作。首次安装可能联网下载 Python 包和可选 Silero VAD；新检出的源码首次本地 ASR 也可能下载 SenseVoice。Silero 缺失或加载失败会退化为 `energy`，不保证纯离线或固定 `20 ms` 延迟。

在 **`⚙`** 或 `.env.local` 配置 OpenAI 兼容视觉服务。`%LOCALAPPDATA%\MiniSkydive\settings.json` 以本机**明文**保存密钥，不使用 Windows 凭据管理器；更换视觉 URL 或远程 ASR 地址会清除对应的旧密钥。

可选 [`windows/package_windows.sh`](../windows/package_windows.sh) 需要 Bash、Python 3、`rsync`、`zip`/`unzip`、`curl`、`shasum`、联网获取固定资源及构建原生启动器的 Go；构建时会用 Python 标准库把随包 256×256 PNG 图标转换为 ICO。自构建包首次启动也可能联网安装 Python 或依赖，`dist/` 产物未签名。
