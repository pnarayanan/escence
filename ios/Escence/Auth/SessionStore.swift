import Foundation

@MainActor
final class SessionStore: ObservableObject {
    enum Phase: Equatable {
        case loading
        case signedOut
        case signedIn(CurrentContext)
        case unavailable(message: String)
    }

    @Published private(set) var phase: Phase = .loading
    private(set) var token: String?

    private let api: any AuthAPI
    private let tokenStore: any TokenStoring

    init(api: any AuthAPI, tokenStore: any TokenStoring) {
        self.api = api
        self.tokenStore = tokenStore
        self.token = try? tokenStore.read()
    }

    /// Restore a Keychain session if one exists, otherwise show sign-in.
    func restore() async {
        guard let token else {
            phase = .signedOut
            return
        }
        phase = .loading
        do {
            let context = try await api.me(token: token)
            phase = .signedIn(context)
        } catch let error as APIError where error.isUnauthorized {
            clearStoredToken()
            phase = .signedOut
        } catch is CancellationError {
            return
        } catch {
            phase = .unavailable(message: error.localizedDescription)
        }
    }

    /// Exchange a verified Google ID token for an Escence bearer session.
    func signInWithGoogle(
        idToken: String,
        nonce: String,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws {
        let response = try await api.signInWithGoogle(
            idToken: idToken,
            nonce: nonce,
            inviteToken: inviteToken,
            termsAccepted: termsAccepted
        )
        try await completeSignIn(response)
    }

    /// Exchange a verified Apple identity token for an Escence bearer session.
    func signInWithApple(
        identityToken: String,
        nonce: String,
        name: String?,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws {
        let response = try await api.signInWithApple(
            identityToken: identityToken,
            nonce: nonce,
            name: name,
            inviteToken: inviteToken,
            termsAccepted: termsAccepted
        )
        try await completeSignIn(response)
    }

    private func completeSignIn(_ response: NativeAuthResponse) async throws {
        do {
            try tokenStore.save(response.token)
        } catch {
            try? await api.logout(token: response.token)
            throw APIError(
                statusCode: nil,
                code: "keychain_failed",
                message: "Couldn't save your session securely. Please try again."
            )
        }
        token = response.token
        phase = .signedIn(response.context)
    }

    func signOut() async {
        if let token {
            try? await api.logout(token: token)
        }
        clearStoredToken()
        phase = .signedOut
    }

    /// Keep the signed-in context in sync after the household is renamed.
    func updateHouseholdName(_ name: String) {
        guard case .signedIn(let context) = phase else { return }
        phase = .signedIn(
            CurrentContext(
                userId: context.userId,
                householdId: context.householdId,
                householdName: name,
                role: context.role,
                timezone: context.timezone,
                scanMode: context.scanMode
            )
        )
    }

    /// Called when an authenticated request returns 401 (expired or revoked token).
    func handleUnauthorized() {
        clearStoredToken()
        phase = .signedOut
    }

    /// Give up on a stored session after a network failure and return to sign-in.
    func abandonStoredSession() {
        clearStoredToken()
        phase = .signedOut
    }

    private func clearStoredToken() {
        token = nil
        try? tokenStore.delete()
    }
}
