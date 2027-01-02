import SwiftUI

extension View {
    /// Applies the modern per-screen status bar color scheme on iOS 27+.
    /// Older SDKs keep the default status bar behavior.
    @ViewBuilder
    func escenceStatusBarScheme(_ scheme: ColorScheme) -> some View {
        if #available(iOS 27.0, *) {
            toolbarColorScheme(scheme, for: .statusBar)
        } else {
            self
        }
    }
}
