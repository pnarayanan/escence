import XCTest
@testable import Escence

private enum FakeTodayError: Error {
    case missingItem
}

private final class FakeTodayAPI: TodayAPI {
    var inventoryResult: Result<[InventoryItem], Error> = .failure(APIError.network())
    var digestResult: Result<Digest, Error> = .failure(APIError.network())
    var itemToReturn: InventoryItem?
    var failureOnResolve: Error?
    var failureOnConfirm: Error?

    private(set) var inventoryCalls = 0
    private(set) var digestCalls = 0
    private(set) var inventoryTokens: [String] = []
    private(set) var digestRequests: [(token: String, horizonDays: Int)] = []
    private(set) var resolvedCalls: [(itemID: String, status: String)] = []
    private(set) var confirmCalls: [String] = []

    func inventory(token: String) async throws -> [InventoryItem] {
        inventoryCalls += 1
        inventoryTokens.append(token)
        return try inventoryResult.get()
    }

    func digest(token: String, horizonDays: Int) async throws -> Digest {
        digestCalls += 1
        digestRequests.append((token, horizonDays))
        return try digestResult.get()
    }

    func resolveItem(token: String, itemID: String, status: String) async throws -> InventoryItem {
        resolvedCalls.append((itemID, status))
        if let failureOnResolve {
            throw failureOnResolve
        }
        guard let itemToReturn else { throw FakeTodayError.missingItem }
        return itemToReturn
    }

    func confirmItem(token: String, itemID: String) async throws -> InventoryItem {
        confirmCalls.append(itemID)
        if let failureOnConfirm {
            throw failureOnConfirm
        }
        guard let itemToReturn else { throw FakeTodayError.missingItem }
        return itemToReturn
    }
}

@MainActor
final class TodayViewModelTests: XCTestCase {
    private func makeLoaded() async throws -> (TodayViewModel, FakeTodayAPI, [InventoryItem]) {
        let inventory = try TestFixtures.inventory()
        let digest = try TestFixtures.digest()
        let api = FakeTodayAPI()
        api.inventoryResult = .success(inventory)
        api.digestResult = .success(digest)
        api.itemToReturn = inventory.first
        let model = TodayViewModel(api: api, token: "bearer-token", onUnauthorized: {})
        await model.loadIfNeeded()
        return (model, api, inventory)
    }

    func testLoadFetchesInventoryAndDigestWithBearerToken() async throws {
        let (model, api, inventory) = try await makeLoaded()

        XCTAssertTrue(model.hasLoaded)
        XCTAssertFalse(model.isLoading)
        XCTAssertNil(model.loadError)
        XCTAssertNil(model.actionError)
        XCTAssertEqual(model.inventory.count, inventory.count)
        XCTAssertEqual(model.digest?.horizonDays, 3)
        XCTAssertEqual(api.inventoryCalls, 1)
        XCTAssertEqual(api.digestCalls, 1)
        XCTAssertEqual(api.inventoryTokens, ["bearer-token"])
        XCTAssertEqual(api.digestRequests.first?.token, "bearer-token")
        XCTAssertEqual(api.digestRequests.first?.horizonDays, 3)

        // Calling loadIfNeeded again does not duplicate the initial fetch.
        await model.loadIfNeeded()
        XCTAssertEqual(api.inventoryCalls, 1)
        XCTAssertEqual(api.digestCalls, 1)
    }

    func testConsumeTossAndConfirmCallEndpointsAndReload() async throws {
        let (model, api, inventory) = try await makeLoaded()
        let spinach = try XCTUnwrap(inventory.first { $0.name == "spinach" })
        let milk = try XCTUnwrap(inventory.first { $0.name == "milk" })
        let leftovers = try XCTUnwrap(inventory.first { $0.name == "leftovers" })
        api.itemToReturn = spinach

        await model.consume(spinach)
        XCTAssertEqual(api.resolvedCalls.last?.itemID, spinach.id)
        XCTAssertEqual(api.resolvedCalls.last?.status, "CONSUMED")
        XCTAssertEqual(api.inventoryCalls, 2)
        XCTAssertEqual(api.digestCalls, 2)
        XCTAssertTrue(model.busyItemIDs.isEmpty)

        await model.toss(milk)
        XCTAssertEqual(api.resolvedCalls.last?.itemID, milk.id)
        XCTAssertEqual(api.resolvedCalls.last?.status, "WASTED")
        XCTAssertEqual(api.inventoryCalls, 3)

        await model.undoAutoResolved(leftovers)
        XCTAssertEqual(api.confirmCalls, [leftovers.id])
        XCTAssertEqual(api.inventoryCalls, 4)
        XCTAssertNil(model.actionError)
    }

    func testInitialLoadFailureShowsLoadErrorAndRetryRecovers() async throws {
        let api = FakeTodayAPI()
        api.inventoryResult = .failure(APIError.network())
        let model = TodayViewModel(api: api, token: "bearer-token", onUnauthorized: {})

        await model.loadIfNeeded()
        XCTAssertFalse(model.hasLoaded)
        XCTAssertFalse(model.isLoading)
        XCTAssertEqual(model.loadError, APIError.network().message)
        XCTAssertNil(model.actionError)

        api.inventoryResult = .success(try TestFixtures.inventory())
        api.digestResult = .success(try TestFixtures.digest())
        await model.load()

        XCTAssertTrue(model.hasLoaded)
        XCTAssertNil(model.loadError)
        XCTAssertFalse(model.isLoading)
        XCTAssertEqual(model.inventory.count, 7)
    }

    func testActionFailureKeepsContentAndShowsActionError() async throws {
        let (model, api, inventory) = try await makeLoaded()
        let spinach = try XCTUnwrap(inventory.first { $0.name == "spinach" })
        api.failureOnResolve = APIError.network()

        await model.consume(spinach)

        XCTAssertTrue(model.hasLoaded)
        XCTAssertEqual(model.inventory.count, 7)
        XCTAssertEqual(model.actionError, APIError.network().message)
        XCTAssertNil(model.loadError)
        XCTAssertTrue(model.busyItemIDs.isEmpty)

        model.clearActionError()
        XCTAssertNil(model.actionError)
    }

    func testUnauthorizedActionCallsSignOutHandler() async throws {
        let (model, api, inventory) = try await makeLoaded()
        let spinach = try XCTUnwrap(inventory.first { $0.name == "spinach" })
        api.failureOnResolve = APIError(statusCode: 401, code: "not_authenticated", message: "Sign in required")

        var unauthorizedCalls = 0
        let sessionModel = TodayViewModel(api: api, token: "expired-token", onUnauthorized: {
            unauthorizedCalls += 1
        })
        await sessionModel.loadIfNeeded()
        await sessionModel.consume(spinach)

        XCTAssertEqual(unauthorizedCalls, 1)
        XCTAssertNil(sessionModel.actionError)
        // The original model was unaffected by the second instance's action.
        XCTAssertNil(model.actionError)
    }
}
