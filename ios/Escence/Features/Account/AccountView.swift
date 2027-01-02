import SwiftUI
import UIKit

struct AccountView: View {
    let api: APIClient
    let token: String
    let context: CurrentContext
    let privacyURL: URL
    let termsURL: URL
    let onSignOut: () -> Void
    let onAccountDeleted: @MainActor () -> Void

    @State private var copiedHouseholdID = false
    @State private var showDeleteConfirmation = false
    @State private var showDangerZone = false
    @State private var isDeleting = false
    @State private var errorMessage: String?

    @State private var reminderEnabled = false
    @State private var reminderTime = Date()
    @State private var reminderMessage: String?

    var body: some View {
        ZStack {
            AppBackground()
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let errorMessage {
                        ErrorBanner(message: errorMessage, onDismiss: { self.errorMessage = nil })
                    }
                    householdCard
                    reminderCard
                    dangerZone
                    footerLinks
                }
                .padding(.horizontal, 18)
                .padding(.top, 20)
                .padding(.bottom, 36)
                .frame(maxWidth: 720)
                .frame(maxWidth: .infinity)
            }
        }
        .navigationTitle("Account")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .tabBar)
        .toolbarBackground(Theme.paper, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .tint(Theme.forest)
        .onAppear {
            syncReminderState()
        }
        .alert("Delete your account?", isPresented: $showDeleteConfirmation) {
            Button("Delete account", role: .destructive) {
                Task { await deleteAccount() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(
                "This permanently deletes your account, scans, and videos. If you’re the only household member, the household and inventory are deleted too. This cannot be undone."
            )
        }
    }

    private var householdCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Profile")
            Text("Your household")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
                .padding(.top, 5)

            VStack(spacing: 10) {
                infoRow(label: "Role", value: (context.role ?? "member").capitalized)
                infoRow(label: "Timezone", value: context.timezone)

                VStack(alignment: .leading, spacing: 6) {
                    Text("Household ID")
                        .font(.system(size: 11, weight: .heavy))
                        .tracking(0.9)
                        .textCase(.uppercase)
                        .foregroundStyle(Theme.muted)
                    HStack(alignment: .center, spacing: 8) {
                        Text(context.householdId)
                            .font(.system(size: 12, weight: .medium, design: .monospaced))
                            .foregroundStyle(Theme.inkSoft)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 6)
                        Button(copiedHouseholdID ? "Copied" : "Copy") {
                            UIPasteboard.general.string = context.householdId
                            copiedHouseholdID = true
                        }
                        .buttonStyle(PillButtonStyle(kind: .ghost))
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Theme.cardSoft)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(Theme.line, lineWidth: 1)
                )
            }
            .padding(.top, 16)

            Button {
                onSignOut()
            } label: {
                Label("Sign out", systemImage: "rectangle.portrait.and.arrow.right")
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
            }
            .buttonStyle(PillButtonStyle(kind: .ghost))
            .padding(.top, 18)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var dangerZone: some View {
        DisclosureGroup(isExpanded: $showDangerZone) {
            VStack(alignment: .leading, spacing: 12) {
                Text("Deleting your account permanently removes your scans and videos. If you’re the only household member, the household and inventory are deleted too. This cannot be undone.")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 10)

                Button {
                    showDeleteConfirmation = true
                } label: {
                    HStack(spacing: 8) {
                        if isDeleting {
                            ProgressView()
                                .tint(Theme.danger)
                        }
                        Text(isDeleting ? "Deleting…" : "Delete account")
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
                }
                .buttonStyle(PillButtonStyle(kind: .danger))
                .disabled(isDeleting)
            }
        } label: {
            Text("Danger zone")
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(Theme.muted)
        }
        .tint(Theme.muted)
        .padding(.horizontal, 16)
        .padding(.vertical, 13)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft.opacity(0.7))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }

    private func infoRow(label: String, value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(label)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(Theme.inkSoft)
            Spacer()
            Text(value)
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.ink)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }

    private var reminderCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Reminder")
            Text("Morning reminder")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
                .padding(.top, 5)
            Text("A local notification when something needs attention. No reminder is sent when nothing is urgent.")
                .font(.system(size: 14))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)

            Toggle(isOn: reminderBinding) {
                Text("Daily reminder")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Theme.ink)
            }
            .tint(Theme.accent)
            .padding(.top, 16)

            if reminderEnabled {
                HStack {
                    Text("Morning time")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Theme.inkSoft)
                    Spacer()
                    DatePicker(
                        "Morning time",
                        selection: $reminderTime,
                        displayedComponents: .hourAndMinute
                    )
                    .labelsHidden()
                    .onChange(of: reminderTime) { _, newValue in
                        let components = Calendar.current.dateComponents(
                            [.hour, .minute],
                            from: newValue
                        )
                        MorningReminder.shared.setTime(
                            hour: components.hour ?? 8,
                            minute: components.minute ?? 0
                        )
                    }
                }
                .padding(.top, 12)
            }

            if let reminderMessage {
                Text(reminderMessage)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Theme.danger)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 10)
            }

            Link("Privacy Policy", destination: privacyURL)
                .font(.system(size: 13, weight: .semibold))
                .tint(Theme.accentDark)
                .padding(.top, 14)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var reminderBinding: Binding<Bool> {
        Binding(
            get: { reminderEnabled },
            set: { newValue in
                reminderEnabled = newValue
                reminderMessage = nil
                Task {
                    let success = await MorningReminder.shared.setEnabled(newValue)
                    if !success {
                        reminderEnabled = false
                        reminderMessage = "Notifications are off for Escence. Enable them in iPhone Settings to use the reminder."
                    }
                }
            }
        )
    }

    private func syncReminderState() {
        let reminder = MorningReminder.shared
        reminderEnabled = reminder.isEnabled
        var components = Calendar.current.dateComponents([.year, .month, .day], from: Date())
        components.hour = reminder.hour
        components.minute = reminder.minute
        reminderTime = Calendar.current.date(from: components) ?? Date()
    }

    private var footerLinks: some View {
        HStack(spacing: 9) {
            Link("Terms", destination: termsURL)
            Text("·")
            Link("Privacy", destination: privacyURL)
            Text("·")
            Link("contact@escence.app", destination: URL(string: "mailto:contact@escence.app")!)
        }
        .font(.system(size: 12, weight: .medium))
        .foregroundStyle(Theme.muted)
        .tint(Theme.accentDark)
        .frame(maxWidth: .infinity)
    }

    private func deleteAccount() async {
        guard !isDeleting else { return }
        isDeleting = true
        errorMessage = nil
        defer { isDeleting = false }
        do {
            try await api.deleteAccount(token: token)
            GoogleSignInService.shared.signOut()
            onAccountDeleted()
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onAccountDeleted()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
