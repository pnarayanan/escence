import Foundation

@MainActor
final class TodayViewModel: ObservableObject {
    @Published private(set) var inventory: [InventoryItem] = []
    @Published private(set) var digest: Digest?
    @Published private(set) var hasLoaded = false
    @Published private(set) var isLoading = false
    @Published private(set) var loadError: String?
    @Published private(set) var actionError: String?
    @Published private(set) var busyItemIDs: Set<String> = []

    private let api: any TodayAPI
    private let token: String
    private let onUnauthorized: @MainActor () -> Void
    private var loadGeneration = 0

    init(
        api: any TodayAPI,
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
            async let digestRequest = api.digest(token: token, horizonDays: 3)
            let (fetchedInventory, fetchedDigest) = try await (inventoryRequest, digestRequest)
            guard generation == loadGeneration else { return }
            inventory = fetchedInventory
            digest = fetchedDigest
            hasLoaded = true
            loadError = nil
            actionError = nil
        } catch is CancellationError {
            return
        } catch {
            guard generation == loadGeneration else { return }
            if handleIfUnauthorized(error) {
                return
            }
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

    func undoAutoResolved(_ item: InventoryItem) async {
        await confirm(item)
    }

    func confirm(_ item: InventoryItem) async {
        guard !busyItemIDs.contains(item.id) else { return }
        busyItemIDs.insert(item.id)
        defer { busyItemIDs.remove(item.id) }
        do {
            _ = try await api.confirmItem(token: token, itemID: item.id)
            await load()
        } catch is CancellationError {
            return
        } catch {
            handleActionError(error)
        }
    }

    func clearActionError() {
        actionError = nil
    }

    private func resolve(_ item: InventoryItem, status: String) async {
        guard !busyItemIDs.contains(item.id) else { return }
        busyItemIDs.insert(item.id)
        defer { busyItemIDs.remove(item.id) }
        do {
            _ = try await api.resolveItem(token: token, itemID: item.id, status: status)
            await load()
        } catch is CancellationError {
            return
        } catch {
            handleActionError(error)
        }
    }

    private func handleActionError(_ error: Error) {
        if handleIfUnauthorized(error) {
            return
        }
        actionError = error.localizedDescription
    }

    private func handleIfUnauthorized(_ error: Error) -> Bool {
        guard let apiError = error as? APIError, apiError.isUnauthorized else {
            return false
        }
        onUnauthorized()
        return true
    }
}
