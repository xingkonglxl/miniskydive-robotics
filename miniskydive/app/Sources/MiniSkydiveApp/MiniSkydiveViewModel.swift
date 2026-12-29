// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import AppKit
import ApplicationServices
import AVFoundation
import Combine
import CoreGraphics
import Foundation
import MiniSkydiveKit
import SwiftUI

/// Central `@MainActor` state store driving the Floating Bar, Menu Bar, Settings, History,
/// OverlayController, BrainLauncher, and SkydiveSessionClient.
@MainActor
final class MiniSkydiveViewModel: ObservableObject {
    private let defaults = UserDefaults.standard
    private let llmKeyAccount = "vision_llm_api_key"
    private let asrKeyAccount = "remote_asr_api_key"

    let brainLauncher = BrainLauncher()
    let session: SkydiveSessionClient
    let overlay = OverlayController()
    let hotkeys = GlobalHotkeyMonitor()

    // Connection & live runtime state
    @Published var connection: ConnectionStatus = .offline
    @Published var connectionNote: String? = nil
    @Published var phase: AgentPhase = .idle
    @Published var phaseLabel: String = "Listening"
    @Published var phaseDetail: String? = nil
    @Published var liveEnabled: Bool = false
    @Published var isSpeaking: Bool = false
    @Published var micLevel: Float = 0
    @Published var draftText: String = ""
    @Published var bubble: LiveBubble? = nil
    @Published var tasks: [TaskRecord] = []
    @Published var activeTask: TaskRecord? = nil

    // Persisted configuration
    @Published var brainWSURL: String {
        didSet {
            defaults.set(brainWSURL, forKey: "ms.brainWSURL")
            if brainWSURL != oldValue { resetCredentialState() }
        }
    }
    @Published var driveMode: Bool {
        didSet {
            defaults.set(driveMode, forKey: "ms.driveMode")
            refreshPermissions()
        }
    }
    @Published private(set) var negotiatedDriveMode: NegotiatedDriveMode = .pending
    @Published var letModelSeeOwnWindow: Bool {
        didSet {
            defaults.set(letModelSeeOwnWindow, forKey: "ms.seeOwnWindow")
            session.setIncludeOwnWindows(letModelSeeOwnWindow)
            overlay.setVisibleToCapture(letModelSeeOwnWindow)
        }
    }
    @Published var routeRepliesToCaptions: Bool {
        didSet {
            defaults.set(routeRepliesToCaptions, forKey: "ms.routeCaptions")
            overlay.model.routeRepliesToCaptions = routeRepliesToCaptions
        }
    }
    @Published var virtualCursorEnabled: Bool {
        didSet {
            defaults.set(virtualCursorEnabled, forKey: "ms.virtualCursor")
            overlay.virtualCursorEnabled = virtualCursorEnabled
            if !virtualCursorEnabled {
                overlay.hideVirtualCursor()
            }
        }
    }

    // Vision LLM / Realtime API + ASR API config
    @Published var llm = ModelEndpoint(dialect: "deepseek", url: "", model: "") {
        didSet {
            if oldValue.credentialScope != llm.credentialScope { llmTokenInput = "" }
        }
    }
    @Published var llmTokenInput: String = ""
    var hasSavedLLMToken: Bool { savedLLMScope != nil && savedLLMScope == llm.credentialScope }

    @Published var asrMode: String = "local" { // "local" | "http"
        didSet {
            if asrMode != oldValue { asrTokenInput = "" }
        }
    }
    @Published var asrEndpoint: String = "https://api.siliconflow.cn/v1/audio/transcriptions" {
        didSet {
            if ModelEndpoint.normalizedURL(oldValue) != currentASRScope { asrTokenInput = "" }
        }
    }
    @Published var asrModel: String = "FunAudioLLM/SenseVoiceSmall"
    @Published var asrTokenInput: String = ""
    var hasSavedASRToken: Bool { asrMode != "local" && savedASRScope == currentASRScope }

