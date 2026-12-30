<div align="center">
  <a href="https://github.com/xingkonglxl/miniskydive-robotics"><img src="assets/banner.png" width="100%" alt="MiniSkydive — 对 OpenAI Skydive 的开源探索" /></a>
  <p><strong>You Speak, I Act</strong> — 开源的 Skydive 风格桌面 Agent</p>
  <p><strong>macOS · Windows · Linux · Android Phone · MCP/Skill</strong></p>
  <p>
    <a href="https://github.com/xingkonglxl/miniskydive-robotics/tree/main/miniskydive"><img src="https://img.shields.io/badge/macOS-source-0ea5e9?style=flat-square&logo=apple&logoColor=white" alt="macOS 源码" /></a>
    <a href="docs/windows.zh-CN.md"><img src="https://img.shields.io/badge/Windows-source-0078d4?style=flat-square&logo=windows11&logoColor=white" alt="Windows 源码" /></a>
    <a href="docs/linux.zh-CN.md"><img src="https://img.shields.io/badge/Linux-source-f59e0b?style=flat-square&logo=linux&logoColor=white" alt="Linux 源码" /></a>
    <a href="docs/phone.zh-CN.md"><img src="https://img.shields.io/badge/Phone-source-65a30d?style=flat-square&logo=android&logoColor=white" alt="Android 源码" /></a>
    <br />
    <a href="plugin/skydive-computer-use"><img src="https://img.shields.io/badge/Plugin%20%26%20Skill-MCP%20%2F%20SKILL.md-7c3aed?style=flat-square" alt="MCP Plugin & Skill" /></a>
    <a href="#开放模型配置url--model--token"><img src="https://img.shields.io/badge/API-HTTP%20VLM%20%C2%B7%20OpenAI%20Realtime%20%C2%B7%20Gemini%20Live-334155?style=flat-square" alt="HTTP VLM & Realtime API" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-475569?style=flat-square" alt="Apache-2.0 License" /></a>
  </p>

  <p>
    <a href="README.md">English</a> &nbsp;|&nbsp; <strong>简体中文</strong>
  </p>
</div>

