import Foundation

protocol AuthAPI {
    func signInWithGoogle(
        idToken: String,
        nonce: String,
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

final class APIClient: AuthAPI, TodayAPI {
    private let baseURL: URL
    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    init(baseURL: URL, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.session = session

        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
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

    func me(token: String) async throws -> CurrentContext {
        try await send(path: "auth/me", token: token)
    }

    func logout(token: String) async throws {
        _ = try await sendData(path: "auth/logout", method: "POST", token: token)
    }

    // MARK: - Today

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

    // MARK: - Transport

    private func send<Response: Decodable>(
        path: String,
        method: String = "GET",
        token: String? = nil,
        queryItems: [URLQueryItem] = [],
        body: Data? = nil
    ) async throws -> Response {
        let data = try await sendData(
            path: path,
            method: method,
            token: token,
            queryItems: queryItems,
            body: body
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
        body: Data? = nil
    ) async throws -> Data {
        let url = try makeURL(path: path, queryItems: queryItems)
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = 30
        if let token {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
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
