import SwiftUI

struct TodayView: View {
    let context: CurrentContext
    let api: APIClient
    let token: String
    let onSignOut: () -> Void
    let onUnauthorized: @MainActor () -> Void

    @StateObject private var model: TodayViewModel
    @Environment(\.scenePhase) private var scenePhase

    init(
        context: CurrentContext,
        api: APIClient,
        token: String,
        onSignOut: @escaping () -> Void,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.context = context
        self.api = api
        self.token = token
        self.onSignOut = onSignOut
        self.onUnauthorized = onUnauthorized
        _model = StateObject(
            wrappedValue: TodayViewModel(
                api: api,
                token: token,
                onUnauthorized: onUnauthorized
            )
        )
    }

    var body: some View {
        ZStack {
            AppBackground()
            VStack(spacing: 0) {
                BrandHeader(context: context, onSignOut: onSignOut)
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if let actionError = model.actionError {
                            ErrorBanner(
                                message: actionError,
                                onDismiss: model.clearActionError
                            )
                        }

                        if !model.hasLoaded {
                            if let loadError = model.loadError {
                                LoadFailureCard(
                                    message: loadError,
                                    onRetry: { Task { await model.load() } }
                                )
                            } else {
                                LoadingCard()
                            }
                        } else if let digest = model.digest {
                            let content = TodayBuilder.build(
                                inventory: model.inventory,
                                digest: digest
                            )
                            TodayCard(
                                content: content,
                                isRefreshing: model.isLoading,
                                isBusy: { model.isBusy($0) },
                                onConsume: { item in Task { await model.consume(item) } },
                                onToss: { item in Task { await model.toss(item) } },
                                onConfirm: { item in Task { await model.confirm(item) } }
                            )
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 20)
                    .padding(.bottom, 36)
                    .frame(maxWidth: 720)
                    .frame(maxWidth: .infinity)
                }
                .refreshable {
                    await model.load()
                }
            }
        }
        .task {
            await model.loadIfNeeded()
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active, model.hasLoaded {
                Task { await model.load() }
            }
        }
    }
}

private struct LoadingCard: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Today")
            Text("What to use first")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            HStack(spacing: 10) {
                ProgressView()
                    .tint(Theme.accent)
                Text("Loading your kitchen…")
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.muted)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

private struct LoadFailureCard: View {
    let message: String
    let onRetry: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Eyebrow(text: "Today")
            Text("Couldn’t load your kitchen")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            Text(message)
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)
            Button("Try again", action: onRetry)
                .buttonStyle(PillButtonStyle(kind: .primary))
                .padding(.top, 2)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

private struct TodayCard: View {
    let content: TodayContent
    let isRefreshing: Bool
    let isBusy: (InventoryItem) -> Bool
    let onConsume: (InventoryItem) -> Void
    let onToss: (InventoryItem) -> Void
    let onConfirm: (InventoryItem) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 5) {
                    Eyebrow(text: "Today")
                    Text("What to use first")
                        .font(Theme.serifTitle)
                        .foregroundStyle(Theme.ink)
                }
                Spacer(minLength: 8)
                if isRefreshing {
                    ProgressView()
                        .tint(Theme.accent)
                        .padding(.top, 6)
                }
            }

            if content.isEmpty {
                EmptyKitchenView()
                    .padding(.top, 16)
            }

            if !content.questionRows.isEmpty {
                SectionHeading(text: "Needs your call")
                    .padding(.top, 22)
                VStack(spacing: 8) {
                    ForEach(content.questionRows) { row in
                        QuestionRowView(
                            row: row,
                            isBusy: isBusy(row.item),
                            onConsume: { onConsume(row.item) },
                            onToss: { onToss(row.item) },
                            onConfirm: { onConfirm(row.item) }
                        )
                    }
                }
                .padding(.top, 8)
            }

            if content.showsUseBlock {
                SectionHeading(text: "Use first")
                    .padding(.top, 22)

                if content.useRows.isEmpty {
                    if let message = content.useMessage {
                        Text(message)
                            .font(.system(size: 14))
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 8)
                    }
                } else {
                    VStack(spacing: 8) {
                        ForEach(content.useRows) { item in
                            UseRowView(
                                item: item,
                                isBusy: isBusy(item),
                                onConsume: { onConsume(item) },
                                onToss: { onToss(item) }
                            )
                        }
                    }
                    .padding(.top, 8)
                }
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

