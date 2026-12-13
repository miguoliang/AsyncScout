import AppKit
import SwiftUI

enum PanelHitZone: Equatable {
    case openDigests
    case runDigests
}

struct PanelContentView: View {
    @ObservedObject var model: StatusStore

    /// Trailing strip reserved for the Run control (used by PanelHostingView hit-testing).
    static let runZoneWidth: CGFloat = 52
    static let panelWidth: CGFloat = 248

    private var loud: Bool { model.status.isLoud || model.isRunning }
    private var numberSize: CGFloat { (model.status.isLoud || model.isRunning) ? 36 : 28 }

    private var accent: Color {
        if model.isRunning || model.flashing {
            return Color(red: 1.0, green: 0.85, blue: 0.2)
        }
        if !model.status.ok {
            return Color(red: 1.0, green: 0.28, blue: 0.28)
        }
        if model.status.isLoud {
            return Color(red: 0.35, green: 0.9, blue: 0.5)
        }
        return Color(red: 0.22, green: 0.55, blue: 0.35)
    }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Circle()
                .fill(accent)
                .frame(width: 10, height: 10)
                .shadow(color: accent.opacity(loud || model.flashing ? 0.7 : 0), radius: 5)

            HStack(spacing: 16) {
                countText(model.isRunning ? "…" : model.status.opportunities, hot: model.status.opportunityCount > 0)
                countText(model.isRunning ? "…" : model.status.bounties, hot: model.status.bountyCount > 0)
            }

            if !model.status.ok && !model.isRunning {
                Text("FAILED")
                    .font(.system(size: 16, weight: .heavy, design: .rounded))
                    .foregroundColor(accent)
            }

            Spacer(minLength: 4)

            Text(model.isRunning ? "…" : "Run")
                .font(.system(size: 12, weight: .bold, design: .rounded))
                .foregroundColor(model.isRunning ? accent : Color.white.opacity(0.9))
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(
                    RoundedRectangle(cornerRadius: 5)
                        .fill(Color.white.opacity(model.isRunning ? 0.06 : 0.14))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 5)
                        .stroke(accent.opacity(model.isRunning ? 0.8 : 0.35), lineWidth: 1)
                )
                .frame(width: Self.runZoneWidth - 8)
                .opacity(model.isRunning ? 0.85 : 1.0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, loud ? 12 : 10)
        .frame(width: Self.panelWidth, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(Color(red: 0.07, green: 0.08, blue: 0.10).opacity(loud ? 0.96 : 0.82))
                .overlay(
                    RoundedRectangle(cornerRadius: 10)
                        .stroke(
                            accent.opacity(model.flashing || model.isRunning ? 0.95 : (loud ? 0.55 : 0.22)),
                            lineWidth: (model.flashing || model.isRunning) ? 2.5 : (loud ? 1.5 : 1)
                        )
                )
                .shadow(color: .black.opacity(loud ? 0.4 : 0.22), radius: loud ? 10 : 5, x: 0, y: 3)
        )
        .contentShape(RoundedRectangle(cornerRadius: 10))
        .animation(.easeInOut(duration: 0.18), value: model.flashing)
        .animation(.easeInOut(duration: 0.18), value: model.status)
        .animation(.easeInOut(duration: 0.18), value: model.isRunning)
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
        if model.isRunning {
            return "AsyncScout digests running."
        }
        if !model.status.ok {
            return "AsyncScout failed. Opportunities \(model.status.opportunities), bounties \(model.status.bounties). Run button available."
        }
        return "AsyncScout. Opportunities \(model.status.opportunities), bounties \(model.status.bounties). Run button on the right."
    }
}
