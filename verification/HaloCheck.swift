import AppKit

@main struct HaloCheck {
    @MainActor static func main() throws {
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
            let view=FileFeedback(side:side,bounds:CGRect(x:0,y:0,width:1440,height:900),visible:false)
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
