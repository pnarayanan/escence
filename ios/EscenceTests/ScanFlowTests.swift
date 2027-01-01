import XCTest
@testable import Escence

private final class FakeScanAPI: ScanAPI {
    var scanDetailResult: Result<ScanDetail, Error> = .failure(APIError.network())
    var locationsResult: Result<[LocationOption], Error> = .success([])
    var deleteError: Error?
    private(set) var deletedScanIDs: [String] = []
    private(set) var completeCalls: [String] = []
    private(set) var queuedCreateCalls = 0
    private(set) var syncCreateCalls = 0

    func locations(token: String) async throws -> [LocationOption] {
        try locationsResult.get()
    }

    func createQueuedScan(
        token: String,
        location: String,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> ScanUploadResponse {
        queuedCreateCalls += 1
        throw APIError.network()
    }

    func createSyncScan(
        token: String,
        location: String,
        videoData: Data,
        videoName: String,
        contentType: String,
        note: String?
    ) async throws -> SyncScanResponse {
        syncCreateCalls += 1
        throw APIError.network()
    }

    func completeScan(token: String, scanID: String) async throws -> ScanDetail {
        completeCalls.append(scanID)
        return try scanDetailResult.get()
    }

    func scanDetail(token: String, scanID: String) async throws -> ScanDetail {
        try scanDetailResult.get()
    }

    func deleteScan(token: String, scanID: String) async throws {
        deletedScanIDs.append(scanID)
        if let deleteError {
            throw deleteError
        }
    }
}

@MainActor
final class ScanFlowTests: XCTestCase {
    private var suiteName: String!
    private var defaults: UserDefaults!

    override func setUp() {
        super.setUp()
        suiteName = "app.escence.ios.tests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
        defaults.removePersistentDomain(forName: suiteName)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suiteName)
        defaults = nil
        suiteName = nil
        super.tearDown()
    }

    private func pendingScan(
        expiresAt: Date = Date().addingTimeInterval(900),
        videoPath: String = "/tmp/escence-missing-video.mp4"
    ) -> PendingScan {
        PendingScan(
            scanID: "scan-123",
            location: "fridge",
            videoPath: videoPath,
            videoName: "scan.mp4",
            uploadURL: "https://r2.test/upload/scan-123.mp4",
            uploadMethod: "PUT",
            uploadHeaders: ["Content-Type": "video/mp4"],
            expiresAt: expiresAt,
            createdAt: Date()
        )
    }

    private func awaitingUploadDetail() throws -> ScanDetail {
        let json = """
        {
          "scan_id": "scan-123",
          "status": "AWAITING_UPLOAD",
          "tier": "routine",
          "location": "fridge",
          "video_name": "scan.mp4",
          "video_available": true,
          "transcript": null,
          "warnings": [],
          "error_code": null,
          "observations": []
        }
        """
        return try TestFixtures.decoder().decode(ScanDetail.self, from: Data(json.utf8))
    }

    private func completedDetail() throws -> ScanDetail {
        try TestFixtures.decode(ScanDetail.self, from: "scan_detail_completed")
    }

    func testPendingScanStoreRoundTripAndClear() {
        let store = PendingScanStore(defaults: defaults)
        XCTAssertNil(store.load())

        let pending = pendingScan()
        store.save(pending)
        XCTAssertEqual(store.load(), pending)

        store.clear()
        XCTAssertNil(store.load())
    }

    func testScanOutcomeMappingFromQueueAndSyncResponses() throws {
        let detail = try completedDetail()
        let outcome = ScanOutcome(detail: detail)
        XCTAssertEqual(outcome.scanID, "scan-123")
        XCTAssertEqual(outcome.location, "fridge")
        XCTAssertEqual(outcome.observations.map(\.name), ["spinach", "milk", "unidentified jar"])
        XCTAssertEqual(outcome.warnings, ["Audio was quiet in this clip."])
        XCTAssertNil(outcome.updatedItemCount)

        let sync = try TestFixtures.decode(SyncScanResponse.self, from: "scan_sync")
        let syncOutcome = ScanOutcome(sync: sync)
        XCTAssertEqual(syncOutcome.scanID, "scan-sync-1")
        XCTAssertEqual(syncOutcome.updatedItemCount, 1)
        XCTAssertEqual(syncOutcome.observations.count, 3)
    }

