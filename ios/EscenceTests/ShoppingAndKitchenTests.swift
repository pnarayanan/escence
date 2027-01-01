import XCTest
@testable import Escence

final class ShoppingAndKitchenTests: XCTestCase {
    private func singleItem(_ json: String) throws -> InventoryItem {
        try TestFixtures.decoder().decode(InventoryItem.self, from: Data(json.utf8))
    }

    private func singleShoppingItem(_ json: String) throws -> ShoppingListItem {
        try TestFixtures.decoder().decode(ShoppingListItem.self, from: Data(json.utf8))
    }

    func testShoppingReasonsMatchWebCopy() throws {
        let items = try TestFixtures.decode([ShoppingListItem].self, from: "shopping")
        let now = TestFixtures.now
        let calendar = TestFixtures.calendar

        XCTAssertEqual(
            ShoppingFormat.reason(for: items[0], now: now, calendar: calendar),
            "finished today"
        )
        XCTAssertEqual(
            ShoppingFormat.reason(for: items[1], now: now, calendar: calendar),
            "tossed 2 days ago — buy less?"
        )
        XCTAssertEqual(
            ShoppingFormat.reason(for: items[2], now: now, calendar: calendar),
            "running low"
        )

        let yesterday = try singleShoppingItem("""
        {
          "id": "shop-yesterday",
          "name": "Bread",
          "normalized_name": "bread",
          "status": "open",
          "last_outcome": "used",
          "created_at": "2026-12-31T12:00:00Z",
          "updated_at": "2027-01-01T12:00:00Z"
        }
        """)
        XCTAssertEqual(
            ShoppingFormat.reason(for: yesterday, now: now, calendar: calendar),
            "finished yesterday"
        )

        let manual = try singleShoppingItem("""
        {
          "id": "shop-manual",
          "name": "Oat milk",
          "normalized_name": "oat_milk",
          "status": "open",
          "created_at": "2027-01-01T12:00:00Z",
          "updated_at": "2027-01-01T12:00:00Z"
        }
        """)
        XCTAssertEqual(ShoppingFormat.reason(for: manual, now: now, calendar: calendar), "")
    }

    func testKitchenBuilderGroupsByLocationAndSortsByExpiry() throws {
        let inventory = try TestFixtures.inventory()
        let locations = try TestFixtures.decode([LocationOption].self, from: "locations")
        let content = KitchenBuilder.build(inventory: inventory, locations: locations)

        XCTAssertEqual(content.activeCount, 6)
        XCTAssertEqual(content.sections.map(\.id), ["fridge", "pantry", "counter"])
        XCTAssertEqual(content.sections[0].title, "Fridge")
        XCTAssertEqual(
            content.sections[0].items.map(\.name),
            ["cheese", "spinach", "apples", "milk"]
        )
        XCTAssertEqual(content.sections[1].items.map(\.name), ["yogurt"])
        XCTAssertEqual(content.sections[2].items.map(\.name), ["bread"])
        XCTAssertEqual(content.resolved.map(\.name), ["leftovers"])
        XCTAssertTrue(content.unidentified.isEmpty)
        XCTAssertFalse(content.isEmpty)
    }

    func testKitchenBuilderShowsAllLocationsWhenEmptyAndHandlesUnidentified() throws {
        let locations = try TestFixtures.decode([LocationOption].self, from: "locations")
        let empty = KitchenBuilder.build(inventory: [], locations: locations)
        XCTAssertTrue(empty.isEmpty)
        XCTAssertEqual(empty.sections.map(\.id), locations.map(\.name))
        XCTAssertTrue(empty.sections.allSatisfy { $0.items.isEmpty })

        let unidentified = try singleItem("""
        {
          "id": "unknown-1",
          "label": "unknown_01",
          "name": "jar",
          "status": "PRESENT",
          "identified": false,
          "storage_location": "fridge"
        }
        """)
        let unassigned = try singleItem("""
        {
          "id": "unassigned-1",
          "label": "bread_01",
          "name": "bread",
          "status": "PRESENT",
          "identified": true,
          "storage_location": "garage_shelf"
        }
        """)
        let content = KitchenBuilder.build(
            inventory: [unidentified, unassigned],
            locations: locations
        )
        XCTAssertEqual(content.activeCount, 2)
        XCTAssertEqual(content.unidentified.map(\.id), ["unknown-1"])
        XCTAssertEqual(content.sections.map(\.id), ["_unassigned"])
        XCTAssertEqual(content.sections.first?.title, "Unassigned")
        XCTAssertEqual(content.sections.first?.items.map(\.id), ["unassigned-1"])
    }
}
