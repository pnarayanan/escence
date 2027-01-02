import Foundation

/// A calendar date without a timezone, matching the API's `YYYY-MM-DD` fields.
struct LocalDate: Hashable, Comparable, Sendable {
    let year: Int
    let month: Int
    let day: Int

    init?(year: Int, month: Int, day: Int) {
        guard (1...12).contains(month), (1...31).contains(day) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .gmt
        let components = DateComponents(year: year, month: month, day: day)
        guard let date = calendar.date(from: components) else { return nil }
        let roundTrip = calendar.dateComponents([.year, .month, .day], from: date)
        guard roundTrip.year == year, roundTrip.month == month, roundTrip.day == day else {
            return nil
        }
        self.year = year
        self.month = month
        self.day = day
    }

    init?(isoString: String) {
        let parts = isoString.split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 3,
              let year = Int(parts[0]),
              let month = Int(parts[1]),
              let day = Int(parts[2])
        else {
            return nil
        }
        self.init(year: year, month: month, day: day)
    }

    func date(in calendar: Calendar) -> Date? {
        calendar.date(from: DateComponents(year: year, month: month, day: day))
    }

    func daysUntil(from now: Date, calendar: Calendar) -> Int? {
        guard let expiry = date(in: calendar) else { return nil }
        let start = calendar.startOfDay(for: now)
        let end = calendar.startOfDay(for: expiry)
        return calendar.dateComponents([.day], from: start, to: end).day
    }

    static func < (lhs: LocalDate, rhs: LocalDate) -> Bool {
        (lhs.year, lhs.month, lhs.day) < (rhs.year, rhs.month, rhs.day)
    }
}

extension LocalDate: Decodable {
    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        guard let value = LocalDate(isoString: raw) else {
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "Expected a YYYY-MM-DD date, got \(raw)"
            )
        }
        self = value
    }
}

extension LocalDate: Encodable {
    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(String(format: "%04d-%02d-%02d", year, month, day))
    }
}

enum ItemStatus: String, Decodable, Sendable {
    case present = "PRESENT"
    case unseen = "UNSEEN"
    case consumed = "CONSUMED"
    case wasted = "WASTED"
}

/// Matches `InventoryItem` in the API, decoded with snake_case conversion.
struct InventoryItem: Decodable, Identifiable, Equatable, Sendable {
    let id: String
    let label: String
    let name: String
    let category: String?
    let storageLocation: String?
    let positionNote: String?
    let storageTip: String?
    let quantityNote: String?
    let brand: String?
    let identified: Bool?
    let amountLeft: String?
    let expirySource: String?
    let status: ItemStatus
    let missedScans: Int?
    let pendingQuestion: String?
    let expiresAt: LocalDate?

    var isResolved: Bool {
        status == .consumed || status == .wasted
    }

    var isIdentified: Bool {
        identified ?? true
    }
}

/// Matches `Digest` from `GET /digest`.
struct Digest: Decodable, Equatable, Sendable {
    let asOf: LocalDate
    let horizonDays: Int
    let unseen: [InventoryItem]
    let expiringSoon: [InventoryItem]
    let autoResolved: [InventoryItem]
    let questions: [InventoryItem]
}

/// Matches `CurrentContextResponse` from `GET /auth/me`.
struct CurrentContext: Decodable, Equatable, Sendable {
    let userId: String
    let householdId: String
    let householdName: String
    let role: String?
    let timezone: String
    let scanMode: String
}

/// Matches `NativeAuthResponse` from `POST /auth/native/google`.
struct NativeAuthResponse: Decodable, Equatable, Sendable {
    let token: String
    let tokenType: String
    let userId: String
    let householdId: String
    let householdName: String
    let role: String?
    let timezone: String
    let scanMode: String
    let expiresInDays: Int

    var context: CurrentContext {
        CurrentContext(
            userId: userId,
            householdId: householdId,
            householdName: householdName,
            role: role,
            timezone: timezone,
            scanMode: scanMode
        )
    }
}

struct GoogleSignInRequest: Encodable, Sendable {
    let idToken: String
    let nonce: String
    let inviteToken: String?
    let termsAccepted: Bool
}

