# MiniSkydive Phone Control (Android Source Build & ADB)

> Modified by MiniSkydive Robotics Lab from [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) `19013b5` ([Apache-2.0](../LICENSE)); local changes and selective `dcd095a` syncs are listed in [`UPSTREAMS.md`](../../UPSTREAMS.md). This repository publishes no APK; upstream APKs do not contain these changes.

## Build the standalone Android app

Requires Bash, Python 3, `curl`/`shasum`/`unzip`, JDK 17, Gradle 8.7, and Android Platform Tools, SDK platform, and build-tools 34. Set `ANDROID_HOME` (or place the SDK at `$SKYDIVE_ANDROID_TOOLCHAIN/android-sdk`) and put `adb` on `PATH`.

```bash
git clone https://github.com/xingkonglxl/miniskydive-robotics.git
cd miniskydive-robotics/miniskydive
bash android/package_apk.sh
adb install -r dist/MiniSkydive-Android-debug.apk
```

The script downloads and verifies SenseVoice and Silero, stages them in the APK, and runs unit tests. The resulting **debug APK is for local testing**; configure release signing separately before distribution. Source checkout and desktop first use may still download.

On Android 11+ (`arm64-v8a`), grant **Accessibility Service** (*MiniSkydive 实时语音控屏*; on Android 13+ use **App Info → ⋮ → Allow Restricted Settings** if grayed out), **Display Over Other Apps**, and **Microphone**. Enter an OpenAI-compatible vision **Base URL**, **Model ID**, and **API Key**, then tap **保存并启动 / Save & Launch**; task text, screenshots, and conversation data go to that service.

The app stores vision and optional ASR keys as **plaintext in app-private `SharedPreferences`**. Remote ASR uses only the independent ASR key. Leave it blank to send requests without an Authorization header. Changing the vision Base URL or ASR URL clears the corresponding key field.

## Control a phone from a desktop via ADB

1. Enable **Developer Options → USB Debugging** (Xiaomi/HyperOS also needs *USB Debugging (Security Settings)*), connect by USB or pair Android 11+ wireless debugging, and approve the device prompt. For wireless ADB, use `adb pair <ip>:<pairing-port>` and `adb connect <ip>:<debug-port>` with the ports shown on the phone; older setups use the configured ADB port.
2. Confirm authorization in `adb devices`, then choose **one** of these control paths:
   - **macOS app:** In **Settings → General → Control Target**, select **Android Phone (ADB)**. Enable **Drive mode** under **Behavior** for native voice control. **Open Live Phone Mirror** opens the browser console, where you must also check **Allow Drive**; re-check it after any reconnect.
   - **Windows app:** Start the app with `--live` (for source: `windows\start_windows.bat --live`; pass `--live` to an installed launcher too), select **`⚙` → 📱 Android Phone (ADB)** as the target, and click **Save & Apply**. A default rehearsal launch does not grant drive consent.
   - **CLI / web console:** From `miniskydive/`, use the installed `miniskydive/.venv` (see the root README), run `./start_phone.sh --live`, and open `http://127.0.0.1:8790/phone`. Check **Allow Drive** in the page and re-check it after any reconnect. Use this path instead of either app path so two backends do not compete for the same port.
