// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import Foundation

/// The wire provider and the case-sensitive URL together identify a model service.
public struct ModelEndpoint: Equatable, Sendable {
    private static let supportedDialects: Set<String> = [
        "deepseek", "openai", "qwen4", "openai_realtime", "gemini_live",
    ]

    public var dialect: String
    public var url: String
    public var model: String

    public init(dialect: String, url: String, model: String) {
        self.dialect = dialect
        self.url = url
        self.model = model
    }

    public static func normalizedURL(_ raw: String) -> String {
        var url = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        while url.hasSuffix("/") { url.removeLast() }
        return url
    }

    public static func canonicalDialect(_ raw: String) -> String {
        switch raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "gemini-live": return "gemini_live"
        case "openai-realtime", "realtime": return "openai_realtime"
        case let value: return value
        }
    }

    /// Launcher overrides are emitted only for a complete, user-saved endpoint.
    /// Without one, the backend keeps its external config.toml/environment setup.
    public static func launchEnvironment(
        savedDialect: String?,
        savedURL: String?,
        savedModel: String?
    ) -> [String: String]? {
        guard let savedDialect, let savedURL, let savedModel else { return nil }
        let dialect = savedDialect.trimmingCharacters(in: .whitespacesAndNewlines)
        let url = savedURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let model = savedModel.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !dialect.isEmpty, !url.isEmpty, !model.isEmpty,
              let resolved = ModelEndpoint(dialect: dialect, url: url, model: model).resolved()
        else { return nil }
        return [
            "SKYDIVE_DS_DIALECT": resolved.dialect,
            "SKYDIVE_API_BASE_URL": resolved.url,
            "SKYDIVE_MODEL": resolved.model,
        ]
    }

    // Keep automatic detection in sync with Python resolve_realtime_provider.
    private var provider: String {
        let d = Self.canonicalDialect(dialect)
        let m = model.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let u = Self.normalizedURL(url).lowercased()
        if d == "gemini_live" { return "gemini_live" }
        if d == "openai_realtime" { return "openai_realtime" }
        if u.contains("bidigeneratecontent") ||
            (m.contains("gemini") && (m.contains("-live") || m.contains("_live") || m.hasSuffix("live"))) {
            return "gemini_live"
        }
        if ((u.hasPrefix("ws://") || u.hasPrefix("wss://")) && u.contains("/realtime")) ||
            (m.contains("realtime") && !m.contains("gemini")) {
            return "openai_realtime"
        }
        return "http"
    }

    private var defaults: (url: String, model: String) {
        switch provider {
        case "gemini_live":
            return (
                "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
                "gemini-2.0-flash-live-001"
            )
        case "openai_realtime": return ("wss://api.openai.com/v1/realtime", "gpt-4o-realtime-preview")
        default: return ("http://127.0.0.1:8000/v1", "your-vision-model")
        }
    }

    public var usesHTTP: Bool { provider == "http" }
    public var isSupported: Bool { Self.supportedDialects.contains(Self.canonicalDialect(dialect)) }

    public var effectiveURL: String {
        let value = Self.normalizedURL(url)
        return value.isEmpty && !usesHTTP ? defaults.url : value
    }

    public var credentialScope: String? {
        let endpoint = effectiveURL
        return endpoint.isEmpty ? nil : provider + "|" + endpoint
    }

    public func resolved() -> ModelEndpoint? {
        let canonical = Self.canonicalDialect(dialect)
        guard Self.supportedDialects.contains(canonical) else { return nil }
        var value = self
        value.dialect = canonical
        let selected = value.defaults
        value.url = Self.normalizedURL(value.url)
        value.model = value.model.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.url.isEmpty {
            guard !value.usesHTTP else { return nil }
            value.url = selected.url
        }
        if value.model.isEmpty {
            guard !value.usesHTTP else { return nil }
            value.model = selected.model
        }
        return value
    }

    @discardableResult
    public mutating func select(_ dialect: String) -> Bool {
        let targetDialect = Self.canonicalDialect(dialect)
        guard Self.supportedDialects.contains(targetDialect),
              Self.canonicalDialect(self.dialect) != targetDialect else { return false }
        let previousProvider = provider
        self.dialect = targetDialect
        let target = ModelEndpoint(dialect: targetDialect, url: "", model: "")
        // HTTP dialects can share a custom gateway. Do not carry one service's
        // WebSocket path or realtime model ID into another provider.
        let changed = previousProvider != target.provider
        if changed {
            url = target.defaults.url
            model = target.defaults.model
        } else {
            url = Self.normalizedURL(url)
            model = model.trimmingCharacters(in: .whitespacesAndNewlines)
            if url.isEmpty { url = target.defaults.url }
            if model.isEmpty { model = target.defaults.model }
        }
        return true
    }
}
