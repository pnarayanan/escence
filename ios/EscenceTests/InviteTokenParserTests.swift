import XCTest
@testable import Escence

final class InviteTokenParserTests: XCTestCase {
    func testExtractsInviteFromFullLinkAndRawCode() {
        XCTAssertEqual(
            InviteTokenParser.extract(from: "https://app.escence.app/auth/login?invite=abc123_-XYZ"),
            "abc123_-XYZ"
        )
        XCTAssertEqual(
            InviteTokenParser.extract(from: "  https://app.escence.app/auth/login?foo=1&invite=token-value  "),
            "token-value"
        )
        XCTAssertEqual(InviteTokenParser.extract(from: "  raw-token_value  "), "raw-token_value")
    }

    func testRejectsEmptyAndMalformedLinks() {
        XCTAssertNil(InviteTokenParser.extract(from: ""))
        XCTAssertNil(InviteTokenParser.extract(from: "   "))
        XCTAssertNil(InviteTokenParser.extract(from: "https://app.escence.app/auth/login"))
        XCTAssertNil(InviteTokenParser.extract(from: "https://app.escence.app/auth/login?invite="))
        XCTAssertNil(InviteTokenParser.extract(from: "not a token"))
        XCTAssertNil(InviteTokenParser.extract(from: "auth/login?invite=token"))
    }
}
