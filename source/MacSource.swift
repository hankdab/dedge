import AppKit
import CoreGraphics
import Foundation

struct SourceEdge {
    let sign:Double    // Windows is placed left (-1) or right (+1) relative to Mac.
    let boundary:Double
    var armed=true
    var began:Double?
    var pushes=0
    var last:Double?
    init(side:String,bounds:CGRect) {
        sign=side=="left" ? -1 : 1
        boundary=side=="left" ? bounds.minX : bounds.maxX-1
    }
    mutating func seen(_ x:Double,_ t:Double,_ allowed:Bool) {
        let old=last;last=x
        let travel=(x-boundary)*sign
        if travel<=(-28) {armed=true}
        if travel < 0 || !armed || !allowed {began=nil;pushes=0;return}
        if let old,(x-old)*sign>0 {began=t;pushes=0}
    }
    mutating func pushed(_ dx:Double,_ dy:Double,_ t:Double) -> Bool {
        guard armed,let began,t>=began, dx*sign>0,abs(dx)>abs(dy)/2 else {
            pushes=0
            return false
        }
        if t-began>0.1 { self.began=t;pushes=0 }
        pushes+=1
        return pushes>=2
    }
    mutating func returned(){armed=false;began=nil;last=nil}
    var rescueX:Double {boundary-42*sign}
}

private let tapCallback:CGEventTapCallBack = {_,type,event,opaque in
    guard let opaque else{return Unmanaged.passUnretained(event)}
    let input=Unmanaged<SourceInput>.fromOpaque(opaque).takeUnretainedValue()
    return input.handle(type,event)
}
final class SourceInput {
    var edge=SourceEdge(side:"left",bounds:CGRect(x:0,y:0,width:300,height:300))
    var active=false
    var localKeys=Set<CGKeyCode>(), remoteKeys=Set<CGKeyCode>(), localButtons=Set<Int>(), remoteButtons=Set<Int>()
    var x:Double=0,y:Double=0
    var bounds=CGRect.zero
    var tap:CFMachPort?
    var tapSource:CFRunLoopSource?
    var emit:(([Any])->Void)?
    var unsafe:((String)->Void)?
    var status:((String)->Void)?
    var fileMotion:((CGPoint,Int,Int)->Bool)?
    var fileUp:(()->Void)?
    var fileCancel:(()->Void)?
    private let now:()->Double = {ProcessInfo.processInfo.systemUptime}

