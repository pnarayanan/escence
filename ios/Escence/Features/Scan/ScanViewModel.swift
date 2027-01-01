import Foundation

@MainActor
final class ScanViewModel: ObservableObject {
    enum Phase: Equatable {
        case idle
        case creating
        case uploading(progress: Double)
        case processing(status: ScanStatus)
        case completed(ScanOutcome)
        case failed(message: String, canRetry: Bool)
    }

    private enum RetryAction {
        case resumePending
        case retryWithSelectedVideo
    }

    @Published private(set) var phase: Phase = .idle
    @Published private(set) var locations: [LocationOption] = []
    @Published var selectedLocation: String = "" {
        didSet {
            if !selectedLocation.isEmpty {
                defaults.set(selectedLocation, forKey: lastLocationKey)
            }
        }
    }
    @Published var note: String = ""
    @Published private(set) var selectedVideo: PreparedVideo?
    @Published private(set) var isPreparingVideo = false
    @Published private(set) var videoError: String?
    @Published private(set) var locationsError: String?
    @Published private(set) var isLoadingLocations = false
    @Published var showConsent = false
    @Published private(set) var consentAccepted: Bool

    private let api: any ScanAPI
    private let token: String
    private let scanMode: String
    private let onUnauthorized: @MainActor () -> Void
    private let defaults: UserDefaults
    private let pendingStore: PendingScanStore
    private let lastLocationKey = "escence.lastScanLocation"
    private var retryAction: RetryAction?
    private var didRestorePending = false

    init(
        api: any ScanAPI,
        token: String,
        scanMode: String,
        onUnauthorized: @escaping @MainActor () -> Void,
        defaults: UserDefaults = .standard,
        pendingStore: PendingScanStore? = nil
    ) {
        self.api = api
        self.token = token
        self.scanMode = scanMode
        self.onUnauthorized = onUnauthorized
        self.defaults = defaults
        self.pendingStore = pendingStore ?? PendingScanStore(defaults: defaults)
        self.consentAccepted = defaults.bool(forKey: ScanConsent.acceptedKey)
    }

    var isWorking: Bool {
        switch phase {
        case .creating, .uploading, .processing:
            return true
        case .idle, .completed, .failed:
            return false
        }
    }

    var canChooseVideo: Bool {
        !isWorking && !isPreparingVideo
    }

    // MARK: - Locations and video selection

    func loadLocations() async {
        guard !isLoadingLocations else { return }
        isLoadingLocations = true
        defer { isLoadingLocations = false }
        do {
            let fetched = try await api.locations(token: token)
            locations = fetched
            locationsError = nil
            if selectedLocation.isEmpty
                || !fetched.contains(where: { $0.name == selectedLocation }) {
                let stored = defaults.string(forKey: lastLocationKey)
                if let stored, fetched.contains(where: { $0.name == stored }) {
                    selectedLocation = stored
                } else {
                    selectedLocation = fetched.first?.name ?? ""
                }
            }
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            if locations.isEmpty {
                locationsError = ScanErrorCopy.message(for: error)
            }
        }
    }

    func prepareVideo(from sourceURL: URL) async {
        guard canChooseVideo else { return }
        isPreparingVideo = true
        videoError = nil
        defer { isPreparingVideo = false }
        do {
            let prepared = try await ScanVideoProcessor.prepare(sourceURL: sourceURL)
            if let previous = selectedVideo {
                try? FileManager.default.removeItem(at: previous.url)
            }
            selectedVideo = prepared
            if case .failed = phase {
                phase = .idle
                retryAction = nil
            } else if case .completed = phase {
                phase = .idle
                retryAction = nil
            }
        } catch is CancellationError {
            return
        } catch {
            videoError = error.localizedDescription
        }
    }

