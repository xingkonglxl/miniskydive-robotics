// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
import CryptoKit
import Darwin
import Foundation

/// User-private JSON (not encrypted). Each key is bound to a fingerprint of its
/// normalized service, so changing the address cannot reuse an old credential.
package struct CredentialStore {
    package static let shared = CredentialStore(
        directory: BrainLauncher.supportDirectoryURL,
        privateDirectory: (ProcessInfo.processInfo.environment["SKYDIVE_SUPPORT_DIR"] ?? "").isEmpty
    )

    private static let lock = NSLock()
    private let directory: URL
    private let privateDirectory: Bool
    private var file: URL { directory.appendingPathComponent("credentials.json") }
    private let setPermissions: (Int32, mode_t) -> Int32

    init(directory: URL, privateDirectory: Bool = true, setPermissions: @escaping (Int32, mode_t) -> Int32 = fchmod) {
        self.directory = directory
        self.privateDirectory = privateDirectory
        self.setPermissions = setPermissions
    }

    private func fingerprint(_ service: String) -> String {
        SHA256.hash(data: Data(service.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private func read() -> [String: String] {
        guard let data = try? Data(contentsOf: file),
              let values = try? JSONDecoder().decode([String: String].self, from: data) else {
            return [:]
        }
        return values
    }

    package func load(account: String, service: String?) -> String? {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        guard let service, !service.isEmpty else { return nil }
        let dict = read()
        guard dict[account + ".endpoint"] == fingerprint(service),
              let value = dict[account], !value.isEmpty else { return nil }
        return value
    }

    /// Apply both accounts atomically. A nil secret clears the entry; an empty
    /// field keeps it only for the same service.
    package func update(_ entries: [(account: String, secret: String?, service: String?)]) throws {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        let previous = read()
        var values = previous
        for (account, secret, service) in entries {
            let scope = account + ".endpoint"
            if let service, !service.isEmpty, let secret {
                let bound = fingerprint(service)
                let trimmed = secret.trimmingCharacters(in: .whitespacesAndNewlines)
                if !trimmed.isEmpty {
                    values[account] = trimmed
                    values[scope] = bound
                    continue
                }
                if values[scope] == bound { continue }
            }
            values[account] = nil
            values[scope] = nil
        }
        guard values != previous else { return }

        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        if privateDirectory {
            try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
        }

        // Restrict the temporary inode before writing any secret. A failed
        // write or permission change leaves the previous file untouched.
        let path = directory.appendingPathComponent(".credentials-\(UUID().uuidString).tmp").path
        let fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        do {
            guard setPermissions(fd, 0o600) == 0 else { throw POSIXError(.EACCES) }
            try handle.write(contentsOf: JSONEncoder().encode(values))
            try handle.close()
            guard rename(path, file.path) == 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        } catch {
            try? handle.close()
            try fm.removeItem(atPath: path)
            throw error
        }
    }
}
