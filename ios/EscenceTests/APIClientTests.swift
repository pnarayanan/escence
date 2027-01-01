import XCTest
@testable import Escence

final class MockURLProtocol: URLProtocol {
    typealias Handler = (URLRequest) throws -> (HTTPURLResponse, Data)

    static var handler: Handler?

    override class func canInit(with request: URLRequest) -> Bool {
        true
    }

    override class func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        do {
            let (response, data) = try handler(request)
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

final class APIClientTests: XCTestCase {
    private var client: APIClient!

    override func setUp() {
        super.setUp()
        MockURLProtocol.handler = nil
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [MockURLProtocol.self]
        let session = URLSession(configuration: configuration)
        client = APIClient(baseURL: URL(string: "https://api.escence.test")!, session: session)
    }

    override func tearDown() {
        MockURLProtocol.handler = nil
        client = nil
        super.tearDown()
    }

    func testSignInPostsVerifiedTokenPayloadWithoutAuthorization() async throws {
        let responseData = try TestFixtures.data("native_auth")
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.absoluteString, "https://api.escence.test/auth/native/google")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
            XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")

            let body = try XCTUnwrap(Self.bodyData(of: request))
            let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
            XCTAssertEqual(json["id_token"] as? String, "google-id-token")
            XCTAssertEqual(json["nonce"] as? String, "nonce-123")
            XCTAssertEqual(json["invite_token"] as? String, "invite-abc")
            XCTAssertEqual(json["terms_accepted"] as? Bool, true)

            return (Self.ok(request, data: responseData), responseData)
        }

        let response = try await client.signInWithGoogle(
            idToken: "google-id-token",
            nonce: "nonce-123",
            inviteToken: "invite-abc",
            termsAccepted: true
        )
        XCTAssertEqual(response.token, "native-test-token")
        XCTAssertEqual(response.householdId, "00000000-0000-0000-0000-000000000002")
    }

    func testMeSendsBearerTokenAndDecodesContext() async throws {
        let responseData = try TestFixtures.data("me")
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.absoluteString, "https://api.escence.test/auth/me")
            XCTAssertEqual(request.httpMethod, "GET")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            return (Self.ok(request, data: responseData), responseData)
        }

        let me = try await client.me(token: "bearer-token")
        XCTAssertEqual(me.role, "owner")
        XCTAssertEqual(me.householdId, "00000000-0000-0000-0000-000000000002")
    }

    func testTodayRequestsUseBearerAndSnakeCaseQuery() async throws {
        let inventoryData = try TestFixtures.data("inventory")
        let digestData = try TestFixtures.data("digest")
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            let url = try XCTUnwrap(request.url)
            switch url.path {
            case "/inventory":
                return (Self.ok(request, data: inventoryData), inventoryData)
            case "/digest":
                XCTAssertEqual(url.query, "horizon_days=3")
                return (Self.ok(request, data: digestData), digestData)
            default:
                XCTFail("Unexpected path \(url.path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let inventory = try await client.inventory(token: "bearer-token")
        let digest = try await client.digest(token: "bearer-token", horizonDays: 3)
        XCTAssertEqual(inventory.count, 7)
        XCTAssertEqual(digest.horizonDays, 3)
        XCTAssertEqual(digest.questions.first?.name, "yogurt")
    }

    func testResolveAndConfirmPostToItemEndpoints() async throws {
        let inventoryData = try TestFixtures.data("inventory")
        let rawItems = try XCTUnwrap(
            JSONSerialization.jsonObject(with: inventoryData) as? [[String: Any]]
        )
        let rawItem = try XCTUnwrap(rawItems.first { ($0["name"] as? String) == "spinach" })
        let itemData = try JSONSerialization.data(withJSONObject: rawItem)
        let itemID = "item-id"
        var calls: [(path: String, body: [String: Any]?)] = []

        MockURLProtocol.handler = { request in
            var bodyObject: [String: Any]?
            if let body = Self.bodyData(of: request) {
                bodyObject = try? JSONSerialization.jsonObject(with: body) as? [String: Any]
            }
            calls.append((request.url?.path ?? "", bodyObject))
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            return (Self.ok(request, data: itemData), itemData)
        }

        _ = try await client.resolveItem(token: "bearer-token", itemID: itemID, status: "CONSUMED")
        _ = try await client.confirmItem(token: "bearer-token", itemID: itemID)

        XCTAssertEqual(calls.map { $0.path }, [
            "/inventory/item-id/resolve",
            "/inventory/item-id/confirm",
        ])
        XCTAssertEqual(calls.first?.body?["status"] as? String, "CONSUMED")
        XCTAssertNil(calls.last?.body)
    }

    func testAPIErrorEnvelopeIsParsed() async throws {
        let errorData = try TestFixtures.data("error_invite_required")
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: try XCTUnwrap(request.url),
                statusCode: 403,
                httpVersion: nil,
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, errorData)
        }

        do {
            _ = try await client.signInWithGoogle(
                idToken: "token",
                nonce: "nonce",
                inviteToken: nil,
                termsAccepted: false
            )
            XCTFail("Expected invite_required error")
        } catch let error as APIError {
            XCTAssertEqual(error.statusCode, 403)
            XCTAssertEqual(error.code, "invite_required")
            XCTAssertEqual(error.message, "Escence is invite-only; an invite is required")
            XCTAssertFalse(error.isUnauthorized)
        }
    }

    func testLogoutAcceptsJSONResponseAndNetworkFailureMapsToAPIError() async throws {
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/auth/logout")
            XCTAssertEqual(request.httpMethod, "POST")
            let data = Data("{\"status\":\"ok\"}".utf8)
            return (Self.ok(request, data: data), data)
        }
        try await client.logout(token: "bearer-token")

        MockURLProtocol.handler = { _ in
            throw URLError(.notConnectedToInternet)
        }
        do {
            _ = try await client.me(token: "bearer-token")
            XCTFail("Expected network error")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "network")
            XCTAssertNil(error.statusCode)
        }
    }

    private static func ok(_ request: URLRequest, data: Data) -> HTTPURLResponse {
        HTTPURLResponse(
            url: request.url!,
            statusCode: 200,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
    }

    /// URLSession may hand a custom URLProtocol either httpBody or httpBodyStream.
    private static func bodyData(of request: URLRequest) -> Data? {
        if let body = request.httpBody {
            return body
        }
        guard let stream = request.httpBodyStream else {
            return nil
        }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 {
                break
            }
            data.append(buffer, count: count)
        }
        return data.isEmpty ? nil : data
    }
}
