import AppKit

/// This panel never requests a system permission or touches the clipboard on appearance.
enum GuideAccess: Equatable {
    case control, input, sound, ready, preview

    static func next(control:Bool, input:Bool, sound:Bool) -> GuideAccess {
        if !control { return .control }
        if !input { return .input }
        if !sound { return .sound }
        return .ready
    }

    var pane:String {
        switch self {
        case .input: return "Privacy_ListenEvent"
        case .sound: return "Privacy_ScreenCapture"
        default: return "Privacy_Accessibility"
        }
    }

    var label:String {
        switch self {
        case .control: return "设备控制和数据访问"
        case .input: return "输入监控"
        case .sound: return "屏幕与系统音频录制"
        case .ready: return "权限已就绪"
        case .preview: return "离线预览"
        }
    }

    var explanation:String {
        switch self {
        case .control: return "允许 dedge 在这台 Mac 上使用共享键鼠。旧版 macOS 称为「辅助功能」。"
        case .input: return "已允许设备控制。使用 Mac 键鼠控制 Windows 时还需开启「输入监控」。"
        case .sound: return "键鼠权限已就绪。只有共享 Mac 系统声音时才需要这项权限。"
        case .ready: return "当前模式需要的权限都已就绪。请先在 Windows 启用共享，再回到这里连接。"
        case .preview: return "仅供预览。没有检查或请求系统权限，请只给正式安装的 dedge 授权。"
        }
    }
}

@MainActor
final class PermissionGuide: NSObject {
    let panel = NSPanel(contentRect:NSRect(x:0,y:0,width:500,height:432),
                        styleMask:[.titled], backing:.buffered, defer:false)
    let appURL:URL
    let preview:Bool
    let title = NSTextField(labelWithString:"")
    let note = NSTextField(wrappingLabelWithString:"")
    let instructions = NSTextField(wrappingLabelWithString:"")
    let path = NSTextField(wrappingLabelWithString:"")
    let status = NSTextField(wrappingLabelWithString:"")
    let locate = NSButton(title:"在访达中显示",target:nil,action:nil)
    let copy = NSButton(title:"复制路径",target:nil,action:nil)
    let open = NSButton(title:"仅打开设置",target:nil,action:nil)
    let copyOpen = NSButton(title:"复制路径并打开设置",target:nil,action:nil)
    let refresh = NSButton(title:"刷新状态",target:nil,action:nil)
    let close = NSButton(title:"返回 dedge",target:nil,action:nil)
    var onRefresh:(()->Void)?
    private(set) var current:GuideAccess = .preview
    var isShown:Bool { panel.sheetParent != nil }

