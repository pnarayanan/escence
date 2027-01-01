import Foundation

enum ScanUploadError: Error, LocalizedError, Equatable {
    case network
    case server(Int)
    case invalidResponse

    var errorDescription: String? {
        switch self {
        case .network:
            return "Connection lost while uploading. Check your connection and tap Retry."
        case .server(let status) where status == 403 || status == 400:
            return "The upload link expired. Tap Retry to send the video again."
        case .server(let status):
            return "Upload failed (\(status)). Please try again."
        case .invalidResponse:
            return "The upload didn’t finish. Please try again."
        }
    }
}

private final class UploadProgressDelegate: NSObject, URLSessionTaskDelegate {
    private let onProgress: @MainActor (Double) -> Void

    init(onProgress: @escaping @MainActor (Double) -> Void) {
        self.onProgress = onProgress
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0 else { return }
        let fraction = min(max(Double(totalBytesSent) / Double(totalBytesExpectedToSend), 0), 1)
        let callback = onProgress
        Task { @MainActor in
            callback(fraction)
        }
    }
}

enum ScanUploader {
    /// Uploads a prepared video straight to the signed R2 URL (never through the API).
    static func upload(
        fileURL: URL,
        to uploadURL: URL,
        method: String,
        headers: [String: String],
        onProgress: @escaping @MainActor (Double) -> Void
    ) async throws {
        var request = URLRequest(url: uploadURL)
        request.httpMethod = method
        request.timeoutInterval = 120
        for (name, value) in headers {
            request.setValue(value, forHTTPHeaderField: name)
        }

        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 120
        configuration.timeoutIntervalForResource = 300
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }

        let delegate = UploadProgressDelegate(onProgress: onProgress)
        let response: URLResponse
        do {
            (_, response) = try await session.upload(
                for: request,
                fromFile: fileURL,
                delegate: delegate
            )
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as URLError where error.code == .cancelled {
            throw CancellationError()
        } catch {
            throw ScanUploadError.network
        }

        guard let http = response as? HTTPURLResponse else {
            throw ScanUploadError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            throw ScanUploadError.server(http.statusCode)
        }
    }
}
