import PhotosUI
import SwiftUI
import UIKit

private struct CameraAlert: Identifiable {
    let id = UUID()
    let title: String
    let message: String
}

struct ScanView: View {
    @StateObject private var model: ScanViewModel
    let privacyURL: URL

    @State private var selectedPhotoItem: PhotosPickerItem?
    @State private var showCameraPicker = false
    @State private var cameraAlert: CameraAlert?

    init(
        api: APIClient,
        token: String,
        scanMode: String,
        privacyURL: URL,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.privacyURL = privacyURL
        _model = StateObject(
            wrappedValue: ScanViewModel(
                api: api,
                token: token,
                scanMode: scanMode,
                onUnauthorized: onUnauthorized
            )
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let videoError = model.videoError {
                    ErrorBanner(message: videoError)
                }

                switch model.phase {
                case .idle:
                    scanFormCard
                case .creating, .uploading, .processing:
                    progressCard
                case .completed(let outcome):
                    ScanResultCard(outcome: outcome) {
                        model.resetForAnotherScan()
                    }
                case .failed(let message, let canRetry):
                    ScanFailureCard(
                        message: message,
                        canRetry: canRetry,
                        onRetry: { Task { await model.retry() } },
                        onStartOver: { Task { await model.startOver() } }
                    )
                }
            }
            .padding(.horizontal, 18)
            .padding(.top, 20)
            .padding(.bottom, 36)
            .frame(maxWidth: 720)
            .frame(maxWidth: .infinity)
        }
        .task {
            await model.loadLocations()
            await model.restorePendingIfNeeded()
        }
        .onChange(of: selectedPhotoItem) { _, newItem in
            guard let newItem else { return }
            Task {
                defer { selectedPhotoItem = nil }
                do {
                    guard let data = try await newItem.loadTransferable(type: Data.self) else {
                        model.reportVideoError("That video couldn’t be read. Try choosing another clip.")
                        return
                    }
                    await model.preparePickedVideo(data: data)
                } catch {
                    model.reportVideoError("That video couldn’t be loaded. Try choosing another clip.")
                }
            }
        }
        .fullScreenCover(isPresented: $showCameraPicker) {
            CameraVideoPicker(
                onPicked: { url in
                    showCameraPicker = false
                    Task { await model.prepareVideo(from: url) }
                },
                onCancel: {
                    showCameraPicker = false
                }
            )
            .ignoresSafeArea()
        }
        .sheet(isPresented: $model.showConsent) {
            ScanConsentSheet(
                privacyURL: privacyURL,
                onAgree: { Task { await model.acceptConsentAndScan() } },
                onDecline: { model.declineConsent() }
            )
        }
        .alert(
            cameraAlert?.title ?? "",
            isPresented: Binding(
                get: { cameraAlert != nil },
                set: { if !$0 { cameraAlert = nil } }
            )
        ) {
            Button("Open Settings") {
                cameraAlert = nil
                if let url = URL(string: UIApplication.openSettingsURLString) {
                    UIApplication.shared.open(url)
                }
            }
            Button("Cancel", role: .cancel) {
                cameraAlert = nil
            }
        } message: {
            Text(cameraAlert?.message ?? "")
        }
    }

    // MARK: - Scan form

    private var scanFormCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Scan")
            Text("Scan a shelf")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
                .padding(.top, 5)
            Text("Record a short pan or choose a clip. Escence trims it to 60 seconds and compresses it to 720p.")
                .font(.system(size: 14))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)

            videoSection
                .padding(.top, 18)

            locationSection
                .padding(.top, 18)

            noteSection
                .padding(.top, 16)

            if let locationsError = model.locationsError {
                Text(locationsError)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Theme.danger)
                    .padding(.top, 10)
            }

            scanButton
                .padding(.top, 18)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    @ViewBuilder
    private var videoSection: some View {
        if model.isPreparingVideo {
            HStack(spacing: 10) {
                ProgressView()
                    .tint(Theme.accent)
                Text("Preparing video…")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(Theme.inkSoft)
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(Theme.cardSoft)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .stroke(Theme.lineStrong, lineWidth: 1)
            )
        } else if let video = model.selectedVideo {
            HStack(spacing: 12) {
                Image(systemName: "video.fill")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Theme.accent)
                    .frame(width: 38, height: 38)
                    .background(Circle().fill(Theme.accentSoft))
                VStack(alignment: .leading, spacing: 2) {
                    Text("Video ready")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(Theme.ink)
                    Text("\(video.durationLabel) · \(video.fileSizeLabel) · 720p")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.muted)
                }
                Spacer(minLength: 8)
                Button("Remove") {
                    model.clearSelectedVideo()
                }
                .buttonStyle(PillButtonStyle(kind: .ghost))
                .disabled(!model.canChooseVideo)
            }
            .padding(12)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(Theme.cardSoft)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .stroke(Theme.lineStrong, lineWidth: 1)
            )
        } else {
            HStack(spacing: 10) {
                Button(action: recordTapped) {
                    chooserLabel(systemImage: "video.badge.plus", title: "Record video")
                }
                .buttonStyle(.plain)
                .disabled(!model.canChooseVideo)

                PhotosPicker(selection: $selectedPhotoItem, matching: .videos) {
                    chooserLabel(systemImage: "photo.on.rectangle", title: "Choose video")
                }
                .buttonStyle(.plain)
                .disabled(!model.canChooseVideo)
            }
        }
    }

    private func chooserLabel(systemImage: String, title: String) -> some View {
        VStack(spacing: 8) {
            Image(systemName: systemImage)
                .font(.system(size: 21, weight: .semibold))
                .foregroundStyle(Theme.accent)
            Text(title)
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(Theme.forest)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 92)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [Theme.cardSoft, Theme.accentSoft],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    Theme.lineStrong,
                    style: StrokeStyle(lineWidth: 1.5, dash: [5, 4])
                )
        )
    }

    private var locationSection: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("Storage location")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
            if model.isLoadingLocations && model.locations.isEmpty {
                HStack(spacing: 8) {
                    ProgressView()
                        .tint(Theme.accent)
                    Text("Loading locations…")
                        .font(.system(size: 14))
                        .foregroundStyle(Theme.muted)
                }
                .frame(height: 46)
            } else {
                Menu {
                    ForEach(model.locations) { location in
                        Button {
                            model.selectedLocation = location.name
                        } label: {
                            if location.name == model.selectedLocation {
                                Label(TodayFormat.location(location.name), systemImage: "checkmark")
                            } else {
                                Text(TodayFormat.location(location.name))
                            }
                        }
                    }
                } label: {
                    HStack {
                        Text(
                            model.selectedLocation.isEmpty
                                ? "Choose a location"
                                : TodayFormat.location(model.selectedLocation)
                        )
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(
                            model.selectedLocation.isEmpty ? Theme.muted : Theme.ink
                        )
                        Spacer()
                        Image(systemName: "chevron.up.chevron.down")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Theme.muted)
                    }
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
                }
                .disabled(model.locations.isEmpty || model.isWorking)
            }
        }
    }

    private var noteSection: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("Optional note")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
            TextField("e.g. finished the spinach", text: $model.note)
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
                .disabled(model.isWorking)
        }
    }

    private var scanButton: some View {
        Button {
            Task { await model.startOrRequestConsent() }
        } label: {
            HStack(spacing: 8) {
                if model.isWorking {
                    ProgressView()
                        .tint(.white)
                }
                Text("Scan")
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 4)
        }
        .buttonStyle(PillButtonStyle(kind: .primary))
        .disabled(
            model.selectedVideo == nil
                || model.selectedLocation.isEmpty
                || model.isWorking
                || model.isPreparingVideo
        )
        .opacity(
            model.selectedVideo == nil || model.selectedLocation.isEmpty ? 0.55 : 1
        )
    }

    // MARK: - Progress

    private var progressCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Scan")
            switch model.phase {
            case .creating:
                progressTitle("Starting scan")
                HStack(spacing: 10) {
                    ProgressView()
                        .tint(Theme.accent)
                    Text("Creating a private upload link…")
                        .font(.system(size: 14))
                        .foregroundStyle(Theme.muted)
                }
            case .uploading(let progress):
                progressTitle("Uploading video")
                ProgressView(value: min(max(progress, 0), 1))
                    .tint(Theme.accent)
                Text("\(Int((min(max(progress, 0), 1) * 100).rounded()))% · sending directly to private storage")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
            case .processing(let status):
                progressTitle("Reviewing your shelf")
                HStack(spacing: 10) {
                    ProgressView()
                        .tint(Theme.accent)
                    Text(
                        status == .queued
                            ? "Waiting for a worker…"
                            : "Escence is identifying items and dates…"
                    )
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.muted)
                }
                Text("This can take a minute. You can leave this screen; reopen Scan to check progress.")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            default:
                EmptyView()
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func progressTitle(_ text: String) -> some View {
        Text(text)
            .font(Theme.serifHeadline)
            .foregroundStyle(Theme.ink)
    }

    // MARK: - Camera

    private func recordTapped() {
        guard model.canChooseVideo else { return }
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
            cameraAlert = CameraAlert(
                title: "Camera unavailable",
                message: "This device has no camera available. Choose a video from your library instead."
            )
            return
        }
        Task {
            let granted = await CameraAccess.request()
            if granted {
                showCameraPicker = true
            } else {
                cameraAlert = CameraAlert(
                    title: "Camera access needed",
                    message: "Allow camera and microphone access in Settings to record a scan."
                )
            }
        }
    }
}