    func preparePickedVideo(data: Data) async {
        guard canChooseVideo else { return }
        videoError = nil
        let sourceURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("escence-picked-\(UUID().uuidString).mov")
        do {
            try data.write(to: sourceURL, options: .atomic)
        } catch {
            videoError = "That video couldn’t be read. Try choosing another clip."
            return
        }
        await prepareVideo(from: sourceURL)
        try? FileManager.default.removeItem(at: sourceURL)
    }

    func reportVideoError(_ message: String) {
        videoError = message
    }

    func clearSelectedVideo() {
        guard canChooseVideo else { return }
        cleanupSelectedVideoFile()
        videoError = nil
    }

    // MARK: - Consent and scan start

    func startOrRequestConsent() async {
        guard selectedVideo != nil, !selectedLocation.isEmpty, !isWorking else {
            if selectedLocation.isEmpty {
                locationsError = "Choose a storage location first."
            }
            return
        }
        if !consentAccepted {
            showConsent = true
            return
        }
        await beginScan()
    }

    func acceptConsentAndScan() async {
        consentAccepted = true
        defaults.set(true, forKey: ScanConsent.acceptedKey)
        showConsent = false
        await beginScan()
    }

    func declineConsent() {
        showConsent = false
    }

    // MARK: - Recovery and retry

    /// Restores a scan that was uploading or processing when the app closed.
    func restorePendingIfNeeded() async {
        guard !didRestorePending else { return }
        didRestorePending = true
        guard let pending = pendingStore.load() else { return }
        phase = .creating
        await handlePending(pending, allowNewScan: selectedVideo != nil)
    }

    func retry() async {
        guard case .failed(_, let canRetry) = phase, canRetry,
              let action = retryAction
        else {
            return
        }
        switch action {
        case .resumePending:
            guard let pending = pendingStore.load() else {
                if selectedVideo != nil {
                    await beginScan()
                } else {
                    phase = .idle
                }
                return
            }
            phase = .creating
            await handlePending(pending, allowNewScan: selectedVideo != nil)
        case .retryWithSelectedVideo:
            if let pending = pendingStore.load() {
                phase = .creating
                await handlePending(pending, allowNewScan: selectedVideo != nil)
            } else if selectedVideo != nil {
                await beginScan()
            } else {
                phase = .idle
            }
        }
    }

    func startOver() async {
        if let pending = pendingStore.load() {
            do {
                try await api.deleteScan(token: token, scanID: pending.scanID)
                pendingStore.clear()
            } catch is CancellationError {
                return
            } catch let error as APIError where error.isUnauthorized {
                onUnauthorized()
                return
            } catch let error as APIError where error.statusCode == 404 {
                pendingStore.clear()
            } catch let error as APIError where error.code == "scan_in_progress" {
                retryAction = .resumePending
                phase = .failed(
                    message: "That scan is still processing. Tap Retry to check it.",
                    canRetry: true
                )
                return
            } catch {
                retryAction = .resumePending
                phase = .failed(
                    message: "Couldn’t discard the last scan. Check your connection and tap Retry.",
                    canRetry: true
                )
                return
            }
        }
        retryAction = nil
        phase = .idle
    }

    func resetForAnotherScan() {
        cleanupSelectedVideoFile()
        note = ""
        retryAction = nil
        phase = .idle
    }

    // MARK: - Scan pipeline

