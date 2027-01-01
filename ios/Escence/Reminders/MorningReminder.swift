import Foundation
import UserNotifications

enum MorningReminderPlanner {
    static let identifier = "escence.morningReminder"

    static func attentionNames(content: TodayContent) -> [String] {
        var names: [String] = []
        for row in content.questionRows {
            names.append(TodayFormat.displayName(row.item.name))
        }
        for item in content.useRows {
            names.append(TodayFormat.displayName(item.name))
        }
        var seen = Set<String>()
        return names.filter { seen.insert($0.lowercased()).inserted }
    }

    static func body(for names: [String]) -> String? {
        guard !names.isEmpty else { return nil }
        switch names.count {
        case 1:
            return "\(names[0]) needs attention."
        case 2:
            return "\(names[0]) and \(names[1]) need attention."
        case 3:
            return "\(names[0]), \(names[1]) and \(names[2]) need attention."
        default:
            return "\(names[0]), \(names[1]) and \(names.count - 2) more need attention."
        }
    }

    static func nextFireDate(
        after now: Date,
        hour: Int,
        minute: Int,
        calendar: Calendar
    ) -> Date {
        var components = calendar.dateComponents([.year, .month, .day], from: now)
        components.hour = hour
        components.minute = minute
        components.second = 0
        let today = calendar.date(from: components) ?? now.addingTimeInterval(3600)
        if today > now {
            return today
        }
        return calendar.date(byAdding: .day, value: 1, to: today)
            ?? now.addingTimeInterval(86400)
    }

    static func triggerComponents(for fireDate: Date, calendar: Calendar) -> DateComponents {
        calendar.dateComponents([.year, .month, .day, .hour, .minute], from: fireDate)
    }
}

@MainActor
final class MorningReminder {
    static let shared = MorningReminder()

    private let defaults: UserDefaults
    private let center: UNUserNotificationCenter
    private let namesKey = "escence.reminderNames.v1"
    private let enabledKey = "escence.morningReminderEnabled"
    private let hourKey = "escence.morningReminderHour"
    private let minuteKey = "escence.morningReminderMinute"

    init(
        defaults: UserDefaults = .standard,
        center: UNUserNotificationCenter = .current()
    ) {
        self.defaults = defaults
        self.center = center
    }

    var isEnabled: Bool {
        defaults.bool(forKey: enabledKey)
    }

    var hour: Int {
        defaults.object(forKey: hourKey) == nil ? 8 : defaults.integer(forKey: hourKey)
    }

    var minute: Int {
        defaults.object(forKey: minuteKey) == nil ? 0 : defaults.integer(forKey: minuteKey)
    }

    /// Refreshes the reminder from Today's current urgent/questions list.
    /// Nothing is scheduled when there is nothing urgent to mention.
    func update(with content: TodayContent) {
        let names = MorningReminderPlanner.attentionNames(content: content)
        defaults.set(names, forKey: namesKey)
        if isEnabled {
            schedule(names: names)
        } else {
            cancel()
        }
    }

    /// Requests permission when enabling. Returns false if permission was denied.
    func setEnabled(_ enabled: Bool) async -> Bool {
        if enabled {
            let granted: Bool
            do {
                granted = try await center.requestAuthorization(options: [.alert, .sound])
            } catch {
                granted = false
            }
            guard granted else {
                defaults.set(false, forKey: enabledKey)
                cancel()
                return false
            }
            defaults.set(true, forKey: enabledKey)
            rescheduleFromSnapshot()
            return true
        }
        defaults.set(false, forKey: enabledKey)
        cancel()
        return true
    }

    func setTime(hour: Int, minute: Int) {
        defaults.set(hour, forKey: hourKey)
        defaults.set(minute, forKey: minuteKey)
        if isEnabled {
            rescheduleFromSnapshot()
        }
    }

    /// Cancels any pending reminder and forgets the last household snapshot.
    func clearPending() {
        defaults.removeObject(forKey: namesKey)
        cancel()
    }

    private var storedNames: [String] {
        defaults.stringArray(forKey: namesKey) ?? []
    }

    private func rescheduleFromSnapshot() {
        schedule(names: storedNames)
    }

    private func schedule(names: [String]) {
        cancel()
        guard isEnabled, let body = MorningReminderPlanner.body(for: names) else { return }
        let calendar = Calendar.current
        let fireDate = MorningReminderPlanner.nextFireDate(
            after: Date(),
            hour: hour,
            minute: minute,
            calendar: calendar
        )
        let content = UNMutableNotificationContent()
        content.title = "Escence · Today"
        content.body = body
        content.sound = .default
        let trigger = UNCalendarNotificationTrigger(
            dateMatching: MorningReminderPlanner.triggerComponents(
                for: fireDate,
                calendar: calendar
            ),
            repeats: false
        )
        let request = UNNotificationRequest(
            identifier: MorningReminderPlanner.identifier,
            content: content,
            trigger: trigger
        )
        Task {
            try? await center.add(request)
        }
    }

    private func cancel() {
        center.removePendingNotificationRequests(
            withIdentifiers: [MorningReminderPlanner.identifier]
        )
    }
}
