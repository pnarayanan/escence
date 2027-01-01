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
    let role: String?
    let timezone: String
    let scanMode: String
    let expiresInDays: Int

    var context: CurrentContext {
        CurrentContext(
            userId: userId,
            householdId: householdId,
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

struct ResolveItemRequest: Encodable, Sendable {
    let status: String
}
