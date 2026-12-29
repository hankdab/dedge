import AppKit
import CoreGraphics
import Network
import Foundation

struct ReturnMotion {
    private var away=false
    mutating func observe(_ predictedX:CGFloat, dx:Int, display:CGRect, side:ScreenSide, permitted:Bool)->Bool {
        let inward=side.inward(predictedX,display)
        if inward>=5 { away=true }
        return permitted && away && side.outward(dx) && inward<0
    }
}
final class InputSink {
    var side:ScreenSide = .left
    static let keys:[Int:CGKeyCode] = [
        65:0,83:1,68:2,70:3,72:4,71:5,90:6,88:7,67:8,86:9,66:11,81:12,87:13,69:14,82:15,89:16,84:17,
        49:18,50:19,51:20,52:21,54:22,53:23,187:24,57:25,55:26,189:27,56:28,48:29,221:30,79:31,85:32,
        219:33,73:34,80:35,13:36,76:37,74:38,222:39,75:40,186:41,220:42,188:43,191:44,78:45,77:46,
        190:47,9:48,32:49,192:50,8:51,27:53,91:55,92:54,160:56,20:57,164:58,162:59,161:60,165:61,163:62,
        113:120,114:99,115:118,116:96,117:97,118:98,119:100,120:101,121:109,122:103,112:122,
        36:115,35:119,33:116,34:121,46:117,37:123,39:124,40:125,38:126,
        96:82,97:83,98:84,99:85,100:86,101:87,102:88,103:89,104:91,105:92,106:67,107:69,109:78,110:65,111:75]
    static let mods:[CGKeyCode:CGEventFlags] = [
        56:.maskShift,60:.maskShift,59:.maskControl,62:.maskControl,58:.maskAlternate,61:.maskAlternate,55:.maskCommand,54:.maskCommand]
    private let singleScreen: Bool
    private let displayBounds: () -> CGRect
    private let returnCursor: MacReturnCursor?
    private let postEvent: (CGEvent) -> Void
    private let pointerPosition: () -> CGPoint?
    private let clock: () -> Double
    private struct Landing {
        let key: String, point: CGPoint, display: CGRect, expires: Double
    }
    private var landing: Landing?
    init(singleScreen:Bool = false, displayBounds:@escaping ()->CGRect = {CGDisplayBounds(CGMainDisplayID())},
         returnCursor:MacReturnCursor? = nil,
         pointerPosition:@escaping ()->CGPoint? = {CGEvent(source:nil)?.location},
         clock:@escaping ()->Double = {ProcessInfo.processInfo.systemUptime},
         postEvent:@escaping (CGEvent)->Void = {$0.post(tap:.cghidEventTap)}) {
        self.singleScreen=singleScreen
        self.displayBounds=displayBounds
        self.returnCursor=singleScreen ? nil : returnCursor
        self.postEvent=postEvent
        self.pointerPosition=pointerPosition
        self.clock=clock
    }
    private var bounds:CGRect = .zero
    private var loc:CGPoint = .zero
    private var active = false
    private var filePointer = false
    var targetChanged: ((Bool) -> Void)?
    private var edge = ReturnMotion()
    private var keys = Set<CGKeyCode>(), buttons = Set<Int>()
    private var click:[Int:(Double,CGPoint,Int)] = [:]
    private var scrollX = 0, scrollY = 0
    private var now:Double { ProcessInfo.processInfo.systemUptime }
    private var flags:CGEventFlags { keys.reduce(CGEventFlags()) {$0.union(Self.mods[$1] ?? [])} }

    private func returnToWindows(atEdge point: CGPoint? = nil) {
        guard active else { return }
        release()
        returnCursor?.park(atEdge: point)
        targetChanged?(false)
    }
    // The exact point stays on this Mac. Only the matching one-use gesture
    // from the paired input stream may continue here after a physical drop.
    func prepareDrop(_ key:String,at point:CGPoint,display:CGRect) {
        guard !singleScreen,!active,filePointer,display==displayBounds(),display.contains(point),
              key.utf8.count==32,key.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else {return}
        landing=Landing(key:key,point:point,display:display,expires:clock()+0.25)
        DispatchQueue.main.asyncAfter(deadline:.now()+0.25) { [weak self] in
            guard let self,self.landing?.key==key else {return}
            self.cancelDrop()
        }
    }
    private func stillAt(_ point:CGPoint)->Bool {
        guard let current=pointerPosition() else {return false}
        return abs(current.x-point.x)<=1 && abs(current.y-point.y)<=1
    }
    func cancelDrop() {
        guard let previous=landing else {return}
        landing=nil
        if !active && !filePointer && stillAt(previous.point) {returnCursor?.park()}
    }
    // A released drag is independent of a copy or its animation. Avoid a
    // hide/show flicker between the two matched channels.
    func incomingFile(_ moving: Bool) {
        guard !singleScreen, !active, moving != filePointer else { return }
        filePointer = moving
        if moving { landing=nil;returnCursor?.restore() }
        else if landing==nil { returnCursor?.park() }
    }
    func revealPointer() { returnCursor?.restore() }
    func release() {
        landing=nil
        filePointer=false
        revealPointer()
        for button in buttons.sorted() { mouseButton(button,false) }
        for key in keys.sorted() { keyEvent(key,false) }
        active=false; click.removeAll(); scrollX=0; scrollY=0
    }
    private func send(_ e:CGEvent?) {
        guard let e else { return }
        e.flags=flags; postEvent(e)
    }
    private func mouse(_ t:CGEventType,_ bid:Int=0,_ count:Int?=nil) {
        let b:CGMouseButton = [.left,.right,.center][bid]
        let e=CGEvent(mouseEventSource:nil,mouseType:t,mouseCursorPosition:loc,mouseButton:b)
        if let count { e?.setIntegerValueField(.mouseEventClickState,value:Int64(count)) }
        send(e)
    }
    private func mouseButton(_ n:Int,_ down:Bool) {
        let table:[(CGEventType,CGEventType)] = [(.leftMouseDown,.leftMouseUp),(.rightMouseDown,.rightMouseUp),(.otherMouseDown,.otherMouseUp)]
        if down {
            var count=1
            if let old=click[n], now-old.0<=NSEvent.doubleClickInterval, abs(loc.x-old.1.x)<5, abs(loc.y-old.1.y)<5 { count=old.2+1 }
            click[n]=(now,loc,min(count,3));buttons.insert(n)
        } else {
            guard buttons.remove(n) != nil else { return }
        }
        mouse(down ? table[n].0 : table[n].1,n,click[n]?.2 ?? 1)
    }
    private func keyEvent(_ key:CGKeyCode,_ down:Bool) {
        let repeatDown=down && keys.contains(key)
        if down { keys.insert(key) } else { guard keys.remove(key) != nil else { return } }
        let e=CGEvent(keyboardEventSource:nil,virtualKey:key,keyDown:down)
        if Self.mods[key] != nil { e?.type = .flagsChanged }
        if repeatDown { e?.setIntegerValueField(.keyboardEventAutorepeat,value:1) }
        send(e)
    }
    func apply(_ e:[Any]) -> Int? {
        guard let op=e.first as? String else {return nil}
        if op=="drop-enter",e.count==3,let key=e[1] as? String,
           let fallback=e[2] as? Int,(0...10000).contains(fallback) {
            guard !active else {return nil}
            guard !singleScreen,!filePointer,let pending=landing,pending.key==key,
                  clock()<pending.expires,pending.display==displayBounds(),stillAt(pending.point)
            else {cancelDrop();return fallback}
            release()
            bounds=pending.display;loc=pending.point
            active=true;edge=ReturnMotion()
            _=edge.observe(loc.x,dx:0,display:bounds,side:side,permitted:false)
            // The cursor is already at the release point. No synthetic click,
            // button-up or edge warp is needed to resume ordinary motion.
            targetChanged?(true)
            return nil
        }
        if op=="enter",e.count==2,let v=e[1] as? Int,(0...10000).contains(v) {
            release(); bounds=displayBounds()
            guard bounds.width>=200,bounds.height>=200 else{return nil}
            loc=CGPoint(x:singleScreen ? bounds.midX : side.startX(bounds),y:bounds.minY+(bounds.height-1)*CGFloat(v)/10000)
            active=true; edge=ReturnMotion(); mouse(.mouseMoved)
            targetChanged?(true)
            return nil
        }
        if op=="leave" { cancelDrop();returnToWindows(); return nil }
        guard active else {return nil}
        switch op {
        case "move":
            guard e.count==3,let dx=e[1] as? Int,let dy=e[2] as? Int,(-16384...16384).contains(dx),(-16384...16384).contains(dy) else {return nil}
            let nextX=loc.x+CGFloat(dx)
            loc.x=max(bounds.minX,min(bounds.maxX-1,nextX))
            loc.y=max(bounds.minY,min(bounds.maxY-1,loc.y+CGFloat(dy)))
            if !singleScreen && edge.observe(nextX,dx:dx,display:bounds,side:side,permitted:buttons.isEmpty) {
                let point=Int(((loc.y-bounds.minY)/(bounds.height-1)*10000).rounded())
                // Preserve the clamped edge and return height without posting
                // another move into an application we have just stopped controlling.
                returnToWindows(atEdge: loc)
                return point
            }
            if let b=buttons.min() {mouse([.leftMouseDragged,.rightMouseDragged,.otherMouseDragged][b],b)}
            else {mouse(.mouseMoved)}
        case "button":
            if e.count==3,let n=e[1] as? Int,(0...2).contains(n),let down=e[2] as? Bool {mouseButton(n,down)}
        case "key":
            if e.count==4,let vk=e[1] as? Int,let ext=e[2] as? Bool,let down=e[3] as? Bool,
               let code=(vk==13 && ext) ? 76 : Self.keys[vk] {keyEvent(code,down)}
        case "wheel":
            if e.count==3,let y=e[1] as? Int,let x=e[2] as? Int,(-12000...12000).contains(x),(-12000...12000).contains(y) {
                scrollY+=y;scrollX+=x
                let vy=scrollY/120, vx=scrollX/120;scrollY%=120;scrollX%=120
                if vx != 0 || vy != 0 {send(CGEvent(scrollWheelEvent2Source:nil,units:.line,wheelCount:2,wheel1:Int32(vy),wheel2:Int32(vx),wheel3:0))}
            }
        default: break
        }
        return nil
    }
}

