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
    let onHouseholdRenamed: (String) -> Void

    @State private var householdName = ""
    @State private var isSavingHouseholdName = false
    @State private var showDeleteConfirmation = false
    @State private var showClearConfirmation = false
    @State private var showDangerZone = false
    @State private var isDeleting = false
    @State private var isClearing = false
    @State private var errorMessage: String?
    @State private var statusMessage: String?

    @State private var inviteEmail = ""
    @State private var isGeneratingInvite = false
    @State private var inviteError: String?
    @State private var generatedInvite: InviteResponse?
    @State private var copiedInvite = false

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
                    if let statusMessage {
                        successBanner(statusMessage)
                    }
                    householdCard
                    if isOwner {
                        inviteCard
                    }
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
        .escenceStatusBarScheme(.light)
        .tint(Theme.forest)
        .onAppear {
            syncHouseholdName()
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
        .alert("Start fresh?", isPresented: $showClearConfirmation) {
            Button("Clear kitchen data", role: .destructive) {
                Task { await clearKitchen() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(
                "This permanently deletes all inventory, scans, videos, and shopping-list entries for this household. Your account, locations, and meal preferences stay. This cannot be undone."
            )
        }
    }

    private var isOwner: Bool {
        (context.role ?? "member") == "owner"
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
                    Text("Household name")
                        .font(.system(size: 11, weight: .heavy))
                        .tracking(0.9)
                        .textCase(.uppercase)
                        .foregroundStyle(Theme.muted)
                    if isOwner {
                        HStack(alignment: .center, spacing: 8) {
                            TextField("Our kitchen", text: $householdName)
                                .textInputAutocapitalization(.words)
                                .autocorrectionDisabled()
                                .font(.system(size: 14, weight: .semibold))
                                .foregroundStyle(Theme.ink)
                                .padding(.horizontal, 10)
                                .frame(height: 38)
                                .background(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .fill(.white)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .stroke(Theme.lineStrong, lineWidth: 1)
                                )
                                .disabled(isSavingHouseholdName)
                            Button(isSavingHouseholdName ? "Saving…" : "Save") {
                                Task { await saveHouseholdName() }
                            }
                            .buttonStyle(PillButtonStyle(kind: .ghost))
                            .disabled(isSavingHouseholdName)
                        }
                    } else {
                        Text(context.householdName)
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(Theme.ink)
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

    private var inviteCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Household")
            Text("Invite someone to this household")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 5)
            Text("Generate a single-use invite link for the Google or Apple account you want to add. Invites expire after 7 days.")
                .font(.system(size: 14))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)

            TextField("name@example.com", text: $inviteEmail)
                .keyboardType(.emailAddress)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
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
                .disabled(isGeneratingInvite)
                .padding(.top, 16)

            if let inviteError {
                Text(inviteError)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Theme.danger)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }

            Button {
                Task { await generateInvite() }
            } label: {
                HStack(spacing: 8) {
                    if isGeneratingInvite {
                        ProgressView()
                            .tint(.white)
                    }
                    Text(isGeneratingInvite ? "Generating…" : "Generate invite")
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 4)
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
            .disabled(isGeneratingInvite)
            .padding(.top, 12)

            if let invite = generatedInvite {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Invite link for \(invite.email)")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(Theme.inkSoft)
                    Text(invite.inviteUrl)
                        .font(.system(size: 12, weight: .medium, design: .monospaced))
                        .foregroundStyle(Theme.inkSoft)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        Button(copiedInvite ? "Copied" : "Copy link") {
                            UIPasteboard.general.string = invite.inviteUrl
                            copiedInvite = true
                        }
                        .buttonStyle(PillButtonStyle(kind: .ghost))

                        ShareLink(item: invite.inviteUrl) {
                            Label("Share", systemImage: "square.and.arrow.up")
                                .font(.system(size: 13, weight: .bold))
                                .foregroundStyle(Theme.forest)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 8)
                                .background(Capsule().fill(.white))
                                .overlay(Capsule().stroke(Theme.lineStrong, lineWidth: 1))
                        }
                        .buttonStyle(.plain)
                    }
                    Text("Expires in \(invite.expiresInDays) days.")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.muted)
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
                .padding(.top, 12)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func successBanner(_ message: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 15, weight: .semibold))
                .padding(.top, 1)
            Text(message)
                .font(.system(size: 14, weight: .medium))
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .foregroundStyle(Theme.ok)
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Theme.okSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.okBorder, lineWidth: 1)
        )
    }

    private var dangerZone: some View {
        DisclosureGroup(isExpanded: $showDangerZone) {
            VStack(alignment: .leading, spacing: 12) {
                if isOwner {
                    Text("Start fresh clears all inventory, scans, videos, and shopping-list entries. Your household, locations, and meal preferences stay.")
                        .font(.system(size: 13))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 10)

                    Button {
                        showClearConfirmation = true
                    } label: {
                        HStack(spacing: 8) {
                            if isClearing {
                                ProgressView()
                                    .tint(Theme.danger)
                            }
                            Text(isClearing ? "Clearing…" : "Start fresh")
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 4)
                    }
                    .buttonStyle(PillButtonStyle(kind: .ghost))
                    .disabled(isClearing || isDeleting)

                    Rectangle()
                        .fill(Theme.line)
                        .frame(height: 1)
                }

                Text("Deleting your account permanently removes your scans and videos. If you’re the only household member, the household and inventory are deleted too. This cannot be undone.")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, isOwner ? 0 : 10)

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
                .disabled(isDeleting || isClearing)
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

    private func syncHouseholdName() {
        householdName = context.householdName
    }

    private func saveHouseholdName() async {
        let name = householdName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else {
            errorMessage = "Enter a household name."
            return
        }
        guard !isSavingHouseholdName else { return }
        isSavingHouseholdName = true
        errorMessage = nil
        statusMessage = nil
        defer { isSavingHouseholdName = false }
        do {
            let updated = try await api.updateHouseholdName(
                token: token,
                householdID: context.householdId,
                name: name
            )
            householdName = updated.name
            onHouseholdRenamed(updated.name)
            statusMessage = "Household name saved."
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onAccountDeleted()
        } catch {
            errorMessage = error.localizedDescription
        }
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

    private func generateInvite() async {
        let email = inviteEmail.trimmingCharacters(in: .whitespacesAndNewlines)
        guard email.contains("@"), email.count >= 3 else {
            inviteError = "Enter the email address the person will use to sign in."
            return
        }
        guard !isGeneratingInvite else { return }
        isGeneratingInvite = true
        inviteError = nil
        generatedInvite = nil
        copiedInvite = false
        statusMessage = nil
        defer { isGeneratingInvite = false }
        do {
            let invite = try await api.createInvite(
                token: token,
                householdID: context.householdId,
                email: email
            )
            generatedInvite = invite
            inviteEmail = ""
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onAccountDeleted()
        } catch {
            inviteError = error.localizedDescription
        }
    }

    private func clearKitchen() async {
        guard !isClearing else { return }
        isClearing = true
        errorMessage = nil
        statusMessage = nil
        defer { isClearing = false }
        do {
            try await api.clearHouseholdData(
                token: token,
                householdID: context.householdId
            )
            generatedInvite = nil
            statusMessage = "Kitchen cleared. Your household, locations, and meal preferences are still here."
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onAccountDeleted()
        } catch {
            errorMessage = error.localizedDescription
        }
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
