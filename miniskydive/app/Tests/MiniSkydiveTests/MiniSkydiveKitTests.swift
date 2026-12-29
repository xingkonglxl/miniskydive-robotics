// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import CoreGraphics
import Foundation
import Testing
@testable import MiniSkydiveKit

@Suite("MiniSkydiveKit Clean-Room Tests")
struct MiniSkydiveKitTests {

    @Test("Bridge routes are opt-in, local and distinct")
    func bridgeRouting() throws {
        func decode(_ port: Int, _ model: String) throws -> LocalBridge? {
            let routes: [String: Any] = ["port": port, "gpt": "vision:v1", "deepseek": model]
            return LocalBridge(data: try JSONSerialization.data(withJSONObject: routes))
        }
        let bridge = try #require(try decode(8020, "vision-fast"))
        #expect(bridge.endpoint == "http://127.0.0.1:8020/v1")
        #expect(bridge.models.map(\.id) == ["vision:v1", "vision-fast"])
        #expect(bridge.owns(bridge.endpoint + "/"))
        #expect(bridge.owns("http://localhost:8020/"))
        #expect(!bridge.owns("https://example.com:8020/v1"))
        #expect(!bridge.owns("http://127.0.0.1:8021/v1"))
        #expect(try decode(1023, "fast") == nil)
        #expect(try decode(65536, "fast") == nil)
        for invalid in ["", "vision:v1", "-leading", "bad\n", String(repeating: "x", count: 97)] {
            #expect(try decode(8020, invalid) == nil)
        }
    }

    @Test("MediaPacketCodec encodes and decodes big-endian >BdI headers accurately")
    func mediaPacketRoundTrip() {
        let payload = Data([0xDE, 0xAD, 0xBE, 0xEF])
        let encoded = MediaPacketCodec.encode(channel: .jpegFrame, timestamp: 12.345, sequence: 42, payload: payload)
        #expect(encoded.count == 13 + payload.count)

        let decoded = MediaPacketCodec.decodeHeader(encoded)
        #expect(decoded != nil)
        #expect(decoded?.channel == MediaChannel.jpegFrame.rawValue)
        #expect(abs((decoded?.timestamp ?? 0) - 12.345) < 1e-6)
        #expect(decoded?.sequence == 42)
        #expect(encoded.subdata(in: 13..<encoded.count) == payload)
    }

    @Test("BrainLauncher prefers embedded DMG Python, then legacy bootstrap, then brain.json, then ancestor venv")
    func brainLauncherResolutionOrder() {
        let allInOne = BrainLauncher.resolvePlan(
            bundlePath: "/Applications/MiniSkydive.app",
            supportDir: "/Users/test/Library/Application Support/Skydive-Agent",
            installRecord: nil,
            fileExists: { path in
                path == "/Applications/MiniSkydive.app/Contents/Resources/backend/config.toml"
                    || path == "/Applications/MiniSkydive.app/Contents/Resources/backend/python/bin/python3"
            }
        )
        #expect(allInOne?.pythonExecutable == "/Applications/MiniSkydive.app/Contents/Resources/backend/python/bin/python3")
        #expect(allInOne?.workingDirectory == "/Users/test/Library/Application Support/Skydive-Agent")
        #expect(allInOne?.bootstrapScript == nil)

        let embedded = BrainLauncher.resolvePlan(
            bundlePath: "/Applications/MiniSkydive.app",
            supportDir: "/Users/test/Library/Application Support/Skydive-Agent",
            installRecord: nil,
            fileExists: { path in
                path == "/Applications/MiniSkydive.app/Contents/Resources/backend/config.toml"
                    || path == "/Applications/MiniSkydive.app/Contents/Resources/backend/setup_runtime.sh"
            }
        )
        #expect(embedded?.pythonExecutable == "/Users/test/Library/Application Support/Skydive-Agent/venv/bin/python")
        #expect(embedded?.workingDirectory == "/Users/test/Library/Application Support/Skydive-Agent")
        #expect(embedded?.bootstrapScript == "/Applications/MiniSkydive.app/Contents/Resources/backend/setup_runtime.sh")

        let record = BrainLauncher.InstallRecord(python: "/repo/.venv/bin/python", root: "/repo")
        let fromRecord = BrainLauncher.resolvePlan(
            bundlePath: "/tmp/Other.app",
            supportDir: "/tmp/support",
            installRecord: record,
            fileExists: { path in
                path == "/repo/.venv/bin/python" || path == "/repo/config.toml"
            }
        )
        #expect(fromRecord?.pythonExecutable == "/repo/.venv/bin/python")
        #expect(fromRecord?.configPath == "/repo/config.toml")
        #expect(fromRecord?.bootstrapScript == nil)
    }

