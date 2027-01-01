import XCTest
@testable import Escence

final class MorningReminderTests: XCTestCase {
    private func date(_ year: Int, _ month: Int, _ day: Int, _ hour: Int, _ minute: Int) -> Date {
        TestFixtures.calendar.date(
            from: DateComponents(year: year, month: month, day: day, hour: hour, minute: minute)
        )!
    }

    func testAttentionNamesComeFromQuestionsThenUseFirst() throws {
        let content = TodayBuilder.build(
            inventory: try TestFixtures.inventory(),
            digest: try TestFixtures.digest(),
            now: TestFixtures.now,
            calendar: TestFixtures.calendar,
            locale: TestFixtures.locale
        )
        XCTAssertEqual(
            MorningReminderPlanner.attentionNames(content: content),
            ["Leftovers", "Yogurt", "Cheese", "Spinach", "Apples"]
        )
    }

    func testNothingUrgentProducesNoReminderBody() {
        XCTAssertNil(MorningReminderPlanner.body(for: []))
        XCTAssertEqual(MorningReminderPlanner.body(for: ["Spinach"]), "Spinach needs attention.")
        XCTAssertEqual(
            MorningReminderPlanner.body(for: ["Spinach", "Milk"]),
            "Spinach and Milk need attention."
        )
        XCTAssertEqual(
            MorningReminderPlanner.body(for: ["Spinach", "Milk", "Cheese"]),
            "Spinach, Milk and Cheese need attention."
        )
        XCTAssertEqual(
            MorningReminderPlanner.body(for: ["Spinach", "Milk", "Cheese", "Apples", "Bread"]),
            "Spinach, Milk and 3 more need attention."
        )
    }

    func testNextFireDateUsesTodayOrTomorrow() {
        let calendar = TestFixtures.calendar
        let morning = date(2027, 1, 1, 7, 0)
        let fireToday = MorningReminderPlanner.nextFireDate(
            after: morning,
            hour: 8,
            minute: 30,
            calendar: calendar
        )
        XCTAssertEqual(fireToday, date(2027, 1, 1, 8, 30))

        let evening = date(2027, 1, 1, 9, 0)
        let fireTomorrow = MorningReminderPlanner.nextFireDate(
            after: evening,
            hour: 8,
            minute: 30,
            calendar: calendar
        )
        XCTAssertEqual(fireTomorrow, date(2027, 1, 2, 8, 30))

        let exactlyNow = date(2027, 1, 1, 8, 30)
        let nextDay = MorningReminderPlanner.nextFireDate(
            after: exactlyNow,
            hour: 8,
            minute: 30,
            calendar: calendar
        )
        XCTAssertEqual(nextDay, date(2027, 1, 2, 8, 30))

        let components = MorningReminderPlanner.triggerComponents(
            for: fireToday,
            calendar: calendar
        )
        XCTAssertEqual(components.year, 2027)
        XCTAssertEqual(components.month, 1)
        XCTAssertEqual(components.day, 1)
        XCTAssertEqual(components.hour, 8)
        XCTAssertEqual(components.minute, 30)
    }
}