    private let localBridge = LocalBridge.load()
    var bridge: LocalBridge? { BrainLauncher.isLocalURL(parsedWSURL) ? localBridge : nil }
    @Published private(set) var activeBridgeModel: LocalBridge.Model?
    var usingBridge: Bool { bridge?.owns(llm.url) == true }
    private func bridgeModel(for endpoint: ModelEndpoint) -> LocalBridge.Model? {
        guard let bridge, endpoint.usesHTTP,
              ModelEndpoint.normalizedURL(endpoint.url) == ModelEndpoint.normalizedURL(bridge.endpoint) else { return nil }
        return bridge.models.first { $0.id == endpoint.model }
    }
    var setupCheck: Bool { session.setupCheck }
    private var driveAllowed: Bool {
        driveMode && !setupCheck && (deviceTarget == "android" || (hasScreenPermission && hasAccessibilityPermission))
    }
    var driveModeLocked: Bool {
        if case .dryRun(let locked) = negotiatedDriveMode { return locked }
        return false
    }
    var driveIsActive: Bool {
        driveAllowed && negotiatedDriveMode == .drive
    }
    var driveModeBinding: Binding<Bool> {
        Binding(get: { self.driveMode }, set: { self.setDriveMode($0) })
    }
    var driveStatusText: String {
        if setupCheck { return "打开设置向导期间仅演练。" }
        if driveModeLocked { return "后端已锁定为演练模式，桌面操作不会执行。" }
        if !driveMode { return "关闭时只演练，不会执行桌面操作。" }
        if deviceTarget != "android" && (!hasScreenPermission || !hasAccessibilityPermission) {
            return "缺少屏幕录制或辅助功能权限，当前仅演练。"
        }
        switch negotiatedDriveMode {
        case .pending:
            return connection == .connected ? "等待后端协商桌面控制状态…" : "连接后将协商桌面控制状态。"
        case .dryRun:
            return "后端当前仅接受演练模式，桌面操作不会执行。"
        case .drive:
            return "已与后端协商开启桌面控制。"
        }
    }

    @Published var configBanner: String? = nil
    @Published var isSavingConfig: Bool = false

    // Multi-device target (macOS Desktop vs Android Phone via ADB)
    @Published var deviceTarget: String = "auto"
    @Published var adbSerial: String = ""
    @Published var adbDevices: [String] = []

    // macOS Permissions snapshot
    @Published var hasScreenPermission: Bool = false
    @Published var hasAccessibilityPermission: Bool = false
    @Published var hasMicPermission: Bool = false
    @Published var micAuthStatus: AVAuthorizationStatus = .notDetermined
    @Published var screenCaptureBlocked: Bool = false
    @Published var micCaptureBlocked: Bool = false
    @Published var micSilentWarning: Bool = false
    @Published var accessibilityBlocked: Bool = false
    @Published var permissionBannerDismissed: Bool = false

    @Published private var savedLLMScope: String?
    @Published private var savedASRScope: String?
    private var bubbleDismissWork: DispatchWorkItem?
    private var permissionTimer: Timer?
    private var lastScreenRetryAt: Date = .distantPast
    private var cancellables = Set<AnyCancellable>()
    var onToggleBarRequested: (() -> Void)?