    @Test("QuartzActionExecutor parses all supported wire commands and maps Retina coordinates")
    func wireCommandParsingAndMapping() {
        #expect(QuartzActionExecutor.parse(line: "click 735 478") == .click(x: 735, y: 478, button: "left", clicks: 1))
        #expect(QuartzActionExecutor.parse(line: "click 100 200 right") == .click(x: 100, y: 200, button: "right", clicks: 1))
        #expect(QuartzActionExecutor.parse(line: "double 320 180") == .click(x: 320, y: 180, button: "left", clicks: 2))
        #expect(QuartzActionExecutor.parse(line: "drag 10 20 300 400") == .drag(x1: 10, y1: 20, x2: 300, y2: 400))
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 0 -120") == .scroll(x: 500, y: 500, dx: 0, dy: -120))
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 1.9 -2.8") == .scroll(x: 500, y: 500, dx: 1, dy: -2))
        #expect(QuartzActionExecutor.parse(line: "move 10 nan") == nil)
        #expect(QuartzActionExecutor.parse(line: "drag 1 2 3 nope") == nil)
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 2147483648 0") == nil)
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 0 -2147483649") == nil)
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 inf 0") == nil)
        #expect(QuartzActionExecutor.parse(line: "type \"你好 MiniSkydive\"") == .typeText("你好 MiniSkydive"))
        #expect(QuartzActionExecutor.parse(line: "press cmd+shift+p") == .press(keys: ["cmd", "shift", "p"]))
        #expect(QuartzActionExecutor.parse(line: "wait 450") == .wait(milliseconds: 450))
        #expect(QuartzActionExecutor.parse(line: "done \"all set\"") == .done("all set"))

        let pt = QuartzActionExecutor.mapToDisplayPoint(
            x: 1470, y: 956,
            frameSize: CGSize(width: 2940, height: 1912),
            displayBounds: CGRect(x: 0, y: 0, width: 1470, height: 956)
        )
        #expect(abs(pt.x - 735.0) < 0.01)
        #expect(abs(pt.y - 478.0) < 0.01)
    }

