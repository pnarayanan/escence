import GoogleSignIn
import SwiftUI
import UIKit

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        true
    }

    func application(
        _ app: UIApplication,
        open url: URL,
        options: [UIApplication.OpenURLOptionsKey: Any] = [:]
    ) -> Bool {
        GIDSignIn.sharedInstance.handle(url)
    }
}

@main
@MainActor
struct EscenceApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var session: SessionStore

    private let api: APIClient
    private let config: AppConfig

    init() {
        let config = AppConfig.load()
        let api = APIClient(baseURL: config.apiBaseURL)
        self.config = config
        self.api = api
        _session = StateObject(
            wrappedValue: SessionStore(
                api: api,
                tokenStore: KeychainTokenStore()
            )
        )
        GoogleSignInService.shared.configure(clientID: config.googleIOSClientID)
    }

    var body: some Scene {
        WindowGroup {
            RootView(api: api, config: config)
                .environmentObject(session)
                .tint(Theme.accent)
                .preferredColorScheme(.light)
        }
    }
}