struct NativeAppleSignInRequest: Encodable, Sendable {
    let identityToken: String
    let nonce: String
    let name: String?
    let inviteToken: String?
    let termsAccepted: Bool
}

struct ResolveItemRequest: Encodable, Sendable {
    let status: String
}

enum APIDateParser {
    static func date(from raw: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: raw) {
            return date
        }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: raw)
    }
}

struct LocationOption: Decodable, Identifiable, Equatable, Sendable {
    let name: String
    let kind: String

    var id: String { name }
}

enum ScanStatus: String, Decodable, Equatable, Sendable {
    case awaitingUpload = "AWAITING_UPLOAD"
    case queued = "QUEUED"
    case processing = "PROCESSING"
    case completed = "COMPLETED"
    case failed = "FAILED"
}

struct ScanObservation: Decodable, Equatable, Sendable {
    let itemId: String?
    let name: String
    let brand: String?
    let category: String?
    let location: String?
    let quantityNote: String?
    let identified: Bool?
    let amountLeft: String?
    let seen: Bool?
    let emptySpot: Bool?
    let narratedFinished: Bool?
    let observedExpiresAt: LocalDate?
    let confidence: Double?
    let notes: String?

    var isIdentified: Bool { identified ?? true }
}

struct ScanDetail: Decodable, Equatable, Sendable {
    let scanId: String
    let status: ScanStatus
    let tier: String
    let location: String?
    let videoName: String?
    let videoAvailable: Bool
    let transcript: String?
    let warnings: [String]
    let errorCode: String?
    let observations: [ScanObservation]
}

struct ScanUploadResponse: Decodable, Equatable, Sendable {
    let scanId: String
    let status: ScanStatus
    let location: String?
    let uploadUrl: String
    let uploadMethod: String
    let uploadHeaders: [String: String]
    let expiresInSeconds: Int
}

struct SyncScanResponse: Decodable, Equatable, Sendable {
    let scanId: String
    let status: ScanStatus
    let tier: String
    let location: String?
    let provider: String
    let model: String
    let videoName: String?
    let latencyMs: Int
    let inputTokens: Int
    let outputTokens: Int
    let reasoningTokens: Int
    let transcript: String?
    let warnings: [String]
    let observations: [ScanObservation]
    let items: [InventoryItem]
}

struct ShoppingListItem: Decodable, Identifiable, Equatable, Sendable {
    let id: String
    let name: String
    let normalizedName: String
    let status: String
    let sourceItemId: String?
    let lastOutcome: String?
    let createdAt: Date
    let updatedAt: Date
}

struct ShoppingItemCreateRequest: Encodable, Sendable {
    let name: String
}

struct ShoppingItemUpdateRequest: Encodable, Sendable {
    let status: String
}

struct HouseholdNameRequest: Encodable, Sendable {
    let name: String
}

struct HouseholdNameResponse: Decodable, Equatable, Sendable {
    let name: String
}

struct InviteRequest: Encodable, Sendable {
    let email: String
}

struct InviteResponse: Decodable, Equatable, Sendable {
    let email: String
    let inviteUrl: String
    let expiresInDays: Int
}

struct MealPreferences: Codable, Equatable, Sendable {
    var diet: String
    var cuisines: [String]
    var mealTypes: [String]
    var avoidIngredients: [String]
    var maxPrepMinutes: Int

    static let defaults = MealPreferences(
        diet: "any",
        cuisines: [],
        mealTypes: ["breakfast", "lunch", "dinner"],
        avoidIngredients: [],
        maxPrepMinutes: 45
    )
}

struct MealIdeaUse: Decodable, Equatable, Sendable {
    let ingredient: String
    let itemId: String
    let itemName: String
    let daysUntilExpiry: Int?
}

struct MealIdea: Decodable, Identifiable, Equatable, Sendable {
    let recipeId: String
    let title: String
    let description: String
    let mealTypes: [String]
    let cuisines: [String]
    let dietTags: [String]
    let prepMinutes: Int
    let uses: [MealIdeaUse]
    let missingIngredients: [String]
    let steps: [String]

    var id: String { recipeId }
}