    @Test("Command display targets reject invalid IDs and stale screens before input dispatch")
    func commandDisplayTargetValidation() {
        let active: CGDirectDisplayID = 42
        func error(_ target: Int?) -> String? {
            QuartzActionExecutor.targetDisplayError(commandDisplayId: target, activeDisplayId: active)
        }
        #expect(error(nil) == nil)
        #expect(error(42) == nil)
        #expect(error(7) == "stale_display_target")
        for invalid in [-1, 0, Int(UInt32.max) + 1] {
            #expect(error(invalid) == "invalid_display_id")
        }
        #expect(QuartzActionExecutor.targetDisplayError(
            commandDisplayId: Int(UInt32.max), activeDisplayId: .max
        ) == nil)
    }

    @Test("QuartzActionExecutor scrolls down for dy > 0 and right for dx > 0, matching the wire protocol")
    func scrollDirectionMatchesProtocol() {
        // Quartz: positive wheel1 = up, positive wheel2 = left. Wire: positive dy = down, positive dx = right.
        let down = QuartzActionExecutor.quartzWheelDeltas(dx: 0, dy: 400)
        #expect(down.wheel1 == -400 && down.wheel2 == 0)
        let up = QuartzActionExecutor.quartzWheelDeltas(dx: 0, dy: -120)
        #expect(up.wheel1 == 120 && up.wheel2 == 0)
        let right = QuartzActionExecutor.quartzWheelDeltas(dx: 80, dy: 0)
        #expect(right.wheel1 == 0 && right.wheel2 == -80)
        let extreme = QuartzActionExecutor.quartzWheelDeltas(dx: .min, dy: .min)
        #expect(extreme.wheel1 == .max && extreme.wheel2 == .max)
    }

    @Test("FrameDiffEstimator detects localized visual change bounding rect")
    func frameDiffRectDetection() {
        let gridW = 16
        let gridH = 10
        let prev = [UInt8](repeating: 40, count: gridW * gridH)
        var curr = prev
        // Mutate a localized patch at (x=4..6, y=2..3)
        for y in 2...3 {
            for x in 4...6 {
                curr[y * gridW + x] = 200
            }
        }
        let rect = FrameDiffEstimator.computeChangedRect(
            previous: prev,
            current: curr,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000
        )
        #expect(rect == [400, 200, 300, 200])

        let identical = FrameDiffEstimator.computeChangedRect(
            previous: prev,
            current: prev,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000
        )
        #expect(identical == [0, 0, 0, 0])

        // Two tiny distant corner pixels must produce a tiny true changeRatio (< 2%), NOT a 90% bounding box
        var twoCorners = prev
        twoCorners[1 * gridW + 0] = 220
        twoCorners[(gridH - 1) * gridW + (gridW - 1)] = 220
        let cornerMetrics = FrameDiffEstimator.computeChangedMetrics(
            previous: prev,
            current: twoCorners,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000,
            skipMenuBarRow: true
        )
        #expect(cornerMetrics.ratio > 0.0)
        #expect(cornerMetrics.ratio < 0.02)

        // Menu-bar row 0 and bottom-center Floating Bar zone must produce 0.0 ratio
        var hudOnly = prev
        hudOnly[0 * gridW + 14] = 250 // menu bar clock / ClashX speed
        hudOnly[(gridH - 1) * gridW + (gridW / 2)] = 250 // floating bar center
        let hudMetrics = FrameDiffEstimator.computeChangedMetrics(
            previous: prev,
            current: hudOnly,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000,
            skipMenuBarRow: true
        )
        #expect(hudMetrics.ratio == 0.0)
    }

    @Test("InkDrawInstruction parses extended colors and projects Retina norm_points accurately")
    func inkParsingAndProjection() {
        let raw: [String: Any] = [
            "shape": "pen",
            "color": "emerald",
            "ttl_ms": 9000,
            "params": [
                "points": [[735, 478], [1470, 956]],
                "norm_points": [[0.25, 0.5], [0.75, 0.5]],
                "frame_w": 2940,
                "frame_h": 1912,
                "width": 5.5,
            ],
        ]
        let inst = SkydiveSessionClient.parseInkInstruction(from: raw)
        #expect(inst != nil)
        #expect(inst?.shape == "pen")
        #expect(inst?.color == "emerald")
        #expect(inst?.ttlMs == 9000)

        let projected = OverlayController.projectPoints(
            instruction: inst!,
            displaySize: CGSize(width: 1470, height: 956)
        )
        #expect(projected.count == 2)
        #expect(abs(projected[0].x - 367.5) < 0.01)
        #expect(abs(projected[0].y - 478.0) < 0.01)
        #expect(abs(projected[1].x - 1102.5) < 0.01)
        #expect(abs(projected[1].y - 478.0) < 0.01)
    }

    @Test("InkPalette resolves ink, coral, brown, and hex colors accurately without sky fallback")
    func inkPaletteColors() {
        let ink = InkPalette.color("ink").usingColorSpace(.sRGB)!
        #expect(ink.redComponent < 0.15 && ink.greenComponent < 0.20 && ink.blueComponent < 0.30)

        let coral = InkPalette.color("coral").usingColorSpace(.sRGB)!
        #expect(coral.redComponent > 0.90 && coral.greenComponent < 0.50 && coral.blueComponent < 0.45)

        let sky = InkPalette.color("sky").usingColorSpace(.sRGB)!
        #expect(abs(ink.blueComponent - sky.blueComponent) > 0.5)

        let hex = InkPalette.color("#123456").usingColorSpace(.sRGB)!
        #expect(abs(hex.redComponent - (0x12 / 255.0)) < 0.01)
        #expect(abs(hex.greenComponent - (0x34 / 255.0)) < 0.01)
        #expect(abs(hex.blueComponent - (0x56 / 255.0)) < 0.01)
    }

    @Test("ModelEndpoint keeps provider scopes consistent across protocol switches")
    func modelEndpointRouting() {
        let geminiURL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        var endpoint = ModelEndpoint(dialect: "gemini_live", url: "", model: "")
        #expect(!endpoint.usesHTTP)
        #expect(endpoint.isSupported)
        #expect(endpoint.effectiveURL == geminiURL)
        #expect(endpoint.credentialScope == "gemini_live|" + geminiURL)

        let selectedRealtime = endpoint.select("openai_realtime")
        #expect(selectedRealtime)
        #expect(endpoint.url == "wss://api.openai.com/v1/realtime")
        #expect(endpoint.model == "gpt-4o-realtime-preview")
        let selectedHTTP = endpoint.select("deepseek")
        #expect(selectedHTTP)
        #expect(endpoint.usesHTTP)
        #expect(endpoint.url == "http://127.0.0.1:8000/v1")
        #expect(endpoint.model == "your-vision-model")

        var gateway = ModelEndpoint(
            dialect: "deepseek",
            url: "  https://Gateway.Example.com/v1/CasePath/  ",
            model: "vision"
        )
        #expect(gateway.effectiveURL == "https://Gateway.Example.com/v1/CasePath")
        #expect(gateway.credentialScope == "http|https://Gateway.Example.com/v1/CasePath")
        let selectedOpenAI = gateway.select("openai")
        #expect(selectedOpenAI)
        #expect(gateway.url == "https://Gateway.Example.com/v1/CasePath")
        #expect(gateway.model == "vision")
        #expect(gateway.credentialScope == "http|https://Gateway.Example.com/v1/CasePath")
        let selectedGemini = gateway.select("gemini-live")
        #expect(selectedGemini)
        #expect(gateway.dialect == "gemini_live")
        #expect(gateway.url == geminiURL)
        #expect(gateway.model == "gemini-2.0-flash-live-001")
        let selectedUnknown = gateway.select("unknown")
        #expect(!selectedUnknown)
        #expect(gateway.dialect == "gemini_live")

        let missingHTTPURL = ModelEndpoint(dialect: "deepseek", url: "  ", model: "vision")
        #expect(missingHTTPURL.effectiveURL.isEmpty)
        #expect(missingHTTPURL.credentialScope == nil)
        #expect(missingHTTPURL.resolved() == nil)
        let missingHTTPModel = ModelEndpoint(dialect: "deepseek", url: "https://example.com/v1", model: "  ")
        #expect(missingHTTPModel.resolved() == nil)

        let blankRealtime = ModelEndpoint(dialect: "openai_realtime", url: "  ", model: "")
        #expect(blankRealtime.effectiveURL == "wss://api.openai.com/v1/realtime")
        #expect(blankRealtime.resolved()?.url == "wss://api.openai.com/v1/realtime")
        #expect(blankRealtime.resolved()?.model == "gpt-4o-realtime-preview")

        let detected = ModelEndpoint(
            dialect: "custom",
            url: "https://example.com/ws/models/BidiGenerateContent",
            model: ""
        )
        #expect(!detected.usesHTTP)
        #expect(!detected.isSupported)
    }

    @Test("Drive commands require both requested and negotiated drive mode")
    func driveModeNegotiation() {
        let locked = SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: true,
            response: ["mode": "dry-run", "drive_locked": true]
        )
        #expect(locked == .dryRun(locked: true))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "drive", requestedDrive: true, negotiatedDriveMode: locked
        ))
        #expect(SkydiveSessionClient.commandModeAllowed(
            "dry-run", requestedDrive: true, negotiatedDriveMode: locked
        ))

        let accepted = SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: true,
            response: ["mode": "drive", "drive_locked": false]
        )
        #expect(accepted == .drive)
        #expect(SkydiveSessionClient.commandModeAllowed(
            "drive", requestedDrive: true, negotiatedDriveMode: accepted
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "drive", requestedDrive: false, negotiatedDriveMode: accepted
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "drive", requestedDrive: true, negotiatedDriveMode: .pending
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "drive", requestedDrive: true, negotiatedDriveMode: .dryRun(locked: false)
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "click 20 40", requestedDrive: true, negotiatedDriveMode: accepted
        ))
        #expect(SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: true, response: [:]
        ) == .dryRun(locked: false))
        #expect(SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: true, response: ["mode": "unknown"]
        ) == .dryRun(locked: false))
        #expect(SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: false, response: ["mode": "drive"]
        ) == .dryRun(locked: false))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "DRY-RUN", requestedDrive: true, negotiatedDriveMode: accepted
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            " dry-run ", requestedDrive: true, negotiatedDriveMode: accepted
        ))
        #expect(!SkydiveSessionClient.commandModeAllowed(
            "Drive", requestedDrive: true, negotiatedDriveMode: accepted
        ))
        #expect(SkydiveSessionClient.parseNegotiatedDriveMode(
            requestedDrive: true, response: ["mode": " DRIVE "]
        ) == .dryRun(locked: false))
    }

    @Test("Model endpoint canonicalization and launcher overrides preserve external config")
    func modelEndpointLaunchEnvironment() {
        #expect(ModelEndpoint.canonicalDialect("  GEMINI-LIVE  ") == "gemini_live")
        #expect(ModelEndpoint.canonicalDialect("OpenAI-Realtime") == "openai_realtime")
        #expect(ModelEndpoint.launchEnvironment(
            savedDialect: nil, savedURL: "https://example.com/v1", savedModel: "vision"
        ) == nil)
        #expect(ModelEndpoint.launchEnvironment(
            savedDialect: "deepseek", savedURL: " ", savedModel: "vision"
        ) == nil)
        #expect(ModelEndpoint.launchEnvironment(
            savedDialect: "deepseek", savedURL: "", savedModel: "vision"
        ) == nil)

        let env = ModelEndpoint.launchEnvironment(
            savedDialect: " DeepSeek ",
            savedURL: " https://gateway.example.com/v1/ ",
            savedModel: " vision "
        )
        #expect(env == [
            "SKYDIVE_DS_DIALECT": "deepseek",
            "SKYDIVE_API_BASE_URL": "https://gateway.example.com/v1",
            "SKYDIVE_MODEL": "vision",
        ])
    }

    @Test("QuartzActionExecutor rejects non-exact wire modes before executing")
    func quartzRejectsMalformedCommandModes() async {
        let executor = QuartzActionExecutor()
        for mode in ["DRY-RUN", " dry-run ", "Drive", "", "other"] {
            let outcome = await executor.execute(
                command: IncomingCommand(
                    cmdId: "bad-\(mode)", line: "click 1 2",
                    frameSeq: 0, mode: mode, displayId: 0
                ),
                frameSize: CGSize(width: 100, height: 100),
                displayId: 0
            )
            #expect(!outcome.ok)
            #expect(outcome.error == "invalid_command_mode")
        }

        let preview = await executor.execute(
            command: IncomingCommand(
                cmdId: "preview", line: "click 1 2",
                frameSeq: 0, mode: "dry-run", displayId: 0
            ),
            frameSize: CGSize(width: 100, height: 100),
            displayId: 0
        )
        #expect(preview.ok)
        #expect(preview.error == nil)
    }

    @Test("Remote credential-bearing config updates require TLS")
    func configCredentialTransportRequiresTLS() async throws {
        let local = URL(string: "ws://127.0.0.1:8790/ws")!
        try SkydiveSessionClient.validateConfigTransport(wsURL: local, containsCredential: true)

        let plain = URL(string: "ws://control.example.invalid/ws")!
        try SkydiveSessionClient.validateConfigTransport(wsURL: plain, containsCredential: false)
        do {
            try SkydiveSessionClient.validateConfigTransport(wsURL: plain, containsCredential: true)
            Issue.record("plain remote transport unexpectedly accepted a credential")
        } catch let error as ConfigUpdateError {
            #expect(error == .insecureCredentialTransport)
        }

        let secure = URL(string: "wss://control.example.invalid/ws")!
        try SkydiveSessionClient.validateConfigTransport(wsURL: secure, containsCredential: true)
        #expect(SkydiveSessionClient.httpBaseURL(from: secure).scheme == "https")
        #expect(SkydiveSessionClient.httpBaseURL(from: URL(string: "https://control.example.invalid/ws")!).scheme == "https")

        let result = await SkydiveSessionClient.postRuntimeConfig(
            wsURL: plain,
            llmDialect: "deepseek",
            llmBaseURL: "https://llm.example.com/v1",
            llmModel: "vision",
            llmToken: "test-token-not-a-secret",
            clearLLMToken: false,
            asrMode: "local",
            asrEndpoint: "",
            asrModel: "",
            asrToken: nil,
            clearASRToken: false
        )
        switch result {
        case .failure(let error):
            #expect((error as? ConfigUpdateError) == .insecureCredentialTransport)
        case .success:
            Issue.record("credential-bearing config request unexpectedly succeeded")
        }
    }

    @Test("Config update distinguishes explicit rejection from an unconfirmed response")
    func configUpdateResponseClassification() throws {
        let url = URL(string: "https://control.example.invalid/v1/config")!
        func response(_ status: Int) -> HTTPURLResponse {
            HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!
        }

        for (status, body, expected) in [
            (400, "", ConfigUpdateError.rejected(statusCode: 400)),
            (503, "", .unconfirmed(statusCode: 503)),
            (200, "truncated", .unconfirmed(statusCode: 200)),
            (200, "{}", .unconfirmed(statusCode: 200)),
            (200, #"{"url":"https://llm.example.com/v1","model":"vision","has_token":true}"#, .unconfirmed(statusCode: 200)),
        ] {
            let result = SkydiveSessionClient.configResponse(data: Data(body.utf8), response: response(status))
            #expect(result == .failure(expected))
        }

        let body = try JSONSerialization.data(withJSONObject: [
            "llm": [
                "dialect": "deepseek",
                "base_url": "https://llm.example.com/v1",
                "model": "vision",
                "has_api_key": true,
            ],
            "asr": ["mode": "local", "has_api_key": false],
            "capture": ["max_edge": 1280, "jpeg_quality": 58],
        ])
        switch SkydiveSessionClient.configResponse(data: body, response: response(200)) {
        case .success(let config):
            #expect(config.llmDialect == "deepseek")
            #expect(config.llmHasToken)
        case .failure(let error):
            Issue.record("valid HTTP 200 failed: \(error)")
        }
    }

    @Test("CredentialStore writes owner-only files bound to one service")
    func credentialStorePermissionsAndBinding() throws {
        let fm = FileManager.default
        let directory = fm.temporaryDirectory
            .appendingPathComponent("MiniSkydiveCredentialTests-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: directory) }

        let store = CredentialStore(directory: directory)
        let service = "http|https://gateway.example.com/v1"
        try store.update([
            (account: "vision_llm_api_key", secret: "synthetic-credential-value", service: service),
            (account: "remote_asr_api_key", secret: "synthetic-asr-value", service: "asr-service"),
        ])

        let file = directory.appendingPathComponent("credentials.json")
        let attrs = try fm.attributesOfItem(atPath: file.path)
        let fileMode = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        #expect(fileMode & 0o777 == 0o600)
        let dirAttrs = try fm.attributesOfItem(atPath: directory.path)
        let dirMode = (dirAttrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        #expect(dirMode & 0o777 == 0o700)
        #expect(store.load(account: "vision_llm_api_key", service: service) == "synthetic-credential-value")
        #expect(store.load(account: "vision_llm_api_key", service: "http|https://other.example.com/v1") == nil)
        let stored = try String(contentsOf: file, encoding: .utf8)
        #expect(!stored.contains("gateway.example.com"))

        try store.update([(account: "vision_llm_api_key", secret: "", service: service)])
        #expect(store.load(account: "vision_llm_api_key", service: service) == "synthetic-credential-value")
        #expect(store.load(account: "remote_asr_api_key", service: "asr-service") == "synthetic-asr-value")

        try store.update([(account: "vision_llm_api_key", secret: "", service: "other-service")])
        #expect(store.load(account: "vision_llm_api_key", service: service) == nil)
        #expect(store.load(account: "remote_asr_api_key", service: "asr-service") == "synthetic-asr-value")
    }

    @Test("CredentialStore removes its temporary file and preserves prior credentials on chmod failure")
    func credentialStoreFailsClosedOnPermissionFailure() throws {
        let fm = FileManager.default
        let directory = fm.temporaryDirectory
            .appendingPathComponent("MiniSkydiveCredentialFailure-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: directory) }

        let account = "vision_llm_api_key"
        let service = "http|https://gateway.example.com/v1"
        let original = CredentialStore(directory: directory)
        try original.update([(account: account, secret: "synthetic-original", service: service)])

        let failing = CredentialStore(directory: directory) { _, _ in -1 }
        #expect(throws: POSIXError.self) {
            try failing.update([(account: account, secret: "synthetic-unpersisted-value", service: service)])
        }

        let file = directory.appendingPathComponent("credentials.json")
        #expect(fm.fileExists(atPath: file.path))
        #expect(original.load(account: account, service: service) == "synthetic-original")
        let leftovers = (try? fm.contentsOfDirectory(atPath: directory.path)) ?? []
        #expect(!leftovers.contains { $0.hasPrefix(".credentials-") })
        let stored = try String(contentsOf: file, encoding: .utf8)
        #expect(!stored.contains("synthetic-unpersisted-value"))
    }

    @Test("MicCaptureEngine skips AVAudioEngine cleanly without crashing when no default input device exists (Issue #27)")
    func micCaptureSkipsWithoutDefaultInputDevice() {
        let engine = MicCaptureEngine(defaultInputDeviceAvailable: { false })
        var receivedError: String?
        engine.onError = { msg in
            receivedError = msg
        }

        engine.start()

        #expect(engine.isRunning == false)
        #expect(engine.voiceProcessingActive == false)
        #expect(receivedError?.contains("No default microphone input device") == true)

        // Calling stop() after skipped start must also remain a safe no-op
        engine.stop()
        #expect(engine.isRunning == false)
    }
}