    func arm(_ side:String) -> Bool {
        stop(notify:false)
        #if DEDGE_PREVIEW
        return false
        #else
        guard CGPreflightListenEventAccess(),CGPreflightPostEventAccess() else{return false}
        bounds=CGDisplayBounds(CGMainDisplayID())
        guard bounds.width>=200,bounds.height>=200 else{return false}
        edge=SourceEdge(side:side,bounds:bounds)
        let types:[CGEventType]=[.keyDown,.keyUp,.flagsChanged,.mouseMoved,.leftMouseDragged,.rightMouseDragged,.otherMouseDragged,
            .leftMouseDown,.leftMouseUp,.rightMouseDown,.rightMouseUp,.otherMouseDown,.otherMouseUp,.scrollWheel]
        let mask=types.reduce(CGEventMask(0)){$0 | (CGEventMask(1) << $1.rawValue)}
        let opaque=Unmanaged.passUnretained(self).toOpaque()
        guard let p=CGEvent.tapCreate(tap:.cgSessionEventTap,place:.headInsertEventTap,options:.defaultTap,eventsOfInterest:mask,callback:tapCallback,userInfo:opaque),
              let run=CFMachPortCreateRunLoopSource(kCFAllocatorDefault,p,0) else{return false}
        tap=p;tapSource=run
        CFRunLoopAddSource(CFRunLoopGetMain(),run,.commonModes)
        CGEvent.tapEnable(tap:p,enable:true)
        return true
        #endif
    }
    func stop(notify:Bool) {
        leave(notify:notify)
        if let tap {CGEvent.tapEnable(tap:tap,enable:false)}
        if let tapSource {CFRunLoopRemoveSource(CFRunLoopGetMain(),tapSource,.commonModes)}
        if let tap {CFMachPortInvalidate(tap)}
        tap=nil;tapSource=nil
        localKeys.removeAll();remoteKeys.removeAll();localButtons.removeAll();remoteButtons.removeAll()
    }
    func leave(notify:Bool, height:Int?=nil) {
        guard active else{return}
        active=false;edge.returned()
        if let height { y=bounds.minY+(bounds.height-1)*Double(height)/10000 }
        remoteKeys.removeAll();remoteButtons.removeAll()
        if notify {emit?(["leave"])}
        _=CGWarpMouseCursorPosition(CGPoint(x:edge.rescueX,y:max(bounds.minY,min(bounds.maxY-1,y))))
        status?("键鼠已回到 Mac。")
    }
    func push(_ dx:Double, _ dy:Double) {
        if !active,tap != nil,localKeys.isEmpty,localButtons.isEmpty,edge.pushed(dx,dy,now()){
            let fy=Int(max(0,min(10000,(y-bounds.minY)*10000/(bounds.height-1))))
            active=true
            emit?(["enter",fy]);status?("键鼠在 Windows。按 F12 或 Ctrl+Shift+Esc 回到 Mac。")
        }
    }
    func handle(_ type:CGEventType,_ e:CGEvent)->Unmanaged<CGEvent>? {
        let keep=Unmanaged.passUnretained(e)
        if [.tapDisabledByTimeout,.tapDisabledByUserInput].contains(type){
            DispatchQueue.main.async{[weak self] in self?.unsafe?("系统停止了输入转发，键鼠已回到 Mac。")}
            return keep
        }
        if [.mouseMoved,.leftMouseDragged,.rightMouseDragged,.otherMouseDragged].contains(type) {
            if active {
                let dx=max(-4096,min(4096,e.getIntegerValueField(.mouseEventDeltaX)))
                let dy=max(-4096,min(4096,e.getIntegerValueField(.mouseEventDeltaY)))
                if dx != 0 || dy != 0 {emit?(["motion",Int(dx),Int(dy)])}
                return nil
            }
            if type == .leftMouseDragged,localButtons.contains(0),
               fileMotion?(e.location,Int(e.getIntegerValueField(.mouseEventDeltaX)),
                            Int(e.getIntegerValueField(.mouseEventDeltaY))) == true {return nil}
            // Only the primary display is eligible for an edge transfer.
            x=e.location.x;y=e.location.y
            let eligible=type == .mouseMoved && localKeys.isEmpty && localButtons.isEmpty && y>=bounds.minY && y<bounds.maxY
            edge.seen(x,now(),eligible)
            if eligible {
                push(Double(e.getIntegerValueField(.mouseEventDeltaX)),
                     Double(e.getIntegerValueField(.mouseEventDeltaY)))
            }
            return keep
        }
        let buttons:[CGEventType:(Int,Bool)]=[.leftMouseDown:(0,true),.leftMouseUp:(0,false),
            .rightMouseDown:(1,true),.rightMouseUp:(1,false),.otherMouseDown:(2,true),.otherMouseUp:(2,false)]
        if let (k,down)=buttons[type] {
            if k==2 && e.getIntegerValueField(.mouseEventButtonNumber) != 2 {return active ? nil : keep}
            if active {
                if down {remoteButtons.insert(k)} else {remoteButtons.remove(k)}
                emit?(["button",k,down]);return nil
            }
            if k==0 && !down {fileUp?()}
            if down {localButtons.insert(k);edge.began=nil} else {localButtons.remove(k)}
            return keep
        }
        if [.keyDown,.keyUp,.flagsChanged].contains(type) {
            let code=CGKeyCode(e.getIntegerValueField(.keyboardEventKeycode)&0xffff)
            let down:Bool
            if type == .flagsChanged {
                let modifiers:Set<CGKeyCode>=[54,55,56,58,59,60,61,62]
                guard modifiers.contains(code) else{return active ? nil : keep}
                let mask:CGEventFlags
                switch code {
                case 54,55:mask = .maskCommand
                case 56,60:mask = .maskShift
                case 58,61:mask = .maskAlternate
                default:mask = .maskControl
                }
                down = e.flags.contains(mask) && !(active ? remoteKeys : localKeys).contains(code)
            } else {down=type == .keyDown}
            if down && (code==53 || code==111) {fileCancel?()}
            if active {
                let escape=(code==111 || (code==53 && e.flags.contains([.maskControl,.maskShift])))
                if escape && down {
                    leave(notify:true);return nil
                }
                if down {remoteKeys.insert(code)} else {remoteKeys.remove(code)}
                if code<=127 {emit?(["key",Int(code),down])}
                return nil
            }
            if down {localKeys.insert(code);edge.began=nil} else {localKeys.remove(code)}
            return keep
        }
        if type == .scrollWheel && active {
            let v=max(-24,min(24,e.getIntegerValueField(.scrollWheelEventDeltaAxis1)))
            let h=max(-24,min(24,e.getIntegerValueField(.scrollWheelEventDeltaAxis2)))
            if v != 0 || h != 0 {emit?(["scroll",Int(v),Int(h)])}
            return nil
        }
        return keep
    }
}
