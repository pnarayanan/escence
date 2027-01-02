import Foundation

protocol AuthAPI {
    func signInWithGoogle(
        idToken: String,
        nonce: String,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse
    func signInWithApple(
        identityToken: String,
        nonce: String,
        name: String?,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse
    func me(token: String) async throws -> CurrentContext
    func logout(token: String) async throws
}

protocol TodayAPI {
    func inventory(token: String) async throws -> [InventoryItem]
    func digest(token: String, horizonDays: Int) async throws -> Digest
    func resolveItem(token: String, itemID: String, status: String) async throws -> InventoryItem
    func confirmItem(token: String, itemID: String) async throws -> InventoryItem
}

protocol ScanAPI {
    func locations(token: String) async throws -> [LocationOption]
    func createQueuedScan(
        token: String,
        location: String,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> ScanUploadResponse
    func createSyncScan(
        token: String,
        location: String,
        videoData: Data,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> SyncScanResponse
    func completeScan(token: String, scanID: String) async throws -> ScanDetail
    func scanDetail(token: String, scanID: String) async throws -> ScanDetail
    func deleteScan(token: String, scanID: String) async throws
}

protocol ShoppingAPI {
    func shoppingList(token: String) async throws -> [ShoppingListItem]
    func createShoppingItem(token: String, name: String) async throws -> ShoppingListItem
    func updateShoppingItem(token: String, itemID: String, status: String) async throws -> ShoppingListItem
}

protocol AccountAPI {
    func deleteAccount(token: String) async throws
    func clearHouseholdData(token: String, householdID: String) async throws
    func updateHouseholdName(
        token: String,
        householdID: String,
        name: String
    ) async throws -> HouseholdNameResponse
    func createInvite(
        token: String,
        householdID: String,
        email: String
    ) async throws -> InviteResponse
}

protocol MealAPI {
    func mealPreferences(token: String) async throws -> MealPreferences
    func updateMealPreferences(
        token: String,
        preferences: MealPreferences
    ) async throws -> MealPreferences
    func mealIdeas(
        token: String,
        meal: String?,
        limit: Int
    ) async throws -> [MealIdea]
    func addMissingRecipeIngredients(
        token: String,
        recipeID: String
    ) async throws -> [ShoppingListItem]
}

final class APIClient: AuthAPI, TodayAPI, ScanAPI, ShoppingAPI, AccountAPI, MealAPI {
    private let baseURL: URL
    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    init(baseURL: URL, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.session = session

        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let raw = try container.decode(String.self)
            guard let date = APIDateParser.date(from: raw) else {
                throw DecodingError.dataCorruptedError(
                    in: container,
                    debugDescription: "Expected an ISO-8601 timestamp, got \(raw)"
                )
            }
            return date
        }
        self.decoder = decoder

        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        self.encoder = encoder
    }

    // MARK: - Auth

    func signInWithGoogle(
        idToken: String,
        nonce: String,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse {
        let body = GoogleSignInRequest(
            idToken: idToken,
            nonce: nonce,
            inviteToken: inviteToken,
            termsAccepted: termsAccepted
        )
        return try await send(
            path: "auth/native/google",
            method: "POST",
            body: try encoder.encode(body)
        )
    }

    func signInWithApple(
        identityToken: String,
        nonce: String,
        name: String?,
        inviteToken: String?,
        termsAccepted: Bool
    ) async throws -> NativeAuthResponse {
        let body = NativeAppleSignInRequest(
            identityToken: identityToken,
            nonce: nonce,
            name: name,
            inviteToken: inviteToken,
            termsAccepted: termsAccepted
        )
        return try await send(
            path: "auth/native/apple",
            method: "POST",
            body: try encoder.encode(body)
        )
    }

    func me(token: String) async throws -> CurrentContext {
        try await send(path: "auth/me", token: token)
    }

    func logout(token: String) async throws {
        _ = try await sendData(path: "auth/logout", method: "POST", token: token)
    }

    func deleteAccount(token: String) async throws {
        _ = try await sendData(path: "auth/account", method: "DELETE", token: token)
    }

    func clearHouseholdData(token: String, householdID: String) async throws {
        _ = try await sendData(
            path: "households/\(householdID)/data",
            method: "DELETE",
            token: token,
            timeout: 60
        )
    }

    func updateHouseholdName(
        token: String,
        householdID: String,
        name: String
    ) async throws -> HouseholdNameResponse {
        try await send(
            path: "households/\(householdID)/name",
            method: "PATCH",
            token: token,
            body: try encoder.encode(HouseholdNameRequest(name: name))
        )
    }

    func createInvite(
        token: String,
        householdID: String,
        email: String
    ) async throws -> InviteResponse {
        try await send(
            path: "households/\(householdID)/invites",
            method: "POST",
            token: token,
            body: try encoder.encode(InviteRequest(email: email))
        )
    }

    // MARK: - Today and kitchen

    func inventory(token: String) async throws -> [InventoryItem] {
        try await send(path: "inventory", token: token)
    }

    func digest(token: String, horizonDays: Int = 3) async throws -> Digest {
        try await send(
            path: "digest",
            token: token,
            queryItems: [URLQueryItem(name: "horizon_days", value: String(horizonDays))]
        )
    }

    func resolveItem(
        token: String,
        itemID: String,
        status: String
    ) async throws -> InventoryItem {
        try await send(
            path: "inventory/\(itemID)/resolve",
            method: "POST",
            token: token,
            body: try encoder.encode(ResolveItemRequest(status: status))
        )
    }

    func confirmItem(token: String, itemID: String) async throws -> InventoryItem {
        try await send(path: "inventory/\(itemID)/confirm", method: "POST", token: token)
    }

    func locations(token: String) async throws -> [LocationOption] {
        try await send(path: "locations", token: token)
    }

    // MARK: - Scanning

    func createQueuedScan(
        token: String,
        location: String,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> ScanUploadResponse {
        var fields: [(String, String)] = [
            ("location", location),
            ("video_name", videoName),
            ("content_type", contentType),
            ("tier", "routine"),
        ]
        if let note, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            fields.append(("note", note))
        }
        return try await send(
            path: "scans",
            method: "POST",
            token: token,
            body: formBody(fields),
            contentType: "application/x-www-form-urlencoded"
        )
    }

    func createSyncScan(
        token: String,
        location: String,
        videoData: Data,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> SyncScanResponse {
        let boundary = "EscenceBoundary-\(UUID().uuidString)"
        var body = Data()
        appendField(&body, boundary: boundary, name: "location", value: location)
        appendField(&body, boundary: boundary, name: "tier", value: "routine")
        if let note, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            appendField(&body, boundary: boundary, name: "note", value: note)
        }
        body.append(Data("--\(boundary)\r\n".utf8))
        body.append(
            Data(
                "Content-Disposition: form-data; name=\"video\"; filename=\"\(videoName)\"\r\n".utf8
            )
        )
        body.append(Data("Content-Type: \(contentType)\r\n\r\n".utf8))
        body.append(videoData)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))

        return try await send(
            path: "scans",
            method: "POST",
            token: token,
            body: body,
            contentType: "multipart/form-data; boundary=\(boundary)",
            timeout: 240
        )
    }

    func completeScan(token: String, scanID: String) async throws -> ScanDetail {
        try await send(
            path: "scans/\(scanID)/complete",
            method: "POST",
            token: token,
            timeout: 60
        )
    }

    func scanDetail(token: String, scanID: String) async throws -> ScanDetail {
        try await send(path: "scans/\(scanID)", token: token)
    }

    func deleteScan(token: String, scanID: String) async throws {
        _ = try await sendData(
            path: "scans/\(scanID)",
            method: "DELETE",
            token: token
        )
    }

    // MARK: - Shopping list

    func shoppingList(token: String) async throws -> [ShoppingListItem] {
        try await send(path: "shopping-list", token: token)
    }

    func createShoppingItem(token: String, name: String) async throws -> ShoppingListItem {
        try await send(
            path: "shopping-list",
            method: "POST",
            token: token,
            body: try encoder.encode(ShoppingItemCreateRequest(name: name))
        )
    }

    func updateShoppingItem(
        token: String,
        itemID: String,
        status: String
    ) async throws -> ShoppingListItem {
        try await send(
            path: "shopping-list/\(itemID)",
            method: "PATCH",
            token: token,
            body: try encoder.encode(ShoppingItemUpdateRequest(status: status))
        )
    }

    // MARK: - Cook

    func mealPreferences(token: String) async throws -> MealPreferences {
        try await send(path: "meal-preferences", token: token)
    }

    func updateMealPreferences(
        token: String,
        preferences: MealPreferences
    ) async throws -> MealPreferences {
        try await send(
            path: "meal-preferences",
            method: "PUT",
            token: token,
            body: try encoder.encode(preferences)
        )
    }

    func mealIdeas(
        token: String,
        meal: String?,
        limit: Int = 3
    ) async throws -> [MealIdea] {
        var queryItems = [URLQueryItem(name: "limit", value: String(limit))]
        if let meal, !meal.isEmpty {
            queryItems.append(URLQueryItem(name: "meal", value: meal))
        }
        return try await send(path: "meal-ideas", token: token, queryItems: queryItems)
    }

    func addMissingRecipeIngredients(
        token: String,
        recipeID: String
    ) async throws -> [ShoppingListItem] {
        try await send(
            path: "meal-ideas/\(recipeID)/add-missing",
            method: "POST",
            token: token
        )
    }

    // MARK: - Transport

    private func send<Response: Decodable>(
        path: String,
        method: String = "GET",
        token: String? = nil,
        queryItems: [URLQueryItem] = [],
        body: Data? = nil,
        contentType: String? = nil,
        timeout: TimeInterval = 30
    ) async throws -> Response {
        let data = try await sendData(
            path: path,
            method: method,
            token: token,
            queryItems: queryItems,
            body: body,
            contentType: contentType,
            timeout: timeout
        )
        do {
            return try decoder.decode(Response.self, from: data)
        } catch {
            throw APIError.invalidResponse()
        }
    }

    private func sendData(
        path: String,
        method: String = "GET",
        token: String? = nil,
        queryItems: [URLQueryItem] = [],
        body: Data? = nil,
        contentType: String? = nil,
        timeout: TimeInterval = 30
    ) async throws -> Data {
        let url = try makeURL(path: path, queryItems: queryItems)
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = timeout
        if let token {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            request.setValue(contentType ?? "application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as URLError where error.code == .cancelled {
            throw CancellationError()
        } catch {
            throw APIError.network()
        }

        guard let http = response as? HTTPURLResponse else {
            throw APIError.invalidResponse()
        }
        guard (200..<300).contains(http.statusCode) else {
            throw decodeError(from: data, statusCode: http.statusCode)
        }
        return data
    }

    private func makeURL(path: String, queryItems: [URLQueryItem]) throws -> URL {
        var url = baseURL
        for component in path.split(separator: "/") {
            url.appendPathComponent(String(component))
        }
        guard !queryItems.isEmpty else { return url }
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw APIError.invalidResponse()
        }
        components.queryItems = queryItems
        guard let result = components.url else {
            throw APIError.invalidResponse()
        }
        return result
    }

    private func formBody(_ fields: [(String, String)]) -> Data {
        var components = URLComponents()
        components.queryItems = fields.map { URLQueryItem(name: $0.0, value: $0.1) }
        return Data((components.percentEncodedQuery ?? "").utf8)
    }

    private func appendField(_ body: inout Data, boundary: String, name: String, value: String) {
        body.append(Data("--\(boundary)\r\n".utf8))
        body.append(Data("Content-Disposition: form-data; name=\"\(name)\"\r\n\r\n".utf8))
        body.append(Data("\(value)\r\n".utf8))
    }

    private func decodeError(from data: Data, statusCode: Int) -> APIError {
        if let envelope = try? decoder.decode(APIErrorEnvelope.self, from: data),
           let detail = envelope.detail {
            let message = detail.message
                ?? detail.code.map { $0.replacingOccurrences(of: "_", with: " ").capitalized }
                ?? "Request failed (\(statusCode))"
            return APIError(statusCode: statusCode, code: detail.code, message: message)
        }
        let fallback = statusCode == 401 ? "Sign in required" : "Request failed (\(statusCode))"
        return APIError(statusCode: statusCode, code: nil, message: fallback)
    }
}
