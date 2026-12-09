import AppKit
import SwiftUI

/// Owns mouse drag so the borderless panel moves.
/// Click left/body → open digests; click trailing Run zone → run digests.
final class PanelHostingView: NSHostingView<PanelContentView> {
    private weak var store: StatusStore?
    private var didDrag = false
    private let dragSlop: CGFloat = 4
    private var downScreen: NSPoint?

    init(store: StatusStore) {
        self.store = store
        super.init(rootView: PanelContentView(model: store))
    }

    @MainActor required init(rootView: PanelContentView) {
        super.init(rootView: rootView)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override var mouseDownCanMoveWindow: Bool { true }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        didDrag = false
        downScreen = event.window?.convertPoint(toScreen: event.locationInWindow)
    }

    override func mouseDragged(with event: NSEvent) {
        guard let window else { return }
        if let start = downScreen {
            let now = window.convertPoint(toScreen: event.locationInWindow)
            if hypot(now.x - start.x, now.y - start.y) >= dragSlop {
                didDrag = true
            }
        } else {
            didDrag = true
        }
        var origin = window.frame.origin
        origin.x += event.deltaX
        origin.y -= event.deltaY
        window.setFrameOrigin(origin)
    }

    override func mouseUp(with event: NSEvent) {
        defer {
            didDrag = false
            downScreen = nil
        }
        guard !didDrag else { return }
        let local = convert(event.locationInWindow, from: nil)
        if local.x >= bounds.width - PanelContentView.runZoneWidth {
            store?.runDigestsNow()
        } else {
            store?.openDigests()
        }
    }
}