    private func beginScan() async {
        guard let video = selectedVideo, !selectedLocation.isEmpty, !isWorking else { return }
        retryAction = nil
        phase = .creating

        do {
            if scanMode.lowercased() == "queue" {
                let response = try await api.createQueuedScan(
                    token: token,
                    location: selectedLocation,
                    videoName: video.fileName,
                    contentType: "video/mp4",
                    note: note
                )
                let now = Date()
                let pending = PendingScan(
                    scanID: response.scanId,
                    location: selectedLocation,
                    videoPath: video.url.path,
                    videoName: video.fileName,
                    uploadURL: response.uploadUrl,
                    uploadMethod: response.uploadMethod,
                    uploadHeaders: response.uploadHeaders,
                    expiresAt: now.addingTimeInterval(TimeInterval(response.expiresInSeconds)),
                    createdAt: now
                )
                pendingStore.save(pending)
                guard let uploadURL = URL(string: pending.uploadURL) else {
                    throw ScanFlowError.invalidUploadURL
                }
                await uploadAndComplete(pending, uploadURL: uploadURL)
            } else {
                let data = try await Task.detached(priority: .userInitiated) {
                    try Data(contentsOf: video.url)
                }.value
                let response = try await api.createSyncScan(
                    token: token,
                    location: selectedLocation,
                    videoData: data,
                    videoName: video.fileName,
                    contentType: "video/mp4",
                    note: note
                )
                pendingStore.clear()
                finish(ScanOutcome(sync: response))
            }
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            let message = ScanErrorCopy.message(for: error)
            if pendingStore.load() != nil {
                retryAction = selectedVideo == nil ? .resumePending : .retryWithSelectedVideo
                phase = .failed(message: message, canRetry: true)
            } else {
                retryAction = nil
                phase = .failed(message: message, canRetry: false)
            }
        }
    }