    init() {
        let savedWS = defaults.string(forKey: "ms.brainWSURL") ?? MiniSkydiveConstants.defaultBrainWSURL
        self.brainWSURL = savedWS
        self.driveMode = !defaults.bool(forKey: "ms.setupCheck") && defaults.bool(forKey: "ms.driveMode")
        self.letModelSeeOwnWindow = defaults.bool(forKey: "ms.seeOwnWindow")
        self.routeRepliesToCaptions = defaults.bool(forKey: "ms.routeCaptions")
        self.virtualCursorEnabled = defaults.object(forKey: "ms.virtualCursor") == nil ? true : defaults.bool(forKey: "ms.virtualCursor")
        let savedDialect = defaults.string(forKey: "ms.saved.llmDialect") ?? "deepseek"
        self.llm = ModelEndpoint(
            dialect: ModelEndpoint.canonicalDialect(savedDialect),
            url: defaults.string(forKey: "ms.saved.llmBaseURL") ?? "",
            model: defaults.string(forKey: "ms.saved.llmModel") ?? ""
        )
        self.asrMode = defaults.string(forKey: "ms.saved.asrMode") ?? "local"
        self.asrEndpoint = defaults.string(forKey: "ms.saved.asrEndpoint") ?? "https://api.siliconflow.cn/v1/audio/transcriptions"
        self.asrModel = defaults.string(forKey: "ms.saved.asrModel") ?? "FunAudioLLM/SenseVoiceSmall"

        let url = URL(string: savedWS) ?? URL(string: MiniSkydiveConstants.defaultBrainWSURL)!
        self.session = SkydiveSessionClient(wsURL: url)
        self.session.delegate = self

        overlay.model.routeRepliesToCaptions = routeRepliesToCaptions
        overlay.virtualCursorEnabled = virtualCursorEnabled
        overlay.model.objectWillChange
            .sink { [weak self] _ in self?.objectWillChange.send() }
            .store(in: &cancellables)

        NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
            .merge(with: NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification))
            .sink { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.pollPermissionsAndRecover()
                }
            }
            .store(in: &cancellables)

        wireHotkeys()
        refreshPermissions()
    }

    var parsedWSURL: URL {
        if setupCheck { return URL(string: MiniSkydiveConstants.defaultBrainWSURL)! }
        return URL(string: brainWSURL.trimmingCharacters(in: .whitespacesAndNewlines))
            ?? URL(string: MiniSkydiveConstants.defaultBrainWSURL)!
    }

    func startApp() {
        overlay.install()
        overlay.setVisibleToCapture(letModelSeeOwnWindow)
        if !setupCheck {
            hotkeys.start()
            refreshPermissions()
            startPermissionWatchdog()
        }
        bootAndConnect()
    }

    func shutdown() {
        permissionTimer?.invalidate()
        permissionTimer = nil
        hotkeys.stop()
        session.disconnect()
        brainLauncher.stopIfOwned()
    }

    func bootAndConnect() {
        let wsURL = parsedWSURL
        session.updateEndpoint(wsURL)
        connection = .connecting
        connectionNote = "Starting local runtime..."

        var env = ModelEndpoint.launchEnvironment(
            savedDialect: defaults.string(forKey: "ms.saved.llmDialect"),
            savedURL: defaults.string(forKey: "ms.saved.llmBaseURL"),
            savedModel: defaults.string(forKey: "ms.saved.llmModel")
        ) ?? [:]
        if let profile = defaults.string(forKey: "ms.saved.bridgeProfile"),
           let bridge, let model = bridge.models.first(where: { $0.title == profile }) {
            env["SKYDIVE_API_BASE_URL"] = bridge.endpoint
            env["SKYDIVE_MODEL"] = model.id
            if env["SKYDIVE_DS_DIALECT"] == nil {
                env["SKYDIVE_DS_DIALECT"] = ModelEndpoint.canonicalDialect(
                    defaults.string(forKey: "ms.saved.llmDialect") ?? "deepseek"
                )
            }
        }
        if let url = env["SKYDIVE_API_BASE_URL"] {
            let endpoint = ModelEndpoint(
                dialect: env["SKYDIVE_DS_DIALECT"] ?? llm.dialect,
                url: url,
                model: env["SKYDIVE_MODEL"] ?? ""
            ).resolved()
            let key = bridge?.owns(url) == true ? nil : CredentialStore.shared.load(
                account: llmKeyAccount,
                service: endpoint?.credentialScope
            )
            env["SKYDIVE_DESKTOP_LLM_TOKEN"] = key ?? ""
        }
        if let savedASRMode = defaults.string(forKey: "ms.saved.asrMode"), !savedASRMode.isEmpty {
            env["SKYDIVE_ASR_MODE"] = savedASRMode
        }
        if let savedASREndpoint = defaults.string(forKey: "ms.saved.asrEndpoint"), !savedASREndpoint.isEmpty {
            env["SKYDIVE_ASR_URL"] = savedASREndpoint
        }
        if let savedASRModel = defaults.string(forKey: "ms.saved.asrModel"), !savedASRModel.isEmpty {
            env["SKYDIVE_ASR_MODEL"] = savedASRModel
        }
        if let url = env["SKYDIVE_ASR_URL"] {
            let service = ModelEndpoint.normalizedURL(url)
            env["SKYDIVE_DESKTOP_ASR_TOKEN"] = CredentialStore.shared.load(
                account: asrKeyAccount,
                service: service
            ) ?? ""
        }

        Task {
            let outcome = await brainLauncher.ensureRunning(
                wsURL: wsURL,
                extraEnv: env,
                onProgress: { [weak self] msg in
                    Task { @MainActor in self?.connectionNote = msg }
                }
            )
            switch outcome {
            case .alreadyRunning, .started:
                self.connectionNote = nil
                await self.syncConfigFromBackend()
                self.session.connect(
                    liveOn: self.liveEnabled,
                    driveMode: self.driveAllowed,
                    includeOwnWindows: self.letModelSeeOwnWindow
                )
            case .failed(let msg):
                self.connection = .unreachable
                self.connectionNote = msg
            }
        }
    }

    func syncConfigFromBackend() async {
        let wsURL = parsedWSURL
        Task { await syncDeviceFromBackend(scanADB: false) }
        guard let cfg = await SkydiveSessionClient.fetchRuntimeConfig(wsURL: wsURL),
              !isSavingConfig, parsedWSURL == wsURL else { return }
        applyRuntimeConfig(cfg)
        session.screenCapture.updateCaptureQuality(maxEdge: cfg.captureMaxEdge, jpegQuality: cfg.captureJpegQuality)
    }

    private func applyRuntimeConfig(_ cfg: BackendRuntimeConfig) {
        llm = ModelEndpoint(
            dialect: ModelEndpoint.canonicalDialect(cfg.llmDialect),
            url: cfg.llmBaseURL,
            model: cfg.llmModel
        )
        activeBridgeModel = bridgeModel(for: llm)
        savedLLMScope = !usingBridge && cfg.llmHasToken ? llm.credentialScope : nil
        virtualCursorEnabled = cfg.virtualCursor
        asrMode = cfg.asrMode
        asrEndpoint = cfg.asrEndpoint
        asrModel = cfg.asrModel
        savedASRScope = cfg.asrHasToken && !currentASRScope.isEmpty ? currentASRScope : nil
    }

    private var backendHTTPBase: URL {
        SkydiveSessionClient.httpBaseURL(from: parsedWSURL)
    }

    func syncDeviceFromBackend(scanADB: Bool = false) async {
        var comps = URLComponents(url: backendHTTPBase.appendingPathComponent("v1/device"), resolvingAgainstBaseURL: false)
        if scanADB {
            comps?.queryItems = [URLQueryItem(name: "scan_adb", value: "1")]
        }
        guard let url = comps?.url,
              let (data, resp) = try? await URLSession.shared.data(from: url),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
        let rawTarget = (obj["configured_target"] as? String) ?? "auto"
        self.deviceTarget = (rawTarget == "android") ? "android" : "auto"
        self.adbSerial = (obj["adb_serial"] as? String) ?? ""
        if let devs = obj["adb_devices"] as? [[String: Any]] {
            self.adbDevices = devs.compactMap { $0["serial"] as? String }
        }
    }

    func applyDeviceTarget(target: String? = nil, serial: String? = nil) {
        let chosenTarget = target ?? deviceTarget
        let chosenSerial = serial ?? adbSerial
        deviceTarget = chosenTarget
        adbSerial = chosenSerial
        let url = backendHTTPBase.appendingPathComponent("v1/device")
        Task {
            var req = URLRequest(url: url)
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            let body: [String: Any] = ["device_target": chosenTarget, "adb_serial": chosenSerial]
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
            _ = try? await URLSession.shared.data(for: req)
            await syncDeviceFromBackend(scanADB: chosenTarget == "android")
        }
    }

    func openPhoneConsole() {
        let url = backendHTTPBase.appendingPathComponent("console")
        NSWorkspace.shared.open(url)
    }

    private static func sanitizeASCIIIdentifier(_ raw: String) -> String {
        let dashChars: Set<Character> = ["\u{2010}", "\u{2011}", "\u{2012}", "\u{2013}", "\u{2014}", "\u{2015}", "\u{2212}", "\u{FE58}", "\u{FE63}", "\u{FF0D}"]
        var normalized = String(raw.map { dashChars.contains($0) ? "-" : $0 })
        normalized = normalized.replacingOccurrences(of: "：", with: ":").replacingOccurrences(of: "／", with: "/")
        // Strip whitespace, zero-width chars, and stray macOS Option-key characters (e.g. Option+S -> 'ß' \xdf)
        let scalars = normalized.unicodeScalars.filter { $0.value >= 0x21 && $0.value <= 0x7E }
        return String(String.UnicodeScalarView(scalars))
    }

    private var currentASRScope: String {
        ModelEndpoint.normalizedURL(asrEndpoint)
    }

    private func clearCredentialDrafts() {
        llmTokenInput = ""
        asrTokenInput = ""
    }

    private func resetCredentialState() {
        clearCredentialDrafts()
        savedLLMScope = nil
        savedASRScope = nil
        activeBridgeModel = nil
    }

    func chooseBridgeModel(_ model: LocalBridge.Model) {
        guard let bridge, !isSavingConfig else { return }
        clearCredentialDrafts()
        llm = ModelEndpoint(dialect: "deepseek", url: bridge.endpoint, model: model.id)
        asrMode = "local"
        applyConfig()
    }

    func applyDialectSelection(_ dialect: String) {
        guard !isSavingConfig else { return }
        var endpoint = llm
        guard endpoint.select(dialect) else { return }
        llm = endpoint
    }

    func setDriveMode(_ enabled: Bool) {
        guard !setupCheck, !driveModeLocked, driveMode != enabled else { return }
        driveMode = enabled
    }

    func applyConfig(clearLLMToken: Bool = false, clearASRToken: Bool = false) {
        guard !isSavingConfig else { return }
        let draft = ModelEndpoint(
            dialect: llm.dialect,
            url: Self.sanitizeASCIIIdentifier(llm.url),
            model: Self.sanitizeASCIIIdentifier(llm.model)
        )
        guard let endpoint = draft.resolved() else {
            if !draft.isSupported {
                configBanner = "Unsupported model protocol: \(draft.dialect)"
            } else if draft.effectiveURL.isEmpty {
                configBanner = "Enter an API base URL before saving."
            } else {
                configBanner = "Enter a vision model before saving."
            }
            return
        }
        let selectedBridge = bridge?.owns(endpoint.url) == true
        if selectedBridge && bridgeModel(for: endpoint) == nil {
            configBanner = "请通过桥接按钮选择模型。"
            return
        }
        let requestedASREndpoint = Self.sanitizeASCIIIdentifier(asrEndpoint)
        let requestedASRModel = Self.sanitizeASCIIIdentifier(asrModel)
        if !clearASRToken && asrMode != "local" {
            if requestedASREndpoint.isEmpty {
                configBanner = "Enter an ASR endpoint before saving."
                return
            }
            if requestedASRModel.isEmpty {
                configBanner = "Enter an ASR model before saving."
                return
            }
        }
        // Capture both drafts before normalized endpoints trigger didSet.
        let newLLMTok = clearLLMToken || selectedBridge ? "" : Self.sanitizeASCIIIdentifier(llmTokenInput)
        let newASRTok = clearASRToken || asrMode == "local" ? "" : Self.sanitizeASCIIIdentifier(asrTokenInput)
        llm = endpoint
        asrEndpoint = requestedASREndpoint
        asrModel = requestedASRModel
        llmTokenInput = newLLMTok
        asrTokenInput = newASRTok

        isSavingConfig = true
        configBanner = nil
        let requestWSURL = parsedWSURL
        let requestedASRService = currentASRScope

        Task { [asrMode, virtualCursorEnabled] in
            let result = await SkydiveSessionClient.postRuntimeConfig(
                wsURL: requestWSURL,
                llmDialect: endpoint.dialect,
                llmBaseURL: endpoint.url,
                llmModel: endpoint.model,
                llmToken: newLLMTok,
                clearLLMToken: clearLLMToken,
                virtualCursor: virtualCursorEnabled,
                asrMode: asrMode,
                asrEndpoint: requestedASREndpoint,
                asrModel: requestedASRModel,
                asrToken: newASRTok,
                clearASRToken: clearASRToken
            )
            self.isSavingConfig = false
            guard self.parsedWSURL == requestWSURL else {
                self.configBanner = "后端地址已变化，请重新连接并保存。"
                self.clearCredentialDrafts()
                return
            }
            switch result {
            case .success(let updated):
                self.applyRuntimeConfig(updated)
                let llmScope = self.llm.credentialScope
                let asrService = self.currentASRScope
                let keepLLM = llmScope == endpoint.credentialScope && !clearLLMToken && self.hasSavedLLMToken
                let keepASR = asrService == requestedASRService && !clearASRToken && updated.asrHasToken
                do {
                    try CredentialStore.shared.update([
                        (account: llmKeyAccount, secret: keepLLM ? newLLMTok : nil, service: llmScope),
                        (account: asrKeyAccount, secret: keepASR ? newASRTok : nil, service: asrService),
                    ])
                } catch {
                    self.savedLLMScope = nil
                    self.savedASRScope = nil
                    self.configBanner = "已应用到后端，但本机凭据保存失败：\(error.localizedDescription) 请检查设置并重试。"
                    return
                }
                self.defaults.set(self.activeBridgeModel?.title, forKey: "ms.saved.bridgeProfile")
                self.defaults.set(updated.llmDialect, forKey: "ms.saved.llmDialect")
                self.defaults.set(updated.llmBaseURL, forKey: "ms.saved.llmBaseURL")
                self.defaults.set(updated.llmModel, forKey: "ms.saved.llmModel")
                self.defaults.set(updated.asrMode, forKey: "ms.saved.asrMode")
                self.defaults.set(updated.asrEndpoint, forKey: "ms.saved.asrEndpoint")
                self.defaults.set(updated.asrModel, forKey: "ms.saved.asrModel")
                self.clearCredentialDrafts()
                self.configBanner = self.activeBridgeModel.map { "已切换到" + $0.title } ?? "Saved & applied"
            case .failure(let err):
                if let updateError = err as? ConfigUpdateError {
                    switch updateError {
                    case .rejected:
                        self.configBanner = "保存失败：\(err.localizedDescription)"
                        self.clearCredentialDrafts()
                        await self.syncConfigFromBackend()
                    case .insecureCredentialTransport:
                        self.configBanner = "保存被拒绝：非本机控制端必须使用 wss:// 或 https:// 才能发送密钥，草稿已保留。"
                    case .unconfirmed:
                        self.configBanner = "保存结果未确认，密钥草稿已保留；请检查连接后重试。"
                    }
                } else {
                    self.configBanner = "保存结果未确认（网络异常），密钥草稿已保留；请检查连接后重试。"
                }
            }
        }
    }

    func toggleLive() {
        setLive(!liveEnabled)
    }

    func setLive(_ enabled: Bool) {
        guard !setupCheck else { return }
        if enabled && AVCaptureDevice.authorizationStatus(for: .audio) != .authorized {
            requestMicPermission(startAfterGrant: true)
            return
        }
        liveEnabled = enabled
        session.setLive(enabled)
        if !enabled {
            isSpeaking = false
            micLevel = 0
        }
    }

    func submitDraft() {
        guard !setupCheck else { return }
        let text = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draftText = ""
        session.sendText(text)
    }

    func stopCurrentTask(scope: String = "user") {
        session.sendStop(scope: scope)
        if scope == "escape" {
            liveEnabled = false
            isSpeaking = false
        }
    }

    func dismissBubble() {
        bubbleDismissWork?.cancel()
        bubble = nil
    }

    func rerunTask(_ task: TaskRecord) {
        session.sendTaskAction("task.activate", taskId: task.id)
    }

    func dismissTask(_ task: TaskRecord) {
        session.sendTaskAction("task.dismiss", taskId: task.id)
        if activeTask?.id == task.id {
            activeTask = nil
        }
    }

    func clearCompletedTasks() {
        tasks.removeAll { !$0.isActive }
    }

    func refreshPermissions() {
        guard !setupCheck else { return }
        hasScreenPermission = CGPreflightScreenCaptureAccess()
        hasAccessibilityPermission = AXIsProcessTrusted()
        micAuthStatus = AVCaptureDevice.authorizationStatus(for: .audio)
        hasMicPermission = (micAuthStatus == .authorized)
        screenCaptureBlocked = !hasScreenPermission || session.screenCapture.permissionDenied
        micCaptureBlocked = liveEnabled && !hasMicPermission
        micSilentWarning = liveEnabled && hasMicPermission && session.micCapture.isDeliveringZeroSilence
        accessibilityBlocked = driveMode && !hasAccessibilityPermission
        session.setDriveMode(driveAllowed)
        if !screenCaptureBlocked && !micCaptureBlocked && !micSilentWarning && !accessibilityBlocked {
            permissionBannerDismissed = false
        }
    }

    func dismissPermissionBanner() {
        permissionBannerDismissed = true
    }

    func retryMicCapture() {
        guard !setupCheck else { return }
        session.micCapture.stop()
        if liveEnabled && hasMicPermission {
            session.micCapture.start()
        }
        refreshPermissions()
    }

    private func startPermissionWatchdog() {
        permissionTimer?.invalidate()
        permissionTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.pollPermissionsAndRecover()
            }
        }
    }

    private func pollPermissionsAndRecover() {
        guard !setupCheck else { return }
        refreshPermissions()
        guard connection == .connected else { return }

        // Only auto-start ScreenCaptureKit when preflight says authorized AND it did not already fail with TCC -3801,
        // so macOS never repeatedly pops the system Screen Recording modal while the user is opening System Settings.
        if hasScreenPermission && !session.screenCapture.permissionDenied && !session.screenCapture.isCapturing &&
            Date().timeIntervalSince(lastScreenRetryAt) >= 4.0 {
            lastScreenRetryAt = Date()
            Task {
                await session.retryScreenCaptureIfNeeded()
                await MainActor.run { self.refreshPermissions() }
            }
        }
        if liveEnabled && hasMicPermission && !session.micCapture.isRunning && !session.micCapture.isRestarting {
            session.micCapture.start()
        }
    }

    func relaunchApp() {
        let bundlePath = Bundle.main.bundleURL.path
        shutdown()
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/sh")
        proc.arguments = ["-c", "sleep 0.65 && /usr/bin/open -n \"$1\"", "--", bundlePath]
        try? proc.run()
        NSApp.terminate(nil)
    }

    func requestScreenPermission() {
        guard !setupCheck else { return }
        CGRequestScreenCaptureAccess()
        openPrivacyPane("Privacy_ScreenCapture")
    }

    func requestAccessibilityPermission() {
        guard !setupCheck else { return }
        let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opts)
        openPrivacyPane("Privacy_Accessibility")
    }

    func requestMicPermission(startAfterGrant: Bool = false) {
        guard !setupCheck else { return }
        let status = AVCaptureDevice.authorizationStatus(for: .audio)
        switch status {
        case .notDetermined:
            // Activate first so macOS presents the native TCC prompt cleanly without System Settings covering it.
            NSApp.activate(ignoringOtherApps: true)
            AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    self.refreshPermissions()
                    if granted && startAfterGrant {
                        self.setLive(true)
                    } else if granted && self.liveEnabled && self.connection == .connected {
                        self.session.micCapture.start()
                    } else if !granted {
                        self.openPrivacyPane("Privacy_Microphone")
                    }
                }
            }
        case .denied, .restricted:
            openPrivacyPane("Privacy_Microphone")
        case .authorized:
            retryMicCapture()
        @unknown default:
            openPrivacyPane("Privacy_Microphone")
        }
    }

    func openSoundInputSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Sound-Settings.extension") {
            NSWorkspace.shared.open(url)
        }
    }

    private func openPrivacyPane(_ anchor: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(anchor)") {
            NSWorkspace.shared.open(url)
        }
    }

    private func wireHotkeys() {
        hotkeys.onToggleVoiceMute = { [weak self] in
            Task { @MainActor in self?.toggleLive() }
        }
        hotkeys.onToggleFloatingBar = { [weak self] in
            Task { @MainActor in self?.onToggleBarRequested?() }
        }
        hotkeys.onToggleDrawMode = { [weak self] in
            Task { @MainActor in self?.overlay.toggleDrawMode() }
        }
        hotkeys.onEscapePressed = { [weak self] isDouble in
            Task { @MainActor in
                guard let self else { return }
                if self.overlay.handlesEscape && !isDouble {
                    self.overlay.clearInk()
                }
                if self.activeTask != nil || self.phase == .working || isDouble {
                    self.stopCurrentTask(scope: isDouble ? "escape" : "user")
                }
            }
        }
    }

    private func presentBubble(_ newBubble: LiveBubble, autoDismissAfter seconds: Double?) {
        bubbleDismissWork?.cancel()
        bubble = newBubble
        if let seconds {
            let work = DispatchWorkItem { [weak self] in
                if self?.bubble?.id == newBubble.id {
                    self?.bubble = nil
                }
            }
            bubbleDismissWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
        }
    }
}