private struct ConnectionSettings:Codable, Equatable {
    var host=""
    var local=""
    var pairingPath:String?=nil
    var onboardingDismissed:Bool?=nil
    var sharing:SharingPlan?=nil

    var automaticLocal:Bool?=nil
    static func isPrivate(_ value:String)->Bool {LocalIPv4.allowed(value)}

    var valid:Bool {
        let pairValid=(host.isEmpty && local.isEmpty) ||
            (host != local && Self.isPrivate(host) && Self.isPrivate(local))
        return pairValid && (pairingPath?.hasPrefix("/") ?? true)
    }
}

private struct ConnectionPreferences {
    let file:URL
    func load() throws -> ConnectionSettings {
        let data:Data
        do {data=try Data(contentsOf:file)}
        catch let error as CocoaError where error.code == .fileReadNoSuchFile {return ConnectionSettings()}
        guard data.count<=65536 else {throw CocoaError(.fileReadCorruptFile)}
        let settings=try JSONDecoder().decode(ConnectionSettings.self,from:data)
        guard settings.valid else {throw CocoaError(.fileReadCorruptFile)}
        return settings
    }
    func save(_ settings:ConnectionSettings) throws {
        guard settings.valid else {throw CocoaError(.fileWriteInvalidFileName)}
        _=try load()  // A damaged existing settings file is not overwritten.
        try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
        let encoded=try JSONEncoder().encode(settings)
        var existing:[String:Any]=[:]
        if FileManager.default.fileExists(atPath:file.path) {
            existing=try JSONSerialization.jsonObject(with:Data(contentsOf:file)) as? [String:Any] ?? [:]
        }
        let current=try JSONSerialization.jsonObject(with:encoded) as! [String:Any]
        for key in ["host","local","pairingPath","onboardingDismissed","sharing","automaticLocal"] {existing[key]=current[key]}
        let merged=try JSONSerialization.data(withJSONObject:existing,options:[.sortedKeys])
        guard merged.count<=65536 else {throw CocoaError(.fileWriteUnknown)}
        try merged.write(to:file,options:.atomic)
    }
}

final class Surface:NSView {
    override var isOpaque:Bool { true }
    override func draw(_ dirtyRect:NSRect) {
        NSColor.windowBackgroundColor.setFill()
        NSBezierPath(rect:dirtyRect).fill()
    }
}
private enum LinkState {
    case idle, verifying, paired, paused, error, permission
    var label:String {
        switch self {
        case .idle:return "未连接"
        case .verifying:return "正在验证"
        case .paired:return "已连接"
        case .paused:return "已暂停"
        case .error:return "连接未完成"
        case .permission:return "需要设备控制权限"
        }
    }
    var symbol:String {
        switch self {
        case .idle:return "circle.dashed"
        case .verifying:return "arrow.triangle.2.circlepath"
        case .paired:return "lock.shield"
        case .paused:return "pause.circle"
        case .error:return "exclamationmark.circle"
        case .permission:return "hand.raised"
        }
    }
    var color:NSColor {
        switch self {
        case .paired:return .systemGreen
        case .error,.permission:return .systemOrange
        case .verifying:return .controlAccentColor
        default:return .secondaryLabelColor
        }
    }
}

@MainActor
final class App: NSObject, NSApplicationDelegate, NSComboBoxDelegate {
    let title="dedge"
    let host=NSTextField(string:"")
    let bind=NSComboBox()
    private let detect=NSButton(title:"自动识别",target:nil,action:nil)
    private var automaticLocal=true
    private var addresses=[LocalIPv4]()
    private var editingAddresses=false
    private let pathChanges=NWPathMonitor()
    private var lastAddressHint:String?
    private func refreshAddressHint() {
        guard child==nil,retiring==nil,preferencesReadable,
              stateTitle.stringValue==LinkState.idle.label else {return}
        let hint=LocalIPv4.hint(addresses,local:bind.stringValue.trimmingCharacters(in:.whitespaces),
                                peer:host.stringValue.trimmingCharacters(in:.whitespaces))
        if let hint {
            if status.stringValue != hint {show(.idle,hint)}
        } else if status.stringValue==lastAddressHint {
            show(.idle,"先在 Windows 启用共享，再从这里连接。")
        }
        lastAddressHint=hint
    }

