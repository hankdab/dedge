import AppKit

/// Receiver-only visual feedback. The surface is nonactivating and transparent to input.
@MainActor final class FileHalo:NSView {
    let bar=NSProgressIndicator()
    var anchor=CGPoint(x:132,y:86)
    var count=1,completed=0,skipped=0
    var doneBytes:Int64=0,total:Int64=0
    var copy=false,big=false
    var fraction:Double=0
    var burst:Double?
    let reduced=NSWorkspace.shared.accessibilityDisplayShouldReduceMotion

    override init(frame:NSRect) {
        super.init(frame:frame)
        bar.isIndeterminate=false;bar.style = .bar;bar.minValue=0;bar.maxValue=100
        bar.controlSize = .small
        bar.setAccessibilityLabel("复制进度")
        bar.isHidden=true
        addSubview(bar)
        setAccessibilityElement(false)
    }
    required init?(coder:NSCoder) {fatalError()}

    var card:NSRect {
        let x=max(8,min(bounds.width-252,anchor.x-122))
        let y=anchor.y>=108 ? anchor.y-103 : anchor.y+41
        return NSRect(x:x,y:y,width:244,height:57)
    }
    func update() {
        bar.isHidden = !copy || !big || burst != nil
        bar.frame=NSRect(x:card.minX+14,y:card.minY+7,width:216,height:9)
        bar.doubleValue=fraction*100
        needsDisplay=true
    }
    override var isOpaque:Bool {false}
    override func draw(_ dirtyRect:NSRect) {
        guard let ctx=NSGraphicsContext.current?.cgContext else {return}
        ctx.clear(dirtyRect)
        let blue=NSColor(srgbRed:0.11,green:0.57,blue:1,alpha:1)
        let violet=NSColor(srgbRed:0.61,green:0.29,blue:1,alpha:1)
        let t=burst ?? 0
        let r:CGFloat=26+13*t
        let rect=NSRect(x:anchor.x-r,y:anchor.y-r,width:r*2,height:r*2)
        ctx.saveGState()
        ctx.setAlpha(1-t)
        let bubble=NSBezierPath(ovalIn:rect)
        ctx.setShadow(offset:.zero,blur:12,color:blue.withAlphaComponent(0.58).cgColor)
        NSGradient(colors:[NSColor.white.withAlphaComponent(0.72),blue.withAlphaComponent(0.15),
                            violet.withAlphaComponent(0.35)])?.draw(in:bubble,angle:286)
        ctx.setShadow(offset:.zero,blur:0,color:nil)
        bubble.lineWidth=2.8
        violet.withAlphaComponent(0.92).setStroke();bubble.stroke()
        for (start,end,ink) in [(40,158,NSColor.white),(153,275,blue),(276,340,violet)] {
            let edge=NSBezierPath()
            edge.appendArc(withCenter:anchor,radius:r-0.7,startAngle:CGFloat(start),endAngle:CGFloat(end))
            edge.lineCapStyle = .round;edge.lineWidth=1.9
            ink.withAlphaComponent(0.96).setStroke();edge.stroke()
        }
        if copy && fraction>0 {
            let progress=NSBezierPath()
            progress.appendArc(withCenter:anchor,radius:r+4,startAngle:90,endAngle:90-360*fraction,clockwise:true)
            progress.lineCapStyle = .round;progress.lineWidth=3.4
            blue.setStroke();progress.stroke()
        }
        if burst==nil {
            let title=count>1 ? "\(count)" : copy ? "\(Int(fraction*100))%" : "+"
            let text=title as NSString
            let shadow=NSShadow();shadow.shadowBlurRadius=3;shadow.shadowColor=NSColor.black.withAlphaComponent(0.4)
            let attrs:[NSAttributedString.Key:Any]=[.font:NSFont.monospacedDigitSystemFont(ofSize:13,weight:.bold),
                                                    .foregroundColor:NSColor.white,.shadow:shadow]
            let size=text.size(withAttributes:attrs)
            text.draw(at:NSPoint(x:anchor.x-size.width/2,y:anchor.y-size.height/2),withAttributes:attrs)
        } else {
            for i in 0..<11 {
                let a=Double(i)*2*Double.pi/11
                let d=27+t*(19+Double(i%3)*8)
                let size=CGFloat(5-3*t)
                let droplet=NSBezierPath(ovalIn:NSRect(x:anchor.x+cos(a)*d-size/2,y:anchor.y+sin(a)*d-size/2,width:size,height:size))
                (i%2==0 ? blue : violet).setFill();droplet.fill()
            }
        }
        ctx.restoreGState()
        if copy && big && burst==nil {
            ctx.saveGState()
            ctx.setShadow(offset:CGSize(width:0,height:-2),blur:7,color:NSColor.black.withAlphaComponent(0.17).cgColor)
            let surface=NSBezierPath(roundedRect:card,xRadius:13,yRadius:13)
            NSColor(srgbRed:0.10,green:0.12,blue:0.21,alpha:0.94).setFill();surface.fill()
            ctx.restoreGState()
            let bytes=ByteCountFormatter()
            bytes.countStyle = .file
            let label="\(completed + skipped)/\(count) 项   ·   \(bytes.string(fromByteCount:doneBytes)) / \(bytes.string(fromByteCount:total))"
            let line:NSDictionary=[NSAttributedString.Key.font:NSFont.monospacedDigitSystemFont(ofSize:12,weight:.medium),
                                   NSAttributedString.Key.foregroundColor:NSColor.white]
            (label as NSString).draw(in:card.insetBy(dx:14,dy:9).offsetBy(dx:0,dy:-2),withAttributes:line as? [NSAttributedString.Key:Any])
        }
    }
}

