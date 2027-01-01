import XCTest
@testable import Escence

final class KeychainTokenStoreTests: XCTestCase {
    func testSaveReadOverwriteAndDelete() throws {
        let store = KeychainTokenStore(
            service: "app.escence.ios.tests.\(UUID().uuidString)",
            account: "session-token"
        )
        defer { try? store.delete() }

        XCTAssertNil(try store.read())

        try store.save("first-token")
        XCTAssertEqual(try store.read(), "first-token")

        try store.save("second-token")
        XCTAssertEqual(try store.read(), "second-token")

        try store.delete()
        XCTAssertNil(try store.read())

        // Deleting a missing item is idempotent.
        try store.delete()
    }
}
