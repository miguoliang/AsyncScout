import AppKit
import SwiftUI

@main
enum AsyncScoutWidgetMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        app.run()
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var panel: NSPanel!
    private var store: StatusStore!
    private var statusItem: NSStatusItem?

    func applicationDidFinishLaunching(_ notification: Notification) {
        store = StatusStore()
        panel = makePanel()
        store.attach(panel: panel)
        store.start()

        positionPanel(panel)
        panel.orderFrontRegardless()

        // Menu-bar affordance so the panel can be restored after Hide.
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = item.button {
            button.title = "AS"
            button.toolTip = "AsyncScout digest panel"
        }
        let menu = NSMenu()
        menu.addItem(NSMenuItem(title: "Show Panel", action: #selector(showPanel), keyEquivalent: "s"))
        menu.addItem(NSMenuItem(title: "Hide Panel", action: #selector(hidePanelMenu), keyEquivalent: "h"))
        menu.addItem(NSMenuItem(title: "Open Digests", action: #selector(openDigests), keyEquivalent: "o"))
        menu.addItem(NSMenuItem(title: "Run Digests Now", action: #selector(runDigests), keyEquivalent: "r"))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Quit AsyncScout Widget", action: #selector(quit), keyEquivalent: "q"))
        item.menu = menu
        statusItem = item
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    @objc private func showPanel() {
        store.showPanel()
    }

    @objc private func hidePanelMenu() {
        store.hidePanel()
    }

    @objc private func openDigests() {
        store.openDigests()
    }

    @objc private func runDigests() {
        store.runDigestsNow()
    }

    @objc private func quit() {
        NSApp.terminate(nil)
    }

    private func makePanel() -> NSPanel {
        let panel = NSPanel(
            contentRect: NSRect(x: 0, y: 0, width: 248, height: 56),
            styleMask: [.borderless, .nonactivatingPanel, .utilityWindow, .hudWindow],
            backing: .buffered,
            defer: false
        )
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.hasShadow = true
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true

        let hosting = PanelHostingView(store: store)
        hosting.frame = NSRect(x: 0, y: 0, width: 248, height: 56)
        panel.contentView = hosting
        let fitted = hosting.fittingSize
        if fitted.width > 0, fitted.height > 0 {
            panel.setContentSize(NSSize(width: 248, height: max(52, fitted.height)))
        }
        return panel
    }

    private func positionPanel(_ panel: NSPanel) {
        guard let screen = NSScreen.main else { return }
        let visible = screen.visibleFrame
        let size = panel.frame.size
        let margin: CGFloat = 18
        let origin = NSPoint(
            x: visible.maxX - size.width - margin,
            y: visible.maxY - size.height - margin
        )
        panel.setFrameOrigin(origin)
    }
}