    func testScanErrorCopyCoversDailyLimitsAndUploadFailures() {
        XCTAssertEqual(
            ScanErrorCopy.message(
                for: APIError(statusCode: 429, code: "daily_scan_limit_reached", message: "raw")
            ),
            "You’ve reached today’s scan limit. Try again tomorrow."
        )
        XCTAssertEqual(
            ScanErrorCopy.message(
                for: APIError(statusCode: 429, code: "scan_budget_exhausted", message: "raw")
            ),
            "Scanning is paused for today. Try again tomorrow."
        )
        XCTAssertEqual(
            ScanErrorCopy.message(
                for: APIError(statusCode: 409, code: "scan_in_progress", message: "raw")
            ),
            "A scan is already in progress. Wait for it to finish, then try again."
        )
        XCTAssertEqual(
            ScanErrorCopy.message(for: ScanUploadError.network),
            "Connection lost while uploading. Check your connection and tap Retry."
        )
        XCTAssertEqual(
            ScanErrorCopy.message(for: ScanUploadError.server(403)),
            "The upload link expired. Tap Retry to send the video again."
        )
        XCTAssertEqual(
            ScanErrorCopy.message(for: ScanFlowError.fileMissing),
            "The video file is no longer available. Choose it again to scan."
        )
    }

    func testRestoreCompletedPendingScanShowsResultAndClearsRecovery() async throws {
        let store = PendingScanStore(defaults: defaults)
        store.save(pendingScan())
        let api = FakeScanAPI()
        api.scanDetailResult = .success(try completedDetail())
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.restorePendingIfNeeded()

        guard case .completed(let outcome) = model.phase else {
            return XCTFail("Expected completed phase, got \(model.phase)")
        }
        XCTAssertEqual(outcome.scanID, "scan-123")
        XCTAssertEqual(outcome.observations.count, 3)
        XCTAssertNil(store.load())
    }

    func testRestoreExpiredUploadCleansUpServerScan() async throws {
        let store = PendingScanStore(defaults: defaults)
        store.save(pendingScan(expiresAt: Date().addingTimeInterval(-60)))
        let api = FakeScanAPI()
        api.scanDetailResult = .success(try awaitingUploadDetail())
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.restorePendingIfNeeded()

        XCTAssertEqual(api.deletedScanIDs, ["scan-123"])
        XCTAssertNil(store.load())
        guard case .failed(let message, let canRetry) = model.phase else {
            return XCTFail("Expected failed phase, got \(model.phase)")
        }
        XCTAssertFalse(canRetry)
        XCTAssertTrue(message.contains("upload didn’t finish"))
    }

    func testRestoreServerMissingScanReturnsToIdle() async throws {
        let store = PendingScanStore(defaults: defaults)
        store.save(pendingScan())
        let api = FakeScanAPI()
        api.scanDetailResult = .failure(
            APIError(statusCode: 404, code: "scan_not_found", message: "not found")
        )
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.restorePendingIfNeeded()

        XCTAssertNil(store.load())
        XCTAssertEqual(model.phase, .idle)
    }

    func testRestoreNetworkFailureKeepsPendingForRetry() async throws {
        let store = PendingScanStore(defaults: defaults)
        store.save(pendingScan())
        let api = FakeScanAPI()
        api.scanDetailResult = .failure(APIError.network())
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.restorePendingIfNeeded()

        XCTAssertNotNil(store.load())
        guard case .failed(let message, let canRetry) = model.phase else {
            return XCTFail("Expected failed phase, got \(model.phase)")
        }
        XCTAssertTrue(canRetry)
        XCTAssertTrue(message.contains("Connection lost"))
    }

    func testStartOverDeletesPendingScanAndReturnsToForm() async throws {
        let store = PendingScanStore(defaults: defaults)
        store.save(pendingScan())
        let api = FakeScanAPI()
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.startOver()

        XCTAssertEqual(api.deletedScanIDs, ["scan-123"])
        XCTAssertNil(store.load())
        XCTAssertEqual(model.phase, .idle)
    }

    func testStartOverKeepsPendingWhenDeleteFailsWithNetwork() async throws {
        let store = PendingScanStore(defaults: defaults)
        let pending = pendingScan()
        store.save(pending)
        let api = FakeScanAPI()
        api.deleteError = APIError.network()
        let model = ScanViewModel(
            api: api,
            token: "bearer-token",
            scanMode: "queue",
            onUnauthorized: {},
            defaults: defaults
        )

        await model.startOver()

        XCTAssertEqual(store.load(), pending)
        guard case .failed(let message, let canRetry) = model.phase else {
            return XCTFail("Expected failed phase, got \(model.phase)")
        }
        XCTAssertTrue(canRetry)
        XCTAssertTrue(message.contains("discard"))
    }
}
