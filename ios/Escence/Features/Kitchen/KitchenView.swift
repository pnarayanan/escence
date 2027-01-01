import SwiftUI

struct KitchenView: View {
    @StateObject private var model: KitchenViewModel
    let onStartScan: () -> Void

    init(
        api: APIClient,
        token: String,
        onStartScan: @escaping () -> Void,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.onStartScan = onStartScan
        _model = StateObject(
            wrappedValue: KitchenViewModel(
                api: api,
                token: token,
                onUnauthorized: onUnauthorized
            )
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let actionError = model.actionError {
                    ErrorBanner(message: actionError, onDismiss: model.clearActionError)
                }

                if !model.hasLoaded {
                    if let loadError = model.loadError {
                        kitchenLoadFailure(loadError)
                    } else {
                        kitchenLoading
                    }
                } else {
                    kitchenCard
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
        .task {
            await model.loadIfNeeded()
        }
        .onAppear {
            if model.hasLoaded {
                Task { await model.load() }
            }
        }
    }

    private var kitchenLoading: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Kitchen")
            Text("What’s in your kitchen")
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

    private func kitchenLoadFailure(_ message: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Eyebrow(text: "Kitchen")
            Text("Couldn’t load your kitchen")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            Text(message)
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)
            Button("Try again") {
                Task { await model.load() }
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var kitchenCard: some View {
        let content = KitchenBuilder.build(
            inventory: model.inventory,
            locations: model.locations
        )
        return VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 5) {
                    Eyebrow(text: "Kitchen")
                    Text("What’s in your kitchen")
                        .font(Theme.serifTitle)
                        .foregroundStyle(Theme.ink)
                }
                Spacer(minLength: 8)
                Text("\(content.activeCount) active item\(content.activeCount == 1 ? "" : "s")")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 4)
            }

            if model.inventory.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("No inventory yet")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(Theme.inkSoft)
                    Text("Run a scan to start tracking what’s in your kitchen.")
                        .font(.system(size: 14))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Scan a shelf", action: onStartScan)
                        .buttonStyle(PillButtonStyle(kind: .primary))
                        .padding(.top, 2)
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
                .padding(.top, 16)
            } else {
                VStack(spacing: 12) {
                    ForEach(content.sections) { section in
                        locationSection(section)
                    }
                }
                .padding(.top, 16)
            }

            if !content.unidentified.isEmpty {
                unidentifiedPanel(content.unidentified)
                    .padding(.top, 12)
            }

            if !content.resolved.isEmpty {
                resolvedPanel(content.resolved)
                    .padding(.top, 12)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func locationSection(_ section: KitchenSection) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 8) {
                Text(section.title)
                    .font(.system(size: 18, weight: .semibold, design: .serif))
                    .foregroundStyle(Theme.ink)
                Spacer()
                Text("\(section.items.count)")
                    .font(.system(size: 12, weight: .heavy))
                    .foregroundStyle(Theme.accentDark)
                    .frame(minWidth: 26, minHeight: 26)
                    .background(Circle().fill(Theme.accentSoft))
            }
            if section.items.isEmpty {
                Text("Nothing here yet.")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
            } else {
                VStack(spacing: 7) {
                    ForEach(section.items) { item in
                        KitchenItemRow(
                            item: item,
                            isBusy: model.isBusy(item),
                            onStillHere: { Task { await model.confirm(item) } },
                            onConsume: { Task { await model.consume(item) } },
                            onToss: { Task { await model.toss(item) } }
                        )
                    }
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }

    private func identifiedItemRow(_ item: InventoryItem) -> some View {
        let expiry = TodayFormat.expiry(for: item)
        let location = item.storageLocation.map { TodayFormat.location($0) } ?? ""
        let meta = TodayFormat.meta(for: item, extra: location)
        return VStack(alignment: .leading, spacing: 4) {
            Text(TodayFormat.displayName(item.name))
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.ink)
            let line = [expiry, meta].filter { !$0.isEmpty }.joined(separator: " · ")
            if !line.isEmpty {
                Text(line)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }

    private func unidentifiedPanel(_ items: [InventoryItem]) -> some View {
        DisclosureGroup {
            VStack(spacing: 7) {
                ForEach(items) { item in
                    identifiedItemRow(item)
                }
            }
            .padding(.top, 8)
        } label: {
            Text("\(items.count) thing\(items.count == 1 ? "" : "s") we couldn’t identify")
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
        }
        .tint(Theme.accent)
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }

    private func resolvedPanel(_ items: [InventoryItem]) -> some View {
        DisclosureGroup {
            VStack(spacing: 7) {
                ForEach(items) { item in
                    HStack(alignment: .center, spacing: 8) {
                        identifiedItemRow(item)
                        Text(item.status == .consumed ? "Used" : "Tossed")
                            .font(.system(size: 11, weight: .heavy))
                            .foregroundStyle(Theme.muted)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(Capsule().fill(Theme.cardSoft))
                            .overlay(Capsule().stroke(Theme.line, lineWidth: 1))
                    }
                }
            }
            .padding(.top, 8)
        } label: {
            Text("Resolved items (\(items.count))")
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
        }
        .tint(Theme.accent)
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
    }
}

private struct KitchenItemRow: View {
    let item: InventoryItem
    let isBusy: Bool
    let onStillHere: () -> Void
    let onConsume: () -> Void
    let onToss: () -> Void

    @State private var expanded = false

    private var expiryText: String {
        TodayFormat.expiry(for: item)
    }

    private var metaText: String {
        let location = item.storageLocation.map { TodayFormat.location($0) } ?? ""
        var extra = location
        if let brand = item.brand, !brand.isEmpty {
            extra = extra.isEmpty ? brand : "\(extra) · \(brand)"
        }
        return TodayFormat.meta(for: item, extra: extra)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.easeInOut(duration: 0.18)) {
                    expanded.toggle()
                }
            } label: {
                HStack(alignment: .center, spacing: 8) {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(TodayFormat.displayName(item.name))
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(Theme.ink)
                        if !expiryText.isEmpty {
                            Text("· \(expiryText)")
                                .font(.system(size: 12))
                                .foregroundStyle(Theme.muted)
                        }
                    }
                    Spacer(minLength: 6)
                    Image(systemName: expanded ? "chevron.up" : "chevron.down")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(Theme.muted)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 11)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if expanded {
                VStack(alignment: .leading, spacing: 9) {
                    if !metaText.isEmpty {
                        Text(metaText)
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    ItemActions(
                        isBusy: isBusy,
                        showStillHere: item.status == .unseen,
                        onStillHere: onStillHere,
                        onConsume: onConsume,
                        onToss: onToss
                    )
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
        .opacity(isBusy ? 0.6 : 1)
    }
}
