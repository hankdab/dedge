import AppKit
import ApplicationServices
import Darwin

/// A helper writes small, newline-delimited messages and keeps its pipe open
/// for the entire session. Read the bytes that are available in one syscall.
/// Foundation's read(upToCount:) can wait for the full count on a Darwin pipe.
struct FileMessageReader {
    // Keep a private read descriptor so closing a retired session cannot
    // redirect its pending read to the next helper through descriptor reuse.
    private let input: FileHandle
    init(_ pipe: FileHandle) throws {
        let fd = fcntl(pipe.fileDescriptor, F_DUPFD_CLOEXEC, 0)
        guard fd >= 0 else { throw CocoaError(.fileReadUnknown) }
        input = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    }

    func read(_ receive: ([Any]) -> Void) throws {
        var chunk = [UInt8](repeating: 0, count: 8192)
        var pending = Data()
        while true {
            let count = chunk.withUnsafeMutableBytes {
                Darwin.read(input.fileDescriptor, $0.baseAddress!, $0.count)
            }
            if count < 0 && errno == EINTR { continue }
            if count == 0 && pending.isEmpty { return }
            guard count > 0 else { throw CocoaError(.fileReadUnknown) }
            pending.append(contentsOf: chunk.prefix(count))
            while let end = pending.firstIndex(of: 10) {
                let raw = pending[..<end]
                guard !raw.isEmpty, raw.count <= 2048,
                      let frame = try JSONSerialization.jsonObject(with: raw) as? [Any],
                      frame.first is String else { throw CocoaError(.fileReadCorruptFile) }
                pending.removeSubrange(...end)
                receive(frame)
            }
            guard pending.count <= 2048 else { throw CocoaError(.fileReadCorruptFile) }
        }
    }
}