@MainActor final class FileFeedback {
    let halo=FileHalo(frame:NSRect(x:0,y:0,width:270,height:220))
    private var panel:NSPanel?
    private var animation:Timer?
    private var pendingPlacement=false
    #if DEDGE_PREVIEW
    private(set) var placements=0
    #endif
    private var current:Int?
    private var copyingBegan:TimeInterval=0
    private var began=CGPoint.zero
    private var traveled=false
    private(set) var position=CGPoint.zero
    private let bounds:CGRect
    private let macSide:ScreenSide
    private let visible:Bool
    init(side:ScreenSide,bounds:CGRect,visible:Bool) {
        self.bounds=bounds;macSide=side;self.visible=visible
    }
    func start(_ seq:Int,y:Int,count:Int)->Bool {
        guard (0...10000).contains(y),(1...4096).contains(count),bounds.width>=270,bounds.height>=220 else {return false}
        clear()
        current=seq
        began=CGPoint(x:macSide.startX(bounds),y:bounds.minY+CGFloat(y)*(bounds.height-1)/10000)
        position=began;traveled=false
        halo.copy=false;halo.big=false;halo.burst=nil;halo.count=count;halo.fraction=0
        halo.total=0;halo.doneBytes=0;halo.completed=0;halo.skipped=0
        #if !DEDGE_PREVIEW
        if visible {
            let p=NSPanel(contentRect:halo.bounds,styleMask:[.borderless,.nonactivatingPanel],
                          backing:.buffered,defer:false)
            p.backgroundColor = .clear;p.isOpaque=false;p.hasShadow=false;p.level = .floating
            p.ignoresMouseEvents=true;p.hidesOnDeactivate=false;p.isReleasedWhenClosed=false
            p.collectionBehavior=[.canJoinAllSpaces,.fullScreenAuxiliary,.ignoresCycle]
            p.contentView=halo;p.setAccessibilityElement(false)
            panel=p
        }
        #endif
        place()
        panel?.orderFrontRegardless()
        return true
    }
    private func place() {
        pendingPlacement=false
        #if DEDGE_PREVIEW
        placements+=1
        #else
        if visible,let screen=NSScreen.screens.first {
            let p=CGPoint(x:position.x-bounds.minX+screen.frame.minX,y:screen.frame.maxY-(position.y-bounds.minY))
            let origin=NSPoint(x:max(screen.frame.minX,min(p.x-135,screen.frame.maxX-270)),
                               y:max(screen.frame.minY,min(p.y-110,screen.frame.maxY-220)))
            panel?.setFrameOrigin(origin)
            halo.anchor=CGPoint(x:p.x-origin.x,y:p.y-origin.y)
            _=CGWarpMouseCursorPosition(position)
        }
        #endif
        halo.update()
    }
    func move(_ seq:Int,dx:Int,dy:Int) {
        guard current==seq,!halo.copy,(-16384...16384).contains(dx),(-16384...16384).contains(dy) else {return}
        position=CGPoint(x:max(bounds.minX,min(bounds.maxX-1,position.x+CGFloat(dx))),
                         y:max(bounds.minY,min(bounds.maxY-1,position.y+CGFloat(dy))))
        if abs(position.x-began.x)>=18 {traveled=true}
        // Apply every delta in order (including reversals at a clamped edge),
        // but only reposition the panel and system pointer once per burst.
        guard !pendingPlacement else {return}
        pendingPlacement=true
        DispatchQueue.main.async { [weak self] in
            guard let self,self.current==seq,self.pendingPlacement,!self.halo.copy else {return}
            self.place()
        }
    }
    func release(_ seq:Int)->CGPoint? {
        guard current==seq,traveled,!halo.copy else {return nil}
        // Last drag motion must reach Finder before the release hit-test.
        // No outstanding placement can warp the pointer back during the copy.
        if pendingPlacement {place()}
        halo.copy=true;copyingBegan=ProcessInfo.processInfo.systemUptime
        halo.update()
        return position
    }
    func progress(_ seq:Int,total:Int64,written:Int64,count:Int,done:Int,skipped:Int,percent:Int) {
        guard current==seq,halo.copy,halo.burst==nil,count==halo.count,
              total>=0,(0...total).contains(written),written>=halo.doneBytes,
              done>=0,skipped>=0,done+skipped<=count,(0...100).contains(percent) else {return}
        halo.total=total;halo.doneBytes=written;halo.completed=done;halo.skipped=skipped
        halo.fraction=Double(percent)/100
        halo.big=count>1 || total>8*1024*1024 || ProcessInfo.processInfo.systemUptime-copyingBegan>0.28
        halo.update()
    }
    func finish(_ seq:Int,complete:Bool) {
        guard current==seq else {return}
        guard complete,halo.copy,!halo.reduced else {clear();return}
        let start=ProcessInfo.processInfo.systemUptime
        halo.burst=0;halo.update()
        animation=Timer.scheduledTimer(withTimeInterval:1/60,repeats:true) {[weak self] timer in
            MainActor.assumeIsolated {
                guard let self,self.current==seq else {timer.invalidate();return}
                let t=(ProcessInfo.processInfo.systemUptime-start)/0.32
                if t>=1 {self.clear()}
                else {self.halo.burst=t;self.halo.update()}
            }
        }
    }
    func clear(_ seq:Int?=nil) {
        guard seq==nil || current==seq else {return}
        pendingPlacement=false
        animation?.invalidate();animation=nil
        panel?.orderOut(nil);panel?.contentView=nil;panel=nil;current=nil
        halo.burst=nil;halo.copy=false
    }
}
