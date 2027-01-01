import SwiftUI

struct MainTabView: View {
    private enum Tab: Hashable {
        case today
        case shopping
        case scan
        case kitchen
        case account
    }

    let context: CurrentContext
    let api: APIClient
    let config: AppConfig
    let token: String
    let onSignOut: () -> Void
    let onUnauthorized: @MainActor () -> Void

    @State private var selection: Tab = .today

    var body: some View {
        ZStack {
            AppBackground()
            VStack(spacing: 0) {
                BrandHeader(context: context, onSignOut: onSignOut)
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

                    AccountView(
                        api: api,
                        token: token,
                        context: context,
                        privacyURL: config.privacyURL,
                        termsURL: config.termsURL,
                        onSignOut: onSignOut,
                        onAccountDeleted: onUnauthorized
                    )
                    .tag(Tab.account)
                    .tabItem {
                        Label("Account", systemImage: "person.crop.circle")
                    }
                }
                .tint(Theme.accent)
            }
        }
    }
}
