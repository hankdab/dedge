import AppKit

@main
struct DragChecks {
    @MainActor static func main() throws {
        let root = FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let file = root.appendingPathComponent("示例.txt")
        try Data("sample".utf8).write(to: file)
        let link = root.appendingPathComponent("link.txt")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: file)
        // Supplying file URLs via the pasteboard server would request sandbox
        // extensions unrelated to detection. Exercise the same typed items in memory.
        var items = [NSPasteboardItem]()
        func put(_ urls: [URL], as type: NSPasteboard.PasteboardType = .fileURL) {
            items = urls.map { url -> NSPasteboardItem in
                let item = NSPasteboardItem()
                item.setString(url.absoluteString, forType: type)
                return item
            }
        }
        func detect(_ paired: Bool = true, _ local: Bool = true, _ peer: Bool = true,
                    _ held: Bool = true, _ mask: NSDragOperation = .copy, single: Bool = false) -> [FileDragDetector.Offer]? {
            FileDragDetector(paired: paired, localEnabled: local, remoteEnabled: peer, singleScreen: single)
                .metadata(items, sequence: 31, leftHeld: held, allowed: mask)
        }
        put([file])
        precondition(detect() == [.init(sequence:31, name:"示例.txt", size:6)])
        precondition(detect(single:true) == nil)
        precondition(detect(false) == nil && detect(true,false) == nil && detect(true,true,false) == nil)
        precondition(detect(true,true,true,false) == nil && detect(true,true,true,true,.move) == nil)
        put([file], as:.string)
        precondition(detect() == nil)
        let secondFile=root.appendingPathComponent("second.txt")
        try Data().write(to: secondFile)
        put([file,secondFile])
        precondition(detect()?.map { $0.size } == [6,0])
        for list in [[file,link], [root], [link]] {
            put(list)
            precondition(detect() == nil)
        }
        var bubble = FileBubble()
        let id = UUID(), other = UUID()
        let pos = CGPoint(x: 4,y: 100), inside = CGPoint(x: 570,y: 300)
        func enter(_ ack: Bool) {
            bubble.take(id, enabledOnBoth:true, paired:true, stillHeld:true, originalCancelled:ack, at:pos)
        }
        enter(false)
        precondition(bubble.phase == .idle)
        enter(true)
        bubble.move(id, to:inside)
        precondition(bubble.phase == .dragging && bubble.center == inside)
        bubble.release(id, at:inside)
        bubble.move(id, to:pos)
        bubble.finished(other, committed:true)
        precondition(bubble.phase == .copying && bubble.center == inside)
        bubble.finished(id, committed:true)
        precondition(bubble.phase == .burst)
        bubble.cancel(id)
        for cause in ["failure","cancel","reduced"] {
            enter(true)
            bubble.release(id, at:inside)
            if cause == "cancel" { bubble.cancel(id) }
            bubble.finished(id, committed:cause != "failure", reducedMotion:cause == "reduced")
            precondition(bubble.phase == .idle)
        }
        print("In-memory AppKit drag metadata and receiver bubble lifecycle passed. No drag registered or input captured.")
    }
}
