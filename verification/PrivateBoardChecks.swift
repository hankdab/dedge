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
        if args.count==2 && args[1]=="large-stream" {
            let board=NSPasteboard.withUniqueName()
            defer {board.releaseGlobally()}
            let port=SessionClipboard(board) {exit(9)}
            try port.attach(FeaturePipe(Process(),.standardInput,.standardOutput))
            let deadline=Date(timeIntervalSinceNow:10)
            var ready=false
            while Date()<deadline {
                RunLoop.main.run(until:Date(timeIntervalSinceNow:0.003))
                if !ready {
                    if board.string(forType:.string)=="prepare" {
                        board.clearContents()
                        require(board.setString("ready",forType:.string),"response")
                        ready=true
                    }
                    continue
                }
                guard let item=board.pasteboardItems?.first,let png=item.data(forType:.png) else {continue}
                require(item.data(forType:.tiff) != nil && item.data(forType:.fileURL)==nil,"native screenshot types")
                let paste=board.readObjects(forClasses:[NSImage.self],options:nil)
                require(paste?.count==1 && (paste?.first as? NSImage)?.isValid==true,"private image paste")
                guard let image=ClipboardPixels.read(item) else {exit(8)}
                require(image.width==1920 && image.height==1080,"native screenshot dimensions")
                // A new copy on the same isolated pasteboard travels back to the Windows adapter.
                board.clearContents()
                require(board.setData(png,forType:.png),"return screenshot")
                let until=Date(timeIntervalSinceNow:0.5)
                while Date()<until {RunLoop.main.run(until:Date(timeIntervalSinceNow:0.005))}
                return
            }
            require(false,"large private pasteboard timeout")
            return
        }
        if args.count==2 && args[1]=="stream" {
            let board=NSPasteboard.withUniqueName()
            defer {board.releaseGlobally()}
            board.clearContents()
            board.setString("do not backfill",forType:.string)
            let port=SessionClipboard(board) { exit(7) }
            try port.attach(FeaturePipe(Process(),.standardInput,.standardOutput))
            let deadline=Date(timeIntervalSinceNow:6)
            var sent=false
            while Date()<deadline {
                RunLoop.main.run(until:Date(timeIntervalSinceNow:0.01))
                if !sent,let item=board.pasteboardItems?.first,let pixels=ClipboardPixels.read(item) {
                    require(pixels.width==3 && pixels.height==2 && pixels.rgba==Data(Array(repeating:[UInt8(30),60,120,255],count:6).flatMap{$0}),"Win bitmap")
                    require(board.data(forType:.png) != nil && board.data(forType:.tiff) != nil,"AppKit native types")
                    board.clearContents()
                    board.setString("来自 Mac 的文字 🧭",forType:.string)
                    sent=true
                    let flushUntil=Date(timeIntervalSinceNow:0.20)
                    while Date()<flushUntil {RunLoop.main.run(until:Date(timeIntervalSinceNow:0.01))}
                    return
                }
            }
            require(false,"private pasteboard timeout")
            return
        }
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
        require(port.beginReceive()==nil,"unpolled local change must not be overwritten")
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
        let message="双端剪贴板\nΔ 🌍"
        let next=port.beginReceive()!
        require(port.publish(ClipValue.text(message).item()!,for:next),"text publish")
        require(board.string(forType:.string)==message && port.nextValue()==nil,"text roundtrip and echo")
        board.clearContents()
        board.setString("local",forType:.string)
        if case .text("local")=port.nextValue() {} else {require(false,"read plain text")}
        require(ClipValue.text(String(repeating:"a",count:65537)).item()==nil,"oversized text")
        FileHandle.standardOutput.write(result.rgba)
    }
}