    private func identify(_ refresh:Bool) {
        guard child==nil,retiring==nil else {return}
        editingAddresses=true
        defer {editingAddresses=false;refreshAddressHint()}
        if refresh {
            if !previewOnly {addresses=LocalIPv4.interfaces()}
            let old=bind.stringValue
            bind.removeAllItems()
            bind.addItems(withObjectValues:Array(Set(addresses.map(\.ip))).sorted())
            bind.stringValue=old
        }
        guard automaticLocal else {return}
        let peer=host.stringValue.trimmingCharacters(in:.whitespaces)
        bind.stringValue=LocalIPv4.choose(addresses,peer:peer) ?? ""
        bind.placeholderString=addresses.isEmpty ? "未识别，请手动输入" : "请选择本机网卡地址"
        bind.toolTip="从本机已连接的以太网或 Wi-Fi 识别，可手动选择或输入。"
    }
    @objc private func detectLocal() {
        guard child==nil,retiring==nil else {return}
        automaticLocal=true
        identify(true)
        if let hint=LocalIPv4.hint(addresses,local:bind.stringValue,peer:host.stringValue.trimmingCharacters(in:.whitespaces)) {
            show(.idle,hint)
            lastAddressHint=hint
        } else if bind.stringValue.isEmpty {
            show(.idle,addresses.isEmpty ? "未识别到可用内网地址，请检查网络或手动输入。" :
                    "请填写对端地址，或从本机下拉菜单选择网卡地址。")
        } else {show(.idle,"已自动填写本机 IPv4。对端地址首次填写，连接后保存。")}
    }
    func controlTextDidChange(_ note:Notification) {
        guard !editingAddresses,child==nil else {return}
        if note.object as? NSControl === host {identify(false)}
        if note.object as? NSControl === bind {automaticLocal=false;refreshAddressHint()}
    }
    func comboBoxSelectionDidChange(_ note:Notification) {
        if !editingAddresses && bind.indexOfSelectedItem>=0 {automaticLocal=false;refreshAddressHint()}
    }
    private let stateTitle=NSTextField(labelWithString:"未连接")
    private let stateIcon=NSImageView()
    let status=NSTextField(wrappingLabelWithString:"先在 Windows 启用共享，再从这里连接。")
    private let leftImage=NSImageView(), rightImage=NSImageView(), seam=NSImageView()
    private let leftName=NSTextField(labelWithString:"Windows")
    private let rightName=NSTextField(labelWithString:"Mac")
    private let layoutHint=NSTextField(wrappingLabelWithString:"屏幕左右位置由 Windows 端选择，连接后显示。")
    private let versionLabel=NSTextField(labelWithString:"")
    private let brandImage=NSImageView()
    let start=NSButton(title:"连接到 Windows",target:nil,action:nil)
    let stop=NSButton(title:"断开连接",target:nil,action:nil)
    let access=NSButton(title:"设备控制和数据访问…",target:nil,action:nil)
    private var permissionGuide:PermissionGuide?
    private let captureOnly:Bool
    private let preferences:ConnectionPreferences?
    private var saved=ConnectionSettings()
    private var pendingAddresses:(host:String,local:String,automatic:Bool)?
    private var preferencesReadable=true
    let pairingButton=NSButton(title:"选择配对目录…",target:nil,action:nil)
    let pairingLabel=NSTextField(labelWithString:"使用默认配对目录")
    var input=InputSink()
    private let source=SourceInput()
    private let modePicker=NSPopUpButton()
    private let soundPicker=NSPopUpButton()
    private let clip=NSButton(checkboxWithTitle:"剪贴板",target:nil,action:nil)
    private let files=NSButton(checkboxWithTitle:"拖文件",target:nil,action:nil)
    private let escape=NSTextField(labelWithString:"F12  返回 Windows")
    private let featureNote=NSTextField(labelWithString:"共享功能需两端同时开启")
    private var retiring:Process?
    private var negotiated:SharingPlan?
    private var clipboard:SessionClipboard?
    private var dragFiles:SessionFiles?
    private var endpoint:FeatureEndpoint?
    private var audio:SessionAudio?
    private func audioFocus(_ isMac:Bool,id:UUID) {
        guard !previewOnly,let plan=negotiated,plan.sound != "off",let endpoint,session==id else {return}
        if plan.single && !isMac {
            audio?.stop();audio=nil;return
        }
        guard audio==nil else {return}
        let service=SessionAudio {[weak self] message in
            guard let self,self.session==id else {return}
            self.featureNote.stringValue=message
            self.audio=nil
        }
        audio=service
        do {try service.start(endpoint,source:plan.sound=="mac")}
        catch {service.stop();audio=nil;featureNote.stringValue="系统声音启动失败"}
    }
    private func beginFeatures(_ plan:SharingPlan,_ token:String,id:UUID) {
        guard !previewOnly,plan.clipboard || plan.sound != "off" || plan.files else {return}
        let keys=["mac.crt","mac.key","win.crt"].map{pairing.appendingPathComponent($0).path}
        guard let remote=FeatureEndpoint(arguments:[saved.host,saved.local]+keys,token:token) else {
            featureNote.stringValue="共享组件缺失，仅使用键鼠。";return
        }
        endpoint=remote
        if plan.files && !plan.single {
            let files=SessionFiles(input.side,bounds:CGDisplayBounds(CGMainDisplayID())) {[weak self] message in
                guard let self,self.session==id else {return}
                self.featureNote.stringValue=message
            }
            if !plan.reverse {
                files.incomingDrag = { [weak self] moving in
                    guard let self, self.session==id else {return}
                    self.input.incomingFile(moving)
                }
                files.landing = { [weak self] key,point,bounds in
                    guard let self,self.session==id,self.authenticated else {return}
                    self.input.prepareDrop(key,at:point,display:bounds)
                }
                files.invalidateLanding = { [weak self] in
                    guard let self,self.session==id else {return}
                    self.input.cancelDrop()
                }
            }
            do {
                try files.start(remote,source:plan.reverse)
                dragFiles=files
                if plan.reverse {
                    source.fileMotion={[weak files] pos,dx,dy in files?.motion(pos,dx:dx,dy:dy) ?? false}
                    source.fileUp={[weak files] in files?.up()}
                    source.fileCancel={[weak files] in files?.cancel()}
                }
            } catch {featureNote.stringValue="文件通道未启动"}
        }
        if !plan.single {audioFocus(false,id:id)}
        if plan.clipboard {
            let service=SessionClipboard(.general) {[weak self] in
                guard let self,self.session==id else {return}
                self.featureNote.stringValue="剪贴板通道已断开"
                self.clipboard=nil
            }
            do {try service.start(remote);clipboard=service}
            catch {featureNote.stringValue="剪贴板启动失败"}
        }
    }
    private var selection:SharingPlan {
        SharingPlan(selection:modePicker.indexOfSelectedItem,clipboard:clip.state == .on,
                    soundIndex:soundPicker.indexOfSelectedItem,files:files.state == .on)
    }
    private func restoreSharing(_ plan:SharingPlan) {
        modePicker.selectItem(at:plan.single ? 2 : plan.reverse ? 1 : 0)
        clip.state=plan.clipboard ? .on : .off
        files.state=plan.files ? .on : .off
        soundPicker.selectItem(at:SharingPlan.soundValues.firstIndex(of:plan.sound) ?? 0)
        updateControls(false)
    }
    private func updateControls(_ running:Bool) {
        let single=selection.single
        if single {
            files.state = .off
            if soundPicker.indexOfSelectedItem==2 {soundPicker.selectItem(at:0)}
        }
        for view in [modePicker,soundPicker,clip,files] as [NSControl] {view.isEnabled = !running}
        files.isEnabled = !running && !single
        soundPicker.item(at:2)?.isEnabled = !single
        escape.stringValue=selection.reverse ? "F12  返回 Mac" : "F12  返回 Windows"
        escape.setAccessibilityLabel("按 "+escape.stringValue)
        featureNote.stringValue=running ? "断开连接后可更改设置" : single ? "单屏模式不允许越界" : "共享功能需两端同时开启"
    }
    @objc private func sharingChanged() {
        guard child==nil,retiring==nil else {return}
        updateControls(false)
        var next=saved
        next.sharing=selection
        do {
            try preferences?.save(next)
            saved=next
            show(.idle,selection.single ? "在 Windows 校准信号源并设置切换快捷键。" : "请在两端选择相同的模式和键鼠来源。")
        } catch {
            restoreSharing(saved.sharing ?? .standard)
            show(.error,"无法保存共享选项，已保留原设置。")
        }
    }
    var pairing=FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/OfficeInputBridge/pairing",isDirectory:true)
    var window:NSWindow!
    var child:Process?
    var inbound:FileHandle?
    var control:FileHandle?
    var session=UUID()
    var buffer=Data()
    var authenticated=false
    var watchdog:Timer?
    var lastPipe=ProcessInfo.processInfo.systemUptime
    var previewOnly:Bool {
        #if DEDGE_PREVIEW
        return true
        #else
        return captureOnly
        #endif
    }

