import AppKit
import Foundation

@main
struct PrivateBoardChecks {
    static func require(_ condition: Bool, _ problem: String) {
        if !condition {
            FileHandle.standardError.write(Data((problem+"\n").utf8))
            exit(1)
        }
    }

    @MainActor static func main() throws {
        let args = CommandLine.arguments
        guard args.count == 4, args[1] == "image",
              let w = Int(args[2]), let h = Int(args[3]), ClipboardPixels.supported(w,h)
        else { exit(2) }
        let bytes = FileHandle.standardInput.readDataToEndOfFile()
        guard let pixels = ClipboardPixels(w,h,bytes), let item = pixels.item() else { exit(3) }
        let board = NSPasteboard.withUniqueName()
        defer { board.releaseGlobally() }
        let port = ClipboardPort(board)
        require(port.beginReceive() == nil, "default off")
        port.setEnabled(true)
        let token = port.beginReceive()!
        require(port.publish(item, for: token), "native publish")
        require(!port.publish(item, for: token), "consumed ticket")
        require(port.nextImage() == nil, "echo")
        require(board.data(forType: .png) != nil && board.data(forType: .tiff) != nil, "image types")
        require(board.data(forType: .fileURL) == nil, "unexpected file URL")
        let images = board.readObjects(forClasses: [NSImage.self], options: nil)
        require(images?.count == 1 && (images?[0] as? NSImage)?.isValid == true, "AppKit image paste")
        let token2 = port.beginReceive()!
        board.clearContents()
        require(board.writeObjects([pixels.item()!]), "simulate local copy")
        require(!port.publish(pixels.item()!, for: token2), "stale remote image")
        guard let result = port.nextImage() else { require(false, "PNG extraction"); return }
        require(result.width == w && result.height == h, "dimensions")
        let tiffItem = NSPasteboardItem()
        tiffItem.setData(board.data(forType: .tiff)!, forType: .tiff)
        board.clearContents()
        require(board.writeObjects([tiffItem]), "local TIFF")
        require(port.nextImage()?.rgba == result.rgba, "TIFF extraction")
        let old = port.beginReceive()!
        port.setEnabled(false)
        port.setEnabled(true)
        require(!port.publish(pixels.item()!, for: old), "old session")
        require(port.nextImage() == nil, "backfill")
        for marker in [NSPasteboard.PasteboardType.fileURL, .init("org.nspasteboard.ConcealedType")] {
            let marked = pixels.item()!
            marked.setString("synthetic", forType: marker)
            board.clearContents()
            require(board.writeObjects([marked]), "marked local fixture")
            require(port.nextImage() == nil, "sensitive or file-based item")
        }
        FileHandle.standardOutput.write(result.rgba)
    }
}