> **MiniSkydive Robotics Lab 修改说明：** 当前 `miniskydive/` 目录基于
> [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5`
> （[Apache-2.0](LICENSE)），包含本地改动，选择性同步至上游 `3c226be`；具体范围见
> [`UPSTREAMS.md`](../UPSTREAMS.md)。本仓库不发布已签名或预编译的桌面端/Android 安装包，
> 上游二进制和演示素材也不包含这些改动。

<p align="center">
  <a href="https://xingkonglxl.github.io/miniskydive-robotics/">在线机械臂仿真</a> &nbsp;|&nbsp; <a href="https://github.com/xingkonglxl/miniskydive-robotics">当前仓库</a> &nbsp;|&nbsp; <a href="https://miniskydive.github.io">上游主页</a> &nbsp;|&nbsp; <a href="https://youtu.be/d3icdHYXgNI">上游演示视频（中文）</a> &nbsp;|&nbsp; <a href="https://youtu.be/8TUHeB0NAtU">上游演示视频（英文）</a>
</p>
<p align="center">
  
https://github.com/user-attachments/assets/1f8a1316-9ca6-4552-9b19-08eb231611d2

</p>

<p align="center">
  <b>🔊 请开启声音，以享受完整体验!</b>
</p>

<br />

<p align="center">
  <img src="assets/framework.zh-CN.svg" alt="MiniSkydive 核心能力" width="100%" />
</p>

<br />

## 方法架构

<p align="center">
  <img src="assets/method.zh-CN.svg" alt="MiniSkydive 方法架构图" width="100%" />
</p>

- **实时流式交互**：持续监听语音与屏幕变化，可在一句话尚未说完时提前动作，也可随时打断。
- **快执行 + 慢思考**：快模式优先立即执行桌面操作与回复；慢思考模式可核验结果、回溯较早画面，并在后台继续记录。
- **Computer Memory**：开启后可按时间段回溯已经记录的屏幕与对话内容。仓库默认配置关闭持久桌面记忆、启动恢复和 shell 工具。

<br />

## 开放模型配置（URL / Model / Token）

可通过匹配的协议方言或本地适配器连接 **OpenAI 兼容 HTTP 视觉大模型**、**OpenAI Realtime 双向 WebSocket 接口**与 **Google Gemini Live 原生实时音视频流接口**，并提供可开关的**虚拟 AI 鼠标光标（`↖ AI` 平滑滑行指示器）**：

| 配置方式 | 使用方法 |
| :--- | :--- |
| **桌面端 App 界面（`macOS` / `Windows` / `Linux`）** | 点击悬浮栏右侧 **`⚙`**（或 macOS **Settings → API &amp; Model**）→ 选择 **HTTP VLM**、**OpenAI HTTP**、**OpenAI Realtime** 或 **Gemini Live**，填写服务配置 → **Save &amp; Apply** |
| **本地 `.env.local`** | `cp -n .env.example .env.local` 并配置 `SKYDIVE_API_BASE_URL`、`SKYDIVE_MODEL`、`SKYDIVE_API_TOKEN`（已被 Git 忽略） |
| **项目 [`config.toml`](config.toml)** | 本地开发配置；发布脚本只复制无凭据的 [`config.example.toml`](config.example.toml) |
| **运行时 HTTP 接口** | 无需重启，通过 `GET` / `POST http://127.0.0.1:8790/v1/config` 动态热切换 |

```bash
# 示例 1：常规 HTTP 视觉推理模型（/v1/chat/completions）+ 虚拟 AI 鼠标
curl -X POST http://127.0.0.1:8790/v1/config \
  -H "Content-Type: application/json" \
  -d '{
    "dialect": "deepseek",
    "url": "https://api.example.com/v1",
    "model": "your-vision-model",
    "token": "sk-your-vision-llm-api-key",
    "virtual_cursor": true,
    "asr": { "mode": "local" }
  }'

# 示例 2：全双工 OpenAI Realtime 接口（切换 Gemini Live 还需填写对应的 WS URL、模型与密钥）
curl -X POST http://127.0.0.1:8790/v1/config \
  -H "Content-Type: application/json" \
  -d '{
    "dialect": "openai_realtime",
    "url": "wss://api.openai.com/v1/realtime",
    "model": "gpt-4o-realtime-preview",
    "token": "sk-your-openai-api-key",
    "virtual_cursor": true
  }'
```

> **模型与协议说明：**
> - **HTTP 视觉推理大模型（`dialect: "deepseek"` 或 `"openai"`）**：发送 `image_url` 图像输入，但各网关的扩展字段与流式行为存在差异。若端点拒绝可选字段，请使用匹配的方言或本地适配器。
> - **全双工 Realtime 流式接口（`openai_realtime` / `gemini_live`）**：原生支持 **OpenAI Realtime API**（`/v1/realtime`）与 **Google Gemini Live API**（`BidiGenerateContent`，如 `gemini-2.0-flash-live-001`，内置 `contextWindowCompression` 与 `sessionResumption` 长会话续接），自动适配 Windows 系统代理（Clash / v2rayN）。
> - **Gemini Live**：仅修改 `dialect` 不足；还需把 `url` 设为 Gemini 的 `BidiGenerateContent` WebSocket 端点（例如 `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent`），填写 `gemini-2.0-flash-live-001` 等 Gemini Live 模型及对应 API 密钥。
> - **语音识别模型（ASR）**：默认使用本地 `SenseVoice-Small int8`（无需 ASR Key），也可切换 **Remote API** 或原生 Realtime 语音流。源码首次使用且无缓存时，可能联网下载并校验 SenseVoice 与词表。Silero VAD 缺失或无法加载时会退化为 `energy`；不保证纯离线可用或固定 `20 ms` 延迟。

<br />

## 快速开始

<div align="center">
<table>
  <tr>
    <td align="center" width="20%">
      <img src="assets/platforms/macos.svg" width="38" height="38" alt="macOS" /><br />
      <strong>macOS</strong><br />
      <sub>源码构建</sub><br />
      <a href="../README.zh-CN.md#miniskydive">源码构建说明</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/windows.svg" width="38" height="38" alt="Windows" /><br />
      <strong>Windows</strong><br />
      <sub>源码构建</sub><br />
      <a href="../README.zh-CN.md#miniskydive">源码构建说明</a> · <a href="docs/windows.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/linux.svg" width="38" height="38" alt="Linux" /><br />
      <strong>Linux</strong><br />
      <sub>源码构建</sub><br />
      <a href="../README.zh-CN.md#miniskydive">源码构建说明</a> · <a href="docs/linux.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/android.svg" width="38" height="38" alt="Phone" /><br />
      <strong>Phone</strong><br />
      <sub>源码构建</sub><br />
      <a href="../README.zh-CN.md#miniskydive">源码构建说明</a> · <a href="docs/phone.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/plugin.svg" width="38" height="38" alt="Skill & Plugin" /><br />
      <strong>Skill / Plugin</strong><br />
      <sub>✓ MCP 与通用 Skill</sub><br />
      <a href="plugin/skydive-computer-use">MCP 插件</a> · <a href="plugin/skydive-computer-use/skills/skydive-computer-use/SKILL.md">SKILL.md</a>
    </td>
  </tr>
</table>
</div>

**发布状态**

本仓库目前尚未发布已签名或预编译的桌面端/Android 安装包。上游二进制不包含本分支改动，
不要与本仓库混用。请按下节从源码构建，或使用 `app/scripts/`、`windows/`、`linux/`
中的脚本在本机打包。发布脚本只复制 `config.example.toml`，会附带 `LICENSE` 与 README，
并拒绝含明文凭据的模板；正式再分发前仍需完整核对第三方许可。

**从源码编译运行**

**环境要求：** macOS 14+（推荐 Apple Silicon）、Xcode Command Line Tools（`xcode-select --install`）、Python 3.11+（或 `uv`），以及一个**支持视觉输入**的 OpenAI 兼容模型服务。

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive

# 1. 一键安装依赖并编译原生 macOS 应用
./install.sh

# 2. 配置 API Base URL、Model 与 Token（也可启动后直接在 App 界面填写）
cp -n .env.example .env.local

# 3. 启动 MiniSkydive
./start_app.sh
```

macOS 脚本会创建并使用当前目录自己的 `.venv`（仓库检出中即 `miniskydive/.venv`），
与仓库根测试和基准使用的虚拟环境分开。首次启动默认进入演练模式；**桌面控制（Drive mode）**
会跨重启保留，操作真实电脑前请检查并明确开启该开关，麦克风开关控制监听。源码检出默认不附带模型权重。

> 首次启动请在 **系统设置 → 隐私与安全性** 中授予 `MiniSkydive` 的 **麦克风**、**辅助功能** 和 **屏幕录制** 权限。（通过 `.dmg` 安装请先拖入 **应用程序**；如首次打开遇到 macOS 未公证安全提示，前往 **系统设置 → 隐私与安全性** 底部点击 **「仍要打开」** 即可。）

<br />

## 快捷键与常用命令

| 快捷键 | 功能 | 命令 | 说明 |
| :--- | :--- | :--- | :--- |
| `Esc` | 清除屏幕标注并退出绘画模式，或中止当前任务 | `./start_app.sh` | 启动桌面助手与本地服务 |
| `Esc × 2` | 暂停 7×24 监听 | `./start_app.sh doctor` | 检查本机配置、VAD 与系统权限 |
| `⌃Space` | 静音 / 恢复麦克风 | `./start_app.sh stop` | 退出本仓库 App；前台进程按 Ctrl+C 停止 |
| `⌥Space` | 显示 / 隐藏控制面板 | [根目录测试配置](../README.zh-CN.md#miniskydive) | 测试与共享基准虚拟环境 |
| `⌥D` | 开启 / 退出屏幕绘画模式 | `./app/scripts/bundle.sh` | 重新构建 macOS 应用 |

点击悬浮栏上的画笔图标（或按 `⌥D`），即可开启 Metal 屏幕绘画、切换画笔与荧光笔、更改颜色、清除墨迹，或按需开启将回复同步到底部字幕条。显式 `caption` 指令始终通过底部字幕条呈现（macOS 26 使用液态玻璃效果，macOS 14–15 使用模糊背景），默认保留原有悬浮栏回复卡片交互。

试试说「在屏幕上圈出这个按钮」来标注屏幕，或者说「在 Freeform 里画一个圆」来操作画板。说「清除画笔」即可清除屏幕标注。

<br />

## 致谢

衷心感谢 **SkyDive** 在 macOS 桌面操控、原生悬浮交互设计与桌面智能体架构方面提供的优秀工作与启发。

## 开源协议

导入的 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) 目录及其派生文件
沿用 [Apache-2.0 License](LICENSE)。MiniSkydive Robotics Lab (xingkonglxl) 新增的原创代码
与文档同样采用 Apache-2.0，详见 [`UPSTREAMS.md`](../UPSTREAMS.md)；该文件在源码中位于
仓库根目录，在 macOS 打包件中与 README 同级。语音模型与运行时组件遵循
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 中的各自条款。

## 数据与隐私

配置视觉模型后，任务文本、截图和相关对话历史会发送到该端点；配置了备用端点时，故障转移
请求也可能发往备用端点。远程 ASR 与实时语音服务会接收音频。

桌面设置把 API 密钥以**明文**保存在本机文件而非系统钥匙串：macOS 使用
`~/Library/Application Support/Skydive-Agent/credentials.json`，Windows 使用
`%LOCALAPPDATA%\MiniSkydive\settings.json`，Linux 使用
`$XDG_CONFIG_HOME/miniskydive/settings.json`（默认 `~/.config/miniskydive/settings.json`）。
更换服务 URL 后需重新输入密钥；macOS 旧版未绑定服务地址的密钥也需重新输入一次。
也可通过环境变量、`.env.local` 或仓库外的桥接令牌文件提供密钥。

`[agent]` 下的 `allow_slow_bash` 默认关闭。显式设为 `true` 后，慢推理/反思阶段的模型可调用 Bash 工具，
命令以本机当前用户权限执行，没有沙箱隔离。

会话历史、屏幕帧与受控基准记录保存在本机配置的 `runs_dir` 或 `--out-dir` 中。macOS
原生启动器还会把后端输出写入 `~/Library/Logs/Skydive-Agent/brain.log`（可用
`SKYDIVE_LOG_DIR` 覆盖目录）；Linux/Windows Go 启动器则在各自安装目录的 `runs/` 下写入
`brain.log` 与 `client.log`。分享前请检查这些记录和日志是否包含屏幕隐私或个人信息。
