import Foundation

struct TodayQuestionRow: Identifiable, Equatable, Sendable {
    enum Kind: Equatable, Sendable {
        case autoResolved
        case pastDate

        var idPrefix: String {
            switch self {
            case .autoResolved: return "auto"
            case .pastDate: return "question"
            }
        }
    }

    let item: InventoryItem
    let kind: Kind

    var id: String { "\(kind.idPrefix)-\(item.id)" }
}

struct TodayContent: Equatable, Sendable {
    let questionRows: [TodayQuestionRow]
    let useRows: [InventoryItem]
    let useMessage: String?
    let isEmpty: Bool

    var showsUseBlock: Bool {
        !(isEmpty && questionRows.isEmpty)
    }
}

enum TodayFormat {
    static func displayName(_ raw: String) -> String {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let first = text.first else { return "" }
        return String(first).uppercased() + text.dropFirst()
    }

    static func quantity(_ raw: String?) -> String {
        let text = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return "" }
        if text.allSatisfy(\.isNumber), let count = Int(text) {
            return count > 1 ? "\(count) left" : ""
        }
        return text
    }

    static func location(_ raw: String?) -> String {
        let text = (raw ?? "")
            .replacingOccurrences(of: "_", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return "Unassigned" }
        return text
            .split(whereSeparator: \.isWhitespace)
            .map { word -> String in
                guard let first = word.first else { return "" }
                return String(first).uppercased() + word.dropFirst()
            }
            .joined(separator: " ")
    }

    static func shortDate(
        _ date: Date,
        calendar: Calendar,
        locale: Locale = .current
    ) -> String {
        let formatter = DateFormatter()
        formatter.locale = locale
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.setLocalizedDateFormatFromTemplate("MMM d")
        return formatter.string(from: date)
    }

    static func expiry(
        for item: InventoryItem,
        now: Date = Date(),
        calendar: Calendar = .current,
        locale: Locale = .current
    ) -> String {
        guard let expiresAt = item.expiresAt,
              let days = expiresAt.daysUntil(from: now, calendar: calendar),
              let date = expiresAt.date(in: calendar)
        else {
            return ""
        }
        let formatted = shortDate(date, calendar: calendar, locale: locale)
        if item.expirySource == "label" {
            return "label says \(formatted)"
        }
        if days < 0 {
            return "past date (\(formatted))"
        }
        if days == 0 {
            return "use today"
        }
        if days == 1 {
            return "use soon"
        }
        if days < 7 {
            return "about \(days) days left"
        }
        let weeks = Int((Double(days) / 7.0).rounded())
        return "about \(weeks) week\(weeks == 1 ? "" : "s") left"
    }

    static func meta(for item: InventoryItem, extra: String? = nil) -> String {
        var parts: [String] = []
        let quantityText = quantity(item.quantityNote)
        if !quantityText.isEmpty {
            parts.append(quantityText)
        }
        if let extra, !extra.isEmpty {
            parts.append(extra)
        }
        return parts.joined(separator: " · ")
    }
}

enum TodayBuilder {
    static func build(
        inventory: [InventoryItem],
        digest: Digest,
        now: Date = Date(),
        calendar: Calendar = .current,
        locale: Locale = .current
    ) -> TodayContent {
        var questionRows: [TodayQuestionRow] = digest.autoResolved.map {
            TodayQuestionRow(item: $0, kind: .autoResolved)
        }
        questionRows.append(contentsOf: digest.questions.map {
            TodayQuestionRow(item: $0, kind: .pastDate)
        })

        let active = inventory.filter {
            !$0.isResolved && $0.isIdentified && $0.pendingQuestion == nil
        }
        let dated: [(item: InventoryItem, days: Int)] = active.compactMap { item in
            guard let days = item.expiresAt?.daysUntil(from: now, calendar: calendar) else {
                return nil
            }
            return (item, days)
        }
        let sorted = dated.sorted { lhs, rhs in
            if lhs.days != rhs.days {
                return lhs.days < rhs.days
            }
            let nameOrder = lhs.item.name.localizedCaseInsensitiveCompare(rhs.item.name)
            if nameOrder != .orderedSame {
                return nameOrder == .orderedAscending
            }
            return lhs.item.id < rhs.item.id
        }

        let urgentRows = Array(sorted.filter { $0.days <= 3 }.prefix(5)).map { $0.item }
        let useMessage: String?
        if !urgentRows.isEmpty {
            useMessage = nil
        } else if let next = sorted.first {
            let dayLabel = "\(next.days) day\(next.days == 1 ? "" : "s")"
            useMessage = "Nothing urgent. \(TodayFormat.displayName(next.item.name)) is next, in \(dayLabel)."
        } else if !inventory.isEmpty {
            useMessage = "Nothing urgent right now."
        } else {
            useMessage = nil
        }

        return TodayContent(
            questionRows: questionRows,
            useRows: urgentRows,
            useMessage: useMessage,
            isEmpty: inventory.isEmpty
        )
    }
}
