import AppKit
import Foundation

// Source side. Call only from the local drag destination's draggingEntered(_:).
// Does not claim the drop, open the file, infer an OS cancellation, or start a transfer.
@MainActor
struct FileDragDetector {
    let paired: Bool
    let localEnabled: Bool
    let remoteEnabled: Bool
    var singleScreen = false

    struct Offer: Equatable {
        let sequence: Int
        let name: String
        let size: Int
    }

    func observe(_ event: NSDraggingInfo) -> [Offer]? {
        guard !singleScreen, paired, localEnabled, remoteEnabled,
              NSEvent.pressedMouseButtons & 1 == 1,
              event.draggingSourceOperationMask.contains(.copy),
              let items = event.draggingPasteboard.pasteboardItems else { return nil }
        return metadata(items, sequence: event.draggingSequenceNumber,
                        leftHeld: true, allowed: event.draggingSourceOperationMask)
    }

    func metadata(_ items: [NSPasteboardItem], sequence: Int, leftHeld: Bool,
                  allowed: NSDragOperation) -> [Offer]? {
        guard !singleScreen, paired, localEnabled, remoteEnabled, leftHeld, allowed.contains(.copy),
              (1...4096).contains(items.count)
        else { return nil }
        var batch = [Offer]()
        for item in items {
            guard let accepted = metadata(item, sequence: sequence) else { return nil }
            batch.append(accepted)
        }
        return batch
    }

    private func metadata(_ item: NSPasteboardItem, sequence: Int) -> Offer? {
        guard item.types.contains(.fileURL), let raw = item.string(forType: .fileURL),
              let url = URL(string: raw), url.isFileURL, raw.hasPrefix("file:///"),
              url.query == nil, url.fragment == nil, url.user == nil,
              url.path.hasPrefix("/"), !url.path.hasPrefix("//"),
              !url.path.utf8.contains(0), !url.hasDirectoryPath,
              !["alias","webloc","lnk","url","scf","pif"].contains(url.pathExtension.lowercased()),
              url.standardizedFileURL.path == url.path,
              url.resolvingSymlinksInPath().path == url.path,
              let info = try? url.resourceValues(forKeys:[
                .isRegularFileKey, .isSymbolicLinkKey, .isAliasFileKey,
                .isUbiquitousItemKey, .volumeIsLocalKey, .fileSizeKey
              ]), info.isRegularFile == true, info.isSymbolicLink == false,
              info.isAliasFile == false, info.isUbiquitousItem != true,
              info.volumeIsLocal == true, let bytes = info.fileSize,
              bytes >= 0
        else { return nil }
        return Offer(sequence: sequence, name: url.lastPathComponent, size: bytes)
    }
}

// Destination side. Only an authenticated handoff may create a visible bubble.
// Position is display feedback. Never convert coordinates into a destination URL.
struct FileBubble {
    enum Phase: Equatable { case idle, dragging, copying, burst }
    private(set) var phase = Phase.idle
    private(set) var center = CGPoint.zero
    private var active: UUID?

    mutating func take(_ id: UUID, enabledOnBoth: Bool, paired: Bool, stillHeld: Bool,
                       originalCancelled: Bool, at position: CGPoint) {
        guard phase == .idle, enabledOnBoth, paired, stillHeld, originalCancelled else { return }
        active = id
        center = position
        phase = .dragging
    }

    mutating func move(_ id: UUID, to position: CGPoint) {
        guard id == active, phase == .dragging else { return }
        center = position
    }

    mutating func release(_ id: UUID, at position: CGPoint) {
        guard id == active, phase == .dragging else { return }
        center = position
        phase = .copying
    }

    // Called by the native destination's coordinated write completion handler.
    mutating func finished(_ id: UUID, committed: Bool, reducedMotion: Bool = false) {
        guard id == active, phase == .copying else { return }
        if committed && !reducedMotion { phase = .burst }
        else { cancel(id) }
    }

    mutating func cancel(_ id: UUID) {
        guard id == active else { return }
        active = nil
        phase = .idle
    }
}
