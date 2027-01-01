import SwiftUI

struct ShoppingView: View {
    @StateObject private var model: ShoppingViewModel

    init(
        api: APIClient,
        token: String,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        _model = StateObject(
            wrappedValue: ShoppingViewModel(
                api: api,
                token: token,
                onUnauthorized: onUnauthorized
            )
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let errorMessage = model.errorMessage {
                    ErrorBanner(message: errorMessage, onDismiss: model.clearError)
                }
                shoppingCard
            }
            .padding(.horizontal, 18)
            .padding(.top, 20)
            .padding(.bottom, 36)
            .frame(maxWidth: 720)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .onAppear {
            Task { await model.load() }
        }
    }

    private var shoppingCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 5) {
                    Eyebrow(text: "Shopping list")
                    Text("What to buy next")
                        .font(Theme.serifTitle)
                        .foregroundStyle(Theme.ink)
                }
                Spacer(minLength: 8)
                if !model.items.isEmpty {
                    ShareLink(item: model.shareText) {
                        Label("Share", systemImage: "square.and.arrow.up")
                    }
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(Theme.forest)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(
                        Capsule(style: .continuous)
                            .fill(.white)
                    )
                    .overlay(
                        Capsule(style: .continuous)
                            .stroke(Theme.lineStrong, lineWidth: 1)
                    )
                    .padding(.top, 2)
                }
            }

            if !model.hasLoaded && model.isLoading {
                HStack(spacing: 10) {
                    ProgressView()
                        .tint(Theme.accent)
                    Text("Loading your list…")
                        .font(.system(size: 14))
                        .foregroundStyle(Theme.muted)
                }
                .padding(.top, 18)
            } else if model.items.isEmpty {
                Text("Nothing on the list yet. Add something below or finish an item.")
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 18)
            } else {
                VStack(spacing: 8) {
                    ForEach(model.items) { item in
                        shoppingRow(item)
                    }
                }
                .padding(.top, 16)
            }

            addForm
                .padding(.top, 18)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func shoppingRow(_ item: ShoppingListItem) -> some View {
        let busy = model.isBusy(item)
        let reason = ShoppingFormat.reason(for: item)
        return HStack(alignment: .center, spacing: 10) {
            Button {
                Task { await model.markPurchased(item) }
            } label: {
                Image(systemName: "circle")
                    .font(.system(size: 22, weight: .medium))
                    .foregroundStyle(Theme.accent)
                    .frame(width: 32, height: 32)
            }
            .buttonStyle(.plain)
            .disabled(busy)
            .accessibilityLabel("Mark \(TodayFormat.displayName(item.name)) as purchased")

            VStack(alignment: .leading, spacing: 4) {
                Text(TodayFormat.displayName(item.name))
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(Theme.ink)
                if !reason.isEmpty {
                    Text(reason)
                        .font(.system(size: 13))
                        .foregroundStyle(Theme.muted)
                }
            }
            Spacer(minLength: 6)

            Menu {
                Button(role: .destructive) {
                    Task { await model.dismiss(item) }
                } label: {
                    Label("Dismiss", systemImage: "xmark")
                }
            } label: {
                Image(systemName: "ellipsis")
                    .font(.system(size: 15, weight: .heavy))
                    .foregroundStyle(Theme.inkSoft)
                    .frame(width: 32, height: 32)
                    .background(Circle().fill(Color.white))
                    .overlay(Circle().stroke(Theme.lineStrong, lineWidth: 1))
            }
            .disabled(busy)
            .accessibilityLabel("More actions for \(TodayFormat.displayName(item.name))")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .background(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .fill(Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
        .shadow(color: Theme.forest.opacity(0.03), radius: 4, x: 0, y: 2)
        .opacity(busy ? 0.55 : 1)
    }

    private var addForm: some View {
        HStack(spacing: 8) {
            TextField("Add an item (e.g. milk)", text: $model.newItemName)
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(Theme.ink)
                .padding(.horizontal, 12)
                .frame(height: 44)
                .background(
                    RoundedRectangle(cornerRadius: 11, style: .continuous)
                        .fill(.white)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 11, style: .continuous)
                        .stroke(Theme.lineStrong, lineWidth: 1)
                )
                .submitLabel(.done)
                .onSubmit {
                    Task { await model.add() }
                }

            Button {
                Task { await model.add() }
            } label: {
                if model.isAdding {
                    ProgressView()
                        .tint(.white)
                        .frame(width: 36)
                } else {
                    Text("Add")
                }
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
            .disabled(!model.canAdd)
            .opacity(model.canAdd ? 1 : 0.55)
        }
    }
}
