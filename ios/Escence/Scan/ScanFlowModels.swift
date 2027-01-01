import Foundation

struct ScanOutcome: Equatable, Sendable {
    let scanID: String
    let location: String?
    let observations: [ScanObservation]
    let warnings: [String]
    let updatedItemCount: Int?

    init(detail: ScanDetail) {
        scanID = detail.scanId
        location = detail.location
        observations = detail.observations
        warnings = detail.warnings
        updatedItemCount = nil
    }

    init(sync: SyncScanResponse) {
        scanID = sync.scanId
        location = sync.location
        observations = sync.observations
        warnings = sync.warnings
        updatedItemCount = sync.items.count
    }
}

enum ScanFlowError: Error, LocalizedError, Equatable {
    case fileMissing
    case invalidUploadURL

    var errorDescription: String? {
        switch self {
        case .fileMissing:
            return "The video file is no longer available. Choose it again to scan."
        case .invalidUploadURL:
            return "Couldn’t start the upload. Please try again."
        }
    }
}

enum ScanConsent {
    static let providerName = "Google Gemini"
    static let acceptedKey = "escence.scanConsent.v1"
}

enum ScanErrorCopy {
    static func message(for error: Error) -> String {
        if let uploadError = error as? ScanUploadError {
            return uploadError.localizedDescription
        }
        if let flowError = error as? ScanFlowError {
            return flowError.localizedDescription
        }
        if let apiError = error as? APIError {
            switch apiError.code {
            case "daily_scan_limit_reached":
                return "You’ve reached today’s scan limit. Try again tomorrow."
            case "scan_budget_exhausted":
                return "Scanning is paused for today. Try again tomorrow."
            case "scanning_disabled":
                return "Scanning is temporarily unavailable. Please try again later."
            case "scan_in_progress":
                return "A scan is already in progress. Wait for it to finish, then try again."
            case "unsupported_video_type":
                return "That video type isn’t supported. Record or choose another video."
            case "invalid_location":
                return "Choose a storage location first."
            case "upload_not_found":
                return "The upload didn’t finish. Tap Retry to send the video again."
            case "invalid_upload":
                return "That video couldn’t be accepted. Try recording a shorter clip."
            case "storage_unavailable":
                return "Scan storage is temporarily unavailable. Please try again."
            case "scan_failed":
                return "That scan failed. Please try again."
            default:
                return apiError.message
            }
        }
        return error.localizedDescription
    }
}