    init(bundleURL:URL, preview:Bool) {
        appURL=bundleURL.resolvingSymlinksInPath().standardizedFileURL
        self.preview=preview
        super.init()
        panel.contentView=Surface(frame:NSRect(x:0,y:0,width:500,height:432))
        panel.title="dedge 授权引导"
        panel.isReleasedWhenClosed=false
        panel.hidesOnDeactivate=false
        panel.isFloatingPanel=false
        let icon=NSImageView()
        icon.image=NSWorkspace.shared.icon(forFile:preview ? Bundle.main.bundlePath : appURL.path)
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.widthAnchor.constraint(equalToConstant:44).isActive=true
        icon.heightAnchor.constraint(equalToConstant:44).isActive=true
        icon.setAccessibilityElement(false)
        let name=NSTextField(labelWithString:"dedge  ·  "+appURL.lastPathComponent)
        name.lineBreakMode = .byTruncatingMiddle
        name.font = .systemFont(ofSize:14,weight:.semibold)
        name.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        let here=NSTextField(labelWithString:"当前运行的应用")
        here.font = .systemFont(ofSize:12)
        here.textColor = .secondaryLabelColor
        let names=column([here,name],space:3)
        names.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        let file=row([icon,names,space(),locate])
        path.stringValue=appURL.path
        path.isSelectable=true
        path.font = .monospacedSystemFont(ofSize:12,weight:.regular)
        path.textColor = .secondaryLabelColor
        path.lineBreakMode = .byCharWrapping
        path.maximumNumberOfLines=2
        path.toolTip=appURL.path
        path.setAccessibilityLabel("当前应用的完整路径")
        title.font = .systemFont(ofSize:19,weight:.semibold)
        title.lineBreakMode = .byTruncatingTail
        note.textColor = .secondaryLabelColor
        status.font = .systemFont(ofSize:12)
        status.textColor = .secondaryLabelColor
        instructions.font = .systemFont(ofSize:13)
        for (button, action) in [(locate,#selector(revealApplication)), (copy,#selector(copyPath)),
                                  (open,#selector(openPane)), (copyOpen,#selector(copyAndOpen)),
                                  (refresh,#selector(recheck)), (close,#selector(dismiss))] {
            button.target=self
            button.action=action
            button.bezelStyle = .rounded
        }
        close.keyEquivalent="\u{1b}"
        copyOpen.toolTip="仅在点击时将当前应用路径写入剪贴板，并前往系统设置。"
        locate.toolTip="在访达中选中正在运行的应用，避免误选旧版或辅助工具。"
        let actions=row([copy,open,space(),copyOpen])
        let end=row([refresh,space(),close])
        let line=NSBox()
        line.boxType = .separator
        let panelContent=column([title,note,file,path,line,instructions,actions,status,end],space:12)
        panelContent.setCustomSpacing(6,after:title)
        panelContent.setCustomSpacing(6,after:file)
        panelContent.translatesAutoresizingMaskIntoConstraints=false
        let content=panel.contentView!
        content.addSubview(panelContent)
        let width:CGFloat=452
        NSLayoutConstraint.activate([
            panelContent.leadingAnchor.constraint(equalTo:content.leadingAnchor,constant:24),
            panelContent.topAnchor.constraint(equalTo:content.topAnchor,constant:22),
            panelContent.widthAnchor.constraint(equalToConstant:width)
        ])
        for view in [note,file,path,line,instructions,actions,status,end] as [NSView] {
            view.widthAnchor.constraint(equalToConstant:width).isActive=true
        }
        for label in [note,path,instructions,status] {
            label.preferredMaxLayoutWidth=width
            label.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        }
        for view in [file,actions,end] {
            view.detachesHiddenViews=false
        }
        panel.initialFirstResponder=close
        render(.preview)
    }

    private func column(_ views:[NSView],space:CGFloat) -> NSStackView {
        let stack=NSStackView(views:views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing=space
        return stack
    }

    private func row(_ views:[NSView]) -> NSStackView {
        let stack=NSStackView(views:views)
        stack.orientation = .horizontal
        stack.alignment = .centerY
        stack.spacing=8
        return stack
    }

    private func space() -> NSView {
        let v=NSView()
        v.setContentHuggingPriority(.defaultLow,for:.horizontal)
        return v
    }

    func render(_ state: GuideAccess) {
        current=state
        title.stringValue=state == .ready ? state.label : "允许「"+state.label+"」"
        if state == .preview { title.stringValue="授权引导预览" }
        note.stringValue=state.explanation
        let filename=appURL.lastPathComponent
        instructions.stringValue = state == .ready
            ? "无需再次添加应用。返回主窗口后，点「连接到 Windows」。"
            : "1.  点「复制路径并打开设置」。列表里已有 dedge 时，直接打开开关。\n\n2.  若找不到，点「+」，按 ⌘⇧G（Command + Shift + G）。\n\n3.  按 ⌘V 粘贴路径，按回车，选中 "+filename+" 后点「打开」。"
        status.stringValue = state == .ready ? "无须修改其他应用的权限。" : "仅给上方的应用授权。返回 dedge 时会自动检查。"
        for control in [locate,copy,open,copyOpen] {
            control.isEnabled = !preview && state != .preview && state != .ready
        }
        if let content=panel.contentView, let stack=content.subviews.first as? NSStackView {
            content.layoutSubtreeIfNeeded()
            let height=ceil(stack.fittingSize.height)+44
            if abs(content.bounds.height-height)>1 {
                panel.setContentSize(NSSize(width:500,height:height))
            }
            content.layoutSubtreeIfNeeded()
        }
    }

    func present(from parent:NSWindow) {
        guard parent.attachedSheet == nil else {return}
        parent.beginSheet(panel)
    }

    @objc func dismiss() { panel.sheetParent?.endSheet(panel) }
    @objc func recheck() { onRefresh?() }

    @objc func revealApplication() {
        guard !preview,locate.isEnabled else {return}
        NSWorkspace.shared.activateFileViewerSelecting([appURL])
    }

    private func writePath() -> Bool {
        guard !preview,copy.isEnabled else {return false}
        let board=NSPasteboard.general
        board.clearContents()
        let ok=board.setString(appURL.path,forType:.string)
        status.stringValue = ok ? "已复制路径。点「+」后按 ⌘⇧G，再按 ⌘V 和回车。" : "没有复制成功。请选中上方路径手动复制。"
        return ok
    }

    @objc func copyPath() { _=writePath() }
    @objc func copyAndOpen() { if writePath() { openPane() } }

    @objc func openPane() {
        guard !preview,open.isEnabled else {return}
        let urls=["com.apple.preference.security","com.apple.settings.PrivacySecurity.extension"].compactMap {
            URL(string:"x-apple.systempreferences:"+$0+"?"+current.pane)
        }
        if !urls.contains(where:{NSWorkspace.shared.open($0)}) {
            status.stringValue="请打开「系统设置」→「隐私与安全性」→「"+current.label+"」。"
        }
    }
}
