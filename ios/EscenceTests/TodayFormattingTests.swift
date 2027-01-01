import XCTest
@testable import Escence

final class TodayFormattingTests: XCTestCase {
    private func item(named name: String, in inventory: [InventoryItem]) throws -> InventoryItem {
        try XCTUnwrap(inventory.first { $0.name == name })
    }

    private func singleItem(_ json: String) throws -> InventoryItem {
        try TestFixtures.decoder().decode(InventoryItem.self, from: Data(json.utf8))
    }

    private func emptyDigest() throws -> Digest {
        let json = """
        {
          "as_of": "2027-01-01",
          "horizon_days": 3,
          "unseen": [],
          "expiring_soon": [],
          "auto_resolved": [],
          "questions": []
        }
        """
        return try TestFixtures.decoder().decode(Digest.self, from: Data(json.utf8))
    }

    func testTodayContentUsesRealResponsesAndWebRules() throws {
        let inventory = try TestFixtures.inventory()
        let digest = try TestFixtures.digest()
        let content = TodayBuilder.build(
            inventory: inventory,
            digest: digest,
            now: TestFixtures.now,
            calendar: TestFixtures.calendar,
            locale: TestFixtures.locale
        )

        XCTAssertEqual(content.questionRows.map { $0.item.name }, ["leftovers", "yogurt"])
        XCTAssertEqual(content.questionRows.map(\.kind), [.autoResolved, .pastDate])
        XCTAssertEqual(content.useRows.map(\.name), ["cheese", "spinach", "apples"])
        XCTAssertNil(content.useMessage)
        XCTAssertFalse(content.isEmpty)
        XCTAssertTrue(content.showsUseBlock)
    }

    func testNothingUrgentNamesTheNextItem() throws {
        let inventory = try TestFixtures.inventory()
        let milk = try item(named: "milk", in: inventory)
        let bread = try item(named: "bread", in: inventory)
        let content = TodayBuilder.build(
            inventory: [bread, milk],
            digest: try emptyDigest(),
            now: TestFixtures.now,
            calendar: TestFixtures.calendar,
            locale: TestFixtures.locale
        )

        XCTAssertTrue(content.useRows.isEmpty)
        XCTAssertEqual(content.useMessage, "Nothing urgent. Milk is next, in 4 days.")
        XCTAssertFalse(content.isEmpty)
        XCTAssertTrue(content.showsUseBlock)
    }

    func testEmptyKitchenAndOnlyResolvedItems() throws {
        let empty = TodayBuilder.build(
            inventory: [],
            digest: try emptyDigest(),
            now: TestFixtures.now,
            calendar: TestFixtures.calendar,
            locale: TestFixtures.locale
        )
        XCTAssertTrue(empty.isEmpty)
        XCTAssertFalse(empty.showsUseBlock)
        XCTAssertNil(empty.useMessage)
        XCTAssertTrue(empty.useRows.isEmpty)
        XCTAssertTrue(empty.questionRows.isEmpty)

        let inventory = try TestFixtures.inventory()
        let leftovers = try item(named: "leftovers", in: inventory)
        let resolvedOnly = TodayBuilder.build(
            inventory: [leftovers],
            digest: try emptyDigest(),
            now: TestFixtures.now,
            calendar: TestFixtures.calendar,
            locale: TestFixtures.locale
        )
        XCTAssertFalse(resolvedOnly.isEmpty)
        XCTAssertTrue(resolvedOnly.showsUseBlock)
        XCTAssertEqual(resolvedOnly.useMessage, "Nothing urgent right now.")
        XCTAssertTrue(resolvedOnly.useRows.isEmpty)
    }

    func testExpiryFormattingMatchesWebCopy() throws {
        let inventory = try TestFixtures.inventory()
        let format: (InventoryItem) -> String = {
            TodayFormat.expiry(
                for: $0,
                now: TestFixtures.now,
                calendar: TestFixtures.calendar,
                locale: TestFixtures.locale
            )
        }

        XCTAssertEqual(format(try item(named: "cheese", in: inventory)), "past date (Dec 31)")
        XCTAssertEqual(format(try item(named: "spinach", in: inventory)), "use today")
        XCTAssertEqual(format(try item(named: "apples", in: inventory)), "about 3 days left")
        XCTAssertEqual(format(try item(named: "bread", in: inventory)), "about 7 weeks left")
        XCTAssertEqual(format(try item(named: "milk", in: inventory)), "label says Jan 5")
        XCTAssertEqual(format(try item(named: "leftovers", in: inventory)), "")

        let tomorrow = try singleItem("""
        {
          "id": "tomorrow",
          "label": "tomorrow",
          "name": "soup",
          "status": "PRESENT",
          "expires_at": "2027-01-02",
          "expiry_source": "estimate"
        }
        """)
        XCTAssertEqual(format(tomorrow), "use soon")

        let labelPast = try singleItem("""
        {
          "id": "label-past",
          "label": "label-past",
          "name": "cream",
          "status": "PRESENT",
          "expires_at": "2026-12-31",
          "expiry_source": "label"
        }
        """)
        XCTAssertEqual(format(labelPast), "label says Dec 31")
    }

    func testQuantityLocationAndNameFormatting() {
        XCTAssertEqual(TodayFormat.displayName("spinach"), "Spinach")
        XCTAssertEqual(TodayFormat.displayName("  greek yogurt "), "Greek yogurt")
        XCTAssertEqual(TodayFormat.displayName(""), "")

        XCTAssertEqual(TodayFormat.quantity("1"), "")
        XCTAssertEqual(TodayFormat.quantity("3"), "3 left")
        XCTAssertEqual(TodayFormat.quantity("half"), "half")
        XCTAssertEqual(TodayFormat.quantity("  "), "")
        XCTAssertEqual(TodayFormat.quantity(nil), "")

        XCTAssertEqual(TodayFormat.location("garage_freezer"), "Garage Freezer")
        XCTAssertEqual(TodayFormat.location("fridge"), "Fridge")
        XCTAssertEqual(TodayFormat.location(nil), "Unassigned")
    }
}
