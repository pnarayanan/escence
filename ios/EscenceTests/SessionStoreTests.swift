import XCTest
@testable import Escence

private final class FakeAuthAPI: AuthAPI {
    var signInResult: Result<NativeAuthResponse, Error> = .failure(APIError.network())
    var appleSignInResult: Result<NativeAuthResponse, Error> = .failure(APIError.network())
    var meResult: Result<CurrentContext, Error> = .failure(APIError.network())
    var logoutError: Error?

    private(set) var signInCalls: [(idToken: String, nonce: String, inviteToken: String?, terms: Bool)] = []
    private(set) var appleSignInCalls: [(
        identityToken: String, nonce: String, name: String?, inviteToken: String?, terms: Bool
    )] = []
    private(set) var meTokens: [String] = []
    private(set) var logoutTokens: [String] = []

    func signInWithGoogle(
        idToken: String,
        nonce: String,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse {
        signInCalls.append((idToken, nonce, inviteToken, termsAccepted))
        return try signInResult.get()
    }

    func signInWithApple(
        identityToken: String,
        nonce: String,
        name: String?,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse {
        appleSignInCalls.append((identityToken, nonce, name, inviteToken, termsAccepted))
        return try appleSignInResult.get()
    }

    func me(token: String) async throws -> CurrentContext {
        meTokens.append(token)
        return try meResult.get()
    }

    func logout(token: String) async throws {
        logoutTokens.append(token)
        if let logoutError {
            throw logoutError
        }
    }
}

private final class FakeTokenStore: TokenStoring {
    var token: String?
    var saveError: Error?
    private(set) var deleteCount = 0

    func read() throws -> String? {
        token
    }

    func save(_ token: String) throws {
        if let saveError {
            throw saveError
        }
        self.token = token
    }

    func delete() throws {
        deleteCount += 1
        token = nil
    }
}

@MainActor
final class SessionStoreTests: XCTestCase {
    private let context = CurrentContext(
        userId: "user-1",
        householdId: "house-1",
        householdName: "Test household",
        role: "owner",
        timezone: "UTC",
        scanMode: "queue"
    )

    private func authResponse() -> NativeAuthResponse {
        NativeAuthResponse(
            token: "fresh-token",
            tokenType: "bearer",
            userId: "user-1",
            householdId: "house-1",
            householdName: "Test household",
            role: "owner",
            timezone: "UTC",
            scanMode: "queue",
            expiresInDays: 30
        )
    }

    func testRestoreWithStoredTokenSignsIn() async {
        let api = FakeAuthAPI()
        api.meResult = .success(context)
        let store = FakeTokenStore()
        store.token = "stored-token"
        let session = SessionStore(api: api, tokenStore: store)

        XCTAssertEqual(session.phase, .loading)
        await session.restore()

        XCTAssertEqual(api.meTokens, ["stored-token"])
        XCTAssertEqual(session.phase, .signedIn(context))
        XCTAssertEqual(session.token, "stored-token")
    }

    func testRestoreWithoutTokenShowsSignIn() async {
        let api = FakeAuthAPI()
        let store = FakeTokenStore()
        let session = SessionStore(api: api, tokenStore: store)

        await session.restore()

        XCTAssertEqual(session.phase, .signedOut)
        XCTAssertTrue(api.meTokens.isEmpty)
        XCTAssertNil(session.token)
    }

    func testRestoreUnauthorizedClearsStoredToken() async {
        let api = FakeAuthAPI()
        api.meResult = .failure(APIError(statusCode: 401, code: "not_authenticated", message: "Sign in required"))
        let store = FakeTokenStore()
        store.token = "expired-token"
        let session = SessionStore(api: api, tokenStore: store)

        await session.restore()

        XCTAssertEqual(session.phase, .signedOut)
        XCTAssertNil(session.token)
        XCTAssertNil(store.token)
        XCTAssertEqual(store.deleteCount, 1)
    }

    func testRestoreNetworkFailureKeepsTokenForRetry() async {
        let api = FakeAuthAPI()
        api.meResult = .failure(APIError.network())
        let store = FakeTokenStore()
        store.token = "stored-token"
        let session = SessionStore(api: api, tokenStore: store)

        await session.restore()

        XCTAssertEqual(session.token, "stored-token")
        XCTAssertEqual(store.token, "stored-token")
        if case .unavailable(let message) = session.phase {
            XCTAssertEqual(message, APIError.network().message)
        } else {
            XCTFail("Expected unavailable phase, got \(session.phase)")
        }

        api.meResult = .success(context)
        await session.restore()
        XCTAssertEqual(session.phase, .signedIn(context))
    }

    func testGoogleSignInStoresBearerAndSetsContext() async throws {
        let api = FakeAuthAPI()
        api.signInResult = .success(authResponse())
        let store = FakeTokenStore()
        let session = SessionStore(api: api, tokenStore: store)

        try await session.signInWithGoogle(
            idToken: "google-id-token",
            nonce: "nonce-value",
            inviteToken: "invite-value",
            termsAccepted: true
        )

        XCTAssertEqual(api.signInCalls.count, 1)
        XCTAssertEqual(api.signInCalls.first?.idToken, "google-id-token")
        XCTAssertEqual(api.signInCalls.first?.nonce, "nonce-value")
        XCTAssertEqual(api.signInCalls.first?.inviteToken, "invite-value")
        XCTAssertEqual(api.signInCalls.first?.terms, true)
        XCTAssertEqual(store.token, "fresh-token")
        XCTAssertEqual(session.token, "fresh-token")
        XCTAssertEqual(session.phase, .signedIn(context))
        XCTAssertTrue(api.logoutTokens.isEmpty)
    }

    func testAppleSignInStoresBearerAndSetsContext() async throws {
        let api = FakeAuthAPI()
        api.appleSignInResult = .success(authResponse())
        let store = FakeTokenStore()
        let session = SessionStore(api: api, tokenStore: store)

        try await session.signInWithApple(
            identityToken: "apple-identity-token",
            nonce: "raw-nonce-value",
            name: "Apple User",
            inviteToken: "invite-value",
            termsAccepted: true
        )

        XCTAssertEqual(api.appleSignInCalls.count, 1)
        XCTAssertEqual(api.appleSignInCalls.first?.identityToken, "apple-identity-token")
        XCTAssertEqual(api.appleSignInCalls.first?.nonce, "raw-nonce-value")
        XCTAssertEqual(api.appleSignInCalls.first?.name, "Apple User")
        XCTAssertEqual(api.appleSignInCalls.first?.inviteToken, "invite-value")
        XCTAssertEqual(api.appleSignInCalls.first?.terms, true)
        XCTAssertEqual(store.token, "fresh-token")
        XCTAssertEqual(session.token, "fresh-token")
        XCTAssertEqual(session.phase, .signedIn(context))
    }

    func testKeychainFailureRevokesServerSessionAndThrows() async {
        let api = FakeAuthAPI()
        api.signInResult = .success(authResponse())
        let store = FakeTokenStore()
        store.saveError = KeychainError.unexpectedStatus(-34018)
        let session = SessionStore(api: api, tokenStore: store)

        do {
            try await session.signInWithGoogle(
                idToken: "google-id-token",
                nonce: "nonce-value",
                inviteToken: nil,
                termsAccepted: false
            )
            XCTFail("Expected keychain_failed")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "keychain_failed")
        } catch {
            XCTFail("Unexpected error \(error)")
        }

        XCTAssertEqual(api.logoutTokens, ["fresh-token"])
        XCTAssertNil(store.token)
        XCTAssertNil(session.token)
    }

    func testUpdateHouseholdNameKeepsSignedInContext() async {
        let api = FakeAuthAPI()
        api.meResult = .success(context)
        let store = FakeTokenStore()
        store.token = "stored-token"
        let session = SessionStore(api: api, tokenStore: store)
        await session.restore()

        session.updateHouseholdName("Priyesh's kitchen")

        guard case .signedIn(let updated) = session.phase else {
            return XCTFail("Expected signed-in phase")
        }
        XCTAssertEqual(updated.householdName, "Priyesh's kitchen")
        XCTAssertEqual(updated.householdId, "house-1")
        XCTAssertEqual(updated.userId, "user-1")
        XCTAssertEqual(session.token, "stored-token")
    }

    func testSignOutRevokesTokenAndClearsKeychainEvenIfNetworkFails() async {
        let api = FakeAuthAPI()
        api.meResult = .success(context)
        api.logoutError = APIError.network()
        let store = FakeTokenStore()
        store.token = "stored-token"
        let session = SessionStore(api: api, tokenStore: store)
        await session.restore()

        await session.signOut()

        XCTAssertEqual(api.logoutTokens, ["stored-token"])
        XCTAssertNil(store.token)
        XCTAssertNil(session.token)
        XCTAssertEqual(session.phase, .signedOut)
    }
}
