<div align="center">
  <a href="https://github.com/xingkonglxl/miniskydive-robotics"><img src="assets/banner.png" width="100%" alt="MiniSkydive — An Open-Source Exploration of OpenAI's Skydive" /></a>
  <p><strong>You Speak, I Act</strong> — An open-source Skydive style desktop agent</p>
  <p><strong>macOS · Windows · Linux · Android Phone · MCP/Skill</strong></p>
  <p>
    <a href="https://github.com/xingkonglxl/miniskydive-robotics/tree/main/miniskydive"><img src="https://img.shields.io/badge/macOS-source-0ea5e9?style=flat-square&logo=apple&logoColor=white" alt="macOS source" /></a>
    <a href="docs/windows.md"><img src="https://img.shields.io/badge/Windows-source-0078d4?style=flat-square&logo=windows11&logoColor=white" alt="Windows source" /></a>
    <a href="docs/linux.md"><img src="https://img.shields.io/badge/Linux-source-f59e0b?style=flat-square&logo=linux&logoColor=white" alt="Linux source" /></a>
    <a href="docs/phone.md"><img src="https://img.shields.io/badge/Phone-source-65a30d?style=flat-square&logo=android&logoColor=white" alt="Android source" /></a>
    <br />
    <a href="plugin/skydive-computer-use"><img src="https://img.shields.io/badge/Plugin%20%26%20Skill-MCP%20%2F%20SKILL.md-7c3aed?style=flat-square" alt="MCP Plugin & Skill" /></a>
    <a href="#open-api-configuration-url-model--token"><img src="https://img.shields.io/badge/API-HTTP%20VLM%20%C2%B7%20OpenAI%20Realtime%20%C2%B7%20Gemini%20Live-334155?style=flat-square" alt="HTTP VLM & Realtime API" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-475569?style=flat-square" alt="Apache-2.0 License" /></a>
  </p>

  <p>
    <strong>English</strong> &nbsp;|&nbsp; <a href="README.zh-CN.md">简体中文</a>
  </p>
</div>