// MARK: - SkydiveSessionDelegate

extension MiniSkydiveViewModel: SkydiveSessionDelegate {
    nonisolated func sessionDidChangeConnection(_ status: ConnectionStatus, detail: String?) {
        Task { @MainActor in
            self.connection = status
            self.connectionNote = (status == .connected) ? nil : detail
            if status == .connected {
                self.negotiatedDriveMode = self.session.negotiatedDriveMode
                await self.syncConfigFromBackend()
            } else {
                self.negotiatedDriveMode = .pending
            }
        }
    }

    nonisolated func sessionDidUpdatePhase(_ phase: AgentPhase, label: String, detail: String?) {
        Task { @MainActor in
            self.phase = phase
            self.phaseLabel = detail?.isEmpty == false ? detail! : label
            self.phaseDetail = detail
        }
    }

    nonisolated func sessionDidChangeLiveState(_ on: Bool, provider: String?) {
        Task { @MainActor in
            self.liveEnabled = on
            if !on {
                self.isSpeaking = false
                self.micLevel = 0
            }
        }
    }

    nonisolated func sessionDidUpdateVoiceActivity(speaking: Bool) {
        Task { @MainActor in
            self.isSpeaking = speaking
        }
    }

    nonisolated func sessionDidReceiveTranscript(_ text: String, final: Bool) {
        Task { @MainActor in
            let useCaption = self.routeRepliesToCaptions && text.count <= 140
            if useCaption {
                self.overlay.showCaption(text, ttlMs: final ? 4500 : nil, isTranscript: true)
            }
            self.presentBubble(
                LiveBubble(text: text, isTranscript: true, isFinal: final, usesScreenCaption: useCaption),
                autoDismissAfter: final ? 5.0 : nil
            )
        }
    }

