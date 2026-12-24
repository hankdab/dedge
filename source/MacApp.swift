import AppKit
import CoreGraphics
import Foundation

enum ScreenSide: String {
    case left, right
    func exitX(_ b:CGRect)->CGFloat {self == .left ? b.maxX-1 : b.minX}
    func startX(_ b:CGRect)->CGFloat {exitX(b)+(self == .left ? -2 : 2)}
    func inward(_ x:CGFloat,_ b:CGRect)->CGFloat {(x-exitX(b))*(self == .left ? -1 : 1)}
    func outward(_ dx:Int)->Bool {self == .left ? dx>0 : dx<0}
    var directionText:String {self == .left ? "从 Windows 左缘进入 Mac，Mac 右缘返回。" : "从 Windows 右缘进入 Mac，Mac 左缘返回。"}
}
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
    private let postEvent: (CGEvent) -> Void
    init(singleScreen:Bool = false, displayBounds:@escaping ()->CGRect = {CGDisplayBounds(CGMainDisplayID())},
         postEvent:@escaping (CGEvent)->Void = {$0.post(tap:.cghidEventTap)}) {
        self.singleScreen=singleScreen
        self.displayBounds=displayBounds
        self.postEvent=postEvent
    }
    private var bounds:CGRect = .zero
    private var loc:CGPoint = .zero
    private var active = false
    private var edge = ReturnMotion()
    private var keys = Set<CGKeyCode>(), buttons = Set<Int>()
    private var click:[Int:(Double,CGPoint,Int)] = [:]
    private var scrollX = 0, scrollY = 0
    private var now:Double { ProcessInfo.processInfo.systemUptime }
    private var flags:CGEventFlags { keys.reduce(CGEventFlags()) {$0.union(Self.mods[$1] ?? [])} }

    func release() {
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
        if op=="enter",e.count==2,let v=e[1] as? Int,(0...10000).contains(v) {
            release(); bounds=displayBounds()
            guard bounds.width>=200,bounds.height>=200 else{return nil}
            loc=CGPoint(x:singleScreen ? bounds.midX : side.startX(bounds),y:bounds.minY+(bounds.height-1)*CGFloat(v)/10000)
            active=true; edge=ReturnMotion(); mouse(.mouseMoved); return nil
        }
        if op=="leave" { release(); return nil }
        guard active else {return nil}
        switch op {
        case "move":
            guard e.count==3,let dx=e[1] as? Int,let dy=e[2] as? Int,(-16384...16384).contains(dx),(-16384...16384).contains(dy) else {return nil}
            let nextX=loc.x+CGFloat(dx)
            loc.x=max(bounds.minX,min(bounds.maxX-1,nextX))
            loc.y=max(bounds.minY,min(bounds.maxY-1,loc.y+CGFloat(dy)))
            if !singleScreen && edge.observe(nextX,dx:dx,display:bounds,side:side,permitted:buttons.isEmpty) {
                let point=Int(((loc.y-bounds.minY)/(bounds.height-1)*10000).rounded())
                // Post the true clamped edge before reporting handoff. A packet
                // that overshoots must not leave the last Mac event inland.
                mouse(.mouseMoved)
                release()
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

    static func isPrivate(_ value:String)->Bool {
        let parts=value.split(separator:".",omittingEmptySubsequences:false)
        let nums=parts.compactMap{Int($0)}
        guard parts.count==4,nums.count==4,nums.allSatisfy({(0...255).contains($0)}),
              nums.map(String.init).joined(separator:".")==value else {return false}
        return nums[0]==10 || (nums[0]==192 && nums[1]==168) || (nums[0]==172 && (16...31).contains(nums[1]))
    }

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
        try JSONEncoder().encode(settings).write(to:file,options:.atomic)
    }
}

private final class Surface:NSView {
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

final class App: NSObject, NSApplicationDelegate {
    let title="dedge"
    let host=NSTextField(string:"")
    let bind=NSTextField(string:"")
    private let stateTitle=NSTextField(labelWithString:"未连接")
    private let stateIcon=NSImageView()
    let status=NSTextField(wrappingLabelWithString:"先在 Windows 启用共享，再从这里连接。")
    private let leftImage=NSImageView(), rightImage=NSImageView(), seam=NSImageView()
    private let leftName=NSTextField(labelWithString:"Windows")
    private let rightName=NSTextField(labelWithString:"Mac")
    private let layoutHint=NSTextField(wrappingLabelWithString:"屏幕左右位置由 Windows 端选择，连接后显示。")
    private let versionLabel=NSTextField(labelWithString:"v0.3.2 候选")
    let start=NSButton(title:"连接到 Windows",target:nil,action:nil)
    let stop=NSButton(title:"断开连接",target:nil,action:nil)
    let access=NSButton(title:"设备控制和数据访问…",target:nil,action:nil)
    private let permissionState=NSTextField(labelWithString:"未检查")
    private let permissionNote=NSTextField(wrappingLabelWithString:"")
    private var permissionGuide:NSPopover?
    private let captureOnly:Bool
    private let preferences:ConnectionPreferences?
    private var saved=ConnectionSettings()
    private var guideShown=false
    private var preferencesReadable=true
    let pairingButton=NSButton(title:"选择配对目录…",target:nil,action:nil)
    let pairingLabel=NSTextField(labelWithString:"使用默认配对目录")
    let input=InputSink()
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
        let macFirst=(side == .left)
        symbol(leftImage,macFirst ? "macbook" : "desktopcomputer",30,.labelColor)
        symbol(rightImage,macFirst ? "desktopcomputer" : "macbook",30,.labelColor)
        leftName.stringValue=macFirst ? "Mac" : "Windows"
        rightName.stringValue=macFirst ? "Windows" : "Mac"
        symbol(seam,side == nil ? "ellipsis" : "arrow.left.arrow.right",18,side == nil ? .tertiaryLabelColor : .controlAccentColor)
        layoutHint.stringValue=side?.directionText ?? "示意图。实际左右位置连接后读取 Windows 设置。"
    }
    func makeWindow() {
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:648,height:600),styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.contentView=Surface(frame:NSRect(x:0,y:0,width:648,height:600))
        window.title=title;window.center();window.isReleasedWhenClosed=false
        window.contentMinSize=NSSize(width:552,height:536)
        let wordmark=text("dedge",size:32,weight:.semibold)
        let tagline=text("消除边界，一套键鼠跨两屏",size:15)
        tagline.textColor = .secondaryLabelColor
        versionLabel.stringValue=previewOnly ? "离线预览 · v0.3.2" : "v0.3.2 候选"
        versionLabel.font = .monospacedDigitSystemFont(ofSize:12,weight:.regular)
        versionLabel.textColor = .secondaryLabelColor
        let elastic=NSView();elastic.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let header=horizontal([vertical([wordmark,tagline],spacing:2),elastic,versionLabel],spacing:14)

        stateTitle.font = .systemFont(ofSize:15,weight:.semibold)
        status.font = .systemFont(ofSize:13)
        status.textColor = .secondaryLabelColor
        let stateRow=horizontal([stateIcon,vertical([stateTitle,status],spacing:4)],spacing:11)

        let diagramLabel=text("屏幕位置",size:13,weight:.semibold)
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
        host.placeholderString="输入 Windows 办公网 IPv4";bind.placeholderString="输入本机 Mac 办公网 IPv4"
        host.setAccessibilityLabel("Windows 办公网 IPv4");bind.setAccessibilityLabel("本机 Mac 办公网 IPv4")
        for field in [host,bind] {
            field.font = .monospacedDigitSystemFont(ofSize:13,weight:.regular)
            field.widthAnchor.constraint(greaterThanOrEqualToConstant:224).isActive=true
            field.controlSize = .regular
        }
        let form=NSGridView(views:[[text("Windows IPv4"),host],[text("本机 Mac IPv4"),bind]])
        form.rowSpacing=9;form.columnSpacing=15;form.column(at:1).xPlacement = .fill

        pairingLabel.lineBreakMode = .byTruncatingMiddle
        pairingLabel.font = .systemFont(ofSize:12);pairingLabel.textColor = .secondaryLabelColor
        pairingLabel.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        let toolsRow=horizontal([pairingButton,pairingLabel,access],spacing:10)
        let escape=text("F12  返回 Windows",size:13,weight:.medium)
        escape.setAccessibilityLabel("按 F12 返回 Windows")
        let noFiles=text("仅共享键鼠，暂不支持拖文件",size:12)
        noFiles.textColor = .secondaryLabelColor
        let footLabel=vertical([escape,noFiles],spacing:4)
        let footSpacer=NSView();footSpacer.setContentHuggingPriority(.defaultLow,for:.horizontal)
        let footer=horizontal([footLabel,footSpacer,stop,start],spacing:12)

        start.target=self;start.action=#selector(connect)
        stop.target=self;stop.action=#selector(disconnect)
        access.target=self;access.action=#selector(requestAccess)
        pairingButton.target=self;pairingButton.action=#selector(selectPairing)
        start.keyEquivalent="\r";start.bezelStyle = .rounded;stop.bezelStyle = .rounded
        window.initialFirstResponder=host
        window.defaultButtonCell=start.cell as? NSButtonCell
        let firstLine=separator(),lastLine=separator()
        let elements=vertical([header,stateRow,firstLine,diagramLabel,visual,layoutHint,settingsHeading,form,toolsRow,lastLine,footer],spacing:10)
        elements.setCustomSpacing(18,after:header)
        elements.setCustomSpacing(16,after:stateRow)
        elements.setCustomSpacing(17,after:layoutHint)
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
        for row in [header,stateRow,firstLine,visual,layoutHint,settingsHeading,form,toolsRow,lastLine,footer] {
            row.widthAnchor.constraint(equalTo:elements.widthAnchor).isActive=true
        }
        setRunning(false)
        show(.idle,"先在 Windows 启用共享，再从这里连接。")
        do {
            if let preferences {
                saved=try preferences.load()
                host.stringValue=saved.host; bind.stringValue=saved.local
                if let path=saved.pairingPath {
                    pairing=URL(fileURLWithPath:path,isDirectory:true)
                    pairingLabel.stringValue="目录："+pairing.lastPathComponent
                }
            }
        } catch {
            preferencesReadable=false
            show(.error,"无法读取本机保存的连接设置。原文件未改动。")
        }
    }

    func applicationDidFinishLaunching(_ n:Notification) {
        let menu=NSMenu()
        let appItem=NSMenuItem(); let appMenu=NSMenu()
        let setupItem=NSMenuItem(title:"设置引导…",action:#selector(showSetupGuide),keyEquivalent:"")
        setupItem.target=self;appMenu.addItem(setupItem);appMenu.addItem(.separator())
        appMenu.addItem(withTitle:"退出 dedge",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        appItem.submenu=appMenu; menu.addItem(appItem);NSApp.mainMenu=menu
        makeWindow();window.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
        if !previewOnly,preferencesReadable,saved.host.isEmpty,saved.onboardingDismissed != true {
            DispatchQueue.main.async { [weak self] in self?.showSetupGuide() }
        }
    }
    private func makeSetupGuide()->NSAlert {
        let guide=NSAlert()
        guide.messageText="第一次连接 dedge"
        guide.informativeText="1. Windows：确认 Mac 在左侧还是右侧，填好两个办公网地址。\n\n2. Mac：打开「设备控制和数据访问」，只授权 dedge（旧版称「辅助功能」）。\n\n3. Windows 点「启用键鼠共享」，Mac 点「连接到 Windows」。试着推鼠标过边缘；按 F12 随时返回 Windows。"
        guide.alertStyle = .informational
        guide.addButton(withTitle:"知道了")
        guide.addButton(withTitle:"暂不提示")
        return guide
    }

    @objc func showSetupGuide() {
        guard window?.isVisible==true,window.attachedSheet==nil else {return}
        if !guideShown {guideShown=true}
        let guide=makeSetupGuide()
        guide.beginSheetModal(for:window) { [weak self] _ in
            guard let self,!self.previewOnly else{return}
            var next=self.saved;next.onboardingDismissed=true
            do {try self.preferences?.save(next);self.saved=next}
            catch {self.show(.error,"没能保存引导状态，原连接设置没有改动。")}
        }
    }
    func applicationDidBecomeActive(_ notification:Notification) {
        if permissionGuide?.isShown == true || stateTitle.stringValue==LinkState.permission.label {
            refreshPermission()
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    func applicationWillTerminate(_ n:Notification) {finish("已断开。")}

    func setRunning(_ running:Bool) {
        start.isEnabled = !running; start.isHidden=running
        stop.isEnabled=running; stop.isHidden = !running
        host.isEnabled = !running;bind.isEnabled = !running
        pairingButton.isEnabled = !running;access.isEnabled = !running
    }
    @objc func requestAccess() {
        refreshPermission()
        guard window.isVisible else {return}
        if permissionGuide==nil {
            let header=text("设备控制和数据访问",size:16,weight:.semibold)
            permissionState.font = .systemFont(ofSize:13,weight:.semibold)
            permissionNote.font = .systemFont(ofSize:13)
            permissionNote.textColor = .secondaryLabelColor
            let locate=NSButton(title:"打开系统设置",target:self,action:#selector(openPermissionSettings))
            let refresh=NSButton(title:"刷新授权状态",target:self,action:#selector(refreshPermission))
            let copy=NSButton(title:"复制 App 路径",target:self,action:#selector(copyAppPath))
            let prompt=NSButton(title:"请求系统授权提示",target:self,action:#selector(promptForPermission))
            let path=NSTextField(wrappingLabelWithString:Bundle.main.bundlePath)
            path.isSelectable=true;path.font = .monospacedDigitSystemFont(ofSize:12,weight:.regular)
            path.textColor = .secondaryLabelColor
            let actions=horizontal([locate,refresh,copy],spacing:8)
            let manual=text("旧版系统：隐私与安全性 → 辅助功能",size:12)
            manual.textColor = .secondaryLabelColor
            let panel=vertical([header,permissionState,permissionNote,actions,manual,prompt,path],spacing:9)
            panel.translatesAutoresizingMaskIntoConstraints=false
            let controller=NSViewController()
            controller.view=NSView(frame:NSRect(x:0,y:0,width:410,height:260))
            controller.view.addSubview(panel)
            NSLayoutConstraint.activate([
                panel.leadingAnchor.constraint(equalTo:controller.view.leadingAnchor,constant:17),
                panel.trailingAnchor.constraint(equalTo:controller.view.trailingAnchor,constant:-17),
                panel.topAnchor.constraint(equalTo:controller.view.topAnchor,constant:14),
                panel.bottomAnchor.constraint(lessThanOrEqualTo:controller.view.bottomAnchor,constant:-10),
                permissionNote.widthAnchor.constraint(equalTo:panel.widthAnchor),
                path.widthAnchor.constraint(equalTo:panel.widthAnchor)
            ])
            for button in [locate,copy,prompt] {button.isEnabled = !previewOnly}
            let pop=NSPopover();pop.contentViewController=controller
            pop.behavior = .transient;pop.contentSize=NSSize(width:410,height:260)
            permissionGuide=pop
        }
        permissionGuide?.show(relativeTo:access.bounds,of:access,preferredEdge:.maxY)
    }

    @objc func refreshPermission() {
        if previewOnly {
            permissionState.stringValue="离线预览：未检查系统授权"
            permissionNote.stringValue="正式连接时只给使用中的 dedge 授权。不要把预览版、终端或 Python 加入权限列表。"
            show(.permission,"离线预览不会请求权限。正式连接前，在系统设置中为 dedge 开启「设备控制和数据访问」。")
            return
        }
        let granted=CGPreflightPostEventAccess()
        permissionState.stringValue=granted ? "已授权，可返回并连接" : "未授权，暂不能接收键鼠"
        permissionNote.stringValue=granted
            ? "只需要给这个 App 授权。若系统仍报权限错误，可手动刷新，然后按系统提示处理。"
            : "打开系统设置，找到并打开 dedge。列表里没有时点「+」，按 Command + Shift + G 粘贴下方路径。授权后回到 dedge 核验。"
        if child==nil && (permissionGuide?.isShown == true || stateTitle.stringValue==LinkState.permission.label) {
            if granted {show(.idle,"设备控制已授权，现在可以连接。")}
            else {show(.permission,"授权后回到 dedge 自动复查；也可点「刷新授权状态」。")}
        }
    }

    @objc func openPermissionSettings() {
        guard !previewOnly else {return}
        guard let modern=URL(string:"x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility"),
              let legacy=URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility") else {return}
        let urls=[legacy,modern]  // Legacy-form subpane URL verified on the target Mac.
        if !urls.contains(where:{NSWorkspace.shared.open($0)}) {
            permissionNote.stringValue="请手动打开：系统设置 → 隐私与安全性 → 设备控制和数据访问（旧版称辅助功能）。"
        }
    }

    @objc func promptForPermission() {
        guard !previewOnly else {return}
        if !CGPreflightPostEventAccess() {_=CGRequestPostEventAccess()}
        refreshPermission()
    }

    @objc func copyAppPath() {
        guard !previewOnly else {return}
        NSPasteboard.general.clearContents()
        if NSPasteboard.general.setString(Bundle.main.bundlePath,forType:.string) {
            permissionNote.stringValue="已复制 App 路径。点击系统设置的「+」，按 Command + Shift + G 粘贴。"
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
        guard child==nil else{return}
        let h=host.stringValue.trimmingCharacters(in:.whitespaces), b=bind.stringValue.trimmingCharacters(in:.whitespaces)
        guard ConnectionSettings.isPrivate(h),ConnectionSettings.isPrivate(b),h != b else {show(.error,"请填写两台不同的办公网 IPv4 地址。");return}
        if previewOnly {show(.idle,"离线预览：地址格式有效，未读取配对材料和连接设备。");return}
        var next=saved; next.host=h; next.local=b
        do {try preferences?.save(next);saved=next}
        catch {show(.error,"无法保存连接设置。请检查本机文件权限后再连接。");return}
        let keys=["mac.crt","mac.key","win.crt"].map{pairing.appendingPathComponent($0).path}
        guard keys.allSatisfy({FileManager.default.isReadableFile(atPath:$0)}) else {show(.error,"未找到完整配对材料，请选择包含 Mac 配对证书的目录。"); return}
        guard CGPreflightPostEventAccess() else {show(.permission,"在系统设置中授权 dedge 的「设备控制和数据访问」，再点连接。");return}
        let exe="/opt/homebrew/bin/python3"
        guard FileManager.default.isExecutableFile(atPath:exe),let helper=Bundle.main.url(forResource:"mac_transport",withExtension:"py") else {
            show(.error,"找不到本机加密连接组件；先检查应用安装。");return
        }
        let proc=Process(), tx=Pipe(), rx=Pipe()
        proc.executableURL=URL(fileURLWithPath:exe)
        proc.arguments=["-I","-B","-u",helper.path,h,b]+keys
        proc.standardInput=tx;proc.standardOutput=rx;proc.standardError=FileHandle.nullDevice
        let id=UUID();session=id;buffer.removeAll();authenticated=false
        let fd=rx.fileHandleForReading
        fd.readabilityHandler={[weak self] handle in
            let data=handle.availableData
            DispatchQueue.main.async {[weak self] in self?.read(data,id:id)}
        }
        proc.terminationHandler={[weak self] _ in
            DispatchQueue.main.async {[weak self] in
                guard let self,self.session==id else {return}
                self.finish("请检查是否在同一办公网、Windows 是否启用共享，以及配对材料是否匹配。",state:.error)
            }
        }
        do {
            child=proc;inbound=fd;control=tx.fileHandleForWriting
            try proc.run()
            setRunning(true)
            lastPipe=ProcessInfo.processInfo.systemUptime
            watchdog=Timer.scheduledTimer(withTimeInterval:0.5,repeats:true) {[weak self] _ in
                guard let self,self.session==id else{return}
                // The helper owns the TLS heartbeat. It exits and closes the pipe when the peer disappears.
                if !self.authenticated && ProcessInfo.processInfo.systemUptime-self.lastPipe>4 {
                    self.finish("验证超时。请确认 Windows 已启用共享，再重试。",state:.error)
                }
            }
            show(.verifying,"正在验证配对证书。验证通过前不会接收键鼠。")
        } catch {
            finish("无法启动加密连接组件，请检查应用安装。",state:.error)
        }
    }
    func read(_ data:Data,id:UUID) {
        guard session==id,child != nil else {return}
        if data.isEmpty {
            if authenticated {
                finish("连接已断开，Mac 端按键已释放。确认办公网后可重新连接。")
            } else {
                finish("尚未完成配对验证。请检查办公网、Windows 共享和配对材料后重试。",state:.error)
            }
            return
        }
        buffer.append(data)
        while let nl=buffer.firstIndex(of:10) {
            let line=buffer[..<nl];buffer.removeSubrange(...nl)
            guard !line.isEmpty,line.count<=512,let obj=try? JSONSerialization.jsonObject(with:Data(line)),
                  let e=obj as? [Any],let op=e.first as? String else {finish("本机输入流异常，已断开。");return}
            if op=="status",e.count==3,e[1] as? String=="connected",!authenticated,
               let raw=e[2] as? String, let side=ScreenSide(rawValue:raw) {
                input.side=side;authenticated=true;show(.paired,"配对已验证。网络质量 · 采样中",side:side)
            } else if authenticated, op=="quality", e.count==2,
                      let detail=e[1] as? String, detail.hasPrefix("网络质量 · "), detail.count<=80 {
                // Local helper metadata only. Do not forward it to InputSink or announce every sample.
                status.stringValue=detail
                status.setAccessibilityLabel("已连接。"+detail)
            } else if authenticated, op=="heartbeat-timeout", e.count==1 {
                finish("心跳超时，Mac 端按键已释放。请检查网络并重新连接。")
                return
            } else if authenticated {
                if let point=input.apply(e) {
                    do {try control?.write(contentsOf:Data("back \(point)\n".utf8))}
                    catch {finish("无法切回 Windows，已断开。");return}
                }
            } else {finish("对端还未验证，已断开。");return}
        }
        if buffer.count>512 {finish("本机输入流异常，已断开。")}
    }
    @objc func disconnect() {finish("已断开连接；可随时重新连接。")}
    private func finish(_ message:String,state:LinkState = .paused) {
        session=UUID();watchdog?.invalidate();watchdog=nil
        inbound?.readabilityHandler=nil;inbound=nil
        try? control?.close();control=nil
        if let child,child.isRunning {child.terminate()}
        child=nil;authenticated=false;input.release();buffer.removeAll()
        setRunning(false);show(state,message)
    }
    func capture(_ path:String, state:String, dark:Bool, compact:Bool) throws {
        NSApp.appearance=NSAppearance(named:dark ? .darkAqua : .aqua)
        makeWindow()
        if compact {window.setContentSize(NSSize(width:552,height:536))}
        if ["left","right","connecting","quality"].contains(state) {
            host.stringValue="192.168.50.10";bind.stringValue="192.168.50.20"
        }
        switch state {
        case "quality": setRunning(true);show(.paired,"样例 · 网络质量 · 稳定 · 心跳间隔中位数 301 ms · 抖动 2 ms",side:.left)
        case "left": setRunning(true);show(.paired,"样例：配对已验证，可以跨屏使用键鼠。",side:.left)
        case "right": setRunning(true);show(.paired,"样例：配对已验证，可以跨屏使用键鼠。",side:.right)
        case "connecting": setRunning(true);show(.verifying,"正在验证配对证书。验证通过前不会接收键鼠。")
        case "paused": show(.paused,"已断开连接；可随时重新连接。")
        case "permission": show(.permission,"在系统设置中为 dedge 开启「设备控制和数据访问」，然后重试。")
        default:break
        }
        guard let view=window.contentView else {throw CocoaError(.fileWriteUnknown)}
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
        let guide=makeSetupGuide()
        precondition(guide.buttons.count==2 && guide.informativeText.contains("F12") && guide.informativeText.contains("设备控制和数据访问"))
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
            let sink=InputSink(displayBounds:{display},postEvent:{emitted.append($0.location)})
            sink.side=side
            precondition(sink.apply(["enter",5000])==nil)
            precondition(sink.apply(["move",5*sign,20])==nil)
            let landed=sink.apply(["move",-12*sign,10])
            precondition(landed==6003 && emitted.count==3 && emitted.last?.x==b &&
                         abs((emitted.last?.y ?? -1)-179.5)<0.01)
        }
        // In single-screen mode even repeated overshoot stays on the chosen display.
        var pinned:[CGPoint]=[]
        let fixed=InputSink(singleScreen:true,displayBounds:{display},postEvent:{pinned.append($0.location)})
        for side in [ScreenSide.left, .right] {
            fixed.side=side
            _=fixed.apply(["enter",5000])
            precondition(pinned.last?.x == display.midX)
            for dx in [-1000,1000,-1000,1000] {
                precondition(fixed.apply(["move",dx,0])==nil)
                precondition(pinned.last?.x == (dx < 0 ? display.minX : display.maxX-1))
            }
            fixed.release()
        }
        // Test the actual app-side layout exchange parser with a local mock status frame only.
        let id=UUID();session=id;child=Process();authenticated=false
        read(Data("[\"status\",\"connected\",\"left\"]\n".utf8),id:id)
        precondition(authenticated && input.side == .left && layoutHint.stringValue.contains("Mac 右缘") && leftName.stringValue=="Mac" && stateTitle.stringValue=="已连接")
        child=Process();authenticated=false
        read(Data("[\"status\",\"connected\",\"right\"]\n".utf8),id:id)
        precondition(authenticated && input.side == .right && layoutHint.stringValue.contains("Mac 左缘") && rightName.stringValue=="Mac" && stateTitle.stringValue=="已连接")
        read(Data("[\"quality\",\"网络质量 · 稳定 · 心跳间隔中位数 301 ms · 抖动 2 ms\"]\n".utf8),id:id)
        precondition(status.stringValue.contains("抖动") && input.side == .right && authenticated)
        read(Data("[\"heartbeat-timeout\"]\n".utf8),id:id)
        precondition(!authenticated && status.stringValue.contains("心跳超时"))
        let eof=UUID();session=eof;child=Process();authenticated=false
        read(Data(),id:eof)
        precondition(child==nil && stateTitle.stringValue=="连接未完成" && status.stringValue.contains("共享"))
        finish("已断开。")
        print("AppKit GUI: offline controls, negotiated sides and mirrored return geometry OK. No network/input.")
    }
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
