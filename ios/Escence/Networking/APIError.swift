import Foundation

struct APIError: Error, LocalizedError, Equatable, Sendable {
    let statusCode: Int?
    let code: String?
    let message: String

    var errorDescription: String? { message }

    var isUnauthorized: Bool { statusCode == 401 }

    static func network() -> APIError {
        APIError(
            statusCode: nil,
            code: "network",
            message: "Couldn't reach Escence. Check your connection and try again."
        )
    }

    static func invalidResponse() -> APIError {
        APIError(
            statusCode: nil,
            code: "invalid_response",
            message: "Escence returned an unexpected response."
        )
    }
}

struct APIErrorEnvelope: Decodable {
    let detail: APIErrorDetail?

    struct APIErrorDetail: Decodable {
        let code: String?
        let message: String?

        init(from decoder: Decoder) throws {
            if let single = try? decoder.singleValueContainer(),
               let text = try? single.decode(String.self) {
                code = nil
                message = text
                return
            }
            let container = try decoder.container(keyedBy: CodingKeys.self)
            code = try? container.decode(String.self, forKey: .code)
            message = try? container.decode(String.self, forKey: .message)
        }

        private enum CodingKeys: String, CodingKey {
            case code
            case message
        }
    }
}
