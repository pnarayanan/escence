import Foundation

enum ShoppingFormat {
    static func reason(
        for item: ShoppingListItem,
        now: Date = Date(),
        calendar: Calendar = .current
    ) -> String {
        let when = relativeDayLabel(item.createdAt, now: now, calendar: calendar)
        switch item.lastOutcome {
        case "used":
            return "finished \(when)"
        case "wasted":
            return "tossed \(when) — buy less?"
        case "low":
            return "running low"
        default:
            return ""
        }
    }

    static func relativeDayLabel(
        _ date: Date,
        now: Date = Date(),
        calendar: Calendar = .current
    ) -> String {
        let day = calendar.startOfDay(for: date)
        let today = calendar.startOfDay(for: now)
        let days = calendar.dateComponents([.day], from: day, to: today).day ?? 0
        if days <= 0 {
            return "today"
        }
        if days == 1 {
            return "yesterday"
        }
        return "\(days) days ago"
    }
}

@MainActor
final class ShoppingViewModel: ObservableObject {
    @Published private(set) var items: [ShoppingListItem] = []
    @Published private(set) var hasLoaded = false
    @Published private(set) var isLoading = false
    @Published private(set) var isAdding = false
    @Published private(set) var errorMessage: String?
    @Published private(set) var busyIDs: Set<String> = []
    @Published var newItemName = ""

    private let api: any ShoppingAPI
    private let token: String
    private let onUnauthorized: @MainActor () -> Void
    private var loadGeneration = 0

    init(
        api: any ShoppingAPI,
        token: String,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.api = api
        self.token = token
        self.onUnauthorized = onUnauthorized
    }

    var canAdd: Bool {
        !newItemName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !isAdding
    }

    var shareText: String {
        (["Escence shopping list"] + items.map { "☐ \(TodayFormat.displayName($0.name))" })
            .joined(separator: "\n")
    }

    func loadIfNeeded() async {
        guard !hasLoaded, !isLoading else { return }
        await load()
    }

    func load() async {
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        defer {
            if generation == loadGeneration {
                isLoading = false
            }
        }
        do {
            let fetched = try await api.shoppingList(token: token)
            guard generation == loadGeneration else { return }
            items = fetched
            hasLoaded = true
            errorMessage = nil
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            guard generation == loadGeneration else { return }
            errorMessage = error.localizedDescription
        }
    }

    func add() async {
        let name = newItemName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, !isAdding else { return }
        isAdding = true
        defer { isAdding = false }
        do {
            _ = try await api.createShoppingItem(token: token, name: name)
            newItemName = ""
            await load()
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func markPurchased(_ item: ShoppingListItem) async {
        await update(item, status: "purchased")
    }

    func dismiss(_ item: ShoppingListItem) async {
        await update(item, status: "dismissed")
    }

    func isBusy(_ item: ShoppingListItem) -> Bool {
        busyIDs.contains(item.id)
    }

    func clearError() {
        errorMessage = nil
    }

    private func update(_ item: ShoppingListItem, status: String) async {
        guard !busyIDs.contains(item.id) else { return }
        busyIDs.insert(item.id)
        defer { busyIDs.remove(item.id) }
        do {
            _ = try await api.updateShoppingItem(
                token: token,
                itemID: item.id,
                status: status
            )
            await load()
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