/// Resolve only a Finder object that can supply its own URL. A pointer position is never a path.
/// No Apple Events, screen capture, clipboard inspection or last-selected-folder fallback.
@MainActor enum FinderTarget {
    static func folder(_ url:URL)->URL? {
        guard url.isFileURL,(url.host ?? "").isEmpty,url.query==nil,url.fragment==nil,
              url.path != "/",!url.path.hasPrefix("//"),url.standardizedFileURL.path==url.path,
              url.resolvingSymlinksInPath().path==url.path,
              let info=try? url.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,
                    .isPackageKey,.isAliasFileKey,.volumeIsLocalKey,.isUbiquitousItemKey]),
              info.isDirectory==true,info.isSymbolicLink==false,info.isAliasFile==false,
              info.isPackage != true,info.isUbiquitousItem != true,info.volumeIsLocal==true
        else {return nil}
        return url
    }
    // A selected child can be appended to Finder's path bar. A label is only a
    // consistency check. The destination must be an actual, unambiguous file URL.
    static func pathBarFolder(parent: URL, item: URL, label: String,
                              title: String, selected: Bool) -> URL? {
        guard !selected, !title.isEmpty, title == label,
              parent.isFileURL, (parent.host ?? "").isEmpty, parent.query == nil,
              parent.fragment == nil, !parent.path.hasPrefix("//"),
              parent.path == parent.standardizedFileURL.path,
              item.deletingLastPathComponent().path == parent.path,
              let directory = folder(item),
              directory.lastPathComponent == title ||
                (try? directory.resourceValues(forKeys: [.localizedNameKey]).localizedName) == title
        else { return nil }
        return directory
    }
    struct Surface {
        let owner:pid_t
        let level:CGWindowLevel
        let bounds:CGRect
    }
    // Only reached for an empty Finder view. A missing URL on a folder icon is never a desktop drop.
    static func desktop(_ point:CGPoint,finder:pid_t,surfaces:[Surface],directory:()->URL?)->URL? {
        guard finder>0,let front=surfaces.first(where:{$0.owner==finder && $0.bounds.contains(point)}),
              front.level==CGWindowLevelForKey(.desktopIconWindow),
              let url=directory() else {return nil}
        return folder(url)
    }
    #if !DEDGE_PREVIEW
    private static func desktopAt(_ point:CGPoint,finder:pid_t)->URL? {
        // Window metadata only, never screen pixels. Do not use titles, names or a default path.
        guard let windows=CGWindowListCopyWindowInfo(.optionOnScreenOnly,kCGNullWindowID) as? [[String:Any]] else {return nil}
        var candidates=[Surface]()
        for info in windows {
            guard let pid=info[kCGWindowOwnerPID as String] as? Int32,pid==finder else {continue}
            guard let level=info[kCGWindowLayer as String] as? Int32,
                  let raw=info[kCGWindowBounds as String] as? [String:Any],
                  let bounds=CGRect(dictionaryRepresentation:raw as CFDictionary) else {return nil}
            candidates.append(Surface(owner:pid,level:level,bounds:bounds))
        }
        return desktop(point,finder:finder,surfaces:candidates) {
            let urls=FileManager.default.urls(for:.desktopDirectory,in:.userDomainMask)
            return urls.count==1 ? urls[0] : nil
        }
    }
    static func value(_ element:AXUIElement,_ key:String)->CFTypeRef? {
        var result:CFTypeRef?
        guard AXUIElementCopyAttributeValue(element,key as CFString,&result) == .success else {return nil}
        return result
    }
    static func url(_ element:AXUIElement,_ key:String)->URL? {
        address(value(element,key))
    }
    static func address(_ object:CFTypeRef?)->URL? {
        if let result=object {
            if let address=result as? URL {return address}
            if let raw=result as? String,raw.hasPrefix("file:///") {return URL(string:raw)}
        }
        return nil
    }
    static func element(_ object:CFTypeRef?)->AXUIElement? {
        guard let object,CFGetTypeID(object)==AXUIElementGetTypeID() else {return nil}
        return (object as! AXUIElement)
    }
    // Finder on newer releases can expose AXDocument but return kAXErrorNoValue.
    // Inspect only the path bar beside the exact content scroll area under the
    // pointer. Never search other windows, sidebars, file rows or selected files.
    static func pathBarTarget(_ hit: AXUIElement, window: AXUIElement) -> URL? {
        func role(_ node: AXUIElement) -> String? { value(node, kAXRoleAttribute) as? String }
        func parent(_ node: AXUIElement) -> AXUIElement? { element(value(node, kAXParentAttribute)) }
        func belongs(_ node: AXUIElement) -> Bool {
            guard let owner = element(value(node, kAXWindowAttribute)) else { return false }
            return CFEqual(owner, window)
        }
        func children(_ node: AXUIElement, limit: Int) -> [AXUIElement]? {
            var n = 0
            guard AXUIElementGetAttributeValueCount(node, kAXChildrenAttribute as CFString, &n) == .success,
                  (1...limit).contains(n),
                  let items = value(node, kAXChildrenAttribute) as? [AXUIElement],
                  items.count == n else { return nil }
            return items
        }
        guard role(window) == "AXWindow",
              value(window, kAXSubroleAttribute) as? String == "AXStandardWindow",
              let title = value(window, kAXTitleAttribute) as? String, !title.isEmpty,
              belongs(hit), let kind = role(hit),
              ["AXOutline","AXList","AXTable","AXGrid","AXBrowser","AXScrollArea"].contains(kind),
              let scroll = kind == "AXScrollArea" ? hit : parent(hit),
              role(scroll) == "AXScrollArea", let pane = parent(scroll), role(pane) == "AXSplitGroup",
              let peers = children(pane, limit: 16),
              peers.contains(where: { CFEqual($0, scroll) }) else { return nil }
        let bars = peers.filter { role($0) == "AXList" }
        guard bars.count == 1, let bar = bars.first, belongs(bar),
              value(bar, kAXOrientationAttribute) as? String == kAXHorizontalOrientationValue,
              let components = children(bar, limit: 256), components.count >= 2,
              let last = components.last else { return nil }
        let previous = components[components.count - 2]
        guard role(last) == "AXStaticText", role(previous) == "AXStaticText",
              belongs(previous), belongs(last),
              let parentURL = url(previous, kAXURLAttribute), let itemURL = url(last, kAXURLAttribute),
              let label = value(last, kAXValueAttribute) as? String else { return nil }
        var selected = 0
        let selection = (kind == "AXOutline" || kind == "AXTable") ? kAXSelectedRowsAttribute : kAXSelectedChildrenAttribute
        let selectionResult = AXUIElementGetAttributeValueCount(hit, selection as CFString, &selected)
        guard selectionResult == .success || selectionResult == .noValue || selectionResult == .attributeUnsupported,
              let directory = pathBarFolder(parent: parentURL, item: itemURL, label: label,
                                            title: title, selected: selected != 0),
              let end = children(bar, limit: 256)?.last, CFEqual(last, end),
              url(end, kAXURLAttribute) == itemURL, value(window, kAXTitleAttribute) as? String == title
        else { return nil }
        return directory
    }
    static func backgroundFolder(_ hit: AXUIElement, window: AXUIElement) -> URL? {
        var document: CFTypeRef?
        switch AXUIElementCopyAttributeValue(window, kAXDocumentAttribute as CFString, &document) {
        case .success:
            guard let address = address(document) else { return nil }
            return folder(address)
        case .noValue, .attributeUnsupported:
            return pathBarTarget(hit, window: window)
        default:
            return nil
        }
    }
    static func at(_ point:CGPoint, missingFolder: () -> Void)->URL? {
        guard AXIsProcessTrusted(),let current=CGEvent(source:nil)?.location,
              abs(current.x-point.x)<=1,abs(current.y-point.y)<=1 else {return nil}
        let root=AXUIElementCreateSystemWide()
        var hit:AXUIElement?
        guard AXUIElementCopyElementAtPosition(root,Float(point.x),Float(point.y),&hit) == .success,
              let first=hit else {return nil}
        var pid:pid_t=0
        guard AXUIElementGetPid(first,&pid) == .success,
              NSRunningApplication(processIdentifier:pid)?.bundleIdentifier=="com.apple.finder" else {return nil}
        AXUIElementSetMessagingTimeout(first,0.15)
        let role=value(first,kAXRoleAttribute) as? String ?? ""
        let backgrounds=["AXList","AXTable","AXOutline","AXScrollArea","AXGrid","AXBrowser"]
        // A folder icon/row must expose its own file URL, not just its enclosing window.
        if !backgrounds.contains(role) {
            var object:AXUIElement?=first
            for _ in 0..<5 {
                guard let current=object else {return nil}
                let kind=value(current,kAXRoleAttribute) as? String ?? ""
                if backgrounds.contains(kind) || ["AXWindow","AXApplication","AXToolbar","AXMenu"].contains(kind) {
                    return nil
                }
                if let own=url(current,kAXURLAttribute) {return folder(own)}
                object=element(value(current,kAXParentAttribute))
            }
            return nil
        }
        if let own=url(first,kAXURLAttribute) {return folder(own)}
        if let window=element(value(first,kAXWindowAttribute)),
           value(window,kAXSubroleAttribute) as? String=="AXStandardWindow" {
            if let directory=backgroundFolder(first,window:window) {
                var confirmed:AXUIElement?
                guard AXUIElementCopyElementAtPosition(root,Float(point.x),Float(point.y),&confirmed) == .success,
                      let confirmed,CFEqual(confirmed,first) else {return nil}
                return directory
            }
            // Keep support for systems that expose the actual desktop as a
            // standard window. Only the verified desktop icon layer qualifies.
            if let desktop = desktopAt(point,finder:pid) { return desktop }
            missingFolder()
            return nil
        }
        // Only a verified Finder desktop layer is eligible for the system Desktop directory.
        return desktopAt(point,finder:pid)
    }
    #else
    static func at(_ point:CGPoint, missingFolder: () -> Void)->URL? {nil}
    #endif
}

