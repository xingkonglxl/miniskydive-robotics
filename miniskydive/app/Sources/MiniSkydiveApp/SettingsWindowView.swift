// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import AppKit
import MiniSkydiveKit
import SwiftUI

struct BridgeModelButtons: View {
    @ObservedObject var vm: MiniSkydiveViewModel
    let bridge: LocalBridge

    var body: some View {
        HStack(spacing: 8) {
            ForEach(bridge.models) { model in
                let selected = vm.activeBridgeModel?.id == model.id
                Button { vm.chooseBridgeModel(model) } label: {
                    Label(model.title, systemImage: selected ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(selected ? Color.white : Color.primary)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 7)
                        .background(selected ? MSDesign.indigo : Color.primary.opacity(0.08),
                                    in: RoundedRectangle(cornerRadius: 8))
                }
                .buttonStyle(.plain)
                .help(model.id + " · 切换并保存，使用本地语音识别")
            }
        }
        .disabled(vm.isSavingConfig || vm.connection != .connected)
    }
}

struct SettingsWindowView: View {
    @ObservedObject var vm: MiniSkydiveViewModel

    enum SectionTab: String, CaseIterable, Identifiable {
        case api = "API & Model"
        case general = "General"
        case permissions = "Permissions"
        case shortcuts = "Shortcuts"

        var id: String { rawValue }
        var icon: (String, Color) {
            switch self {
            case .api: return ("key.horizontal.fill", MSDesign.sky)
            case .general: return ("gearshape.fill", .gray)
            case .permissions: return ("lock.fill", MSDesign.emerald)
            case .shortcuts: return ("command", .gray)
            }
        }
    }

    @State private var selectedTab: SectionTab? = .api

