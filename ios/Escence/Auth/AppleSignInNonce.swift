import CryptoKit
import Foundation
import Security

enum AppleSignInNonce {
    /// 32 random bytes, base64url-encoded (no padding), as the raw app nonce.
    static func random() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        let data = status == errSecSuccess
            ? Data(bytes)
            : Data(UUID().uuidString.replacingOccurrences(of: "-", with: "").utf8)
        return data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// The lowercase SHA-256 hex digest Apple expects in the request nonce.
    static func sha256Hex(_ value: String) -> String {
        SHA256.hash(data: Data(value.utf8))
            .map { String(format: "%02x", $0) }
            .joined()
    }
}