/// Retain the originating Finder drag. A release is real only in performDragOperation.
/// Exiting/cancelling the strip never becomes a successful transfer.
@MainActor final class DragEdge:NSView {
    private let detector=FileDragDetector(paired:true,localEnabled:true,remoteEnabled:true)
    private var active:Int?
    private var original=0
    private var urls:[String]=[]
    private var ready=false
    private var awaiting:Int?
    private var edgePanel:NSPanel?
    private var side:ScreenSide = .left
    private var displayBounds=CGRect.zero
    var send:(([Any])->Void)?

    func configure(_ side:ScreenSide,_ displayBounds:CGRect) {
        self.side=side;self.displayBounds=displayBounds
        #if !DEDGE_PREVIEW
        registerForDraggedTypes([.fileURL])
        #endif
    }
    private func showStrip() {
        #if !DEDGE_PREVIEW
        if edgePanel != nil {return}
        guard let screen=NSScreen.screens.first else {return}
        let frame=NSRect(x:side == .left ? screen.frame.maxX-5 : screen.frame.minX,
                         y:screen.frame.minY,width:5,height:screen.frame.height)
        let panel=NSPanel(contentRect:frame,styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
        panel.isOpaque=false;panel.backgroundColor=NSColor.clear;panel.hasShadow=false
        panel.isReleasedWhenClosed=false;panel.hidesOnDeactivate=false;panel.level = .floating
        panel.collectionBehavior=[.canJoinAllSpaces,.fullScreenAuxiliary,.ignoresCycle]
        panel.contentView=self
        panel.orderFrontRegardless()
        edgePanel=panel
        #endif
    }
    override func draw(_ rect:NSRect) {
        NSColor(white:0.5,alpha:0.012).setFill()
        rect.fill()
    }
    private func hide() {
        edgePanel?.orderOut(nil);edgePanel?.contentView=nil;edgePanel=nil
    }
    func movement(_ location:CGPoint,dx:Int,dy:Int)->Bool {
        if let active {
            send?(["motion",active,max(-16384,min(16384,dx)),max(-16384,min(16384,dy))])
            return true
        }
        let distance=side == .left ? displayBounds.maxX-location.x : location.x-displayBounds.minX
        if awaiting==nil && distance>=0 && distance<48 && displayBounds.contains(location) {showStrip()}
        else {hide()}
        return false
    }
    func physicalUp() {
        let initial=active
        DispatchQueue.main.asyncAfter(deadline:.now()+0.12) {[weak self] in
            guard let self,self.active==initial else {return}
            if self.active != nil {self.cancel()}
            self.hide()
        }
    }
    func accept(_ seq:Int) {if active==seq {ready=true}}
    func ended(_ seq:Int) {
        if seq==awaiting {awaiting=nil}
        if seq==active {resetDrag();hide()}
    }
    func cancel() {
        if let id=active ?? awaiting {send?(["cancel",id])}
        awaiting=nil
        resetDrag();hide()
    }
    func invalidate() {
        cancel();send=nil;unregisterDraggedTypes()
    }
    private func resetDrag() {
        active=nil;original=0;urls=[];ready=false
    }
    private func paths(_ info:NSDraggingInfo)->[String]? {
        guard let items=info.draggingPasteboard.pasteboardItems,
              detector.metadata(items,sequence:info.draggingSequenceNumber,leftHeld:true,allowed:info.draggingSourceOperationMask) != nil else {return nil}
        let paths=items.compactMap {item->String? in
            guard let raw=item.string(forType:.fileURL) else {return nil}
            return URL(string:raw)?.path
        }
        return paths.count==items.count ? paths : nil
    }
    override func draggingEntered(_ sender:NSDraggingInfo)->NSDragOperation {
        guard awaiting==nil,active==nil,NSEvent.pressedMouseButtons & 1 == 1,
              let selected=paths(sender),let window else {return []}
        let id=Int.random(in:1...Int(Int32.max))
        active=id;original=sender.draggingSequenceNumber;urls=selected;ready=false
        let pos=window.convertPoint(toScreen:sender.draggingLocation)
        let y=Int((max(0,min(1,1-(pos.y-window.frame.minY)/window.frame.height))*10000).rounded())
        send?(["down",id,y,selected.count])
        return .copy
    }
    override func draggingUpdated(_ sender:NSDraggingInfo)->NSDragOperation {
        active != nil && sender.draggingSequenceNumber==original && sender.draggingSourceOperationMask.contains(.copy) ? .copy : []
    }
    override func draggingExited(_ sender:NSDraggingInfo?) {
        if active != nil {cancel()}
    }
    override func prepareForDragOperation(_ sender:NSDraggingInfo)->Bool {
        active != nil && ready && sender.draggingSequenceNumber==original && sender.draggingSourceOperationMask.contains(.copy)
    }
    override func performDragOperation(_ sender:NSDraggingInfo)->Bool {
        guard let active,ready,sender.draggingSequenceNumber==original,
              NSEvent.pressedMouseButtons & 1==0,paths(sender)==urls else {cancel();return false}
        let selected=urls
        awaiting=active;resetDrag()
        send?(["up",active,selected])
        DispatchQueue.main.async {[weak self] in self?.hide()}
        return true
    }
}

@MainActor final class SessionFiles {
    var incomingDrag: ((Bool) -> Void)?
    var landing: ((String,CGPoint,CGRect) -> Void)?
    var invalidateLanding: (() -> Void)?
    private var aiming = false {
        didSet { if aiming != oldValue { incomingDrag?(aiming) } }
    }
    private let receiver:FileFeedback
    private let edge=DragEdge()
    private var pipe:FeaturePipe?
    private var isSource=false
    private let report:(String)->Void
    private let writer=DispatchQueue(label:"dedge.local-drag")
    private let room=DispatchSemaphore(value:128)
    private var retry:DispatchWorkItem?
    private var retries=0
    private var active:Int?
    init(_ side:ScreenSide,bounds:CGRect,report:@escaping (String)->Void) {
        self.report=report
        receiver=FileFeedback(side:side,bounds:bounds,visible:true)
        self.side=side;self.bounds=bounds
    }
    private let side:ScreenSide
    private let bounds:CGRect

