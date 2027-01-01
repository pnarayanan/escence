import Foundation
import GoogleSignIn
import Security
import UIKit

enum GoogleSignInError: Error, LocalizedError, Equatable {
    case notConfigured
    case canceled
    case missingIDToken
    case failed(String)

    var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "Google Sign-In isn't configured yet. Add your iOS OAuth client ID to ios/Config/Local.xcconfig, then rebuild."
        case .canceled:
            return nil
        case .missingIDToken:
            return "Google didn't return an ID token. Please try again."
        case .failed(let message):
            return message
        }
    }
}

@MainActor
final class GoogleSignInService {
    static let shared = GoogleSignInService()

    private var isConfigured = false

    private init() {}

    func configure(clientID: String) {
        let trimmed = clientID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              !trimmed.contains("REPLACE_ME"),
              !trimmed.contains("replace-me")
        else {
            isConfigured = false
            return
        }
        GIDSignIn.sharedInstance.configuration = GIDConfiguration(clientID: trimmed)
        isConfigured = true
    }

    /// Runs the Google sign-in flow and returns the ID token plus the nonce bound to it.
    func signIn(presenting viewController: UIViewController) async throws -> (idToken: String, nonce: String) {
        guard isConfigured else {
            throw GoogleSignInError.notConfigured
        }
        let nonce = try Self.makeNonce()

        let result: GIDSignInResult = try await withCheckedThrowingContinuation { continuation in
            GIDSignIn.sharedInstance.signIn(
                withPresenting: viewController,
                hint: nil,
                additionalScopes: nil,
                nonce: nonce
            ) { result, error in
                if let error {
                    let nsError = error as NSError
                    // GIDSignInErrorCodeCanceled is -5 in the SDK's public header.
                    if nsError.domain == kGIDSignInErrorDomain, nsError.code == -5 {
                        continuation.resume(throwing: GoogleSignInError.canceled)
                    } else {
                        continuation.resume(
                            throwing: GoogleSignInError.failed(error.localizedDescription)
                        )
                    }
                    return
                }
                guard let result else {
                    continuation.resume(throwing: GoogleSignInError.missingIDToken)
                    return
                }
                continuation.resume(returning: result)
            }
        }

        guard let idToken = result.user.idToken?.tokenString, !idToken.isEmpty else {
            throw GoogleSignInError.missingIDToken
        }
        return (idToken, nonce)
    }

    func signOut() {
        GIDSignIn.sharedInstance.signOut()
    }

    private static func makeNonce() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else {
            throw GoogleSignInError.failed("Couldn't create a secure sign-in request. Please try again.")
        }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }
}