    private func handlePending(_ pending: PendingScan, allowNewScan: Bool) async {
        do {
            let detail = try await api.scanDetail(token: token, scanID: pending.scanID)
            switch detail.status {
            case .completed:
                finish(detail)
            case .failed:
                failScan("That scan failed. Please choose a video and try again.")
            case .queued, .processing:
                retryAction = nil
                phase = .processing(status: detail.status)
                await pollScan(scanID: pending.scanID)
            case .awaitingUpload:
                let fileExists = FileManager.default.fileExists(atPath: pending.videoPath)
                if fileExists, Date() < pending.expiresAt,
                   let uploadURL = URL(string: pending.uploadURL) {
                    await uploadAndComplete(pending, uploadURL: uploadURL)
                } else {
                    await discardPendingAndMaybeRestart(
                        pending,
                        allowNewScan: allowNewScan,
                        reason: "Your last upload didn’t finish. Choose the video again to scan."
                    )
                }
            }
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch let error as APIError where error.statusCode == 404 {
            pendingStore.clear()
            cleanupSelectedVideoFile()
            retryAction = nil
            phase = .idle
        } catch {
            retryAction = .resumePending
            phase = .failed(
                message: pendingConnectionMessage(for: error),
                canRetry: true
            )
        }
    }

    private func uploadAndComplete(_ pending: PendingScan, uploadURL: URL) async {
        guard FileManager.default.fileExists(atPath: pending.videoPath) else {
            retryAction = .resumePending
            phase = .failed(
                message: ScanFlowError.fileMissing.localizedDescription,
                canRetry: true
            )
            return
        }

        phase = .uploading(progress: 0)
        do {
            try await ScanUploader.upload(
                fileURL: URL(fileURLWithPath: pending.videoPath),
                to: uploadURL,
                method: pending.uploadMethod,
                headers: pending.uploadHeaders
            ) { [weak self] fraction in
                guard let self else { return }
                if case .uploading = self.phase {
                    self.phase = .uploading(progress: min(max(fraction, 0), 0.99))
                }
            }
        } catch is CancellationError {
            return
        } catch let error as ScanUploadError {
            if case .server(let status) = error, status == 400 || status == 403 {
                await discardPendingAndMaybeRestart(
                    pending,
                    allowNewScan: selectedVideo != nil,
                    reason: "The upload link expired. Choose the video again to scan."
                )
                return
            }
            retryAction = selectedVideo == nil ? .resumePending : .retryWithSelectedVideo
            phase = .failed(message: error.localizedDescription, canRetry: true)
            return
        } catch {
            retryAction = selectedVideo == nil ? .resumePending : .retryWithSelectedVideo
            phase = .failed(message: ScanErrorCopy.message(for: error), canRetry: true)
            return
        }

        phase = .uploading(progress: 1)
        do {
            let detail = try await api.completeScan(token: token, scanID: pending.scanID)
            if detail.status == .completed {
                finish(detail)
                return
            }
            if detail.status == .failed {
                failScan("That scan failed. Please choose a video and try again.")
                return
            }
            retryAction = nil
            phase = .processing(
                status: detail.status == .awaitingUpload ? .queued : detail.status
            )
            await pollScan(scanID: pending.scanID)
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            retryAction = selectedVideo == nil ? .resumePending : .retryWithSelectedVideo
            phase = .failed(message: ScanErrorCopy.message(for: error), canRetry: true)
        }
    }

    private func pollScan(scanID: String) async {
        for _ in 0..<150 {
            if Task.isCancelled { return }
            do {
                let detail = try await api.scanDetail(token: token, scanID: scanID)
                switch detail.status {
                case .completed:
                    finish(detail)
                    return
                case .failed:
                    failScan("That scan failed. Please choose a video and try again.")
                    return
                case .queued, .processing:
                    retryAction = nil
                    phase = .processing(status: detail.status)
                case .awaitingUpload:
                    retryAction = .resumePending
                    phase = .failed(
                        message: "The upload didn’t finish. Tap Retry to send the video again.",
                        canRetry: true
                    )
                    return
                }
            } catch is CancellationError {
                return
            } catch let error as APIError where error.isUnauthorized {
                onUnauthorized()
                return
            } catch let error as APIError where error.statusCode == 404 {
                pendingStore.clear()
                cleanupSelectedVideoFile()
                retryAction = nil
                phase = .failed(
                    message: "This scan is no longer available. Choose a video to try again.",
                    canRetry: false
                )
                return
            } catch {
                retryAction = .resumePending
                phase = .failed(
                    message: pendingConnectionMessage(for: error),
                    canRetry: true
                )
                return
            }
            try? await Task.sleep(nanoseconds: 2_000_000_000)
        }
        retryAction = .resumePending
        phase = .failed(
            message: "This scan is taking longer than expected. Tap Retry to check it again.",
            canRetry: true
        )
    }

    private func discardPendingAndMaybeRestart(
        _ pending: PendingScan,
        allowNewScan: Bool,
        reason: String
    ) async {
        do {
            try await api.deleteScan(token: token, scanID: pending.scanID)
            pendingStore.clear()
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
            return
        } catch let error as APIError where error.statusCode == 404 {
            pendingStore.clear()
        } catch let error as APIError where error.code == "scan_in_progress" {
            retryAction = .resumePending
            phase = .failed(
                message: "That scan is still processing. Tap Retry to check it.",
                canRetry: true
            )
            return
        } catch {
            retryAction = .resumePending
            phase = .failed(
                message: "Couldn’t discard the last upload. Check your connection and tap Retry.",
                canRetry: true
            )
            return
        }

        if allowNewScan, selectedVideo != nil {
            await beginScan()
        } else {
            failScan(reason)
        }
    }

    private func finish(_ detail: ScanDetail) {
        finish(ScanOutcome(detail: detail))
    }

    private func finish(_ outcome: ScanOutcome) {
        pendingStore.clear()
        cleanupSelectedVideoFile()
        retryAction = nil
        phase = .completed(outcome)
    }

    private func failScan(_ message: String) {
        pendingStore.clear()
        cleanupSelectedVideoFile()
        retryAction = nil
        phase = .failed(message: message, canRetry: false)
    }

    private func pendingConnectionMessage(for error: Error) -> String {
        if let apiError = error as? APIError, apiError.code == "network" {
            return "Connection lost while checking your scan. Check your connection and tap Retry."
        }
        return ScanErrorCopy.message(for: error)
    }

    private func cleanupSelectedVideoFile() {
        if let video = selectedVideo {
            try? FileManager.default.removeItem(at: video.url)
        }
        selectedVideo = nil
    }
}