private struct ScanConsentSheet: View {
    let privacyURL: URL
    let onAgree: () -> Void
    let onDecline: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Before your first scan")
            Text("Send videos to \(ScanConsent.providerName)?")
                .font(.system(size: 26, weight: .semibold, design: .serif))
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text("Escence sends the video you record or choose—and any audio with it—to \(ScanConsent.providerName) to identify items and read dates. The provider processes it under its API terms.")
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
            Text("Only scan areas you’re comfortable sharing. Uploaded videos are deleted from Escence storage after 30 days.")
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
            Link("Read the Privacy Policy", destination: privacyURL)
                .font(.system(size: 14, weight: .semibold))
                .tint(Theme.accentDark)
            Spacer(minLength: 4)
            Button {
                onAgree()
            } label: {
                Text("Agree & scan")
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
            Button("Not now", action: onDecline)
                .buttonStyle(PillButtonStyle(kind: .ghost))
                .frame(maxWidth: .infinity)
        }
        .padding(24)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }
}

private struct ScanFailureCard: View {
    let message: String
    let canRetry: Bool
    let onRetry: () -> Void
    let onStartOver: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Scan")
            Text("Couldn’t finish the scan")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            Text(message)
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                if canRetry {
                    Button("Retry", action: onRetry)
                        .buttonStyle(PillButtonStyle(kind: .primary))
                }
                Button(canRetry ? "Start over" : "Choose another video", action: onStartOver)
                    .buttonStyle(PillButtonStyle(kind: canRetry ? .ghost : .primary))
            }
            .padding(.top, 2)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

