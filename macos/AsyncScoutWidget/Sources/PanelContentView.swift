import AppKit
import SwiftUI

struct PanelContentView: View {
    @ObservedObject var model: StatusStore

    private var statusColor: Color {
        if model.flashing {
            return Color(red: 1.0, green: 0.85, blue: 0.2)
        }
        return model.status.ok
            ? Color(red: 0.25, green: 0.85, blue: 0.45)
            : Color(red: 1.0, green: 0.28, blue: 0.28)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text("AsyncScout")
                    .font(.system(size: 15, weight: .bold, design: .rounded))
                    .foregroundColor(.white)
                Spacer(minLength: 8)
                Text(model.status.ok ? "OK" : "FAILED")
                    .font(.system(size: 13, weight: .heavy, design: .rounded))
                    .foregroundColor(statusColor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(statusColor.opacity(0.18))
                    .overlay(
                        RoundedRectangle(cornerRadius: 4)
                            .stroke(statusColor.opacity(0.7), lineWidth: 1)
                    )
                    .cornerRadius(4)
            }

            Text("\(model.status.slot) · \(model.status.finishedAt)")
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundColor(Color.white.opacity(0.78))
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 14) {
                metric(label: "opps", value: model.status.opportunities)
                metric(label: "bounties", value: model.status.bounties)
            }

            Text(model.status.hint)
                .font(.system(size: 11, weight: .regular, design: .monospaced))
                .foregroundColor(Color.white.opacity(0.65))
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 8) {
                Button("Open digests") {
                    model.openDigests()
                }
                .buttonStyle(PanelButtonStyle())

                Button("Hide") {
                    model.hidePanel()
                }
                .buttonStyle(PanelButtonStyle(secondary: true))

                Spacer()

                Button("Quit") {
                    NSApp.terminate(nil)
                }
                .buttonStyle(PanelButtonStyle(secondary: true))
            }
        }
        .padding(12)
        .frame(width: 280, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(Color(red: 0.07, green: 0.08, blue: 0.10))
                .overlay(
                    RoundedRectangle(cornerRadius: 10)
                        .stroke(statusColor.opacity(model.flashing ? 0.95 : 0.35), lineWidth: model.flashing ? 2.5 : 1)
                )
                .shadow(color: .black.opacity(0.45), radius: 10, x: 0, y: 4)
        )
        .animation(.easeInOut(duration: 0.18), value: model.flashing)
        .animation(.easeInOut(duration: 0.18), value: model.status)
        .onTapGesture(count: 2) {
            model.openDigests()
        }
    }

    private func metric(label: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value)
                .font(.system(size: 22, weight: .bold, design: .rounded))
                .foregroundColor(.white)
            Text(label.uppercased())
                .font(.system(size: 9, weight: .semibold, design: .rounded))
                .foregroundColor(Color.white.opacity(0.45))
                .tracking(0.6)
        }
    }
}

private struct PanelButtonStyle: ButtonStyle {
    var secondary: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 11, weight: .semibold))
            .foregroundColor(secondary ? Color.white.opacity(0.75) : Color.black.opacity(0.9))
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 5)
                    .fill(secondary ? Color.white.opacity(0.08) : Color.white.opacity(0.92))
            )
            .opacity(configuration.isPressed ? 0.7 : 1.0)
    }
}
