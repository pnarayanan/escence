import Foundation
@testable import Escence

enum FixtureError: Error {
    case missingResource(String)
}

private final class BundleToken {}

enum TestFixtures {
    static let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        return calendar
    }()

    static let locale = Locale(identifier: "en_US_POSIX")

    /// Matches the date used when the captured API fixtures were recorded.
    static let now: Date = {
        var components = DateComponents()
        components.year = 2027
        components.month = 1
        components.day = 1
        components.hour = 12
        return calendar.date(from: components)!
    }()

    static func data(_ name: String) throws -> Data {
        let bundle = Bundle(for: BundleToken.self)
        guard let url = bundle.url(forResource: name, withExtension: "json") else {
            throw FixtureError.missingResource("\(name).json")
        }
        return try Data(contentsOf: url)
    }

    static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let raw = try container.decode(String.self)
            guard let date = APIDateParser.date(from: raw) else {
                throw DecodingError.dataCorruptedError(
                    in: container,
                    debugDescription: "Bad timestamp \(raw)"
                )
            }
            return date
        }
        return decoder
    }

    static func decode<T: Decodable>(_ type: T.Type, from name: String) throws -> T {
        try decoder().decode(type, from: data(name))
    }

    static func inventory() throws -> [InventoryItem] {
        try decode([InventoryItem].self, from: "inventory")
    }

    static func digest() throws -> Digest {
        try decode(Digest.self, from: "digest")
    }
}
