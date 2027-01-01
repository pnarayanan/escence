import Foundation

struct AppConfig: Equatable {
    let apiBaseURL: URL
    let googleIOSClientID: String

    static let fallbackAPIBaseURL = URL(string: "https://app.escence.app")!

    var isGoogleConfigured: Bool {
        let trimmed = googleIOSClientID.trimmingCharacters(in: .whitespacesAndNewlines)
        return !trimmed.isEmpty && !trimmed.contains("REPLACE_ME") && !trimmed.contains("replace-me")
    }

    var termsURL: URL {
        apiBaseURL.appendingPathComponent("terms")
    }

    var privacyURL: URL {
        apiBaseURL.appendingPathComponent("privacy")
    }

    static func load(bundle: Bundle = .main) -> AppConfig {
        let rawURL = (bundle.object(forInfoDictionaryKey: "ESCENCE_API_BASE_URL") as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let rawClientID = (bundle.object(forInfoDictionaryKey: "GIDClientID") as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        let baseURL = rawURL.flatMap { URL(string: $0) } ?? fallbackAPIBaseURL
        return AppConfig(apiBaseURL: baseURL, googleIOSClientID: rawClientID)
    }
}