private struct SectionHeading: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 13, weight: .bold))
            .tracking(0.9)
            .textCase(.uppercase)
            .foregroundStyle(Theme.inkSoft)
    }
}

private struct EmptyKitchenView: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Your kitchen is empty")
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
            Text("Add your locations and record your first scan to get started.")
                .font(.system(size: 14))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    Theme.lineStrong,
                    style: StrokeStyle(lineWidth: 1.5, dash: [5, 4])
                )
        )
    }
}

private struct QuestionRowView: View {
    let row: TodayQuestionRow
    let isBusy: Bool
    let onConsume: () -> Void
    let onToss: () -> Void
    let onConfirm: () -> Void

    private var expiryText: String {
        TodayFormat.expiry(for: row.item)
    }

    private var message: String {
        switch row.kind {
        case .autoResolved:
            return "We think you finished this. Undo if it’s still there."
        case .pastDate:
            return "Past its date — did you use it or toss it?"
        }
    }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(TodayFormat.displayName(row.item.name))
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(Theme.ink)
                    if row.kind == .pastDate, !expiryText.isEmpty {
                        Text("· \(expiryText)")
                            .font(.system(size: 13))
                            .foregroundStyle(Theme.muted)
                    }
                }
                Text(message)
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 4)

            if row.kind == .autoResolved {
                Button("Undo", action: onConfirm)
                    .buttonStyle(PillButtonStyle(kind: .ok))
                    .disabled(isBusy)
                    .opacity(isBusy ? 0.55 : 1)
            } else {
                TodayActions(
                    isBusy: isBusy,
                    onConsume: onConsume,
                    onToss: onToss
                )
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .fill(row.kind == .autoResolved ? Theme.cardSoft : Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
        .shadow(color: Theme.forest.opacity(0.03), radius: 4, x: 0, y: 2)
        .opacity(row.kind == .autoResolved ? 0.68 : 1)
    }
}

private struct UseRowView: View {
    let item: InventoryItem
    let isBusy: Bool
    let onConsume: () -> Void
    let onToss: () -> Void

    private var expiryText: String {
        TodayFormat.expiry(for: item)
    }

    private var metaText: String {
        let location = item.storageLocation.map { TodayFormat.location($0) } ?? ""
        return TodayFormat.meta(for: item, extra: location)
    }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(TodayFormat.displayName(item.name))
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(Theme.ink)
                    if !expiryText.isEmpty {
                        Text("· \(expiryText)")
                            .font(.system(size: 13))
                            .foregroundStyle(Theme.muted)
                    }
                }
                if !metaText.isEmpty {
                    Text(metaText)
                        .font(.system(size: 13))
                        .foregroundStyle(Theme.muted)
                }
            }
            Spacer(minLength: 4)

            TodayActions(
                isBusy: isBusy,
                onConsume: onConsume,
                onToss: onToss
            )
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .fill(Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
        .shadow(color: Theme.forest.opacity(0.03), radius: 4, x: 0, y: 2)
    }
}

private struct TodayActions: View {
    let isBusy: Bool
    let onConsume: () -> Void
    let onToss: () -> Void

    var body: some View {
        HStack(spacing: 6) {
            Button("Used it", action: onConsume)
                .buttonStyle(PillButtonStyle(kind: .ok))
                .disabled(isBusy)

            Menu {
                Button(role: .destructive, action: onToss) {
                    Label("Tossed", systemImage: "trash")
                }
            } label: {
                Image(systemName: "ellipsis")
                    .font(.system(size: 15, weight: .heavy))
                    .foregroundStyle(Theme.inkSoft)
                    .frame(width: 32, height: 32)
                    .background(
                        Circle()
                            .fill(Color.white)
                    )
                    .overlay(
                        Circle()
                            .stroke(Theme.lineStrong, lineWidth: 1)
                    )
            }
            .disabled(isBusy)
            .accessibilityLabel("More actions")
        }
        .opacity(isBusy ? 0.55 : 1)
    }
}
