import Foundation

struct KitchenSection: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let items: [InventoryItem]
}

struct KitchenContent: Equatable, Sendable {
    let sections: [KitchenSection]
    let unidentified: [InventoryItem]
    let resolved: [InventoryItem]
    let activeCount: Int

    var isEmpty: Bool { activeCount == 0 && resolved.isEmpty }
}

enum KitchenBuilder {
    static func build(
        inventory: [InventoryItem],
        locations: [LocationOption]
    ) -> KitchenContent {
        let active = inventory.filter { !$0.isResolved }
        let identified = active.filter(\.isIdentified)
        let unidentified = sort(active.filter { !$0.isIdentified })
        let resolved = sort(inventory.filter(\.isResolved))

        let configuredNames = Set(locations.map(\.name))
        var sections: [KitchenSection] = []

        for location in locations {
            let items = identified.filter { $0.storageLocation == location.name }
            if identified.isEmpty || !items.isEmpty {
                sections.append(
                    KitchenSection(
                        id: location.name,
                        title: TodayFormat.location(location.name),
                        items: sort(items)
                    )
                )
            }
        }

        let unassigned = identified.filter {
            guard let stored = $0.storageLocation else { return true }
            return !configuredNames.contains(stored)
        }
        if !unassigned.isEmpty {
            sections.append(
                KitchenSection(
                    id: "_unassigned",
                    title: "Unassigned",
                    items: sort(unassigned)
                )
            )
        }

        return KitchenContent(
            sections: sections,
            unidentified: unidentified,
            resolved: resolved,
            activeCount: active.count
        )
    }

    private static func sort(_ items: [InventoryItem]) -> [InventoryItem] {
        items.sorted { lhs, rhs in
            switch (lhs.expiresAt, rhs.expiresAt) {
            case let (left?, right?) where left != right:
                return left < right
            case (_?, nil):
                return true
            case (nil, _?):
                return false
            default:
                break
            }
            let nameOrder = lhs.name.localizedCaseInsensitiveCompare(rhs.name)
            if nameOrder != .orderedSame {
                return nameOrder == .orderedAscending
            }
            return lhs.id < rhs.id
        }
    }
}

@MainActor
final class KitchenViewModel: ObservableObject {
    @Published private(set) var inventory: [InventoryItem] = []
    @Published private(set) var locations: [LocationOption] = []
    @Published private(set) var hasLoaded = false
    @Published private(set) var isLoading = false
    @Published private(set) var loadError: String?
    @Published private(set) var actionError: String?
    @Published private(set) var busyItemIDs: Set<String> = []

    private let api: APIClient
    private let token: String
    private let onUnauthorized: @MainActor () -> Void
    private var loadGeneration = 0

    init(
        api: APIClient,
        token: String,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.api = api
        self.token = token
        self.onUnauthorized = onUnauthorized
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
            async let inventoryRequest = api.inventory(token: token)
            async let locationsRequest = api.locations(token: token)
            let (fetchedInventory, fetchedLocations) = try await (
                inventoryRequest,
                locationsRequest
            )
            guard generation == loadGeneration else { return }
            inventory = fetchedInventory
            locations = fetchedLocations
            hasLoaded = true
            loadError = nil
            actionError = nil
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            guard generation == loadGeneration else { return }
            if hasLoaded {
                actionError = error.localizedDescription
            } else {
                loadError = error.localizedDescription
            }
        }
    }

    func isBusy(_ item: InventoryItem) -> Bool {
        busyItemIDs.contains(item.id)
    }

    func consume(_ item: InventoryItem) async {
        await resolve(item, status: "CONSUMED")
    }

    func toss(_ item: InventoryItem) async {
        await resolve(item, status: "WASTED")
    }

    func confirm(_ item: InventoryItem) async {
        await run(item) { [api, token] in
            _ = try await api.confirmItem(token: token, itemID: item.id)
        }
    }

    func clearActionError() {
        actionError = nil
    }

    private func resolve(_ item: InventoryItem, status: String) async {
        await run(item) { [api, token] in
            _ = try await api.resolveItem(
                token: token,
                itemID: item.id,
                status: status
            )
        }
    }

    private func run(
        _ item: InventoryItem,
        operation: @escaping @MainActor () async throws -> Void
    ) async {
        guard !busyItemIDs.contains(item.id) else { return }
        busyItemIDs.insert(item.id)
        defer { busyItemIDs.remove(item.id) }
        do {
            try await operation()
            await load()
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            actionError = error.localizedDescription
        }
    }
}
