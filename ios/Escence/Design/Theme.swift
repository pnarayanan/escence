import SwiftUI

enum Theme {
    static let ink = Color(hex: 0x172521)
    static let inkSoft = Color(hex: 0x334843)
    static let muted = Color(hex: 0x667873)
    static let line = Color(hex: 0xDBE4DF)
    static let lineStrong = Color(hex: 0xC7D4CE)
    static let paper = Color(hex: 0xF4F1E9)
    static let card = Color(hex: 0xFFFDF8)
    static let cardSoft = Color(hex: 0xF8F6F0)
    static let forest = Color(hex: 0x16453F)
    static let forestDeep = Color(hex: 0x0F302C)
    static let accent = Color(hex: 0x0F6B5E)
    static let accentDark = Color(hex: 0x0B544A)
    static let accentSoft = Color(hex: 0xE4F0EC)
    static let gold = Color(hex: 0xB98245)
    static let goldLight = Color(hex: 0xECD4A4)
    static let danger = Color(hex: 0xB42318)
    static let dangerSoft = Color(hex: 0xFFF1EF)
    static let dangerBorder = Color(hex: 0xECC0BA)
    static let warn = Color(hex: 0xA15C12)
    static let warnSoft = Color(hex: 0xFFF6E8)
    static let warnBorder = Color(hex: 0xECD3AF)
    static let ok = Color(hex: 0x087443)
    static let okSoft = Color(hex: 0xEEFAF3)
    static let okBorder = Color(hex: 0xB7DFC9)

    static let serifTitle = Font.system(size: 30, weight: .semibold, design: .serif)
    static let serifHeadline = Font.system(size: 22, weight: .semibold, design: .serif)
}

extension Color {
    init(hex: UInt32, alpha: Double = 1) {
        let red = Double((hex >> 16) & 0xFF) / 255
        let green = Double((hex >> 8) & 0xFF) / 255
        let blue = Double(hex & 0xFF) / 255
        self.init(.sRGB, red: red, green: green, blue: blue, opacity: alpha)
    }
}

struct AppBackground: View {
    var body: some View {
        ZStack {
            Theme.paper
            RadialGradient(
                colors: [Theme.accent.opacity(0.08), .clear],
                center: .topLeading,
                startRadius: 0,
                endRadius: 460
            )
            RadialGradient(
                colors: [Theme.gold.opacity(0.09), .clear],
                center: .topTrailing,
                startRadius: 0,
                endRadius: 380
            )
        }
        .ignoresSafeArea()
    }
}

private struct CardStyle: ViewModifier {
    func body(content: Content) -> some View {
        content
            .background(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(Theme.card)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .stroke(Theme.line, lineWidth: 1)
            )
            .shadow(color: Theme.forest.opacity(0.08), radius: 24, x: 0, y: 16)
    }
}

extension View {
    func cardStyle() -> some View {
        modifier(CardStyle())
    }
}

struct Eyebrow: View {
    let text: String
    var color: Color = Theme.accent

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .heavy))
            .tracking(1.7)
            .textCase(.uppercase)
            .foregroundStyle(color)
    }
}

struct PillButtonStyle: ButtonStyle {
    enum Kind {
        case ok
        case danger
        case ghost
        case primary
    }

    let kind: Kind

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .bold))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .foregroundStyle(foreground)
            .background(
                Capsule(style: .continuous)
                    .fill(background.opacity(configuration.isPressed ? 0.72 : 1))
            )
            .overlay(
                Capsule(style: .continuous)
                    .stroke(border, lineWidth: 1)
            )
            .contentShape(Capsule(style: .continuous))
            .opacity(configuration.isPressed ? 0.85 : 1)
    }

    private var foreground: Color {
        switch kind {
        case .ok: return Theme.ok
        case .danger: return Theme.danger
        case .ghost: return Theme.forest
        case .primary: return .white
        }
    }

    private var background: Color {
        switch kind {
        case .ok: return Theme.okSoft
        case .danger: return Theme.dangerSoft
        case .ghost: return .white
        case .primary: return Theme.accent
        }
    }

    private var border: Color {
        switch kind {
        case .ok: return Theme.okBorder
        case .danger: return Theme.dangerBorder
        case .ghost: return Theme.lineStrong
        case .primary: return .clear
        }
    }
}

struct ErrorBanner: View {
    let message: String
    var onDismiss: (() -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.circle.fill")
                .font(.system(size: 15, weight: .semibold))
                .padding(.top, 1)
            Text(message)
                .font(.system(size: 14, weight: .medium))
                .frame(maxWidth: .infinity, alignment: .leading)
            if let onDismiss {
                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(.system(size: 12, weight: .bold))
                        .padding(4)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Dismiss error")
            }
        }
        .foregroundStyle(Theme.danger)
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Theme.dangerSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Theme.dangerBorder, lineWidth: 1)
        )
    }
}