    var body: some View {
        NavigationSplitView {
            List(SectionTab.allCases, selection: $selectedTab) { tab in
                Label {
                    Text(tab.rawValue).font(.system(size: 13))
                } icon: {
                    Image(systemName: tab.icon.0)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 20, height: 20)
                        .background(RoundedRectangle(cornerRadius: 5).fill(tab.icon.1.opacity(0.85)))
                }
                .tag(tab)
            }
            .navigationSplitViewColumnWidth(170)
        } detail: {
            Group {
                switch selectedTab ?? .api {
                case .api: apiTab
                case .general: generalTab
                case .permissions: permissionsTab
                case .shortcuts: shortcutsTab
                }
            }
            .formStyle(.grouped)
            .toggleStyle(IndigoSwitchStyle())
        }
        .tint(MSDesign.indigo)
        .frame(width: 680, height: 500)
        .onAppear {
            vm.refreshPermissions()
            Task { await vm.syncConfigFromBackend() }
        }
    }

    private var apiTab: some View {
        Form {
            if let bridge = vm.bridge {
                Section("本地桥接 · 点击即生效") {
                    BridgeModelButtons(vm: vm, bridge: bridge)
                    Text("使用本机授权和本地语音识别，无需填写 API Key。")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }

            Section("Vision Reasoning LLM & Realtime API") {
                Picker("Protocol", selection: Binding(get: { vm.llm.dialect }, set: vm.applyDialectSelection)) {
                    Text("HTTP VLM").tag("deepseek")
                    Text("OpenAI HTTP").tag("openai")
                    Text("Qwen4 HTTP").tag("qwen4")
                    Text("OpenAI Realtime").tag("openai_realtime")
                    Text("Gemini Live").tag("gemini_live")
                }
                .pickerStyle(.segmented)
                TextField(vm.llm.usesHTTP ? "API Base URL" : "Realtime WebSocket URL (optional)", text: $vm.llm.url)
                    .font(.system(.body, design: .monospaced))
                TextField(vm.llm.usesHTTP ? "Vision Model" : "Realtime Model ID", text: $vm.llm.model)
                    .font(.system(.body, design: .monospaced))
                if !vm.usingBridge {
                    HStack {
                        SecureField(
                            vm.hasSavedLLMToken ? "Saved (enter to replace)" : "API Key (sk-...)",
                            text: $vm.llmTokenInput
                        )
                        .font(.system(.body, design: .monospaced))
                        if vm.hasSavedLLMToken {
                            Button("Clear") { vm.applyConfig(clearLLMToken: true) }
                        }
                    }
                }
            }

            Section("Speech Recognition") {
                Picker("Engine", selection: $vm.asrMode) {
                    Text("Local").tag("local")
                    Text("Custom API").tag("http")
                }
                .pickerStyle(.segmented)

                if vm.asrMode == "local" {
                    Text("On-device speech recognition — works offline with no API key required.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                } else {
                    TextField("ASR Endpoint", text: $vm.asrEndpoint)
                        .font(.system(.body, design: .monospaced))
                    TextField("ASR Model", text: $vm.asrModel)
                        .font(.system(.body, design: .monospaced))
                    HStack {
                        SecureField(
                            vm.hasSavedASRToken ? "Saved (enter to replace)" : "API Key",
                            text: $vm.asrTokenInput
                        )
                        .font(.system(.body, design: .monospaced))
                        if vm.hasSavedASRToken {
                            Button("Clear") { vm.applyConfig(clearASRToken: true) }
                        }
                    }
                }
            }

            Section {
                HStack {
                    if let banner = vm.configBanner {
                        Text(banner)
                            .foregroundStyle((banner.hasPrefix("Saved") || banner.hasPrefix("已切换")) ? .green : .red)
                    }
                    Spacer()
                    Button(vm.isSavingConfig ? "Applying…" : "Save & Apply") {
                        vm.applyConfig()
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(vm.isSavingConfig)
                }
            }
        }
    }

    private var generalTab: some View {
        Form {
            Section("Runtime Connection") {
                TextField("Backend WebSocket URL", text: $vm.brainWSURL)
                    .font(.system(.body, design: .monospaced))
                HStack {
                    Text("Status: \(vm.connection.rawValue.capitalized)")
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("Reconnect") { vm.bootAndConnect() }
                }
            }

            Section("Control Target (Desktop & Phone)") {
                Picker("Target Device", selection: Binding(
                    get: { vm.deviceTarget },
                    set: { vm.applyDeviceTarget(target: $0) }
                )) {
                    Text("macOS Desktop").tag("auto")
                    Text("Android Phone (ADB)").tag("android")
                }
                .pickerStyle(.segmented)

                if vm.deviceTarget == "android" {
                    HStack {
                        TextField("ADB Serial (blank = auto first USB/Wi-Fi phone)", text: $vm.adbSerial)
                            .font(.system(.body, design: .monospaced))
                            .onSubmit { vm.applyDeviceTarget() }
                        Button("Refresh ADB") {
                            Task { await vm.syncDeviceFromBackend(scanADB: true) }
                        }
                        Button("Open Live Phone Mirror") {
                            vm.openPhoneConsole()
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    if !vm.adbDevices.isEmpty {
                        Text("Detected ADB devices: \(vm.adbDevices.joined(separator: ", "))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        Text("Connect with USB debugging, or for Android 11+ run `adb pair <ip>:<pairing-port>` then `adb connect <ip>:<debug-port>` using the ports shown on the phone.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section("Behavior") {
                Toggle(
                    "桌面控制（Drive mode）",
                    isOn: vm.driveModeBinding
                )
                    .disabled(vm.setupCheck || vm.driveModeLocked)
                Text(vm.driveStatusText + " 先在 Permissions 中允许屏幕录制和辅助功能；切换模式会停止任务并重连。")
                    .font(.caption).foregroundStyle(.secondary)
                Toggle("Show virtual AI cursor overlay", isOn: $vm.virtualCursorEnabled)
                Toggle("Route short replies & transcripts to bottom captions", isOn: $vm.routeRepliesToCaptions)
                Toggle("Let model see MiniSkydive's own windows", isOn: $vm.letModelSeeOwnWindow)
            }
        }
    }

    private var permissionsTab: some View {
        Form {
            Section("macOS Privacy & Security") {
                Text("先允许屏幕录制；需要点击、输入时再允许辅助功能并开启 General → 桌面控制。语音可从浮窗麦克风开启。")
                    .font(.callout).foregroundStyle(.secondary)
                permissionRow(
                    title: "Screen Recording",
                    detail: "Required for live vision context and proactive screen watch.",
                    granted: vm.hasScreenPermission,
                    action: { vm.requestScreenPermission() }
                )
                permissionRow(
                    title: "Accessibility",
                    detail: "Required to click, type, scroll, and execute shortcuts on macOS.",
                    granted: vm.hasAccessibilityPermission,
                    action: { vm.requestAccessibilityPermission() }
                )
                permissionRow(
                    title: "Microphone",
                    detail: "Required for 7×24 real-time streaming voice input.",
                    granted: vm.hasMicPermission,
                    action: { vm.requestMicPermission() }
                )
            }

            Section {
                HStack(spacing: 12) {
                    Button("Refresh Status") {
                        vm.refreshPermissions()
                    }
                    Button("Relaunch App") {
                        vm.relaunchApp()
                    }
                }
                Text("Tip: After replacing MiniSkydive with a newer build, if a switch in System Settings already shows ON but isn't recognized, select MiniSkydive, click '−' to remove it, then '+' to re-add it.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func permissionRow(title: String, detail: String, granted: Bool, action: @escaping () -> Void) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.headline)
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if granted {
                Label("Granted", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green)
            } else {
                Button("Grant…", action: action)
                    .buttonStyle(.borderedProminent)
            }
        }
    }

    private var shortcutsTab: some View {
        Form {
            Section("Global Shortcuts") {
                shortcutRow("⌃Space", "Mute / resume 7×24 live voice listening")
                shortcutRow("⌥Space", "Show or hide the Floating Companion Bar")
                shortcutRow("⌥D", "Toggle interactive Metal screen drawing mode")
                shortcutRow("Esc", "Clear screen ink / stop the current task")
                shortcutRow("Esc × 2", "Pause 7×24 voice & screen watch immediately")
            }
        }
    }

    private func shortcutRow(_ keys: String, _ desc: String) -> some View {
        HStack {
            Text(keys)
                .font(.system(.body, design: .monospaced).weight(.semibold))
                .frame(width: 90, alignment: .leading)
            Text(desc)
                .foregroundStyle(.secondary)
        }
    }
}
