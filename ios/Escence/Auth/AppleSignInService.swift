import AuthenticationServices
import UIKit

enum AppleSignInError: Error, LocalizedError, Equatable {
    case canceled
    case missingIdentityToken
    case failed(String)

    var errorDescription: String? {
        switch self {
        case .canceled:
            return nil
        case .missingIdentityToken:
            return "Apple didn’t return an identity token. Please try again."
        case .failed(let message):
            return message
        }
    }
}

@MainActor
final class AppleSignInService: NSObject, ASAuthorizationControllerDelegate,
    ASAuthorizationControllerPresentationContextProviding
{
    static let shared = AppleSignInService()

    private var continuation: CheckedContinuation<ASAuthorizationAppleIDCredential, Error>?
    private var anchor: ASPresentationAnchor?

    private override init() {
        super.init()
    }

    /// Runs the native Sign in with Apple sheet and returns the identity token,
    /// the raw nonce (Apple receives its SHA-256 digest), and the optional name.
    func signIn(
        presenting viewController: UIViewController
    ) async throws -> (identityToken: String, rawNonce: String, name: String?) {
        let rawNonce = AppleSignInNonce.random()
        let request = ASAuthorizationAppleIDProvider().createRequest()
        request.requestedScopes = [.fullName, .email]
        request.nonce = AppleSignInNonce.sha256Hex(rawNonce)

        let controller = ASAuthorizationController(authorizationRequests: [request])
        controller.delegate = self
        controller.presentationContextProvider = self
        anchor = viewController.view.window ?? Self.keyWindow()

        let credential: ASAuthorizationAppleIDCredential = try await withCheckedThrowingContinuation {
            continuation in
            self.continuation = continuation
            controller.performRequests()
        }
        self.continuation = nil

        guard let tokenData = credential.identityToken,
              let token = String(data: tokenData, encoding: .utf8),
              !token.isEmpty
        else {
            throw AppleSignInError.missingIdentityToken
        }

        let parts = [credential.fullName?.givenName, credential.fullName?.familyName]
            .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let name = parts.joined(separator: " ")
        return (token, rawNonce, name.isEmpty ? nil : name)
    }

    func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        anchor ?? Self.keyWindow() ?? ASPresentationAnchor()
    }

    func authorizationController(
        controller: ASAuthorizationController,
        didCompleteWithAuthorization authorization: ASAuthorization
    ) {
        guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential else {
            continuation?.resume(throwing: AppleSignInError.missingIdentityToken)
            continuation = nil
            return
        }
        continuation?.resume(returning: credential)
        continuation = nil
    }

    func authorizationController(
        controller: ASAuthorizationController,
        didCompleteWithError error: Error
    ) {
        let nsError = error as NSError
        if nsError.domain == ASAuthorizationError.errorDomain,
           nsError.code == ASAuthorizationError.canceled.rawValue {
            continuation?.resume(throwing: AppleSignInError.canceled)
        } else {
            continuation?.resume(throwing: AppleSignInError.failed(error.localizedDescription))
        }
        continuation = nil
    }

    private static func keyWindow() -> UIWindow? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let windows = scenes.flatMap { $0.windows }
        return windows.first(where: { $0.isKeyWindow }) ?? windows.first
    }
}