private struct ScanResultCard: View {
    let outcome: ScanOutcome
    let onAnother: () -> Void

    private var locationText: String {
        guard let location = outcome.location, !location.isEmpty else { return "" }
        return TodayFormat.location(location)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Eyebrow(text: "Scan complete")
            Text("Here’s what Escence saw")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 5)
            if !locationText.isEmpty {
                Text(locationText)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 5)
            }

            if outcome.observations.isEmpty {
                Text("No items detected in this scan.")
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 16)
            } else {
                VStack(spacing: 8) {
                    ForEach(Array(outcome.observations.enumerated()), id: \.offset) { _, observation in
                        ScanObservationRow(observation: observation)
                    }
                }
                .padding(.top, 16)
            }

            if !outcome.warnings.isEmpty {
                VStack(alignment: .leading, spacing: 5) {
                    Text("Warnings")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(Theme.warn)
                        .textCase(.uppercase)
                        .tracking(0.8)
                    ForEach(Array(outcome.warnings.enumerated()), id: \.offset) { _, warning in
                        Text("• \(warning)")
                            .font(.system(size: 13))
                            .foregroundStyle(Theme.warn)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Theme.warnSoft)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(Theme.warnBorder, lineWidth: 1)
                )
                .padding(.top, 14)
            }

            if let updated = outcome.updatedItemCount {
                Text("\(updated) kitchen item\(updated == 1 ? "" : "s") updated.")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 14)
            }

            Button(action: onAnother) {
                Text("Scan another shelf")
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
            .padding(.top, 18)
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

private struct ScanObservationRow: View {
    let observation: ScanObservation

    private var expiryText: String? {
        guard let expiry = observation.observedExpiresAt,
              let date = expiry.date(in: .current)
        else {
            return nil
        }
        return TodayFormat.shortDate(date, calendar: .current)
    }

    private var metaText: String {
        var parts: [String] = []
        if observation.isIdentified, let brand = observation.brand, !brand.isEmpty {
            parts.append(brand)
        }
        if let quantity = observation.quantityNote, !quantity.isEmpty {
            parts.append("Qty \(quantity)")
        }
        if let location = observation.location, !location.isEmpty {
            parts.append("Position \(location)")
        }
        if let expiryText {
            parts.append("Label date \(expiryText)")
        }
        if let confidence = observation.confidence {
            parts.append(String(format: "Confidence %.2f", confidence))
        }
        return parts.joined(separator: " · ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(
                observation.isIdentified
                    ? TodayFormat.displayName(observation.name)
                    : "Unidentified item"
            )
            .font(.system(size: 15, weight: .bold))
            .foregroundStyle(Theme.ink)
            Text(metaText.isEmpty ? "Detected" : metaText)
                .font(.system(size: 13))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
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