    nonisolated func sessionDidReceiveReply(_ text: String) {
        Task { @MainActor in
            let useCaption = self.routeRepliesToCaptions && text.count <= 180
            if useCaption {
                self.overlay.showCaption(text, ttlMs: 8000, isTranscript: false)
            }
            self.presentBubble(
                LiveBubble(text: text, isTranscript: false, isFinal: true, usesScreenCaption: useCaption),
                autoDismissAfter: text.count > 160 ? nil : 12.0
            )
        }
    }

    nonisolated func sessionDidReceiveInk(_ instruction: InkDrawInstruction) {
        Task { @MainActor in
            self.overlay.applyInk(instruction)
        }
    }

    nonisolated func sessionDidUpdateTask(_ task: TaskRecord) {
        Task { @MainActor in
            if let idx = self.tasks.firstIndex(where: { $0.id == task.id }) {
                self.tasks[idx] = task
            } else {
                self.tasks.insert(task, at: 0)
                if self.tasks.count > 60 {
                    self.tasks.removeLast(self.tasks.count - 60)
                }
            }
            if task.isActive {
                self.activeTask = task
            } else if self.activeTask?.id == task.id {
                self.activeTask = nil
            }
        }
    }

    nonisolated func sessionDidExecuteClick(atDisplayPoint point: CGPoint) {
        Task { @MainActor in
            self.overlay.showClickRipple(atDisplayPoint: point)
        }
    }

    nonisolated func sessionDidMoveVirtualCursor(atDisplayPoint point: CGPoint, verb: String) {
        Task { @MainActor in
            self.overlay.showVirtualCursor(atDisplayPoint: point, verb: verb)
        }
    }

    nonisolated func sessionDidUpdateMicLevel(_ level: Float) {
        Task { @MainActor in
            self.micLevel = level
        }
    }

    nonisolated func sessionDidReceiveError(code: String, message: String) {
        Task { @MainActor in
            self.refreshPermissions()
            if code == "screen" || code == "mic" {
                // Keep the compact permission strip visible rather than spamming transient toast bubbles
                return
            }
            let cleanMsg = message.trimmingCharacters(in: .whitespacesAndNewlines)
            self.presentBubble(
                LiveBubble(text: cleanMsg.isEmpty ? "Request failed" : cleanMsg, isTranscript: false, isFinal: true, usesScreenCaption: false),
                autoDismissAfter: 9.0
            )
        }
    }
}
