import SwiftUI
import UIKit

struct SignInView: View {
    private enum SigningProvider {
        case google
        case apple
    }

    @EnvironmentObject private var session: SessionStore
    let config: AppConfig

    @State private var inviteInput = ""
    @State private var termsAccepted = false
    @State private var showInvite = false
    @State private var signingProvider: SigningProvider?
    @State private var errorMessage: String?

    private var isSigningIn: Bool {
        signingProvider != nil
    }

    var body: some View {
        ZStack {
            AppBackground()
            VStack(spacing: 0) {
                BrandHeader(context: nil)
                ScrollView {
                    VStack(spacing: 18) {
                        signInCard
                        footerLinks
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 22)
                    .padding(.bottom, 32)
                    .frame(maxWidth: 560)
                    .frame(maxWidth: .infinity)
                }
                .scrollDismissesKeyboard(.interactively)
            }
        }
        .escenceStatusBarScheme(.dark)
    }

    private var signInCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Private beta")
            Text("Know what’s in your kitchen—and what to use first.")
                .font(.system(size: 34, weight: .semibold, design: .serif))
                .tracking(-0.8)
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
            Text("Escence keeps track of what you have so you can use things in time, waste less, and plan what to get.")
                .font(.system(size: 16))
                .foregroundStyle(Theme.inkSoft)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)

            if let errorMessage {
                ErrorBanner(message: errorMessage)
                    .padding(.top, 16)
            }

            googleButton
                .padding(.top, 20)

            appleButton
                .padding(.top, 10)

            Text("Escence is invite-only. Use the Google or Apple account that received your invite.")
                .font(.system(size: 12.5))
                .foregroundStyle(Theme.muted)
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)

            inviteToggle
                .padding(.top, 14)

            if showInvite {
                inviteSection
                    .padding(.top, 14)
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var googleButton: some View {
        Button(action: startGoogleSignIn) {
            HStack(spacing: 12) {
                if signingProvider == .google {
                    ProgressView()
                        .tint(Color(hex: 0x3C4043))
                        .frame(width: 20, height: 20)
                } else {
                    Image("GoogleG")
                        .resizable()
                        .interpolation(.high)
                        .frame(width: 20, height: 20)
                }
                Text(signingProvider == .google ? "Signing in…" : "Continue with Google")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(Color(hex: 0x3C4043))
            }
            .frame(maxWidth: .infinity)
            .frame(height: 50)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(Color.white)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .stroke(Color(hex: 0xDADCE0), lineWidth: 1)
            )
            .shadow(color: .black.opacity(0.06), radius: 1, x: 0, y: 1)
        }
        .buttonStyle(.plain)
        .disabled(isSigningIn)
        .opacity(isSigningIn ? 0.72 : 1)
        .accessibilityLabel("Continue with Google")
    }

    private var appleButton: some View {
        Button(action: startAppleSignIn) {
            HStack(spacing: 12) {
                if signingProvider == .apple {
                    ProgressView()
                        .tint(.white)
                        .frame(width: 20, height: 20)
                } else {
                    Image(systemName: "apple.logo")
                        .font(.system(size: 19, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 20, height: 20)
                }
                Text(signingProvider == .apple ? "Signing in…" : "Continue with Apple")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(.white)
            }
            .frame(maxWidth: .infinity)
            .frame(height: 50)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(Color.black)
            )
        }
        .buttonStyle(.plain)
        .disabled(isSigningIn)
        .opacity(isSigningIn ? 0.72 : 1)
        .accessibilityLabel("Continue with Apple")
    }

    private var inviteToggle: some View {
        Button {
            withAnimation(.easeInOut(duration: 0.2)) {
                showInvite.toggle()
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "key.fill")
                    .font(.system(size: 11, weight: .semibold))
                Text(showInvite ? "Hide invite link" : "Have an invite link?")
                    .font(.system(size: 13, weight: .bold))
                Image(systemName: showInvite ? "chevron.up" : "chevron.down")
                    .font(.system(size: 10, weight: .bold))
            }
            .foregroundStyle(Theme.accentDark)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(isSigningIn)
        .accessibilityLabel(showInvite ? "Hide invite link" : "Have an invite link?")
    }

    private var inviteSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Rectangle()
                .fill(Theme.line)
                .frame(height: 1)

            VStack(alignment: .leading, spacing: 6) {
                Text("Invite link")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(Theme.inkSoft)
                TextField("Paste your invite link", text: $inviteInput)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(Theme.ink)
                    .padding(.horizontal, 12)
                    .frame(height: 46)
                    .background(
                        RoundedRectangle(cornerRadius: 11, style: .continuous)
                            .fill(.white)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 11, style: .continuous)
                            .stroke(Theme.lineStrong, lineWidth: 1)
                    )
                    .disabled(isSigningIn)
                    .accessibilityLabel("Invite link")
                Text("Use the full link from your email, or just the invite code.")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack(alignment: .top, spacing: 10) {
                Button {
                    termsAccepted.toggle()
                } label: {
                    Image(systemName: termsAccepted ? "checkmark.square.fill" : "square")
                        .font(.system(size: 20, weight: .medium))
                        .foregroundStyle(termsAccepted ? Theme.accent : Theme.muted)
                }
                .buttonStyle(.plain)
                .disabled(isSigningIn)
                .accessibilityLabel("Agree to Terms and Privacy Policy")
                .accessibilityValue(termsAccepted ? "Checked" : "Unchecked")

                Text(termsText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var termsText: AttributedString {
        var text = plainTermsSegment("I agree to the ")
        text += termsLink("Terms", destination: config.termsURL)
        text += plainTermsSegment(" and ")
        text += termsLink("Privacy Policy", destination: config.privacyURL)
        text += plainTermsSegment(".")
        return text
    }

    private func plainTermsSegment(_ value: String) -> AttributedString {
        var segment = AttributedString(value)
        segment.font = .system(size: 13, weight: .medium)
        segment.foregroundColor = Theme.inkSoft
        return segment
    }

    private func termsLink(
        _ label: String,
        destination: URL
    ) -> AttributedString {
        var link = AttributedString(label)
        link.link = destination
        link.font = .system(size: 13, weight: .semibold)
        link.foregroundColor = Theme.accentDark
        link.underlineStyle = .single
        return link
    }

    private var footerLinks: some View {
        VStack(spacing: 7) {
            HStack(spacing: 9) {
                Link("About Escence", destination: URL(string: "https://escence.app")!)
                Text("·")
                Link("Terms", destination: config.termsURL)
                Text("·")
                Link("Privacy", destination: config.privacyURL)
            }
            Link("contact@escence.app", destination: URL(string: "mailto:contact@escence.app")!)
        }
        .font(.system(size: 12, weight: .medium))
        .foregroundStyle(Theme.muted)
        .tint(Theme.accentDark)
        .frame(maxWidth: .infinity)
    }

    private func startGoogleSignIn() {
        guard !isSigningIn else { return }
        errorMessage = nil
        let invite = validatedInviteForSignIn()
        guard invite.valid else { return }

        guard let presenter = topViewController() else {
            errorMessage = "Couldn’t open Google Sign-In. Please try again."
            return
        }

        signingProvider = .google
        Task { @MainActor in
            defer { signingProvider = nil }
            do {
                let google = try await GoogleSignInService.shared.signIn(presenting: presenter)
                try await session.signInWithGoogle(
                    idToken: google.idToken,
                    nonce: google.nonce,
                    inviteToken: invite.token,
                    termsAccepted: termsAccepted && invite.token != nil
                )
            } catch let error as GoogleSignInError {
                handle(googleError: error)
            } catch let error as APIError {
                GoogleSignInService.shared.signOut()
                handle(apiError: error)
            } catch is CancellationError {
                return
            } catch {
                GoogleSignInService.shared.signOut()
                errorMessage = error.localizedDescription
            }
        }
    }

    private func startAppleSignIn() {
        guard !isSigningIn else { return }
        errorMessage = nil
        let invite = validatedInviteForSignIn()
        guard invite.valid else { return }

        guard let presenter = topViewController() else {
            errorMessage = "Couldn’t open Apple Sign-In. Please try again."
            return
        }

        signingProvider = .apple
        Task { @MainActor in
            defer { signingProvider = nil }
            do {
                let apple = try await AppleSignInService.shared.signIn(presenting: presenter)
                try await session.signInWithApple(
                    identityToken: apple.identityToken,
                    nonce: apple.rawNonce,
                    name: apple.name,
                    inviteToken: invite.token,
                    termsAccepted: termsAccepted && invite.token != nil
                )
            } catch let error as AppleSignInError {
                switch error {
                case .canceled:
                    return
                case .missingIdentityToken, .failed:
                    errorMessage = error.localizedDescription
                }
            } catch let error as APIError {
                handle(apiError: error)
            } catch is CancellationError {
                return
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    private func validatedInviteForSignIn() -> (valid: Bool, token: String?) {
        let inviteToken = InviteTokenParser.extract(from: inviteInput)
        if showInvite, !inviteInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            guard inviteToken != nil else {
                errorMessage = "That invite link doesn’t look right. Paste the full link from your email."
                return (false, nil)
            }
            guard termsAccepted else {
                errorMessage = "Please agree to the Terms and Privacy Policy to continue."
                return (false, nil)
            }
        }
        return (true, inviteToken)
    }

    private func handle(googleError error: GoogleSignInError) {
        switch error {
        case .canceled:
            return
        case .notConfigured, .missingIDToken, .failed:
            errorMessage = error.localizedDescription
        }
    }

    private func handle(apiError error: APIError) {
        switch error.code {
        case "invite_required":
            withAnimation(.easeInOut(duration: 0.2)) {
                showInvite = true
            }
            errorMessage = "Escence is invite-only. Paste the invite link from your email and agree to the Terms to continue."
        case "invalid_invite":
            withAnimation(.easeInOut(duration: 0.2)) {
                showInvite = true
            }
            errorMessage = "That invite isn’t valid, has expired, or doesn’t match this sign-in account."
        case "terms_required":
            withAnimation(.easeInOut(duration: 0.2)) {
                showInvite = true
            }
            errorMessage = "Please agree to the Terms and Privacy Policy to continue."
        case "invalid_google_token":
            errorMessage = "Google sign-in couldn’t be verified. Please try again."
        case "invalid_apple_token":
            errorMessage = "Apple sign-in couldn’t be verified. Please try again."
        case "email_unverified":
            errorMessage = "Use an account with a verified email address."
        default:
            errorMessage = error.message
        }
    }

    @MainActor
    private func topViewController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let windows = scenes.flatMap { $0.windows }
        guard let window = windows.first(where: { $0.isKeyWindow }) ?? windows.first else {
            return nil
        }
        var controller = window.rootViewController
        while let presented = controller?.presentedViewController {
            controller = presented
        }
        return controller
    }
}
