import SwiftUI

struct MainTabView: View {
    private enum Tab: Hashable {
        case today
        case cook
        case shopping
        case scan
        case kitchen
    }

    let context: CurrentContext
    let api: APIClient
    let config: AppConfig
    let token: String
    let onSignOut: () -> Void
    let onUnauthorized: @MainActor () -> Void
    let onHouseholdRenamed: (String) -> Void

    @State private var selection: Tab = .today
    @State private var showAccount = false

    var body: some View {
        NavigationStack {
            ZStack {
                AppBackground()
                VStack(spacing: 0) {
                    BrandHeader(
                        context: context,
                        onAccount: { showAccount = true }
                    )
                    TabView(selection: $selection) {
                        TodayView(
                            api: api,
                            token: token,
                            onUnauthorized: onUnauthorized,
                            onStartScan: { selection = .scan }
                        )
                        .tag(Tab.today)
                        .tabItem {
                            Label("Today", systemImage: "checklist")
                        }

                        CookView(
                            api: api,
                            token: token,
                            onUnauthorized: onUnauthorized
                        )
                        .tag(Tab.cook)
                        .tabItem {
                            Label("Cook", systemImage: "fork.knife")
                        }

                        ShoppingView(
                            api: api,
                            token: token,
                            onUnauthorized: onUnauthorized
                        )
                        .tag(Tab.shopping)
                        .tabItem {
                            Label("Shopping", systemImage: "cart")
                        }

                        ScanView(
                            api: api,
                            token: token,
                            scanMode: context.scanMode,
                            privacyURL: config.privacyURL,
                            onUnauthorized: onUnauthorized
                        )
                        .tag(Tab.scan)
                        .tabItem {
                            Label("Scan", systemImage: "camera.viewfinder")
                        }

                        KitchenView(
                            api: api,
                            token: token,
                            onStartScan: { selection = .scan },
                            onUnauthorized: onUnauthorized
                        )
                        .tag(Tab.kitchen)
                        .tabItem {
                            Label("Kitchen", systemImage: "shippingbox")
                        }
                    }
                    .tint(Theme.accent)
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(isPresented: $showAccount) {
                AccountView(
                    api: api,
                    token: token,
                    context: context,
                    privacyURL: config.privacyURL,
                    termsURL: config.termsURL,
                    onSignOut: onSignOut,
                    onAccountDeleted: onUnauthorized,
                    onHouseholdRenamed: onHouseholdRenamed
                )
            }
            .escenceStatusBarScheme(.dark)
        }
    }
}
