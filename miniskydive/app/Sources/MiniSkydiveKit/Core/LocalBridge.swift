import Foundation

/// The desktop UI needs routing metadata only. The backend owns authentication.
public struct LocalBridge {
    public struct Model: Identifiable {
        public let id: String
        public let title: String
    }

    private let port: Int
    public let models: [Model]
    public var endpoint: String { "http://127.0.0.1:\(port)/v1" }

    public static func load() -> LocalBridge? {
        let path = ProcessInfo.processInfo.environment["SKYDIVE_BRIDGE_CONFIG"] ?? "~/.config/miniskydive/bridge.json"
        let url = URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
        guard let data = try? Data(contentsOf: url) else { return nil }
        return LocalBridge(data: data)
    }

    init?(data: Data) {
        struct Routes: Decodable {
            let port: Int
            let gpt, deepseek: String
        }
        guard let routes = try? JSONDecoder().decode(Routes.self, from: data),
              (1024...65535).contains(routes.port), routes.gpt != routes.deepseek,
              [routes.gpt, routes.deepseek].allSatisfy({
                  $0.wholeMatch(of: #/[A-Za-z0-9][A-Za-z0-9._:-]{0,95}/#) != nil
              }) else { return nil }
        port = routes.port
        models = [Model(id: routes.gpt, title: "GPT"), Model(id: routes.deepseek, title: "DeepSeek")]
    }

    /// Never attach a custom provider key to this listener, even if the user edits its path.
    public func owns(_ address: String) -> Bool {
        guard let url = URL(string: address) else { return false }
        return BrainLauncher.isLocalURL(url) && url.port == port
    }
}
