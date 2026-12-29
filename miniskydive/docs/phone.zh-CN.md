# MiniSkydive 手机端使用指南（Android 源码构建与 ADB 控屏）

> 本指南由 MiniSkydive Robotics Lab 基于 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5`（[Apache-2.0](../LICENSE)）修改；改动及选择性 `dcd095a` 同步范围见 [`UPSTREAMS.md`](../../UPSTREAMS.md)。本仓库不发布 APK，上游 APK 不包含这些改动。

## 从源码构建独立 Android App

需要 Bash、Python 3、`curl`/`shasum`/`unzip`、JDK 17、Gradle 8.7，以及 Android `platform-tools`、SDK platform 与 build-tools 34。设置 `ANDROID_HOME`（或将 SDK 放在 `$SKYDIVE_ANDROID_TOOLCHAIN/android-sdk`），并确保 `adb` 位于 `PATH`。

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
bash android/package_apk.sh
adb install -r dist/MiniSkydive-Android-debug.apk
```

脚本会下载并校验 SenseVoice 与 Silero、打入 APK 并运行单元测试。产物是**用于本地测试的 debug APK**，分发前需另行配置发布签名；这只说明 APK 自带语音模型，不代表源码检出或桌面端首次使用均可离线。

在 Android 11+（`arm64-v8a`）授予 **无障碍控屏服务**（*MiniSkydive 实时语音控屏*；Android 13+ 若开关置灰，进入 **应用信息 → ⋮ → 允许受限设置**）、**悬浮窗**与**麦克风**权限。填入 OpenAI 兼容视觉服务的 **Base URL**、**Model ID** 与 **API Key**，点击 **保存并启动**；任务文本、截图和对话会发送到该服务。

App 将视觉密钥和可选 ASR 密钥以**明文**存于应用私有 `SharedPreferences`。远程 ASR 只使用独立 ASR 密钥，留空时请求不带 Authorization 头。修改视觉 Base URL 或 ASR URL 会清空对应的密钥输入框。

## 电脑通过 USB / 无线 ADB 控屏

1. 开启 **开发者选项 → USB 调试**（小米/澎湃 OS 还需启用「**USB 调试（安全设置）**」），用数据线连接，或按 Android 11+ 手机显示的端口执行 `adb pair <IP>:<配对端口>`、`adb connect <IP>:<调试端口>` 并授权；旧环境使用已配置的 ADB 端口。
2. 用 `adb devices` 确认已授权，然后从以下控制方式中任选一种：
   - **macOS App**：在 **Settings → General → Control Target** 选择 **Android Phone (ADB)**；如需通过原生语音直接控屏，在 **Behavior** 开启 **Drive mode**。点击 **Open Live Phone Mirror** 会打开网页控制台，还须在页面勾选 **Allow Drive**；断线重连后应重新勾选。
   - **Windows App**：以 `--live` 启动客户端（源码目录运行 `windows\start_windows.bat --live`，安装后的启动器同样传入 `--live`），选择 **`⚙` → 📱 Android Phone (ADB)** 并点击 **Save & Apply**。默认演练启动不会发送驱动授权。
   - **CLI / 网页控制台**：在 `miniskydive/` 按仓库根 README 使用已安装的 `miniskydive/.venv`，运行 `./start_phone.sh --live` 并打开 `http://127.0.0.1:8790/phone`；在页面勾选 **Allow Drive**，断线重连后需重新勾选。请用此方式替代上述任一 App 方式，避免两个后端争用同一端口。