    func start(_ endpoint:FeatureEndpoint,source:Bool) throws {
        isSource=source
        let stream=try endpoint.start(source ? "file-source":"file-sink")
        let reader:FileMessageReader
        do { reader=try FileMessageReader(stream.output) }
        catch { stream.stop(); throw error }
        pipe=stream
        DispatchQueue.global(qos:.userInitiated).async {[weak self] in
            do {
                try reader.read { frame in
                    DispatchQueue.main.async {[weak self] in
                        guard let self,self.pipe===stream else {return}
                        self.handle(frame)
                    }
                }
            } catch {}
            DispatchQueue.main.async {[weak self] in
                guard let self,self.pipe===stream else {return}
                self.stop()
                guard self.retries<1 else {self.report("文件通道已停止，未完成的文件已取消。");return}
                self.retries+=1
                let job=DispatchWorkItem {[weak self] in
                    guard let self,self.pipe==nil else {return}
                    do {try self.start(endpoint,source:source)}
                    catch {self.report("请重新连接以启用文件共享。")}
                }
                self.retry=job
                self.report("本次传输已取消，正在恢复文件通道。")
                DispatchQueue.main.asyncAfter(deadline:.now()+0.45,execute:job)
            }
        }
    }
    private func send(_ frame:[Any]) {
        guard let pipe else {return}
        guard room.wait(timeout:.now()) == .success else {stop();report("拖动事件过多，已取消传输。");return}
        writer.async {[room] in
            defer {room.signal()}
            guard var data=try? JSONSerialization.data(withJSONObject:frame),data.count<=8*1024*1024 else {return}
            data.append(10)
            try? pipe.input.write(contentsOf:data)
        }
    }
    func motion(_ pos:CGPoint,dx:Int,dy:Int)->Bool {isSource && pipe != nil && edge.movement(pos,dx:dx,dy:dy)}
    func up() {if isSource {edge.physicalUp()}}
    func cancel() {
        aiming=false
        if isSource {edge.cancel()}
        if let id=active {send(["cancel",id]);receiver.clear(id);active=nil}
    }
    #if DEDGE_PREVIEW
    var testDestination: URL?
    func simulate(_ frame:[Any]) { handle(frame) }
    #endif
    private func handle(_ e:[Any]) {
        guard let op=e.first as? String else {return}
        if op=="connected" {
            if retries>0 {report("文件通道已恢复，可重新拖动。")}
            else {report(isSource ? "拖文件已就绪 · Mac 到 Windows" : "拖文件已就绪 · Windows 到 Mac")}
            if isSource {
                edge.configure(side,bounds)
                edge.send={[weak self] event in self?.send(event)}
            }
            return
        }
        guard e.count>=2,let id=e[1] as? Int else {return}
        if op=="armed" || op=="show" {retries=0}
        if isSource {
            if op=="armed" {edge.accept(id)}
            if op=="stop" {edge.ended(id)}
            return
        }
        if op=="show",e.count==4,let y=e[2] as? Int,let count=e[3] as? Int,
           receiver.start(id,y:y,count:count) {
            active=id
            aiming=true
            report("拖入 Finder 文件夹或桌面后松手")
            send(["ready",id])
            return
        }
        guard let active,active==id else {return}
        switch op {
        case "move":
            guard e.count==4,let dx=e[2] as? Int,let dy=e[3] as? Int else {return}
            receiver.move(id,dx:dx,dy:dy)
        case "release":
            guard let point=receiver.release(id) else {
                cancel();report("请往 Mac 屏幕里面多拖一点再松手。");return
            }
            let genericHint = "请松手在可识别的桌面或 Finder 文件夹内。"
            #if DEDGE_PREVIEW
            guard let folder=testDestination else {cancel();report(genericHint);return}
            #else
            var hint=genericHint
            let target = FinderTarget.at(point) {
                hint = "无法确认目录。请在访达显示路径栏，取消选中后再拖入。"
            }
            guard let folder=target,
                  let current=CGEvent(source:nil)?.location,abs(current.x-point.x)<=1,abs(current.y-point.y)<=1 else {
                cancel();report(hint);return
            }
            #endif
            if e.count==3,let ticket=e[2] as? String {landing?(ticket,point,bounds)}
            aiming=false
            report("正在准备复制…")
            send(["folder",id,folder.path])
        case "progress":
            guard e.count==8,let total=e[2] as? Int64,let written=e[3] as? Int64,
                  let count=e[4] as? Int,let done=e[5] as? Int,let skipped=e[6] as? Int,let percent=e[7] as? Int else {return}
            if written==0 && done==0 && skipped==0 {report("正在复制 \(count) 项…")}
            receiver.progress(id,total:total,written:written,count:count,done:done,skipped:skipped,percent:percent)
        case "finish":
            guard e.count==4,let done=e[2] as? Int,let skipped=e[3] as? Int else {return}
            receiver.finish(id,complete:skipped==0 && done>0)
            self.active=nil
            report(skipped>0 ? "已复制 \(done) 项，跳过 \(skipped) 个同名文件。" : "已复制 \(done) 项。")
        case "space":
            aiming=false;receiver.clear(id);self.active=nil
            report("目标磁盘空间不足，本次未复制。")
        case "stop":
            let message=aiming ? "已取消拖动。" : "本次复制已取消，已复制的文件会保留。"
            aiming=false;receiver.clear(id);self.active=nil
            report(message)
        default:break
        }
    }
    func stop() {
        invalidateLanding?()
        aiming=false
        retry?.cancel();retry=nil
        edge.invalidate();receiver.clear();active=nil
        let old=pipe;pipe=nil;old?.stop()
    }
}