> **Modified by MiniSkydive Robotics Lab:** This `miniskydive/` directory is based on
> [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5`
> ([Apache-2.0](LICENSE)), with local modifications and selective upstream fixes through
> `3c226be` ([`UPSTREAMS.md`](../UPSTREAMS.md)). This repository publishes no signed or
> prebuilt desktop/Android binaries; upstream binaries and demo assets do not include these
> changes.

<p align="center">
  <a href="https://xingkonglxl.github.io/miniskydive-robotics/">Online robotics simulator</a> &nbsp;|&nbsp; <a href="https://github.com/xingkonglxl/miniskydive-robotics">This repository</a> &nbsp;|&nbsp; <a href="https://miniskydive.github.io">Upstream homepage</a> &nbsp;|&nbsp; <a href="https://youtu.be/8TUHeB0NAtU">Upstream demo (English)</a> &nbsp;|&nbsp; <a href="https://youtu.be/d3icdHYXgNI">Upstream demo (Chinese)</a>
</p>
<p align="center">
  
https://github.com/user-attachments/assets/1f8a1316-9ca6-4552-9b19-08eb231611d2

</p>

<p align="center">
  <b>🔊 Sound ON for the full experience!</b>
</p>

<br />

<p align="center">
  <img src="assets/framework.svg" alt="MiniSkydive Core Capabilities" width="100%" />
</p>

<br />

## Method

<p align="center">
  <img src="assets/method.svg" alt="MiniSkydive Method Overview" width="100%" />
</p>

- **Real-Time Streaming**: Listens to voice and watches screen changes, and can begin actions while speech is still finishing or stop when interrupted.
- **Fast Action &amp; Deep Planning**: Fast mode prioritizes immediate GUI actions and replies; planning mode can check task results and recall earlier frames while recording continues.
- **Computer Memory**: Recall previously recorded screen and conversation content by time range when enabled. The repository config disables persistent desktop memory, startup restoration, and shell tools by default.

<br />

## Open API Configuration (URL, Model &amp; Token)

Connect an **OpenAI-compatible HTTP Vision LLM** (with the matching wire dialect or a local adapter), **OpenAI Realtime WebSocket API**, or **Google Gemini Live WebSocket API**, plus toggleable **Virtual AI Cursor** (`↖ AI` pointer glide indicator). Configure **Protocol Mode**, **URL**, **Model**, and **API Token**:

| Method | How to Configure |
| :--- | :--- |
| **Desktop App UI (`macOS` / `Windows` / `Linux`)** | Click **`⚙`** on the Floating Bar (or **Settings → API &amp; Model** on macOS) → select **HTTP VLM**, **OpenAI HTTP**, **OpenAI Realtime**, or **Gemini Live**, enter the service settings → **Save &amp; Apply** |
| **Local `.env.local`** | `cp -n .env.example .env.local` and set `SKYDIVE_API_BASE_URL`, `SKYDIVE_MODEL`, `SKYDIVE_API_TOKEN` *(git-ignored)* |
| **Project [`config.toml`](config.toml)** | Local development settings; release scripts copy the credential-free [`config.example.toml`](config.example.toml) instead |
| **Runtime HTTP API** | Live-switch without restarting via `GET` / `POST http://127.0.0.1:8790/v1/config` |

```bash
# Example 1: HTTP Vision LLM (/v1/chat/completions) + Virtual AI Cursor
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

# Example 2: Full-duplex OpenAI Realtime API (Gemini Live needs its own WS URL, model, and API key)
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

> **Model &amp; Protocol Support:**
> - **HTTP Vision Reasoning LLM (`dialect: "deepseek"` or `"openai"`)**: Sends OpenAI-style image inputs (`image_url`), but vendor extensions and streaming behavior vary. Use the matching dialect or a local adapter when an endpoint rejects optional fields.
> - **Realtime Full-Duplex Streaming (`openai_realtime` / `gemini_live`)**: Native bidirectional WebSocket streaming for **OpenAI Realtime API** (`/v1/realtime`) and **Google Gemini Live API** (`BidiGenerateContent`, e.g. `gemini-2.0-flash-live-001`, with automatic `contextWindowCompression` and `sessionResumption`), compatible out of the box with Windows System Proxy (Clash / v2rayN).
> - **Gemini Live**: Changing `dialect` alone is not sufficient. Set `url` to a Gemini `BidiGenerateContent` WebSocket endpoint (for example `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent`), use a Gemini Live model such as `gemini-2.0-flash-live-001`, and supply the matching API key.
> - **Speech Recognition (ASR)**: Local `SenseVoice-Small int8` is the default (no ASR key); **Remote API** and native Realtime voice streaming are also available. First local use may download and verify SenseVoice in a source checkout when uncached. Missing or unloadable Silero VAD falls back to `energy`; pure offline use and a fixed `20 ms` latency are not guaranteed.

<br />

## Quick Start

<div align="center">
<table>
  <tr>
    <td align="center" width="20%">
      <img src="assets/platforms/macos.svg" width="38" height="38" alt="macOS" /><br />
      <strong>macOS</strong><br />
      <sub>Build from source</sub><br />
      <a href="../README.md#miniskydive">Source build instructions</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/windows.svg" width="38" height="38" alt="Windows" /><br />
      <strong>Windows</strong><br />
      <sub>Build from source</sub><br />
      <a href="../README.md#miniskydive">Source build instructions</a> · <a href="docs/windows.md">Guide</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/linux.svg" width="38" height="38" alt="Linux" /><br />
      <strong>Linux</strong><br />
      <sub>Build from source</sub><br />
      <a href="../README.md#miniskydive">Source build instructions</a> · <a href="docs/linux.md">Guide</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/android.svg" width="38" height="38" alt="Phone" /><br />
      <strong>Phone</strong><br />
      <sub>Build from source</sub><br />
      <a href="../README.md#miniskydive">Source build instructions</a> · <a href="docs/phone.md">Guide</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/plugin.svg" width="38" height="38" alt="Skill & Plugin" /><br />
      <strong>Skill / Plugin</strong><br />
      <sub>✓ MCP &amp; Universal Skill</sub><br />
      <a href="plugin/skydive-computer-use">MCP Server</a> · <a href="plugin/skydive-computer-use/skills/skydive-computer-use/SKILL.md">SKILL.md</a>
    </td>
  </tr>
</table>
</div>

**Distribution status**

This repository currently publishes no signed or prebuilt desktop/Android installers.
Upstream binaries do not contain this fork's changes and should not be mixed with it.
Build locally from source below, or build a package from `app/scripts/`, `windows/`, or
`linux/`. Release scripts copy `config.example.toml`, include `LICENSE` and this README,
and reject literal credentials in the template; built artifacts still need a full
third-party-license review before redistribution.

**Build &amp; Run from Source**

**Requirements:** macOS 14+ (Apple Silicon recommended), Xcode Command Line Tools (`xcode-select --install`), Python 3.11+ (or `uv`), and a configured OpenAI-compatible **vision-capable** LLM API.

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive

# 1. Install dependencies & build the native macOS app
./install.sh

# 2. Configure your API Base URL, Model & Token (or enter them directly in the App UI)
cp -n .env.example .env.local

# 3. Launch MiniSkydive
./start_app.sh
```

The macOS scripts create and use this directory's own `.venv` (`miniskydive/.venv` in a
repository checkout), separate from the repository-root environment used by shared tests and
benchmarks. On first launch, the app starts in rehearsal mode. **Drive mode** is saved across
restarts, so check the toggle and enable it explicitly before real desktop control. Use the
microphone toggle to control listening. Source builds do not bundle model weights unless you
run a packaging script.

