"""Windows owner starts this foreground program explicitly; Ctrl+C exits, F12 returns."""
import argparse
import ctypes as C
from ctypes import wintypes as W
import select
import socket
import threading
import time
from contextlib import suppress
from link_quality import LinkQuality
from bridge import DEAD, HEARTBEAT, PORT, READY, SIDES, Edge, Queue, Reader, first_messages, office_ip, packet, tls_context, valid_event, verify_peer, win_return_x, relative_y, native_y, elapsed32, RAW_MAX_AGE_MS

def serve(args, ctx, channel, state, stop, status):
    with socket.socket() as listener:
        try:
            listener.bind((args.bind, PORT))
            listener.listen(2)
        except OSError:
            status("无法监听：请核对 Windows 办公网 IP，或检查端口是否已占用。")
            return
        listener.settimeout(.25)
        status("已启用：等待已配对的 Mac。")
        while not stop.is_set():
            try:
                raw, addr = listener.accept()
            except socket.timeout:
                continue
            with raw:
                if addr[0] != args.peer or state["locked"]:
                    continue
                try:
                    raw.settimeout(DEAD)
                    raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    with ctx.wrap_socket(raw,server_side=True) as sock:
                        verify_peer(sock,args.peer_cert)
                        reader = Reader()
                        frames = first_messages(reader, sock)
                        if frames != [READY] or not valid_event(frames[0]):
                            raise ValueError("Peer does not support the authenticated layout protocol")
                        sock.sendall(packet(["layout",args.side]))
                        channel.reset()
                        state["back"] = False
                        state["back_y"] = None
                        state["connected"] = True
                        status("已加密连接。Windows "+("左侧" if args.side=="left" else "右侧")+"移入 Mac，F12 可切回。")
                        quality = LinkQuality()
                        last = time.monotonic(); beat=0
                        while not stop.is_set() and not state["locked"]:
                            now = time.monotonic()
                            if now-last > DEAD:
                                status("心跳超时；等待已配对的 Mac。")
                                break
                            events = channel.drain()
                            if now >= beat:
                                quality.sent(now)
                                events.insert(0,["ping"])
                                beat=now+HEARTBEAT
                            if events:
                                sock.sendall(b"".join(packet(e) for e in events))
                            if sock.pending() or select.select([sock],[],[],.008)[0]:
                                for e in reader.read(sock):
                                    if not valid_event(e) or e[0] not in {"pong","back"}:
                                        raise ValueError("Unexpected Mac message")
                                    last = time.monotonic()
                                    if e[0] == "pong":
                                        report = quality.pong(last)
                                        if report: status(report)
                                    elif e[0] == "back":
                                        state["back_y"] = e[1]
                                        state["back"] = True
                except (OSError, ValueError, EOFError, BufferError):
                    if not stop.is_set(): status("连接已结束或身份不符；等待已配对的 Mac。")
                finally:
                    state["connected"] = False
                    state["back"] = True
                    channel.reset()

def main():
    parser=argparse.ArgumentParser(description="OfficeInputBridge Windows | F12 returns, Ctrl+C stops")
    parser.add_argument("--side", choices=SIDES, default="left", help="Mac placement relative to Windows")
    parser.add_argument("--check-native", action="store_true", help="check Windows structures/display only; no listener or hooks")
    for n in ("bind","peer","cert","key","peer-cert"):
        parser.add_argument("--"+n)
    args=parser.parse_args()
    if not args.check_native and not all((args.bind,args.peer,args.cert,args.key,args.peer_cert)):
        parser.error("bind, peer, cert, key and peer-cert are required when starting")
    run(args)