    init(captureOnly:Bool=false) {
        self.captureOnly=captureOnly
        #if DEDGE_PREVIEW
        preferences=nil
        #else
        preferences=captureOnly ? nil : ConnectionPreferences(file:FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/OfficeInputBridge/connection-settings.json"))
        #endif
        super.init()
    }

    private func text(_ title:String, size:CGFloat=13, weight:NSFont.Weight = .regular)->NSTextField {
        let t=NSTextField(labelWithString:title)
        t.font = .systemFont(ofSize:size,weight:weight)
        return t
    }
    private func vertical(_ views:[NSView], spacing:CGFloat)->NSStackView {
        let v=NSStackView(views:views);v.orientation = .vertical;v.alignment = .leading;v.spacing=spacing
        return v
    }
    private func horizontal(_ views:[NSView], spacing:CGFloat)->NSStackView {
        let v=NSStackView(views:views);v.orientation = .horizontal;v.alignment = .centerY;v.spacing=spacing
        return v
    }
    private func symbol(_ view:NSImageView,_ name:String,_ size:CGFloat,_ color:NSColor) {
        view.image=NSImage(systemSymbolName:name,accessibilityDescription:nil)?
            .withSymbolConfiguration(.init(pointSize:size,weight:.regular))
        view.contentTintColor=color
        view.setAccessibilityElement(false)
    }
    private func separator()->NSBox {
        let b=NSBox();b.boxType = .separator
        return b
    }
    private func show(_ state:LinkState,_ message:String,side:ScreenSide?=nil) {
        stateTitle.stringValue=state.label
        symbol(stateIcon,state.symbol,16,state.color)
        status.stringValue=message
        status.setAccessibilityLabel(state.label+"。"+message)
        #if !DEDGE_PREVIEW
        if window?.isVisible == true { NSAccessibility.post(element:status,notification:.valueChanged) }
        #endif
        if selection.single {
            symbol(leftImage,"desktopcomputer",30,.labelColor)
            symbol(rightImage,"macmini",30,.labelColor)
            symbol(seam,"rectangle.on.rectangle",18,.controlAccentColor)
            leftName.stringValue="Windows";rightName.stringValue="Mac"
            layoutHint.stringValue="共用一台显示器。仅用 Windows 端快捷键切换，鼠标和文件都不能越界。"
            return
        }
        let macFirst=(side != .right)
        symbol(leftImage,macFirst ? "macbook" : "desktopcomputer",30,.labelColor)
        symbol(rightImage,macFirst ? "desktopcomputer" : "macbook",30,.labelColor)
        leftName.stringValue=macFirst ? "Mac" : "Windows"
        rightName.stringValue=macFirst ? "Windows" : "Mac"
        symbol(seam,side == nil ? "ellipsis" : "arrow.left.arrow.right",18,side == nil ? .tertiaryLabelColor : .controlAccentColor)
        layoutHint.stringValue=side?.directionText ?? "示意图。实际左右位置连接后读取 Windows 设置。"
        if let side,selection.reverse {
            layoutHint.stringValue=side == .left ? "从 Mac 右缘进入 Windows，Windows 左缘返回。" : "从 Mac 左缘进入 Windows，Windows 右缘返回。"
        }
    }
    func makeWindow() {
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:648,height:635),styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.contentView=Surface(frame:NSRect(x:0,y:0,width:648,height:635))
        window.title=title;window.center();window.isReleasedWhenClosed=false
        window.contentMinSize=NSSize(width:568,height:602)
        let wordmark=text("dedge",size:32,weight:.semibold)
        let tagline=text("消除边界，一套键鼠，两台电脑",size:15)
        tagline.textColor = .secondaryLabelColor
        let version=Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "0.4.12"
        versionLabel.stringValue=(previewOnly ? "离线预览 · " : "")+"v"+version
        if let url=Bundle.main.url(forResource:"dedge",withExtension:"icns"),
           let image=NSImage(contentsOf:url) {
            brandImage.image=image
            brandImage.imageScaling = .scaleProportionallyUpOrDown
            brandImage.setAccessibilityElement(false)
            // Let the Dock choose the native catalog variant when available.
            if !captureOnly && Bundle.main.object(forInfoDictionaryKey:"CFBundleIconName")==nil {
                NSApp.applicationIconImage=image
            }
        }
        NSLayoutConstraint.activate([
            brandImage.widthAnchor.constraint(equalToConstant:64),
            brandImage.heightAnchor.constraint(equalToConstant:64)
        ])
        versionLabel.font = .monospacedDigitSystemFont(ofSize:12,weight:.regular)
        versionLabel.textColor = .secondaryLabelColor
        let elastic=NSView();elastic.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let brand=horizontal([brandImage,vertical([wordmark,tagline],spacing:2)],spacing:7)
        let header=horizontal([brand,elastic,versionLabel],spacing:14)

        stateTitle.font = .systemFont(ofSize:15,weight:.semibold)
        status.font = .systemFont(ofSize:13)
        status.textColor = .secondaryLabelColor
        let stateRow=horizontal([stateIcon,vertical([stateTitle,status],spacing:4)],spacing:11)

        modePicker.addItems(withTitles:["双屏 · Windows 键鼠","双屏 · Mac 键鼠","单屏 · Windows 键鼠"])
        modePicker.setAccessibilityLabel("模式与键鼠来源")
        soundPicker.addItems(withTitles:["声音关闭","Mac → Windows","Windows → Mac"])
        soundPicker.autoenablesItems=false
        soundPicker.setAccessibilityLabel("系统声音方向")
        clip.toolTip="只同步连接后新复制的文字和图片。两端都要开启。"
        files.toolTip="仅在双屏模式下接收真实文件拖动，松开后复制到选定位置。"
        soundPicker.toolTip="只共享系统播放的声音，不共享麦克风。"
        for control in [modePicker,soundPicker,clip,files] as [NSControl] {
            control.target=self;control.action=#selector(sharingChanged)
        }
        let menuSpacer=NSView();menuSpacer.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let diagramLabel=horizontal([text("共享模式",size:13,weight:.semibold),menuSpacer,modePicker],spacing:12)
        let shareSpacer=NSView();shareSpacer.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let shareRow=horizontal([clip,files,shareSpacer,text("系统声音"),soundPicker],spacing:12)
        let tile1=NSStackView(views:[leftImage,leftName]), tile2=NSStackView(views:[rightImage,rightName])
        for tile in [tile1,tile2] {tile.orientation = .vertical;tile.alignment = .centerX;tile.spacing=4}
        for name in [leftName,rightName] {name.font = .systemFont(ofSize:13,weight:.medium)}
        let diagram=horizontal([tile1,seam,tile2],spacing:27)
        let inside=NSView()
        diagram.translatesAutoresizingMaskIntoConstraints=false
        inside.addSubview(diagram)
        NSLayoutConstraint.activate([
            diagram.centerXAnchor.constraint(equalTo:inside.centerXAnchor),
            diagram.topAnchor.constraint(equalTo:inside.topAnchor,constant:12),
            diagram.bottomAnchor.constraint(equalTo:inside.bottomAnchor,constant:-12)
        ])
        let visual=NSBox()
        visual.boxType = .custom;visual.cornerRadius=12;visual.borderWidth=1
        visual.borderColor = .separatorColor;visual.fillColor = .controlBackgroundColor
        visual.contentViewMargins=NSSize(width:0,height:0);visual.contentView=inside
        // NSBox does not take the intrinsic size of its content view.
        visual.heightAnchor.constraint(equalToConstant:89).isActive=true
        layoutHint.textColor = .secondaryLabelColor
        layoutHint.font = .systemFont(ofSize:12)

        let connectionLabel=text("连接设置",size:13,weight:.semibold)
        let guideSpacer=NSView();guideSpacer.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let guide=NSButton(title:"设置引导…",target:self,action:#selector(showSetupGuide))
        let settingsHeading=horizontal([connectionLabel,guideSpacer,guide],spacing:8)
        host.placeholderString="首次输入对端 Windows 地址";bind.placeholderString="自动识别，亦可手动输入"
        host.delegate=self;bind.delegate=self
        bind.completes=false
        detect.target=self;detect.action=#selector(detectLocal)
        detect.setAccessibilityLabel("重新自动识别本机 Mac IPv4")
        detect.toolTip="只读取本机网卡，自动匹配 Windows 所在网段"
        host.setAccessibilityLabel("Windows 局域网 IPv4");bind.setAccessibilityLabel("本机 Mac 局域网 IPv4")
        for field in [host,bind] {
            field.font = .monospacedDigitSystemFont(ofSize:13,weight:.regular)
            field.widthAnchor.constraint(greaterThanOrEqualToConstant:224).isActive=true
            field.controlSize = .regular
        }
        let localRow=horizontal([bind,detect],spacing:8)
        bind.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let form=NSGridView(views:[[text("Windows IPv4"),host],[text("本机 Mac IPv4"),localRow]])
        form.rowSpacing=9;form.columnSpacing=15;form.column(at:1).xPlacement = .fill

        pairingLabel.lineBreakMode = .byTruncatingMiddle
        pairingLabel.font = .systemFont(ofSize:12);pairingLabel.textColor = .secondaryLabelColor
        pairingLabel.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        let toolsRow=horizontal([pairingButton,pairingLabel,access],spacing:10)
        escape.font = .systemFont(ofSize:13,weight:.medium)
        featureNote.lineBreakMode = .byTruncatingTail
        featureNote.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        featureNote.font = .systemFont(ofSize:12)
        featureNote.textColor = .secondaryLabelColor
        let footLabel=vertical([escape,featureNote],spacing:4)
        let footSpacer=NSView();footSpacer.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let footer=horizontal([footLabel,footSpacer,stop,start],spacing:12)

        start.target=self;start.action=#selector(connect)
        stop.target=self;stop.action=#selector(disconnect)
        access.target=self;access.action=#selector(requestAccess)
        access.toolTip="显示当前 App 的位置，复制路径或打开系统设置。快捷键 ⌘I。"
        pairingButton.target=self;pairingButton.action=#selector(selectPairing)
        start.keyEquivalent="\r";start.bezelStyle = .rounded;stop.bezelStyle = .rounded
        window.initialFirstResponder=host
        window.defaultButtonCell=start.cell as? NSButtonCell
        let firstLine=separator(),lastLine=separator()
        let elements=vertical([header,stateRow,firstLine,diagramLabel,visual,layoutHint,shareRow,settingsHeading,form,toolsRow,lastLine,footer],spacing:10)
        elements.setCustomSpacing(18,after:header)
        elements.setCustomSpacing(16,after:stateRow)
        elements.setCustomSpacing(9,after:layoutHint)
        elements.setCustomSpacing(14,after:toolsRow)
        elements.translatesAutoresizingMaskIntoConstraints=false
        guard let view=window.contentView else{return}
        view.addSubview(elements)
        NSLayoutConstraint.activate([
            elements.leadingAnchor.constraint(equalTo:view.leadingAnchor,constant:27),
            elements.trailingAnchor.constraint(equalTo:view.trailingAnchor,constant:-27),
            elements.topAnchor.constraint(equalTo:view.topAnchor,constant:21),
            elements.bottomAnchor.constraint(lessThanOrEqualTo:view.bottomAnchor,constant:-16)
        ])
        for row in [header,stateRow,firstLine,diagramLabel,visual,layoutHint,shareRow,settingsHeading,form,toolsRow,lastLine,footer] {
            row.widthAnchor.constraint(equalTo:elements.widthAnchor).isActive=true
        }
        setRunning(false)
        show(.idle,"先在 Windows 启用共享，再从这里连接。")
        do {
            if let preferences {
                saved=try preferences.load()
                restoreSharing(saved.sharing ?? .standard)
                show(.idle,"先在 Windows 启用共享，再从这里连接。")
                host.stringValue=saved.host; bind.stringValue=saved.local
                automaticLocal=saved.automaticLocal ?? true
                if let path=saved.pairingPath {
                    pairing=URL(fileURLWithPath:path,isDirectory:true)
                    pairingLabel.stringValue="目录："+pairing.lastPathComponent
                }
            }
        } catch {
            preferencesReadable=false
            show(.error,"无法读取本机保存的连接设置。原文件未改动。")
        }
        if preferencesReadable && !previewOnly {identify(true)}
    }

    func applicationDidFinishLaunching(_ n:Notification) {
        let menu=NSMenu()
        let appItem=NSMenuItem(); let appMenu=NSMenu()
        let setupItem=NSMenuItem(title:"设置引导…",action:#selector(showSetupGuide),keyEquivalent:",")
        setupItem.target=self;appMenu.addItem(setupItem);appMenu.addItem(.separator())
        appMenu.addItem(withTitle:"退出 dedge",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        appItem.submenu=appMenu;menu.addItem(appItem)
        let edit=NSMenu(title:"编辑")
        for (name,action,key) in [("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:name,action:Selector(action),keyEquivalent:key)
        }
        let editRoot=NSMenuItem();editRoot.submenu=edit;menu.addItem(editRoot)
        let sharing=NSMenu(title:"共享")
        for (i,name) in ["双屏 · Windows 键鼠","双屏 · Mac 键鼠","单屏 · Windows 键鼠","同步剪贴板",
                         "拖文件","切换声音方向","重新识别本机地址","选择配对目录…","权限说明…","断开连接"].enumerated() {
            let key=["1","2","3","4","5","6","r","o","i","."][i]
            let item=NSMenuItem(title:name,action:#selector(settingCommand(_:)),keyEquivalent:key)
            item.tag=i;item.target=self
            sharing.addItem(item)
        }
        let sharingRoot=NSMenuItem();sharingRoot.submenu=sharing;menu.addItem(sharingRoot)
        NSApp.mainMenu=menu
        makeWindow()
        if !previewOnly {
            // System notifications only. A network change never starts a session or writes settings.
            pathChanges.pathUpdateHandler={ [weak self] _ in
                DispatchQueue.main.async { [weak self] in
                    guard let self,self.preferencesReadable else {return}
                    self.identify(true)
                }
            }
            pathChanges.start(queue:.main)
            let workspace=NSWorkspace.shared.notificationCenter
            for name in [NSWorkspace.willSleepNotification,NSWorkspace.screensDidSleepNotification,NSWorkspace.sessionDidResignActiveNotification] {
                workspace.addObserver(self,selector:#selector(suspendSession),name:name,object:nil)
            }
            DistributedNotificationCenter.default().addObserver(self,selector:#selector(suspendSession),
                name:Notification.Name("com.apple.screenIsLocked"),object:nil)
        }
        window.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
        if !previewOnly,preferencesReadable,saved.host.isEmpty,saved.onboardingDismissed != true {
            DispatchQueue.main.async { [weak self] in self?.showSetupGuide() }
        }
    }
    @objc private func settingCommand(_ item:NSMenuItem) {
        if item.tag==9 {if child != nil {disconnect()};return}
        guard child==nil,retiring==nil,window.attachedSheet==nil else {return}
        switch item.tag {
        case 0...2:modePicker.selectItem(at:item.tag)
        case 3:clip.state=clip.state == .on ? .off:.on
        case 4:guard !selection.single else {return};files.state=files.state == .on ? .off:.on
        case 5:soundPicker.selectItem(at:(soundPicker.indexOfSelectedItem+1) % (selection.single ? 2:3))
        case 6:detectLocal();return
        case 7:selectPairing();return
        case 8:requestAccess();return
        default:return
        }
        sharingChanged()
    }
    private func makeSetupGuide()->NSAlert {
        let guide=NSAlert()
        let local=bind.stringValue.isEmpty ? "从本机地址列表选择网卡。" : "本机地址已填。"
        let input=selection.reverse ? "使用 Mac 键鼠还需要「输入监控」。" : ""
        let mode=selection.single ? "单屏先在 Windows 校准显示器，使用快捷键切换，鼠标不能越界。" : "在 Windows 选择 Mac 的左右位置。"
        guide.messageText="连接 Windows 与这台 Mac"
        guide.informativeText="1.  核对地址和布局\n\(local)把 Windows「连接设置」中的本机 IPv4 填到这里。两端选择相同的键鼠来源。\(mode)\n\n2.  允许设备控制\n点「查看权限步骤」打开「设备控制和数据访问」引导，直接定位正在运行的应用。\(input)\n\n3.  开始共享\n先在 Windows 点「启用键鼠共享」，再在 Mac 点「连接到 Windows」。按 F12 返回键鼠所在的电脑。"
        guide.alertStyle = .informational
        guide.addButton(withTitle:"查看权限步骤")
        guide.addButton(withTitle:"核对地址")
        guide.addButton(withTitle:"稍后").keyEquivalent="\u{1b}"
        for b in guide.buttons.prefix(2) {b.isEnabled = child==nil && retiring==nil}
        return guide
    }

    @objc func showSetupGuide() {
        guard window?.isVisible==true,window.attachedSheet==nil else {return}
        let guide=makeSetupGuide()
        guide.beginSheetModal(for:window) { [weak self] response in
            guard let self else{return}
            if !self.previewOnly && self.preferencesReadable {
                var next=self.saved
                next.onboardingDismissed=true
                do {try self.preferences?.save(next);self.saved=next}
                catch {self.show(.error,"没能保存引导状态，原连接设置没有改动。")}
            }
            DispatchQueue.main.async { [weak self] in
                guard let self,self.child==nil,self.retiring==nil else{return}
                if response == .alertFirstButtonReturn {self.requestAccess()}
                else if response == .alertSecondButtonReturn {self.window.makeFirstResponder(self.host)}
            }
        }
    }

    func applicationDidBecomeActive(_ notification:Notification) {
        if window != nil && child==nil && !previewOnly && preferencesReadable {identify(true)}
        if permissionGuide?.isShown == true || stateTitle.stringValue==LinkState.permission.label {
            refreshPermission()
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    @objc private func suspendSession(_ notification:Notification) {
        if child != nil {finish("系统已暂停会话，恢复后请重新连接。")}
    }
    func applicationDidChangeScreenParameters(_ n:Notification) {
        input.revealPointer()
    }
    func applicationWillTerminate(_ n:Notification) {
        NSWorkspace.shared.notificationCenter.removeObserver(self)
        DistributedNotificationCenter.default().removeObserver(self)
        finish("已断开。")
    }

    func setRunning(_ running:Bool) {
        updateControls(running || retiring != nil)
        start.isEnabled = !running && retiring==nil; start.isHidden=running
        stop.isEnabled=running; stop.isHidden = !running
        host.isEnabled = !running;bind.isEnabled = !running;detect.isEnabled = !running
        pairingButton.isEnabled = !running;access.isEnabled = !running
    }
    @objc func requestAccess() {
        guard child==nil,retiring==nil,window?.attachedSheet==nil else {return}
        if permissionGuide==nil {
            let guide=PermissionGuide(bundleURL:Bundle.main.bundleURL,preview:previewOnly)
            guide.onRefresh={ [weak self] in self?.refreshPermission() }
            permissionGuide=guide
        }
        refreshPermission()
        if window.isVisible {permissionGuide?.present(from:window)}
    }

    @objc func refreshPermission() {
        guard child==nil,retiring==nil else{return}
        let state:GuideAccess
        if previewOnly {
            state = .preview
        } else {
            state = GuideAccess.next(control:CGPreflightPostEventAccess(),
                input:!selection.reverse || CGPreflightListenEventAccess(),
                sound:selection.sound != "mac" || CGPreflightScreenCaptureAccess())
        }
        permissionGuide?.render(state)
        guard preferencesReadable else {return}
        switch state {
        case .preview: show(.permission,"离线预览不会请求权限。正式连接时请只给正在运行的 dedge 授权。")
        case .control: show(.permission,"点「设备控制和数据访问…」，按步骤定位并允许当前的 dedge。")
        case .input: show(.permission,"请在「输入监控」允许当前的 dedge 使用 Mac 键鼠。")
        case .sound: show(.idle,"键鼠权限已就绪。若要共享 Mac 声音，请允许录制系统音频。")
        case .ready: show(.idle,"权限已就绪。请先在 Windows 启用键鼠共享，再点击连接。")
        }
    }

    @objc func selectPairing() {
        if previewOnly {show(.idle,"离线预览不打开配对目录，也不读取配对材料。");return}
        let panel=NSOpenPanel();panel.canChooseFiles=false;panel.canChooseDirectories=true
        panel.allowsMultipleSelection=false;panel.prompt="选择配对目录"
        if panel.runModal() == .OK, let url=panel.url {
            var next=saved; next.pairingPath=url.path
            do {
                try preferences?.save(next)
                saved=next
                pairing=url;pairingLabel.stringValue="目录："+url.lastPathComponent
            } catch {show(.error,"无法保存配对目录，继续使用此前的位置。")}
        }
    }

    @objc func connect() {
        guard child==nil,retiring==nil else{return}
        if !previewOnly {identify(true)}
        let h=host.stringValue.trimmingCharacters(in:.whitespaces), b=bind.stringValue.trimmingCharacters(in:.whitespaces)
        guard ConnectionSettings.isPrivate(h) else {show(.error,"请填写对端 Windows 的局域网 IPv4 地址。");return}
        guard !addresses.contains(where:{$0.ip==h}),h != b else {show(.error,"Windows IPv4 不能是本机地址。");return}
        guard ConnectionSettings.isPrivate(b) else {show(.error,"请选择本机网卡，或手动输入 Mac 的局域网 IPv4 地址。");return}
        if previewOnly {show(.idle,"离线预览：地址格式有效，未读取配对材料和连接设备。");return}
        guard preferencesReadable else {show(.error,"请先检查本机连接设置。原文件未改动。");return}
        let keys=["mac.crt","mac.key","win.crt"].map{pairing.appendingPathComponent($0).path}
        guard let proc=BundledRuntime.process(.transport,[h,b]+keys+[selection.argument]) else {
            show(.error,"应用内置组件不完整，请从发布页重新下载并复制整个 dedge.app。");return
        }
        guard keys.allSatisfy({FileManager.default.isReadableFile(atPath:$0)}) else {show(.error,"未找到完整配对材料，请选择包含 Mac 配对证书的目录。"); return}
        guard CGPreflightPostEventAccess() else {requestAccess();return}
        guard !selection.reverse || CGPreflightListenEventAccess() else {
            requestAccess()
            return
        }
        let tx=Pipe(), rx=Pipe()
        proc.standardInput=tx;proc.standardOutput=rx;proc.standardError=FileHandle.nullDevice
        let id=UUID();session=id;buffer.removeAll();authenticated=false
        let fd=rx.fileHandleForReading
        fd.readabilityHandler={[weak self] handle in
            let data=handle.availableData
            DispatchQueue.main.async {[weak self] in self?.read(data,id:id)}
        }
        proc.terminationHandler={[weak self] done in
            DispatchQueue.main.async {[weak self] in
                guard let self else {return}
                if self.retiring===done {self.retiring=nil;self.setRunning(false);return}
                guard self.session==id else {return}
                self.finish("请检查是否在同一局域网、Windows 是否启用共享，以及配对材料是否匹配。",state:.error)
            }
        }
        do {
            pendingAddresses=(h,b,automaticLocal)
            child=proc;inbound=fd;control=tx.fileHandleForWriting
            try ControlPipe.prepare(tx.fileHandleForWriting)
            try proc.run()
            setRunning(true)
            lastPipe=ProcessInfo.processInfo.systemUptime
            watchdog=Timer.scheduledTimer(withTimeInterval:0.5,repeats:true) {[weak self] _ in
                DispatchQueue.main.async {
                    guard let self,self.session==id else{return}
                    if !self.authenticated && ProcessInfo.processInfo.systemUptime-self.lastPipe>4 {
                        self.finish("验证超时。请确认 Windows 已启用共享，再重试。",state:.error)
                    }
                }
            }
            show(.verifying,"正在验证配对证书。验证通过前不会接收键鼠。")
        } catch {
            finish("无法启动加密连接组件，请检查应用安装。",state:.error)
        }
    }
    private func armSource(_ side:ScreenSide,id:UUID)->Bool {
        guard !previewOnly else {return true}
        source.emit={[weak self] event in
            guard let self,self.session==id else {return}
            guard var data=try? JSONSerialization.data(withJSONObject:event) else {return}
            data.append(10)
            if !ControlPipe.send(data,to:self.control) {
                DispatchQueue.main.async {[weak self] in
                    guard let self,self.session==id else {return}
                    self.finish("转发暂停，已收回 Mac 键鼠。",state:.error)
                }
            }
        }
        source.status={[weak self] message in
            guard let self,self.session==id else {return}
            self.status.stringValue=message
        }
        source.unsafe={[weak self] message in
            guard let self,self.session==id else {return}
            self.finish(message,state:.error)
        }
        return source.arm(side == .left ? "right" : "left")
    }
    func read(_ data:Data,id:UUID) {
        guard session==id,child != nil else {return}
        if data.isEmpty {
            if authenticated {
                finish("连接已断开，Mac 端按键已释放。确认局域网后可重新连接。")
            } else {
                finish("尚未完成配对验证。请检查局域网、Windows 共享和配对材料后重试。",state:.error)
            }
            return
        }
        buffer.append(data)
        while let nl=buffer.firstIndex(of:10) {
            let line=buffer[..<nl];buffer.removeSubrange(...nl)
            guard !line.isEmpty,line.count<=512,let obj=try? JSONSerialization.jsonObject(with:Data(line)),
                  let e=obj as? [Any],let op=e.first as? String else {finish("本机输入流异常，已断开。");return}
            if op=="decline",e.count==2,!authenticated {
                let reason:String
                switch e[1] as? String {
                case "busy":reason="已有会话，请先断开。"
                case "certificate":reason="证书验证失败。请核对 Windows 地址和配对证书，原设置未改动。"
                default:reason="请在两端选择相同的模式、键鼠来源和版本。"
                }
                finish(reason,state:.error)
                return
            } else if op=="status",!authenticated,let (plan,token)=selection.negotiated(e),
               let raw=e[2] as? String, let side=ScreenSide(rawValue:raw) {
                // Save a new destination only after the peer and the selected mode are verified.
                if let pending=pendingAddresses {
                    var next=saved
                    next.host=pending.host;next.local=pending.local
                    next.automaticLocal=pending.automatic;next.sharing=selection
                    do {
                        try preferences?.save(next)
                        saved=next
                        pendingAddresses=nil
                    } catch {
                        finish("无法保存连接设置。请检查本机文件权限后再连接。",state:.error)
                        return
                    }
                } else if !previewOnly {
                    finish("本次连接信息已过期，请重新连接。",state:.error)
                    return
                }
                input.release()
                let hideOnReturn = !previewOnly && !plan.reverse && !plan.single
                input=InputSink(singleScreen:plan.single,returnCursor:hideOnReturn ? .live() : nil)
                input.side=side
                if !plan.reverse && !plan.single {
                    input.targetChanged = { [weak self] onMac in
                        guard let self, self.session==id, self.authenticated else { return }
                        self.stateTitle.stringValue=onMac ? "已连接 · 正在控制 Mac" : "已连接 · 已回到 Windows"
                    }
                }
                guard !plan.reverse || armSource(side,id:id) else {
                    finish("无法启用 Mac 键鼠，请检查输入监控和设备控制权限。",state:.permission)
                    return
                }
                negotiated=plan;authenticated=true
                let features=[plan.clipboard ? "剪贴板":nil,plan.files ? "文件":nil,plan.sound != "off" ? "声音":nil].compactMap{$0}
                featureNote.stringValue=features.isEmpty ? "本次仅共享键鼠" : "本次共享 · "+features.joined(separator:"、")
                if plan.files {featureNote.stringValue="正在连接文件通道…"}
                if selection.files && !plan.files {
                    featureNote.stringValue="拖文件未启用，请在 Windows 也勾选"
                }
                beginFeatures(plan,token,id:id)
                show(.paired,plan==selection ? "配对已验证。网络质量 · 采样中" : "已连接。部分共享功能未在两端同时开启。",side:side)
            } else if authenticated,negotiated?.reverse==true,op=="return",e.count==2,
                      let height=e[1] as? Int,(0...10000).contains(height) {
                source.leave(notify:true,height:height)
            } else if authenticated, op=="quality", e.count==2,
                      let detail=e[1] as? String, detail.hasPrefix("网络质量 · "), detail.count<=80 {
                // Local helper metadata only. Do not forward it to InputSink or announce every sample.
                status.stringValue=detail
                status.setAccessibilityLabel("已连接。"+detail)
            } else if authenticated, op=="heartbeat-timeout", e.count==1 {
                finish("心跳超时，Mac 端按键已释放。请检查网络并重新连接。")
                return
            } else if authenticated,negotiated?.reverse==false,
                      ["enter","leave","move","button","key","wheel"].contains(op) ||
                      (op=="drop-enter" && negotiated?.files==true && negotiated?.single==false) {
                guard !previewOnly else {finish("预览不接收实际输入。");return}
                if negotiated?.single==true && (op=="enter" || op=="leave") {audioFocus(op=="enter",id:id)}
                if let point=input.apply(e),!ControlPipe.send(Data("back \(point)\n".utf8),to:control) {
                    finish("无法切回 Windows，已断开。");return
                }
            } else {finish("对端还未验证，已断开。");return}
        }
        if buffer.count>512 {finish("本机输入流异常，已断开。")}
    }
    @objc func disconnect() {finish("已断开连接；可随时重新连接。")}
    private func finish(_ message:String,state:LinkState = .paused) {
        session=UUID();pendingAddresses=nil;watchdog?.invalidate();watchdog=nil
        source.fileMotion=nil;source.fileUp=nil;source.fileCancel=nil
        dragFiles?.stop();dragFiles=nil
        source.stop(notify:false)
        source.emit=nil;source.unsafe=nil;source.status=nil
        audio?.stop();audio=nil
        clipboard?.stop();clipboard=nil;endpoint=nil
        negotiated=nil
        inbound?.readabilityHandler=nil;inbound=nil
        try? control?.close();control=nil
        if let child,child.isRunning {retiring=child;child.terminate()}
        child=nil;authenticated=false;input.release();buffer.removeAll()
        setRunning(false);show(state,message)
    }
    func capture(_ path:String, state:String, dark:Bool, compact:Bool) throws {
        NSApp.appearance=NSAppearance(named:dark ? .darkAqua : .aqua)
        makeWindow()
        if compact {window.setContentSize(NSSize(width:568,height:602))}
        if ["left","right","connecting","quality"].contains(state) {
            host.stringValue="192.168.50.10";bind.stringValue="192.168.50.20"
        }
        switch state {
        case "away":
            host.stringValue="192.168.50.10"
            addresses=[LocalIPv4(ip:"192.168.1.20",prefix:24)]
            detectLocal()
        case "automatic":
            addresses=[LocalIPv4(ip:"192.168.50.20",prefix:24)]
            detectLocal()
            show(.idle,"示例 · 已自动填写本机地址。首次只需填写对端 Windows 地址。")
        case "single":
            restoreSharing(SharingPlan(selection:2,clipboard:true,soundIndex:1))
            show(.idle,"示例 · 在 Windows 校准显示器并设置快捷键。")
        case "reverse":
            restoreSharing(SharingPlan(selection:1,clipboard:true))
            show(.idle,"示例 · 使用 Mac 的键鼠控制 Windows。")
        case "quality": setRunning(true);show(.paired,"网络质量 · 稳定 · 往返中位数 6 ms · P95 11 ms · 抖动 2 ms",side:.left)
        case "left": setRunning(true);show(.paired,"样例：配对已验证，可以跨屏使用键鼠。",side:.left)
        case "right": setRunning(true);show(.paired,"样例：配对已验证，可以跨屏使用键鼠。",side:.right)
        case "connecting": setRunning(true);show(.verifying,"正在验证配对证书。验证通过前不会接收键鼠。")
        case "paused": show(.paused,"已断开连接；可随时重新连接。")
        case "permission": show(.permission,"在系统设置中为 dedge 开启「设备控制和数据访问」，然后重试。")
        default:break
        }
        let sample: PermissionGuide?
        if state.hasPrefix("access-") {
            let demo=PermissionGuide(bundleURL:URL(fileURLWithPath:"/Applications/OfficeInputBridge.app"),preview:true)
            demo.render(state=="access-input" ? .input : state=="access-ready" ? .ready : .control)
            sample=demo
        } else {sample=nil}
        guard let view=sample?.panel.contentView ?? window.contentView else {throw CocoaError(.fileWriteUnknown)}
        view.layoutSubtreeIfNeeded()
        view.displayIfNeeded()
        guard let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds) else {throw CocoaError(.fileWriteUnknown)}
        view.cacheDisplay(in:view.bounds,to:bitmap)
        guard let data=bitmap.representation(using:.png,properties:[:]) else {throw CocoaError(.fileWriteUnknown)}
        try data.write(to:URL(fileURLWithPath:path),options:.withoutOverwriting)
    }
    func dryRun() {
        precondition(previewOnly)
        let temp=FileManager.default.temporaryDirectory.appendingPathComponent("dedge-pref-fixture-"+UUID().uuidString,isDirectory:true)
        defer {try? FileManager.default.removeItem(at:temp)}
        do {
            let fixture=temp.appendingPathComponent("connection-settings.json")
            let prefs=ConnectionPreferences(file:fixture)
            let prior=try prefs.load()
            precondition(prior == ConnectionSettings())
            let saved=ConnectionSettings(host:"192.168.50.10",local:"192.168.50.20",pairingPath:temp.appendingPathComponent("fake-pairing").path,onboardingDismissed:true)
            try prefs.save(saved)
            let reopened=try ConnectionPreferences(file:fixture).load()
            precondition(reopened==saved)
            do {
                try prefs.save(.init(host:"8.8.8.8",local:saved.local,pairingPath:saved.pairingPath))
                preconditionFailure("Public address must not overwrite existing preferences")
            } catch {}
            let retained=try prefs.load()
            precondition(retained==saved)
            try Data("not a settings file".utf8).write(to:fixture,options:.atomic)
            do {try prefs.save(saved);preconditionFailure("Corrupt settings must not be overwritten")} catch {}
            let unchanged=try Data(contentsOf:fixture)
            precondition(unchanged==Data("not a settings file".utf8))
        } catch {preconditionFailure("Preferences fixture failed: "+String(describing:error))}
        makeWindow()
        addresses=[LocalIPv4(ip:"192.168.50.20",prefix:24),LocalIPv4(ip:"127.0.0.1",prefix:8)]
        addresses=LocalIPv4.candidates(addresses)
        detectLocal()
        precondition(bind.stringValue=="192.168.50.20" && bind.numberOfItems==1)
        let oldPreferences=saved
        let oldPairing=pairing
        host.stringValue="192.168.50.10"
        addresses=[LocalIPv4(ip:"192.168.1.20",prefix:24)]
        identify(true)
        precondition(status.stringValue.contains("不在同一网段") && bind.stringValue=="192.168.1.20")
        precondition(host.stringValue=="192.168.50.10" && saved.local==oldPreferences.local &&
                     saved.host==oldPreferences.host && pairing==oldPairing && child==nil)
        addresses=[];identify(true)
        precondition(bind.stringValue.isEmpty && status.stringValue.contains("未识别"))
        addresses=[LocalIPv4(ip:"192.168.50.20",prefix:24)]
        identify(true)
        precondition(bind.stringValue=="192.168.50.20" && lastAddressHint==nil)
        host.stringValue=""
        addresses.append(LocalIPv4(ip:"10.8.5.20",prefix:24))
        identify(true)
        precondition(bind.stringValue.isEmpty && bind.numberOfItems==2)
        host.stringValue="10.8.5.19";identify(false)
        precondition(bind.stringValue=="10.8.5.20")
        bind.stringValue="192.168.50.20";controlTextDidChange(Notification(name:NSControl.textDidChangeNotification,object:bind))
        identify(true);precondition(bind.stringValue=="192.168.50.20")
        detectLocal();precondition(bind.stringValue=="10.8.5.20")
        addresses.append(LocalIPv4(ip:"10.8.5.21",prefix:24))
        identify(true);precondition(bind.stringValue.isEmpty)
        addresses=[];host.stringValue=""
        let command=NSMenuItem()
        command.tag=2;settingCommand(command)
        command.tag=4;settingCommand(command)
        precondition(selection.single && !selection.files)
        command.tag=0;settingCommand(command)
        command.tag=3;settingCommand(command)
        precondition(selection.clipboard)
        settingCommand(command)
        precondition(selection == .standard)
        let guide=makeSetupGuide()
        precondition(guide.buttons.count==3 && guide.informativeText.contains("F12") && guide.informativeText.contains("设备控制和数据访问"))
        precondition(guide.buttons[0].title=="查看权限步骤" && guide.buttons[1].title=="核对地址")
        precondition(GuideAccess.next(control:false,input:false,sound:false) == .control)
        precondition(GuideAccess.next(control:true,input:false,sound:false) == .input)
        precondition(GuideAccess.next(control:true,input:true,sound:false) == .sound)
        precondition(GuideAccess.next(control:true,input:true,sound:true) == .ready)
        let demoURL=URL(fileURLWithPath:"/Applications/中文 示例/OfficeInputBridge.app")
        let panel=PermissionGuide(bundleURL:demoURL,preview:true)
        for state in [GuideAccess.control,.input,.sound,.ready,.preview] {
            panel.render(state)
            precondition(!panel.copy.isEnabled && !panel.copyOpen.isEnabled && !panel.locate.isEnabled && !panel.open.isEnabled)
            precondition(panel.path.stringValue == demoURL.path && panel.path.isSelectable)
            if state != .ready {
                precondition(panel.instructions.stringValue.contains("OfficeInputBridge.app"))
                precondition(panel.instructions.stringValue.contains("Command + Shift + G"))
            }
            guard let area=panel.panel.contentView else {preconditionFailure("Missing guide")}
            area.layoutSubtreeIfNeeded()
            let bottom=area.convert(panel.close.bounds,from:panel.close)
            precondition(area.bounds.contains(bottom) && bottom.minY>=8,"Permission actions clipped")
        }
        precondition(start.isEnabled && !stop.isEnabled && child==nil)
        host.stringValue="8.8.8.8";connect()
        precondition(child==nil && status.stringValue.contains("IPv4"))
        host.stringValue="192.168.50.10"; bind.stringValue="192.168.50.20"
        pairing=URL(fileURLWithPath:"/nonexistent/OfficeInputBridgeTest")
        connect()
        precondition(child==nil && status.stringValue.contains("配对"))
        if previewOnly {requestAccess();precondition(stateTitle.stringValue=="需要设备控制权限")}
        setRunning(true)
        show(.verifying,"正在验证配对证书。")
        precondition(start.isHidden && !stop.isHidden && !host.isEnabled)
        disconnect()
        precondition(start.isEnabled && !stop.isEnabled && child==nil && status.stringValue.contains("断开"))
        let display=CGRect(x:15,y:0,width:200,height:300)
        let left=ScreenSide.left, right=ScreenSide.right
        precondition(left.exitX(display)==214 && left.startX(display)==212 && left.inward(182,display)==32 && left.outward(3) && !left.outward(-3))
        precondition(right.exitX(display)==15 && right.startX(display)==17 && right.inward(47,display)==32 && right.outward(-3) && !right.outward(3))
        for side in [left,right] {
            let b=side.exitX(display), sign=(side == .left ? -1 : 1)
            var edge=ReturnMotion()
            precondition(!edge.observe(b-CGFloat(sign),dx:-3*sign,display:display,side:side,permitted:true))
            precondition(!edge.observe(b+CGFloat(5*sign),dx:6*sign,display:display,side:side,permitted:true))
            precondition(!edge.observe(b,dx:-5*sign,display:display,side:side,permitted:true))
            precondition(!edge.observe(b-CGFloat(sign),dx:-sign,display:display,side:side,permitted:false))
            precondition(edge.observe(b-CGFloat(sign),dx:-sign,display:display,side:side,permitted:true))
            var emitted:[CGPoint]=[]
            // The real InputSink path, with an isolated synthetic display and no event posting.
            var visibility:[Bool]=[]
            var aligned:[CGPoint]=[]
            var pending:[()->Void]=[]
            var targets:[Bool]=[]
            let cursor=MacReturnCursor(hide:{visibility.append(true);return true},
                                       show:{visibility.append(false);return true},activity:{0},
                                       observe:{pending.append($0);return {}},
                                       placeEdge:{aligned.append($0)})
            let sink=InputSink(displayBounds:{display},returnCursor:cursor,postEvent:{emitted.append($0.location)})
            sink.targetChanged={targets.append($0)}
            _=sink.apply(["leave"])
            precondition(visibility.isEmpty && targets.isEmpty)
            sink.side=side
            precondition(sink.apply(["enter",5000])==nil)
            precondition(sink.apply(["move",5*sign,20])==nil)
            let landed=sink.apply(["move",-12*sign,10])
            precondition(landed==6003 && emitted.count==2 && aligned.count==1 && aligned.last?.x==b &&
                         abs((aligned.last?.y ?? -1)-179.5)<0.01)
            precondition(visibility==[true] && pending.count==1)
            _=sink.apply(["leave"])
            _=sink.apply(["move",4*sign,0])
            precondition(visibility==[true] && emitted.count==2 && aligned.count==1)
            _=sink.apply(["enter",5000])
            pending.removeFirst()()
            precondition(visibility==[true,false] && emitted.count==3 && aligned.count==1)
            _=sink.apply(["move",100*sign,0])
            _=sink.apply(["leave"]) // F12 away from the edge does not move the pointer.
            precondition(visibility==[true,false,true] && emitted.count==4 && aligned.count==1)
            sink.release() // disconnect before the next local activity check
            pending.removeFirst()()
            precondition(visibility==[true,false,true,false] && pending.isEmpty)
            precondition(targets==[true,false,true,false])
            visibility.removeAll()
            sink.incomingFile(true)
            sink.incomingFile(false)
            sink.incomingFile(true)
            precondition(visibility==[true,false])
            _=sink.apply(["enter",2500])
            sink.incomingFile(false) // stale file-end cannot hide the newly controlled Mac
            precondition(visibility==[true,false] && targets.last==true && aligned.count==1)
            sink.release()
            // File-copy work and feedback may still be running. Feed the
            // real input sink only synthetic coordinates, never post input.
            let ticket=String(repeating:"a",count:32)
            let point=CGPoint(x:display.midX,y:display.midY)
            var hardware=point,clock=1.0,geometry=display
            var moves=[CGPoint](),changes=[Bool]()
            let follow=InputSink(displayBounds:{geometry},pointerPosition:{hardware},clock:{clock},
                                 postEvent:{event in
                precondition(event.type == .mouseMoved)
                moves.append(event.location)
            })
            follow.side=side
            follow.targetChanged={changes.append($0)}
            func lift() {
                follow.incomingFile(true)
                follow.prepareDrop(ticket,at:point,display:display)
                follow.incomingFile(false)
            }
            let enter:[Any]=["drop-enter",ticket,4200]
            precondition(follow.apply(enter)==4200)
            lift()
            precondition(follow.apply(enter)==nil && moves.isEmpty && changes==[true])
            _=follow.apply(["move",sign*7,-11])
            precondition(moves==[CGPoint(x:point.x+CGFloat(sign*7),y:point.y-11)])
            _=follow.apply(["leave"])
            precondition(changes==[true,false] && follow.apply(enter)==4200)
            lift()
            precondition(follow.apply(enter)==nil)
            // From a drop deep inside, one fast outward delta can return.
            precondition(follow.apply(["move",-sign*480,0]) != nil)
            precondition(changes==[true,false,true,false] && moves.count==1)
            lift()
            hardware.x+=12
            precondition(follow.apply(enter)==4200)
            hardware=point
            lift()
            clock+=0.26
            precondition(follow.apply(enter)==4200)
            lift()
            geometry.size.width+=1
            precondition(follow.apply(enter)==4200)
            geometry=display
            lift()
            precondition(follow.apply(["drop-enter",String(repeating:"c",count:32),7777])==7777)
            precondition(follow.apply(enter)==4200)
            lift()
            follow.release()
            precondition(follow.apply(enter)==4200 && changes.count==4 && moves.count==1)
            lift()
            _=follow.apply(["enter",5000])
            precondition(moves.last?.x==side.startX(display))
            _=follow.apply(["leave"])
            precondition(follow.apply(enter)==4200)
            #if DEDGE_PREVIEW
            let screen=CGRect(x:0,y:0,width:1440,height:900)
            var last=CGPoint.zero,marks=[CGPoint](),destinations=[String]()
            let native=InputSink(displayBounds:{screen},pointerPosition:{last},postEvent:{marks.append($0.location)})
            native.side=side
            let transfer=SessionFiles(side,bounds:screen) {destinations.append($0)}
            transfer.testDestination=URL(fileURLWithPath:"/dedge-simulation",isDirectory:true)
            transfer.incomingDrag={native.incomingFile($0)}
            transfer.landing={key,here,area in
                last=here
                native.prepareDrop(key,at:here,display:area)
            }
            transfer.simulate(["show",42,5000,2])
            transfer.simulate(["move",42,sign*190,47])
            transfer.simulate(["release",42,ticket])
            precondition(last.x==side.startX(screen)+CGFloat(sign*190))
            precondition(native.apply(enter)==nil)
            transfer.simulate(["progress",42,Int64(20000000),Int64(1234000),2,0,0,6])
            _=native.apply(["move",-2*sign,25])
            transfer.simulate(["finish",42,2,0])
            _=native.apply(["move",10*sign,-8])
            precondition(marks==[CGPoint(x:last.x-CGFloat(2*sign),y:last.y+25),
                                 CGPoint(x:last.x+CGFloat(8*sign),y:last.y+17)])
            precondition(destinations.last=="已复制 2 项。")
            transfer.stop()
            native.release()
            #endif
        }
        // In single-screen mode even repeated overshoot stays on the chosen display.
        var pinned:[CGPoint]=[]
        let unused=MacReturnCursor(hide:{preconditionFailure()},show:{preconditionFailure()},
                                   activity:{preconditionFailure()},observe:{_ in preconditionFailure()})
        let fixed=InputSink(singleScreen:true,displayBounds:{display},returnCursor:unused,
                            postEvent:{pinned.append($0.location)})
        for side in [ScreenSide.left, .right] {
            fixed.side=side
            _=fixed.apply(["enter",5000])
            precondition(pinned.last?.x == display.midX)
            for dx in [-1000,1000,-1000,1000] {
                precondition(fixed.apply(["move",dx,0])==nil)
                precondition(pinned.last?.x == (dx < 0 ? display.minX : display.maxX-1))
            }
            _=fixed.apply(["leave"])
            fixed.release()
        }
        // Test the actual app-side layout exchange parser with a local mock status frame only.
        let retained=saved
        let failed=UUID();session=failed;child=Process()
        pendingAddresses=("192.168.1.10","192.168.1.20",true)
        read(Data("[\"decline\",\"certificate\"]\n".utf8),id:failed)
        precondition(pendingAddresses==nil && saved==retained && status.stringValue.contains("证书验证失败"))
        let id=UUID();session=id;child=Process();authenticated=false
        pendingAddresses=("192.168.50.10","192.168.50.20",true)
        read(Data("[\"status\",\"connected\",\"left\",\"windows\",\"dual\",false,\"off\",false,\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"]\n".utf8),id:id)
        precondition(pendingAddresses==nil && saved.host=="192.168.50.10" && saved.local=="192.168.50.20")
        precondition(authenticated && input.side == .left && layoutHint.stringValue.contains("Mac 右缘") && leftName.stringValue=="Mac" && stateTitle.stringValue=="已连接")
        child=Process();authenticated=false
        read(Data("[\"status\",\"connected\",\"right\",\"windows\",\"dual\",false,\"off\",false,\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"]\n".utf8),id:id)
        precondition(authenticated && input.side == .right && layoutHint.stringValue.contains("Mac 左缘") && rightName.stringValue=="Mac" && stateTitle.stringValue=="已连接")
        read(Data("[\"quality\",\"网络质量 · 稳定 · 往返中位数 7 ms · P95 8 ms · 抖动 2 ms\"]\n".utf8),id:id)
        precondition(status.stringValue.contains("抖动") && input.side == .right && authenticated)
        read(Data("[\"heartbeat-timeout\"]\n".utf8),id:id)
        precondition(!authenticated && status.stringValue.contains("心跳超时"))
        modePicker.selectItem(at:1);sharingChanged()
        precondition(escape.stringValue.contains("Mac") && selection.reverse)
        let reverse=UUID();session=reverse;child=Process()
        read(Data("[\"status\",\"connected\",\"left\",\"mac\",\"dual\",false,\"off\",false,\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"]\n".utf8),id:reverse)
        precondition(authenticated && negotiated?.reverse==true && source.tap==nil && layoutHint.stringValue.hasPrefix("从 Mac 右缘"))
        disconnect()
        clip.state = .on;files.state = .on;soundPicker.selectItem(at:2)
        modePicker.selectItem(at:2);sharingChanged()
        precondition(selection.single && !selection.files && selection.sound=="off" && !files.isEnabled && selection.clipboard)
        precondition(layoutHint.stringValue.contains("不能越界"))
        let bad=UUID();session=bad;child=Process()
        read(Data("[\"status\",\"connected\",\"left\",\"windows\",\"single\",true,\"mac\",false,\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"]\n".utf8),id:bad)
        precondition(!authenticated && child==nil)
        restoreSharing(.standard)
        let stale=UUID();session=stale;child=Process();authenticated=false
        suspendSession(Notification(name:NSWorkspace.willSleepNotification))
        precondition(child==nil && !authenticated && status.stringValue.contains("暂停会话"))
        let eof=UUID();session=eof;child=Process();authenticated=false
        read(Data("[\"decline\",\"busy\"]\n".utf8),id:stale)
        precondition(child != nil && session==eof)
        read(Data(),id:eof)
        precondition(child==nil && stateTitle.stringValue=="连接未完成" && status.stringValue.contains("共享"))
        finish("已断开。")
        window.contentView?.layoutSubtreeIfNeeded()
        guard brandImage.image?.isValid==true,brandImage.frame.width==64,brandImage.frame.height==64 else {
            fputs("Offline icon check failed. Inspect the bundled ICNS and header layout.\n",stderr)
            exit(2)
        }
        print("AppKit GUI: offline controls, negotiated sides and mirrored return geometry OK. No network/input.")
    }
}
@main enum DedgeEntry {
@MainActor static func main() {
signal(SIGPIPE,SIG_IGN)
if CommandLine.arguments.dropFirst().elementsEqual(["--runtime-self-test"]) {
    exit(BundledRuntime.check())
}
let app=NSApplication.shared
app.setActivationPolicy(.regular)
let args=CommandLine.arguments
let delegate=App(captureOnly:args.contains("--ui-self-test") || args.contains("--ui-render"))
app.delegate=delegate
if args.contains("--ui-self-test") { delegate.dryRun() }
else if args.count>=4 && args[1]=="--ui-render" {
    do {try delegate.capture(args[2],state:args[3],dark:args.contains("--dark"),compact:args.contains("--compact"))}
    catch {fputs("Offline UI capture failed: \(error)\n",stderr); exit(2)}
} else {app.run()}

}
}
