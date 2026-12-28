import AppKit

@main struct HaloCheck {
    /// Require the ready message while the writer is still open. A fill-or-EOF
    /// read would stall both sides of a real drag until the offer times out.
    static func checkOpenFilePipe() throws {
        let pipe = Pipe()
        let input = try FileMessageReader(pipe.fileHandleForReading)
        try pipe.fileHandleForReading.close()
        let output = pipe.fileHandleForWriting
        let delivered = DispatchSemaphore(value: 0)
        let eof = DispatchSemaphore(value: 0)
        DispatchQueue.global(qos: .userInitiated).async {
            var messages = [String]()
            do {
                try input.read { frame in
                    messages.append(frame[0] as! String)
                    delivered.signal()
                }
                if messages == ["connected", "show", "move", "release"] { eof.signal() }
            } catch { return }
        }
        func expectFrame() throws {
            guard delivered.wait(timeout: .now() + 1) == .success else {
                try? output.close()
                throw CocoaError(.fileReadUnknown)
            }
        }
        let started = ProcessInfo.processInfo.systemUptime
        try output.write(contentsOf: Data("[\"connected\"]\n".utf8))
        try expectFrame()
        let ms = Int((ProcessInfo.processInfo.systemUptime - started) * 1000)
        try output.write(contentsOf: Data("[\"sh".utf8))
        precondition(delivered.wait(timeout: .now() + 0.025) == .timedOut)
        try output.write(contentsOf: Data("ow\",8,4000,1]\n[\"move\",8,-52,0]\n[\"release\",8]\n".utf8))
        for _ in 0..<3 { try expectFrame() }
        try output.close()
        precondition(eof.wait(timeout: .now() + 1) == .success)

        // A partial, malformed or oversized line must not reach the UI.
        for bad in ["[\"show\"", "false\n", "[9]\n", "\n", String(repeating:"x", count:2049)] {
            let fixture = Pipe()
            let reader = try FileMessageReader(fixture.fileHandleForReading)
            try fixture.fileHandleForWriting.write(contentsOf: Data(bad.utf8))
            try fixture.fileHandleForWriting.close()
            do {
                try reader.read { _ in preconditionFailure("accepted invalid file frame") }
                preconditionFailure("invalid file pipe was clean EOF")
            } catch {}
        }
        print("File pipe passed: ready in \(ms) ms before EOF, split and coalesced messages, rejected invalid frames.")
    }

    @MainActor static func main() throws {
        try checkOpenFilePipe()
        _=NSApplication.shared
        let root=FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
            .appendingPathComponent(UUID().uuidString,isDirectory:true)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
        defer {try? FileManager.default.removeItem(at:root)}
        let local=root.appendingPathComponent("item")
        try Data("not a directory".utf8).write(to:local)
        precondition(FinderTarget.folder(root)?.path==root.path)
        precondition(FinderTarget.folder(local)==nil)
        precondition(FinderTarget.folder(URL(string:"https://example.invalid")!)==nil)
        let point=CGPoint(x:50,y:60)
        let rect=CGRect(x:0,y:0,width:100,height:100)
        let icons=FinderTarget.Surface(owner:100,level:CGWindowLevelForKey(.desktopIconWindow),bounds:rect)
        let foreground=FinderTarget.Surface(owner:100,level:CGWindowLevelForKey(.normalWindow),bounds:rect)
        let missing=CGPoint(x:101,y:60)
        precondition(FinderTarget.desktop(point,finder:100,surfaces:[icons],directory:{root})?.path==root.path)
        precondition(FinderTarget.desktop(point,finder:100,surfaces:[icons],directory:{local})==nil)
        precondition(FinderTarget.desktop(point,finder:100,surfaces:[icons],directory:{nil})==nil)
        for (pid,location,windows) in [(Int32(100),point,[foreground,icons]),(101,point,[icons]),(100,missing,[icons]),(100,point,[])] {
            precondition(FinderTarget.desktop(location,finder:pid,surfaces:windows,directory:{
                preconditionFailure("ambiguous target must not read the desktop location")
            })==nil)
        }
        for side in [ScreenSide.left,.right] {
            let display=CGRect(x:0,y:0,width:1440,height:900)
            var reports=[String](),aiming=[Bool]()
            let session=SessionFiles(side,bounds:display) {reports.append($0)}
            session.incomingDrag={aiming.append($0)}
            session.simulate(["connected"])
            precondition(reports.last?.contains("Windows 到 Mac")==true)
            session.simulate(["show",7,5000,1])
            session.simulate(["stop",8])
            precondition(aiming==[true])
            session.simulate(["release",7])
            precondition(aiming==[true,false] && reports.last?.contains("多拖一点")==true)
            session.simulate(["show",9,5000,1])
            session.simulate(["move",9,side == .left ? -80:80,0])
            session.simulate(["release",9])
            precondition(aiming==[true,false,true,false] && reports.last?.contains("Finder")==true)
            session.simulate(["show",10,5000,1])
            session.stop()
            precondition(aiming==[true,false,true,false,true,false])
            let view=FileFeedback(side:side,bounds:display,visible:false)
            precondition(!view.start(1,y:10001,count:3))
            precondition(view.start(2,y:5000,count:7))
            precondition(view.release(2)==nil)
            view.move(2,dx:side == .left ? -660:660,dy:-110)
            let p=view.position
            precondition(view.release(2)==p && view.halo.copy)
            view.move(2,dx:40,dy:60)
            precondition(view.position==p)
            view.progress(2,total:80000000,written:47200000,count:7,done:4,skipped:0,percent:59)
            precondition(view.halo.big && !view.halo.bar.isHidden && view.halo.bar.doubleValue==59)
            if side == .left,CommandLine.arguments.count==2 {
                let frame=view.halo.bounds
                let window=NSWindow(contentRect:frame,styleMask:.borderless,backing:.buffered,defer:false)
                window.contentView=view.halo
                view.halo.layoutSubtreeIfNeeded()
                guard let bitmap=view.halo.bitmapImageRepForCachingDisplay(in:frame) else {fatalError()}
                view.halo.cacheDisplay(in:frame,to:bitmap)
                try bitmap.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
            }
            view.finish(3,complete:true)
            precondition(view.halo.burst==nil && view.halo.copy)
            view.finish(2,complete:true)
            precondition(view.halo.reduced || view.halo.burst != nil)
            view.clear()
            precondition(view.start(3,y:5010,count:1))
            view.move(3,dx:side == .left ? -50:50,dy:0)
            precondition(view.release(3) != nil)
            view.finish(3,complete:false)
            precondition(view.halo.burst==nil && !view.halo.copy)
        }
        print("Mac feedback, exact local folder, mirrored drag, progress, cancellation and success passed. No OS drag.")
    }
}