def run(args, stop=None, status=None):
    if status is None:
        status=lambda message:print(message,flush=True)
    if not args.check_native:
        args.bind=office_ip(args.bind);args.peer=office_ip(args.peer)
        ctx=tls_context(True,args.peer_cert,args.cert,args.key)
    u=C.WinDLL("user32",use_last_error=True)
    k=C.WinDLL("kernel32",use_last_error=True)
    wts=C.WinDLL("wtsapi32",use_last_error=True)
    P=C.c_ssize_t
    U=C.c_size_t
    FUN=C.WINFUNCTYPE(P, C.c_int,U,P)
    WPROC=C.WINFUNCTYPE(P,W.HWND,W.UINT,U,P)
    class KT(C.Structure):
        _fields_=[("vk",W.DWORD),("scan",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",U)]
    class MT(C.Structure):
        _fields_=[("pos",W.POINT),("data",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",U)]
    class WC(C.Structure):
        _fields_=[("style",W.UINT),("proc",WPROC),("cls",C.c_int),("wnd",C.c_int),
            ("instance",W.HINSTANCE),("icon",W.HANDLE),("cursor",W.HANDLE),("background",W.HANDLE),("menu",W.LPCWSTR),("name",W.LPCWSTR)]
    class MI(C.Structure):
        _fields_=[("size",W.DWORD),("monitor",W.RECT),("work",W.RECT),("flags",W.DWORD)]
    class RID(C.Structure):
        _fields_=[("page",W.USHORT),("usage",W.USHORT),("flags",W.DWORD),("target",W.HWND)]
    class HEADER(C.Structure):
        _fields_=[("kind",W.DWORD),("size",W.DWORD),("device",W.HANDLE),("wparam",U)]
    class RAWMOUSE(C.Structure):
        _fields_=[("flags",W.USHORT),("buttons",W.ULONG),("raw_buttons",W.ULONG),("dx",W.LONG),("dy",W.LONG),("extra",W.ULONG)]
    def sig(lib,name,restype,*types):
        fn=getattr(lib,name);fn.restype=restype;fn.argtypes=types;return fn
    module=sig(k,"GetModuleHandleW",W.HMODULE,W.LPCWSTR)(None)
    call=sig(u,"CallNextHookEx",P,W.HANDLE,C.c_int,U,P)
    hook=sig(u,"SetWindowsHookExW",W.HANDLE,C.c_int,FUN,W.HINSTANCE,W.DWORD)
    unhook=sig(u,"UnhookWindowsHookEx",W.BOOL,W.HANDLE)
    defproc=sig(u,"DefWindowProcW",P,W.HWND,W.UINT,U,P)
    rawread=sig(u,"GetRawInputData",W.UINT,W.HANDLE,W.UINT,C.c_void_p,C.POINTER(W.UINT),W.UINT)
    register=sig(u,"RegisterRawInputDevices",W.BOOL,C.POINTER(RID),W.UINT,W.UINT)
    create=sig(u,"CreateWindowExW",W.HWND,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p)
    cursor = sig(u,"GetCursorPos",W.BOOL,C.POINTER(W.POINT))
    warp = sig(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)
    # The low-level mouse hook supplies per-monitor-aware screen coordinates.
    # Read the full monitor rectangle (not the taskbar work area) in that same space.
    pmv2=C.c_void_p(-4)
    sig(u,"SetProcessDpiAwarenessContext",W.BOOL,C.c_void_p)(pmv2)
    if not sig(u,"SetThreadDpiAwarenessContext",C.c_void_p,C.c_void_p)(pmv2):
        raise C.WinError(C.get_last_error())
    monitor_from=sig(u,"MonitorFromPoint",W.HANDLE,W.POINT,W.DWORD)
    monitor_info=sig(u,"GetMonitorInfoW",W.BOOL,W.HANDLE,C.POINTER(MI))
    msgtime=sig(u,"GetMessageTime",W.LONG)
    ticks=sig(k,"GetTickCount64",C.c_uint64)

    def primary_bounds():
        # Windows keeps the primary monitor at desktop origin; negative coordinates
        # may be present on other displays. GetMonitorInfo returns exclusive ends.
        mi=MI();mi.size=C.sizeof(MI)
        if not monitor_info(monitor_from(W.POINT(0,0),1),C.byref(mi)) or not mi.flags&1:
            raise RuntimeError("Could not determine physical primary display")
        r=mi.monitor
        if r.right-r.left<320 or r.bottom-r.top<240:
            raise RuntimeError("No active primary display")
        return r.left,r.top,r.right-1,r.bottom-1

    left,top,right,bottom=primary_bounds()
    if args.check_native:
        assert C.sizeof(HEADER)==(24 if C.sizeof(C.c_void_p)==8 else 16)
        assert C.sizeof(RAWMOUSE)==24 and RAWMOUSE.dx.offset==12
        pos=W.POINT()
        if not cursor(C.byref(pos)):raise C.WinError(C.get_last_error())
        print(f"Native check OK; physical primary {right-left+1}x{bottom-top+1}; no sockets or hooks.")
        return
    queue=Queue()
    if stop is None: stop=threading.Event()
    state={"connected":False,"back":False,"back_y":None,"locked":False}
    edge=Edge(args.side)
    def boundary_x():
        return left if args.side=="left" else right
    local_keys=set(); local_buttons=set(); consumed=set()
    remote=False
    remote_stamp=0
    remote_y=(top+bottom)//2
    swallow_f12=False

    def leave(notify,return_p=None):
        nonlocal remote
        if not remote:
            return
        remote=False
        if notify and state["connected"]:
            queue.push(["leave"])
        edge.returned()
        y=native_y(return_p,top,bottom) if return_p is not None else max(top,min(bottom,remote_y))
        warp(win_return_x(args.side,right,left),y)

    def enter(y,stamp):
        nonlocal remote,remote_y,remote_stamp
        if remote or not state["connected"] or state["back"] or local_keys or local_buttons:
            return
        remote_y=max(top,min(bottom,y))
        if queue.push(["enter",relative_y(remote_y,top,bottom)]):
            remote=True
            remote_stamp=stamp
            edge.returned()

    def pending_return():
        if not state["back"] and state["connected"]:
            return False
        y=state["back_y"]
        state["back_y"]=None
        state["back"]=False
        leave(False,y)
        if not state["connected"]:
            edge.clear_contact()
        return True

    def can_enter():
        return state["connected"] and not state["back"] and not state["locked"] and not local_keys and not local_buttons

    @FUN
    def mouse(code,msg,ptr):
        if code<0: return call(None,code,msg,ptr)
        try:
            s=C.cast(ptr,C.POINTER(MT)).contents
            if s.flags & 1:
                return call(None,code,msg,ptr)
            pending_return()
            if msg==0x0200:
                if remote:
                    return 1
                edge.observe(s.pos.x,boundary_x(),s.time,can_enter() and top<=s.pos.y<=bottom)
                return call(None,code,msg,ptr)
            buttons={0x201:(0,True),0x202:(0,False),0x204:(1,True),0x205:(1,False),0x207:(2,True),0x208:(2,False)}
            if msg in buttons:
                bid,down=buttons[msg]
                token=("button",bid)
                if not down and token in consumed and not remote:
                    consumed.discard(token);return 1
                if remote:
                    if down: consumed.add(token)
                    else: consumed.discard(token)
                    if not queue.push(["button",bid,down]):leave(False)
                    return 1
                if down:
                    local_buttons.add(bid);edge.clear_contact()
                else:local_buttons.discard(bid)
            if remote and msg in (0x20A,0x20E):
                amount=C.c_int16(s.data>>16).value
                if not queue.push(["wheel",amount if msg==0x20A else 0,amount if msg==0x20E else 0]):leave(False)
                return 1
            if remote and msg in (0x20B,0x20C):
                return 1
        except Exception:
            leave(True)
        return call(None,code,msg,ptr)

    @FUN
    def key(code,msg,ptr):
        nonlocal swallow_f12
        if code<0:return call(None,code,msg,ptr)
        try:
            s=C.cast(ptr,C.POINTER(KT)).contents
            if s.flags & 0x10:
                return call(None,code,msg,ptr)
            down=not bool(s.flags & 0x80); vk=s.vk; extended=bool(s.flags & 1)
            if vk==123 and (remote or swallow_f12):
                swallow_f12=down
                if down:leave(True)
                return 1
            pending_return()
            token=("key",vk,extended)
            if not down and token in consumed and not remote:
                consumed.discard(token);return 1
            if remote:
                if down:consumed.add(token)
                else:consumed.discard(token)
                if not queue.push(["key",vk,extended,down]):leave(False)
                return 1
            if down:
                local_keys.add(token);edge.clear_contact()
            else:local_keys.discard(token)
        except Exception:
            leave(True)
        return call(None,code,msg,ptr)

    @WPROC
    def wnd(hwnd,msg,wp,lp):
        nonlocal left,top,right,bottom
        try:
            if msg==0x007E:  # WM_DISPLAYCHANGE: discard old geometry and intent
                left,top,right,bottom=primary_bounds()
                leave(True)
                edge.reset()
            if msg==0x02B1:
                if wp in (2,4,6,7):
                    state["locked"]=True; leave(True); edge.reset()
                elif wp in (1,3,5,8):
                    state["locked"]=False
                return 0
            if msg==0x00FF and state["connected"] and not pending_return():
                n=W.UINT()
                if rawread(lp,0x10000003,None,C.byref(n),C.sizeof(HEADER))==0 and C.sizeof(HEADER)+C.sizeof(RAWMOUSE)<=n.value<=256:
                    buf=C.create_string_buffer(n.value)
                    if rawread(lp,0x10000003,buf,C.byref(n),C.sizeof(HEADER))==n.value:
                        if HEADER.from_buffer_copy(buf).kind==0:
                            m=RAWMOUSE.from_buffer_copy(buf,C.sizeof(HEADER))
                            if not (m.flags&1) and (m.dx or m.dy):
                                stamp=msgtime() & 0xffffffff
                                t=ticks() & 0xffffffff
                                if remote:
                                    # Queued local raw motion is not remote movement.
                                    if elapsed32(stamp,remote_stamp)<0x80000000 and elapsed32(t,stamp)<=RAW_MAX_AGE_MS:
                                        if not queue.push(["move",max(-16384,min(16384,m.dx)),max(-16384,min(16384,m.dy))]):leave(False)
                                else:
                                    pos=W.POINT()
                                    if cursor(C.byref(pos)) and edge.push(pos.x,boundary_x(),m.dx,m.dy,stamp,t,can_enter() and top<=pos.y<=bottom):
                                        enter(pos.y,stamp)
            if msg==0x0113:
                pending_return()  # timer only handles disconnect/return, never entry
                return 0
        except Exception:
            leave(True)
        return defproc(hwnd,msg,wp,lp)

    cls=WC();cls.proc=wnd;cls.instance=module;cls.name="OfficeInputBridgeLocal"
    if not sig(u,"RegisterClassW",W.ATOM,C.POINTER(WC))(C.byref(cls)):
        raise C.WinError(C.get_last_error())
    hwnd=create(0,cls.name,cls.name,0,0,0,0,0,None,None,module,None)
    if not hwnd:
        raise C.WinError(C.get_last_error())
    rid=RID(1,2,0x100,hwnd)
    if not register(C.byref(rid),1,C.sizeof(RID)):
        raise C.WinError(C.get_last_error())
    if not sig(wts,"WTSRegisterSessionNotification",W.BOOL,W.HWND,W.DWORD)(hwnd,0):
        raise C.WinError(C.get_last_error())
    set_timer=sig(u,"SetTimer",U,W.HWND,U,W.UINT,C.c_void_p)
    set_timer(hwnd,1,12,None)
    # Do not install input hooks until a paired accessible Mac sends TLS-authenticated ready.
    thread=threading.Thread(target=serve,args=(args,ctx,queue,state,stop,status),daemon=True)
    thread.start()
    m=kbd=None
    pump=sig(u,"PeekMessageW",W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
    dispatch=sig(u,"DispatchMessageW",P,C.POINTER(W.MSG))
    try:
        msg=W.MSG()
        while thread.is_alive() and not stop.is_set():
            if state["connected"] and not m and not state["locked"]:
                m=hook(14,mouse,module,0);kbd=hook(13,key,module,0)
                if not m or not kbd:
                    raise C.WinError(C.get_last_error())
                edge.reset()
            elif (not state["connected"] or state["locked"]) and m:
                leave(False);unhook(m);unhook(kbd);m=kbd=None
                local_keys.clear(); local_buttons.clear(); consumed.clear()
            while pump(C.byref(msg),None,0,0,1):
                dispatch(C.byref(msg))
            time.sleep(.002)
    except KeyboardInterrupt:
        pass
    finally:
        leave(True);stop.set()
        for h in (m,kbd):
            if h:unhook(h)
        sig(u,"KillTimer",W.BOOL,W.HWND,U)(hwnd,1)
        sig(wts,"WTSUnRegisterSessionNotification",W.BOOL,W.HWND)(hwnd)
        sig(u,"DestroyWindow",W.BOOL,W.HWND)(hwnd)
        sig(u,"UnregisterClassW",W.BOOL,W.LPCWSTR,W.HINSTANCE)(cls.name,module)
        thread.join(timeout=2*DEAD+.5)
        status("已停止，键鼠留在 Windows。")

if __name__=="__main__":
    main()
