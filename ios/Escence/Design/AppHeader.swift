import SwiftUI

struct BrandHeader: View {
    let context: CurrentContext?
    var onAccount: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 12) {
                HStack(spacing: 9) {
                    Image("BrandMark")
                        .resizable()
                        .interpolation(.high)
                        .frame(width: 30, height: 30)
                        .clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
                        .shadow(color: .white.opacity(0.12), radius: 0, x: 0, y: 0)
                    Text("escence")
                        .font(.system(size: 20, weight: .heavy))
                        .tracking(-0.4)
                        .foregroundStyle(.white)
                }
                Spacer(minLength: 8)
                if context != nil, let onAccount {
                    accountButton(action: onAccount)
                }
            }
            .padding(.top, 6)

            VStack(alignment: .leading, spacing: 7) {
                Eyebrow(text: "A kitchen with a memory", color: Theme.goldLight)
                Text("Stay on top of your kitchen. Waste less.")
                    .font(.system(size: 25, weight: .semibold, design: .serif))
                    .tracking(-0.5)
                    .foregroundStyle(.white)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.top, 26)
        }
        .padding(.horizontal, 20)
        .padding(.bottom, 22)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            LinearGradient(
                colors: [Theme.forest, Theme.forestDeep],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            .ignoresSafeArea(edges: .top)
        )
        .overlay(alignment: .bottom) {
            Rectangle()
                .fill(Theme.gold)
                .frame(height: 4)
        }
    }

    private func accountButton(action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: "person.crop.circle")
                    .font(.system(size: 15, weight: .semibold))
                Text("Account")
            }
            .font(.system(size: 13, weight: .bold))
            .foregroundStyle(.white)
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .background(
                Capsule(style: .continuous)
                    .fill(.white.opacity(0.12))
            )
            .overlay(
                Capsule(style: .continuous)
                    .stroke(.white.opacity(0.2), lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Account")
    }
}
