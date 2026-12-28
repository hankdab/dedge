// Compile only with -D DEDGE_PREVIEW in place of MacMedia.swift. The actual
// SessionFiles connection, event loop, UI, handling, writer and lifecycle run
// over two anonymous pipes. No real Finder lookup, input or network traffic.
#if !DEDGE_PREVIEW
#error("This test requires the offline-only AppKit variant")
#endif
import AppKit
import Darwin

final class FeaturePipe: Sendable {
    let output: FileHandle
    let input: FileHandle
    init(_ fromHelper: Pipe, _ toHelper: Pipe) {
        output = fromHelper.fileHandleForReading
        input = toHelper.fileHandleForWriting
    }
    func stop() {
        try? output.close()
        try? input.close()
    }
}

struct FeatureEndpoint {
    let pipe: FeaturePipe
    func start(_ mode: String) throws -> FeaturePipe {
        precondition(mode == "file-sink")
        return pipe
    }
}

@main
struct FileSessionCheck {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        let from = Pipe(), to = Pipe()
        let write = from.fileHandleForWriting
        let read = to.fileHandleForReading
        let endpoint = FeatureEndpoint(pipe: FeaturePipe(from, to))
        var hints = [String]()
        var visible = [Bool]()
        let session = SessionFiles(.left, bounds: CGRect(x: 0, y: 0, width: 1440, height: 900)) {
            hints.append($0)
        }
        session.incomingDrag = { visible.append($0) }
        try session.start(endpoint, source: false)
        defer {
            try? write.close()
            session.stop()
            try? read.close()
        }
        func pump(_ condition: () -> Bool) -> Bool {
            let end = Date(timeIntervalSinceNow: 1.0)
            while !condition(), Date() < end {
                RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.002))
            }
            return condition()
        }
        func nextReply() throws -> [Any] {
            var fd = pollfd(fd: read.fileDescriptor, events: Int16(POLLIN), revents: 0)
            guard pump({ poll(&fd, 1, 0) == 1 && fd.revents & Int16(POLLIN) != 0 }),
                  let reply = try JSONSerialization.jsonObject(with: read.availableData) as? [Any]
            else { throw CocoaError(.fileReadUnknown) }
            return reply
        }
        let began = ProcessInfo.processInfo.systemUptime
        try write.write(contentsOf: Data("[\"connected\"]\n".utf8))
        guard pump({ hints.last?.contains("Windows 到 Mac") == true }) else {
            fputs("Missing connected frame after 1 s while helper pipe stays open.\n", stderr)
            exit(2)
        }
        let first = (ProcessInfo.processInfo.systemUptime - began) * 1000
        for i in 1...100 {
            let seq = 1200+i
            try write.write(contentsOf: Data("[\"show\",\(seq),5000,1]\n".utf8))
            let ready = try nextReply()
            precondition(ready[0] as? String == "ready" && ready[1] as? Int == seq && visible.last == true)
            try write.write(contentsOf: Data("[\"move\",\(seq),-64,1]\n[\"release\",\(seq)]\n".utf8))
            let reply = try nextReply()
            // No Finder in the isolated build. Reject instead of picking a folder.
            precondition(reply[0] as? String == "cancel" && reply[1] as? Int == seq)
            precondition(visible.last == false && hints.last?.contains("Finder") == true)
        }
        precondition(visible.count == 200)
        print("SessionFiles passed: ready in \(Int(first)) ms while open, 100 handshakes, 100 unverified drops refused. No user input.")
    }
}
