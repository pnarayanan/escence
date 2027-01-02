import SwiftUI

struct RootView: View {
    @EnvironmentObject private var session: SessionStore
    let api: APIClient
    let config: AppConfig

    var body: some View {
        ZStack {
            switch session.phase {
            case .loading:
                LaunchView()
            case .signedOut:
                SignInView(config: config)
            case .signedIn(let context):
                MainTabView(
                    context: context,
                    api: api,
                    config: config,
                    token: session.token ?? "",
                    onSignOut: signOut,
                    onUnauthorized: sessionEnded,
                    onHouseholdRenamed: { session.updateHouseholdName($0) }
                )
                .id(context.userId)
            case .unavailable(let message):
                SessionUnavailableView(
                    message: message,
                    onRetry: { Task { await session.restore() } },
                    onSignOut: signOut
                )
            }
        }
        .task {
            await session.restore()
        }
    }

    private func signOut() {
        GoogleSignInService.shared.signOut()
        MorningReminder.shared.clearPending()
        Task {
            await session.signOut()
        }
    }

    private func sessionEnded() {
        GoogleSignInService.shared.signOut()
        MorningReminder.shared.clearPending()
        session.handleUnauthorized()
    }
}

private struct LaunchView: View {
    var body: some View {
        ZStack {
            AppBackground()
            VStack(spacing: 14) {
                Image("BrandMark")
                    .resizable()
                    .interpolation(.high)
                    .frame(width: 54, height: 54)
                    .clipShape(RoundedRectangle(cornerRadius: 13, style: .continuous))
                Text("escence")
                    .font(.system(size: 28, weight: .heavy))
                    .tracking(-0.6)
                    .foregroundStyle(Theme.forest)
                ProgressView()
                    .tint(Theme.accent)
                    .padding(.top, 4)
            }
        }
    }
}

private struct SessionUnavailableView: View {
    let message: String
    let onRetry: () -> Void
    let onSignOut: () -> Void

    var body: some View {
        ZStack {
            AppBackground()
            VStack(alignment: .leading, spacing: 14) {
                Eyebrow(text: "Connection")
                Text("Couldn’t load your kitchen")
                    .font(Theme.serifTitle)
                    .foregroundStyle(Theme.ink)
                Text(message)
                    .font(.system(size: 15))
                    .foregroundStyle(Theme.inkSoft)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Try again", action: onRetry)
                    .buttonStyle(PillButtonStyle(kind: .primary))
                Button("Sign out", action: onSignOut)
                    .buttonStyle(PillButtonStyle(kind: .ghost))
            }
            .padding(24)
            .frame(maxWidth: 420, alignment: .leading)
            .cardStyle()
            .padding(.horizontal, 20)
        }
    }
}
