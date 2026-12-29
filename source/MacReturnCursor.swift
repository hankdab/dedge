import AppKit
import CoreGraphics

/// Own at most one Quartz hide count for a receiving Mac. All transitions and
/// the local-use check run on the main thread. A successful hide must always
/// be paired with a show, including after disconnect, sleep, or rapid re-entry.
final class MacReturnCursor {
    typealias Cancel = () -> Void
    typealias Observe = (@escaping () -> Void) -> Cancel
    private let placeEdge: (CGPoint) -> Void
    private let hide: () -> Bool
    private let show: () -> Bool
    private let activity: () -> UInt64
    private let observe: Observe
    private var cancel: Cancel?
    private var generation: UInt64 = 0
    private var restoreRequested = false
    private(set) var parked = false

    init(hide: @escaping () -> Bool, show: @escaping () -> Bool,
         activity: @escaping () -> UInt64, observe: @escaping Observe,
         placeEdge: @escaping (CGPoint) -> Void = { _ in }) {
        self.placeEdge = placeEdge
        self.hide = hide
        self.show = show
        self.activity = activity
        self.observe = observe
    }

    static func live() -> MacReturnCursor {
        let display = CGMainDisplayID()
        // Aggregate hardware pointer activity only, while the pointer is
        // hidden. No keyboard state, coordinates, event hooks or history.
        let kinds: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged,
                                    .otherMouseDragged, .leftMouseDown, .rightMouseDown,
                                    .otherMouseDown, .scrollWheel]
        return MacReturnCursor(hide: { CGDisplayHideCursor(display) == .success },
                               show: { CGDisplayShowCursor(display) == .success },
                               activity: {
            kinds.reduce(0) {
                $0 + UInt64(CGEventSource.counterForEventType(.hidSystemState, eventType: $1))
            }
        }, observe: { check in
            let timer = Timer(timeInterval: 1.0 / 60, repeats: true) { _ in check() }
            timer.tolerance = 0.003
            RunLoop.main.add(timer, forMode: .common)
            return { timer.invalidate() }
        }, placeEdge: { point in
            // Quartz updates the position synchronously without queuing a
            // mouse-moved event after control has already left this display.
            // Even if a display changed, still balance visibility as for F12.
            _ = CGWarpMouseCursorPosition(point)
        })
    }

    func park(atEdge point: CGPoint? = nil) {
        guard !parked else { return }
        // Sample only after the final alignment. F12 and file releases leave
        // the cursor at its current position and never call placeEdge.
        if let point { placeEdge(point) }
        let before = activity()
        guard hide() else { return }
        parked = true
        generation &+= 1
        let ticket = generation
        cancel = observe { [weak self] in
            guard let self, self.parked, self.generation == ticket else { return }
            if self.restoreRequested || self.activity() != before { self.restore() }
        }
    }

    func restore() {
        guard parked else { return }
        // On an error keep ownership and retry on the next tick, never add
        // another hide count or balance another application's cursor.
        restoreRequested = true
        guard show() else { return }
        restoreRequested = false
        parked = false
        cancel?()
        cancel = nil
    }

    deinit {
        cancel?()
        if parked { _ = show() }
    }
}
