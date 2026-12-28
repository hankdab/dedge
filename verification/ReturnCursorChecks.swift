import Foundation

@main
struct ReturnCursorChecks {
    static func main() {
        var calls = [Bool]()
        var frames = [() -> Void]()
        var activity: UInt64 = 0
        var samples = 0
        func instance() -> MacReturnCursor {
            MacReturnCursor(hiddenUntilMove: { calls.append($0) },
                            activity: { samples += 1; return activity },
                            schedule: { frames.append($0) })
        }
        let cursor = instance()
        cursor.restore()
        precondition(calls.isEmpty && frames.isEmpty && samples == 0)
        // All actions are injected. This executable never calls AppKit or HID.
        for n in 0..<10_000 {
            calls.removeAll()
            cursor.park()
            cursor.park()
            precondition(calls == [true] && frames.count == 1)
            let queued = frames.removeFirst()
            switch n % 4 {
            case 0:
                queued()
                precondition(calls == [true, true])
                cursor.restore()
                precondition(calls == [true, true, false])
            case 1:
                activity += 1
                queued()
                precondition(calls == [true, false])
            case 2:
                cursor.restore()
                queued()
                precondition(calls == [true, false])
            default:
                cursor.restore()
                cursor.park()
                queued()
                precondition(calls == [true, false, true])
                frames.removeFirst()()
                cursor.restore()
                precondition(calls == [true, false, true, true, false])
            }
            let count = calls.count
            cursor.restore()
            precondition(calls.count == count && calls.last == false && frames.isEmpty)
        }
        calls.removeAll()
        var disposable: MacReturnCursor? = instance()
        disposable?.park()
        disposable = nil
        frames.removeFirst()()
        precondition(calls == [true, false])
        print("Mac return cursor checks passed: 10000 simulated transfers, local motion, rapid return and disposal")
    }
}