> On first launch, grant `MiniSkydive` **Microphone**, **Accessibility**, and **Screen Recording** permissions in *System Settings → Privacy &amp; Security*. (For ad-hoc signed `.dmg` builds, drag `MiniSkydive.app` to **Applications** first; if macOS Gatekeeper blocks first launch, click **Open Anyway** in *System Settings → Privacy &amp; Security*.)

<br />

## Shortcuts &amp; Commands

| Shortcut | Action | Command | Purpose |
| :--- | :--- | :--- | :--- |
| `Esc` | Clear screen ink and exit Draw mode, or stop the current task | `./start_app.sh` | Launch agent &amp; menu bar app |
| `Esc × 2` | Pause 7×24 listening | `./start_app.sh doctor` | Check local config, VAD, and permissions |
| `⌃Space` | Mute / unmute mic | `./start_app.sh stop` | Quit this repository's app; stop foreground processes with Ctrl+C |
| `⌥Space` | Toggle control panel | [Root test setup](../README.md#miniskydive) | Tests and shared benchmark venv |
| `⌥D` | Toggle drawing on screen | `./app/scripts/bundle.sh` | Rebuild the macOS app |

Click the paintbrush on the floating bar (or press `⌥D`) to draw on screen with a Metal pen or marker, change colors, clear ink, or optionally route replies to the bottom caption bar. Explicit `caption` overlays always display in the bottom bar (Liquid Glass on macOS 26, blurred backdrop on macOS 14–15), while standard voice/reply cards keep the default floating bar UX.

Try “Circle this button on screen” for a temporary overlay, or “Draw a circle in Freeform” to draw inside the app. Say “clear ink” to remove the overlay.

<br />

## Acknowledgments

We gratefully acknowledge **SkyDive** for its pioneering work and inspiration in macOS computer-use interaction, native overlay design, and desktop agent architecture.

## License

The imported [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) tree and derived
files retain the [Apache-2.0 License](LICENSE). Original code and documentation added by
MiniSkydive Robotics Lab (xingkonglxl) are also licensed under Apache-2.0; see
[`UPSTREAMS.md`](../UPSTREAMS.md), which is at the repository root in source and beside
this README in the macOS package. Bundled speech assets and runtime components retain their
separate terms in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Data and Privacy

Configured vision endpoints receive task text, screenshots, and relevant conversation
history. If a fallback endpoint is configured, requests can be sent there too. Remote
ASR and realtime voice services receive audio.

Desktop settings store API keys as **plaintext** local files rather than in a system
keychain: macOS uses `~/Library/Application Support/Skydive-Agent/credentials.json`,
Windows uses `%LOCALAPPDATA%\MiniSkydive\settings.json`, and Linux uses
`$XDG_CONFIG_HOME/miniskydive/settings.json` (default `~/.config/miniskydive/settings.json`).
Changing the service URL requires entering the key again; legacy macOS entries that were
not bound to an endpoint also require one-time re-entry. API keys may instead come from
the environment, `.env.local`, or a bridge token file outside the repository.

The `[agent]` option `allow_slow_bash` defaults to `false`. Setting it to `true` allows the
slow planner/verifier model to run Bash commands with the local user’s privileges and no sandbox.

Session history, captured frames, and controlled benchmark records stay under the configured
`runs_dir` or `--out-dir`. The native macOS launcher also writes backend output to
`~/Library/Logs/Skydive-Agent/brain.log` (override the directory with `SKYDIVE_LOG_DIR`), while
the Linux/Windows Go launchers write `brain.log` and `client.log` under `runs/` in their
installation directory. Inspect these records and logs before sharing.
