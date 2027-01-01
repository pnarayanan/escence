import SwiftUI

struct ItemActions: View {
    let isBusy: Bool
    var showStillHere: Bool = false
    var onStillHere: (() -> Void)?
    let onConsume: () -> Void
    let onToss: () -> Void

    var body: some View {
        HStack(spacing: 6) {
            if showStillHere, let onStillHere {
                Button("Still here", action: onStillHere)
                    .buttonStyle(PillButtonStyle(kind: .ok))
                    .disabled(isBusy)
            }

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
