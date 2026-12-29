import Foundation

@main
struct ReturnCursorChecks {
    static func main() {
        var calls = [Bool]()
        var tick: (() -> Void)?
        var activity: UInt64 = 0
        var samples = 0
        var acceptHide = true
        var acceptShow = true
        var balance = 0
        var placements = 0
        let edge = CGPoint(x: 1439, y: 450)
        func instance() -> MacReturnCursor {
            MacReturnCursor(hide: {
                calls.append(true)
                if acceptHide { balance += 1 }
                return acceptHide
            }, show: {
                calls.append(false)
                if acceptShow { balance -= 1 }
                return acceptShow
            }, activity: { samples += 1; return activity }, observe: { check in
                precondition(tick == nil)
                tick = check
                return { tick = nil }
            }, placeEdge: { p in
                precondition(p == edge && tick == nil && balance == 0)
                placements += 1
                // A completed local position adjustment must not count as
                // a later touchpad event, even if the activity total changed.
                activity += 1
            })
        }
        let cursor = instance()
        cursor.restore()
        precondition(calls.isEmpty && tick == nil && samples == 0)
        // All OS calls are fakes. Exercise actual handoff behaviour under -O.
        for n in 0..<10_000 {
            calls.removeAll()
            let start = placements
            let isEdge = n % 8 < 4
            cursor.park(atEdge: isEdge ? edge : nil)
            cursor.park(atEdge: edge)
            precondition(placements == start + (isEdge ? 1 : 0))
            tick?()
            precondition(calls == [true] && balance == 1 && cursor.parked)
            let stale = tick!
            switch n % 4 {
            case 0:
                for _ in 0..<60 { tick?() }
                precondition(calls == [true] && cursor.parked)
                cursor.restore()
                precondition(calls == [true, false])
            case 1:
                activity += 1
                tick?()
                precondition(calls == [true, false] && !cursor.parked)
            case 2:
                cursor.restore()
                activity += 1
                stale()
                precondition(calls == [true, false])
            default:
                cursor.restore()
                cursor.park()
                activity += 1
                stale()
                precondition(calls == [true, false, true] && cursor.parked)
                tick?()
                precondition(calls == [true, false, true, false])
            }
            let count = calls.count
            cursor.restore()
            precondition(calls.count == count && tick == nil && !cursor.parked && balance == 0)
        }
        calls.removeAll()
        precondition(placements == 5000)
        acceptHide = false
        cursor.park()
        cursor.restore()
        precondition(calls == [true] && tick == nil && balance == 0)
        acceptHide = true
        acceptShow = false
        calls.removeAll()
        cursor.park()
        cursor.restore()
        cursor.park()
        precondition(balance == 1 && cursor.parked && calls == [true, false])
        acceptShow = true
        tick?()
        precondition(balance == 0 && !cursor.parked && calls == [true, false, false])
        calls.removeAll()
        var disposable: MacReturnCursor? = instance()
        disposable?.park()
        // Retain the owner until its callback is captured even with -O.
        let old = withExtendedLifetime(disposable) { tick! }
        disposable = nil
        old()
        precondition(calls == [true, false] && balance == 0 && tick == nil)
        print("Mac return cursor checks passed: 10000 simulated transfers, 5000 silent edge placements, HID, failed hide/show, stale callbacks and disposal")
    }
}
