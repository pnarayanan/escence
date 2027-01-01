import AVFoundation
import Foundation

struct PreparedVideo: Equatable, Sendable {
    let url: URL
    let fileName: String
    let duration: TimeInterval
    let fileSize: Int64

    var durationLabel: String {
        let total = max(0, Int(duration.rounded()))
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    var fileSizeLabel: String {
        ByteCountFormatter.string(fromByteCount: fileSize, countStyle: .file)
    }
}

enum VideoPreparationError: Error, LocalizedError, Equatable {
    case unreadable
    case exportFailed(String)
    case tooLarge(Int64)

    var errorDescription: String? {
        switch self {
        case .unreadable:
            return "That video couldn’t be read. Try choosing another clip."
        case .exportFailed(let reason):
            return reason.isEmpty
                ? "That video couldn’t be prepared. Try choosing another clip."
                : "That video couldn’t be prepared: \(reason)"
        case .tooLarge:
            return "That video is still too large after compression. Try a shorter clip."
        }
    }
}

enum ScanVideoProcessor {
    static let maxDuration: TimeInterval = 60
    static let maxFileSize: Int64 = 75 * 1024 * 1024

    /// Trims to 60 seconds and exports a 720p MP4 that fits the API upload limit.
    static func prepare(sourceURL: URL) async throws -> PreparedVideo {
        let asset = AVURLAsset(url: sourceURL)
        let duration: CMTime
        do {
            duration = try await asset.load(.duration)
        } catch {
            throw VideoPreparationError.unreadable
        }
        let seconds = duration.seconds
        guard seconds.isFinite, seconds > 0 else {
            throw VideoPreparationError.unreadable
        }
        let exportSeconds = min(seconds, maxDuration)

        let outputURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("escence-scan-\(UUID().uuidString).mp4")
        guard let exporter = AVAssetExportSession(
            asset: asset,
            presetName: AVAssetExportPreset1280x720
        ) else {
            throw VideoPreparationError.exportFailed("")
        }
        exporter.timeRange = CMTimeRange(
            start: .zero,
            duration: CMTime(seconds: exportSeconds, preferredTimescale: 600)
        )
        exporter.shouldOptimizeForNetworkUse = true

        do {
            if #available(iOS 18.0, *) {
                try await exporter.export(to: outputURL, as: .mp4)
            } else {
                exporter.outputURL = outputURL
                exporter.outputFileType = .mp4
                await withCheckedContinuation { continuation in
                    exporter.exportAsynchronously {
                        continuation.resume()
                    }
                }
                switch exporter.status {
                case .completed:
                    break
                case .cancelled:
                    throw CancellationError()
                default:
                    throw VideoPreparationError.exportFailed(
                        exporter.error?.localizedDescription ?? ""
                    )
                }
            }
        } catch let error as VideoPreparationError {
            try? FileManager.default.removeItem(at: outputURL)
            throw error
        } catch is CancellationError {
            try? FileManager.default.removeItem(at: outputURL)
            throw CancellationError()
        } catch {
            try? FileManager.default.removeItem(at: outputURL)
            throw VideoPreparationError.exportFailed(error.localizedDescription)
        }

        let size: Int64
        do {
            let values = try outputURL.resourceValues(forKeys: [.fileSizeKey])
            size = Int64(values.fileSize ?? 0)
        } catch {
            try? FileManager.default.removeItem(at: outputURL)
            throw VideoPreparationError.unreadable
        }
        guard size <= maxFileSize else {
            try? FileManager.default.removeItem(at: outputURL)
            throw VideoPreparationError.tooLarge(size)
        }

        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let fileName = "scan-\(formatter.string(from: Date())).mp4"
        return PreparedVideo(
            url: outputURL,
            fileName: fileName,
            duration: exportSeconds,
            fileSize: size
        )
    }
}
