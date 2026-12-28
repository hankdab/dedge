import AppKit
import CoreGraphics

/// Main-thread state for a Mac receiving a Windows pointer in dual-screen mode.
/// Only a real transfer back to Windows may park the pointer. Disconnect and
/// re-entry cancel pending work before another event can reach the display.
final class MacReturnCursor {
    typealias Schedule = (@escaping () -> Void) -> Void
    private let hiddenUntilMove: (Bool) -> Void
    private let activity: () -> UInt64
    private let schedule: Schedule
    private var generation: UInt64 = 0
    private var parked = false

    init(hiddenUntilMove: @escaping (Bool) -> Void,
         activity: @escaping () -> UInt64, schedule: @escaping Schedule) {
        self.hiddenUntilMove = hiddenUntilMove
        self.activity = activity
        self.schedule = schedule
    }

    static func live() -> MacReturnCursor {
        // Hardware-only totals, sampled twice per handoff. No key events,
        // pointer coordinates, input taps, continuous polling or saved history.
        let kinds: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged,
                                    .otherMouseDragged, .leftMouseDown, .rightMouseDown,
                                    .otherMouseDown, .scrollWheel]
        return MacReturnCursor(hiddenUntilMove: { NSCursor.setHiddenUntilMouseMoves($0) },
                               activity: {
            kinds.reduce(0) {
                $0 + UInt64(CGEventSource.counterForEventType(.hidSystemState, eventType: $1))
            }
        }, schedule: { action in
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(24), execute: action)
        })
    }

    func park() {
        guard !parked else { return }
        parked = true
        generation &+= 1
        let ticket = generation
        let before = activity()
        // AppKit restores on local mouse or trackpad motion, even if our
        // session is stalled. This is a boolean, not a stacked hide count.
        hiddenUntilMove(true)
        // The final synthetic edge move may still be queued in WindowServer.
        // Reassert at most once, only if no new local pointer activity occurred.
        schedule { [weak self] in
            guard let self, self.parked, self.generation == ticket else { return }
            if self.activity() == before {
                self.hiddenUntilMove(true)
            } else {
                self.restore()
            }
        }
    }

    func restore() {
        guard parked else { return }
        parked = false
        hiddenUntilMove(false)
    }

    deinit { restore() }
}
