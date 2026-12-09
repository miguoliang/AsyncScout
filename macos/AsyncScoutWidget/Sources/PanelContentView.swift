import AppKit
import SwiftUI

struct PanelContentView: View {
    @ObservedObject var model: StatusStore

    private var loud: Bool { model.status.isLoud }
    private var numberSize: CGFloat { loud ? 36 : 28 }

    private var accent: Color {
        if model.flashing {
            return Color(red: 1.0, green: 0.85, blue: 0.2)
        }
        if !model.status.ok {
            return Color(red: 1.0, green: 0.28, blue: 0.28)
        }
        if loud {
            return Color(red: 0.35, green: 0.9, blue: 0.5)
        }
        return Color(red: 0.22, green: 0.55, blue: 0.35)
    }

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Circle()
                .fill(accent)
                .frame(width: 10, height: 10)
                .shadow(color: accent.opacity(loud || model.flashing ? 0.7 : 0), radius: 5)

            HStack(spacing: 18) {
                countText(model.status.opportunities, hot: model.status.opportunityCount > 0)
                countText(model.status.bounties, hot: model.status.bountyCount > 0)
            }

            if !model.status.ok {
                Text("FAILED")
                    .font(.system(size: 18, weight: .heavy, design: .rounded))
                    .foregroundColor(accent)
                    .padding(.leading, 2)
            }

            Spacer(minLength: 0)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, loud ? 12 : 10)
        .frame(width: 220, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(Color(red: 0.07, green: 0.08, blue: 0.10).opacity(loud ? 0.96 : 0.82))
                .overlay(
                    RoundedRectangle(cornerRadius: 10)
                        .stroke(
                            accent.opacity(model.flashing ? 0.95 : (loud ? 0.55 : 0.22)),
                            lineWidth: model.flashing ? 2.5 : (loud ? 1.5 : 1)
                        )
                )
                .shadow(color: .black.opacity(loud ? 0.4 : 0.22), radius: loud ? 10 : 5, x: 0, y: 3)
        )
        .contentShape(RoundedRectangle(cornerRadius: 10))
        // Click / drag handled by PanelHostingView (SwiftUI tap would block dragging).
        .animation(.easeInOut(duration: 0.18), value: model.flashing)
        .animation(.easeInOut(duration: 0.18), value: model.status)
        .animation(.easeInOut(duration: 0.18), value: loud)
        .accessibilityLabel(accessibilityText)
    }

    private func countText(_ value: String, hot: Bool) -> some View {
        Text(value)
            .font(.system(size: numberSize, weight: .bold, design: .rounded))
            .foregroundColor(
                hot
                    ? Color.white
                    : Color.white.opacity(loud ? 0.55 : 0.42)
            )
            .monospacedDigit()
    }

    private var accessibilityText: String {
        if !model.status.ok {
            return "AsyncScout failed. Opportunities \(model.status.opportunities), bounties \(model.status.bounties)."
        }
        return "AsyncScout. Opportunities \(model.status.opportunities), bounties \(model.status.bounties)."
    }
}
