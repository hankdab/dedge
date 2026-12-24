import AppKit
import ImageIO

// AppKit boundary for the isolated candidate. The caller owns the pasteboard
// and supplies a fresh session. No polling, global board or filesystem access.
struct ClipboardPixels {
    let width: Int
    let height: Int
    let rgba: Data

    static func supported(_ w: Int, _ h: Int) -> Bool {
        (1...8192).contains(w) && (1...8192).contains(h) && w * h <= 16_777_216
    }

    init?(_ w: Int, _ h: Int, _ bytes: Data) {
        guard Self.supported(w,h), bytes.count == w * h * 4 else { return nil }
        width = w
        height = h
        rgba = bytes
    }

    func item() -> NSPasteboardItem? {
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width,
            pixelsHigh: height, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
            isPlanar: false, colorSpaceName: .deviceRGB, bitmapFormat: .alphaNonpremultiplied,
            bytesPerRow: width*4, bitsPerPixel: 32), let ptr = rep.bitmapData else { return nil }
        rgba.copyBytes(to: ptr, count: rgba.count)
        guard let png = rep.representation(using: .png, properties: [:]) else { return nil }
        let item = NSPasteboardItem()
        guard item.setData(png, forType: .png) else { return nil }
        if let tiff = rep.representation(using: .tiff, properties: [:]) {
            item.setData(tiff, forType: .tiff)
        }
        return item
    }

    static func read(_ item: NSPasteboardItem) -> ClipboardPixels? {
        guard let type = item.availableType(from: [.png, .tiff]),
              let data = item.data(forType: type) else {return nil}
        return read(data,type:type)
    }
    static func read(_ data:Data,type:NSPasteboard.PasteboardType)->ClipboardPixels? {
        guard data.count <= 68*1024*1024,
              let src = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetType(src) as String? == type.rawValue,
              CGImageSourceGetCount(src) == 1,
              let info = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [String: Any],
              let w = info[kCGImagePropertyPixelWidth as String] as? Int,
              let h = info[kCGImagePropertyPixelHeight as String] as? Int,
              supported(w,h), (info[kCGImagePropertyOrientation as String] as? Int ?? 1) == 1,
              let cg = CGImageSourceCreateImageAtIndex(src, 0, nil),
              cg.width == w, cg.height == h,
              let space = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
        var bytes = Data(count: w*h*4)
        let ok = bytes.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) -> Bool in
            let format = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
            guard let ctx = CGContext(data: raw.baseAddress, width: w, height: h,
                bitsPerComponent: 8, bytesPerRow: w*4, space: space, bitmapInfo: format)
            else { return false }
            ctx.setBlendMode(.copy)
            ctx.draw(cg, in: CGRect(x:0,y:0,width:w,height:h))
            for i in stride(from:0, to:raw.count, by:4) {
                let alpha = Int(raw[i+3])
                if alpha > 0 && alpha < 255 {
                    for j in i..<(i+3) {
                        raw[j] = UInt8(clamping: (Int(raw[j])*255 + alpha/2)/alpha)
                    }
                }
            }
            return true
        }
        return ok ? ClipboardPixels(w,h,bytes) : nil
    }
}

@MainActor
final class ClipboardPort {
    private let board: NSPasteboard
    private var seen: Int
    private var enabled = false
    private var epoch = UUID()
    struct Ticket {
        fileprivate let epoch: UUID
        fileprivate let count: Int
    }

    init(_ board: NSPasteboard) {
        self.board = board
        seen = board.changeCount
    }

    func setEnabled(_ value: Bool) {
        enabled = value
        epoch = UUID()
        seen = board.changeCount  // no backfill after enabling or reconnecting
    }

    func unchanged()->Bool {enabled && board.changeCount==seen}

    func beginReceive() -> Ticket? {
        guard unchanged() else { return nil }
        return Ticket(epoch: epoch, count: seen)
    }

    func publish(_ item: NSPasteboardItem, for ticket: Ticket) -> Bool {
        guard enabled, ticket.epoch == epoch, board.changeCount == ticket.count,
              (item.types.contains(.png) && item.types.allSatisfy({ $0 == .png || $0 == .tiff })) ||
              (item.types == [.string] && item.string(forType:.string).map(ClipValue.textAllowed) == true)
        else { return false }
        board.clearContents()
        let result = board.writeObjects([item])
        seen = board.changeCount
        return result
    }

    func nextImage() -> ClipboardPixels? {
        if case .image(let value)=nextValue() {return value}
        return nil
    }
    enum Snapshot {
        case text(String)
        case image(Data,NSPasteboard.PasteboardType)
        func decode()->ClipValue? {
            switch self {
            case .text(let message):return .text(message)
            case .image(let data,let type):
                return ClipboardPixels.read(data,type:type).map(ClipValue.image)
            }
        }
    }
    func nextValue() -> ClipValue? {nextSnapshot()?.decode()}
    func nextSnapshot() -> Snapshot? {
        guard enabled else {return nil}
        let current=board.changeCount
        guard current != seen else {return nil}
        seen=current
        let rejected = [NSPasteboard.PasteboardType.fileURL,
            .init("org.nspasteboard.ConcealedType"), .init("org.nspasteboard.TransientType"),
            .init("org.nspasteboard.AutoGeneratedType"), .init("com.apple.pasteboard.promised-file-url"),
            .init("NSFilenamesPboardType"), .init("com.apple.pasteboard.promised-file-content-type"),
            .init("com.agilebits.onepassword"), .init("com.typeit4me.clipping")]
        guard let items = board.pasteboardItems, items.count == 1,
              items[0].types.allSatisfy({ !rejected.contains($0) })
        else { return nil }
        let item=items[0]
        if let type=item.availableType(from:[.png,.tiff]) {
            guard let raw=item.data(forType:type),raw.count<=68*1024*1024,board.changeCount==seen else {return nil}
            return .image(raw,type)
        }
        if let text=item.string(forType:.string),ClipValue.textAllowed(text),board.changeCount==seen {
            return .text(text)
        }
        return nil
    }
}
