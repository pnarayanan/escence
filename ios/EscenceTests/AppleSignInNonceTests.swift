import XCTest
@testable import Escence

final class AppleSignInNonceTests: XCTestCase {
    func testNonceHashMatchesKnownSHA256Vector() {
        XCTAssertEqual(
            AppleSignInNonce.sha256Hex("abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        )
    }

    func testRandomNonceIsURLSafeAndLongEnough() {
        let first = AppleSignInNonce.random()
        let second = AppleSignInNonce.random()
        XCTAssertGreaterThanOrEqual(first.count, 40)
        XCTAssertNotEqual(first, second)
        XCTAssertFalse(first.contains("+"))
        XCTAssertFalse(first.contains("/"))
        XCTAssertFalse(first.contains("="))
    }
}
