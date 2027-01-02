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

    func testSignInWithApplePostsIdentityTokenAndName() async throws {
        let responseData = try TestFixtures.data("native_auth")
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.absoluteString, "https://api.escence.test/auth/native/apple")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
            let body = try XCTUnwrap(Self.bodyData(of: request))
            let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
            XCTAssertEqual(json["identity_token"] as? String, "apple-identity-token")
            XCTAssertEqual(json["nonce"] as? String, "raw-apple-nonce")
            XCTAssertEqual(json["name"] as? String, "Apple User")
            XCTAssertEqual(json["invite_token"] as? String, "invite-abc")
            XCTAssertEqual(json["terms_accepted"] as? Bool, true)
            return (Self.ok(request, data: responseData), responseData)
        }

        let response = try await client.signInWithApple(
            identityToken: "apple-identity-token",
            nonce: "raw-apple-nonce",
            name: "Apple User",
            inviteToken: "invite-abc",
            termsAccepted: true
        )
        XCTAssertEqual(response.token, "native-test-token")
        XCTAssertEqual(response.scanMode, "queue")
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

    func testLocationsAndShoppingEndpoints() async throws {
        let locationsData = try TestFixtures.data("locations")
        let shoppingData = try TestFixtures.data("shopping")
        let rawShopping = try XCTUnwrap(
            JSONSerialization.jsonObject(with: shoppingData) as? [[String: Any]]
        )
        let firstItemData = try JSONSerialization.data(withJSONObject: rawShopping[0])
        var seenPaths: [String] = []

        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            seenPaths.append("\(request.httpMethod ?? "") \(path)")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            switch (request.httpMethod, path) {
            case ("GET", "/locations"):
                return (Self.ok(request, data: locationsData), locationsData)
            case ("GET", "/shopping-list"):
                return (Self.ok(request, data: shoppingData), shoppingData)
            case ("POST", "/shopping-list"):
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual(json["name"] as? String, "Oat milk")
                return (Self.ok(request, data: firstItemData), firstItemData)
            case ("PATCH", "/shopping-list/shop-milk"):
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual(json["status"] as? String, "purchased")
                return (Self.ok(request, data: firstItemData), firstItemData)
            default:
                XCTFail("Unexpected request \(request.httpMethod ?? "") \(path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let locations = try await client.locations(token: "bearer-token")
        XCTAssertEqual(locations.count, 5)
        let items = try await client.shoppingList(token: "bearer-token")
        XCTAssertEqual(items.count, 3)
        XCTAssertEqual(items.first?.name, "Milk")
        _ = try await client.createShoppingItem(token: "bearer-token", name: "Oat milk")
        _ = try await client.updateShoppingItem(
            token: "bearer-token",
            itemID: "shop-milk",
            status: "purchased"
        )

        XCTAssertEqual(seenPaths, [
            "GET /locations",
            "GET /shopping-list",
            "POST /shopping-list",
            "PATCH /shopping-list/shop-milk",
        ])
    }

    func testQueuedScanFlowEndpoints() async throws {
        let uploadData = try TestFixtures.data("scan_upload")
        let processingData = try TestFixtures.data("scan_detail_processing")
        let completedData = try TestFixtures.data("scan_detail_completed")
        var completedCalls = 0
        var deleteCalled = false

        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let method = request.httpMethod ?? ""
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            switch (method, path) {
            case ("POST", "/scans"):
                XCTAssertEqual(
                    request.value(forHTTPHeaderField: "Content-Type"),
                    "application/x-www-form-urlencoded"
                )
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let form = try XCTUnwrap(String(data: body, encoding: .utf8))
                XCTAssertTrue(form.contains("location=fridge"))
                XCTAssertTrue(form.contains("video_name=scan.mp4"))
                XCTAssertTrue(form.contains("content_type=video/mp4"))
                XCTAssertTrue(form.contains("tier=routine"))
                XCTAssertTrue(form.contains("note=top%20shelf"))
                return (Self.ok(request, data: uploadData), uploadData)
            case ("POST", "/scans/scan-123/complete"):
                completedCalls += 1
                return (Self.ok(request, data: completedData), completedData)
            case ("GET", "/scans/scan-123"):
                return (Self.ok(request, data: processingData), processingData)
            case ("DELETE", "/scans/scan-123"):
                deleteCalled = true
                return (Self.ok(request, data: Data(), statusCode: 204), Data())
            default:
                XCTFail("Unexpected request \(method) \(path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let upload = try await client.createQueuedScan(
            token: "bearer-token",
            location: "fridge",
            videoName: "scan.mp4",
            contentType: "video/mp4",
            note: "top shelf"
        )
        XCTAssertEqual(upload.uploadUrl, "https://r2.test/upload/scan-123.mp4?expires=900")
        let completed = try await client.completeScan(token: "bearer-token", scanID: "scan-123")
        XCTAssertEqual(completed.status, .completed)
        let detail = try await client.scanDetail(token: "bearer-token", scanID: "scan-123")
        XCTAssertEqual(detail.status, .processing)
        try await client.deleteScan(token: "bearer-token", scanID: "scan-123")
        XCTAssertEqual(completedCalls, 1)
        XCTAssertTrue(deleteCalled)
    }

    func testMealPreferencesIdeasAndAddMissingEndpoints() async throws {
        let preferencesData = try TestFixtures.data("meal_preferences")
        let ideasData = try TestFixtures.data("meal_ideas")
        let shoppingData = try TestFixtures.data("shopping")
        let rawShopping = try XCTUnwrap(
            JSONSerialization.jsonObject(with: shoppingData) as? [[String: Any]]
        )
        let addedData = try JSONSerialization.data(withJSONObject: [rawShopping[0]])
        var seen: [String] = []

        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let method = request.httpMethod ?? ""
            seen.append("\(method) \(path)\(request.url?.query.map { "?\($0)" } ?? "")")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            switch (method, path) {
            case ("GET", "/meal-preferences"):
                return (Self.ok(request, data: preferencesData), preferencesData)
            case ("PUT", "/meal-preferences"):
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual(json["diet"] as? String, "vegetarian")
                XCTAssertEqual(json["cuisines"] as? [String], ["indian"])
                XCTAssertEqual(json["meal_types"] as? [String], ["breakfast", "lunch", "dinner"])
                XCTAssertEqual(json["avoid_ingredients"] as? [String], ["peanuts"])
                XCTAssertEqual(json["max_prep_minutes"] as? Int, 30)
                return (Self.ok(request, data: preferencesData), preferencesData)
            case ("GET", "/meal-ideas"):
                XCTAssertEqual(request.url?.query, "limit=3&meal=breakfast")
                return (Self.ok(request, data: ideasData), ideasData)
            case ("POST", "/meal-ideas/masala-scrambled-eggs/add-missing"):
                return (Self.ok(request, data: addedData), addedData)
            default:
                XCTFail("Unexpected request \(method) \(path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let preferences = try await client.mealPreferences(token: "bearer-token")
        XCTAssertEqual(preferences.diet, "vegetarian")
        let updated = try await client.updateMealPreferences(
            token: "bearer-token",
            preferences: preferences
        )
        XCTAssertEqual(updated.maxPrepMinutes, 30)
        let ideas = try await client.mealIdeas(token: "bearer-token", meal: "breakfast", limit: 3)
        XCTAssertEqual(ideas.count, 2)
        XCTAssertEqual(ideas.first?.uses.count, 3)
        let added = try await client.addMissingRecipeIngredients(
            token: "bearer-token",
            recipeID: "masala-scrambled-eggs"
        )
        XCTAssertEqual(added.map(\.name), ["Milk"])

        XCTAssertEqual(seen, [
            "GET /meal-preferences",
            "PUT /meal-preferences",
            "GET /meal-ideas?limit=3&meal=breakfast",
            "POST /meal-ideas/masala-scrambled-eggs/add-missing",
        ])
    }

    func testInviteAndClearHouseholdDataEndpoints() async throws {
        let inviteData = Data(
            "{\"email\":\"friend@example.com\",\"invite_url\":\"https://app.escence.app/auth/login?invite=abc\",\"expires_in_days\":7}".utf8
        )
        var clearCalled = false
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let method = request.httpMethod ?? ""
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            switch (method, path) {
            case ("POST", "/households/house-1/invites"):
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual(json["email"] as? String, "friend@example.com")
                return (Self.ok(request, data: inviteData), inviteData)
            case ("PATCH", "/households/house-1/name"):
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual(json["name"] as? String, "Our kitchen")
                let renamed = Data("{\"name\":\"Our kitchen\"}".utf8)
                return (Self.ok(request, data: renamed), renamed)
            case ("DELETE", "/households/house-1/data"):
                clearCalled = true
                return (Self.ok(request, data: Data(), statusCode: 204), Data())
            default:
                XCTFail("Unexpected request \(method) \(path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let invite = try await client.createInvite(
            token: "bearer-token",
            householdID: "house-1",
            email: "friend@example.com"
        )
        XCTAssertEqual(invite.email, "friend@example.com")
        XCTAssertEqual(invite.inviteUrl, "https://app.escence.app/auth/login?invite=abc")
        XCTAssertEqual(invite.expiresInDays, 7)
        let renamed = try await client.updateHouseholdName(
            token: "bearer-token",
            householdID: "house-1",
            name: "Our kitchen"
        )
        XCTAssertEqual(renamed.name, "Our kitchen")
        try await client.clearHouseholdData(token: "bearer-token", householdID: "house-1")
        XCTAssertTrue(clearCalled)
    }

    func testSyncScanMultipartAndAccountDeletion() async throws {
        let syncData = try TestFixtures.data("scan_sync")
        let videoBytes = Data("fake-mp4-bytes".utf8)
        var deletedAccount = false

        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let method = request.httpMethod ?? ""
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-token")
            switch (method, path) {
            case ("POST", "/scans"):
                let contentType = request.value(forHTTPHeaderField: "Content-Type") ?? ""
                XCTAssertTrue(contentType.hasPrefix("multipart/form-data; boundary="))
                let body = try XCTUnwrap(Self.bodyData(of: request))
                let text = String(decoding: body, as: UTF8.self)
                XCTAssertTrue(text.contains("name=\"location\"\r\n\r\nfridge"))
                XCTAssertTrue(text.contains("name=\"video\"; filename=\"scan.mp4\""))
                XCTAssertTrue(text.contains("fake-mp4-bytes"))
                return (Self.ok(request, data: syncData), syncData)
            case ("DELETE", "/auth/account"):
                deletedAccount = true
                return (Self.ok(request, data: Data(), statusCode: 204), Data())
            default:
                XCTFail("Unexpected request \(method) \(path)")
                return (Self.ok(request, data: Data("{}".utf8)), Data("{}".utf8))
            }
        }

        let sync = try await client.createSyncScan(
            token: "bearer-token",
            location: "fridge",
            videoData: videoBytes,
            videoName: "scan.mp4",
            contentType: "video/mp4",
            note: nil
        )
        XCTAssertEqual(sync.scanId, "scan-sync-1")
        XCTAssertEqual(sync.items.first?.name, "spinach")
        try await client.deleteAccount(token: "bearer-token")
        XCTAssertTrue(deletedAccount)
    }

    private static func ok(
        _ request: URLRequest,
        data: Data,
        statusCode: Int = 200
    ) -> HTTPURLResponse {
        HTTPURLResponse(
            url: request.url!,
            statusCode: statusCode,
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
