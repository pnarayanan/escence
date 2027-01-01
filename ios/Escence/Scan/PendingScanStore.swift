import Foundation

/// Local recovery record for a queued scan. It lets the app continue or clean up
/// an upload after the app is closed or loses its connection mid-scan.
struct PendingScan: Codable, Equatable, Sendable {
    let scanID: String
    let location: String
    let videoPath: String
    let videoName: String
    let uploadURL: String
    let uploadMethod: String
    let uploadHeaders: [String: String]
    let expiresAt: Date
    let createdAt: Date
}

final class PendingScanStore {
    static let shared = PendingScanStore()

    private let defaults: UserDefaults
    private let key = "escence.pendingScan.v1"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    func load() -> PendingScan? {
        guard let data = defaults.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(PendingScan.self, from: data)
    }

    func save(_ pending: PendingScan) {
        guard let data = try? JSONEncoder().encode(pending) else { return }
        defaults.set(data, forKey: key)
    }

    func clear() {
        defaults.removeObject(forKey: key)
    }
}
