"""macOS Quartz receiver. Operator starts this visibly; never captures local keys."""
import argparse
import ctypes as C
import socket
import time
from bridge import DEAD, PORT, EDGE_INSET, relative_y, ReturnEdge, Reader, office_ip, packet, paired_mac_layout, tls_context, valid_event, verify_peer

KEYS = {65:0,83:1,68:2,70:3,72:4,71:5,90:6,88:7,67:8,86:9,66:11,81:12,87:13,69:14,82:15,89:16,84:17,
        49:18,50:19,51:20,52:21,54:22,53:23,187:24,57:25,55:26,189:27,56:28,48:29,221:30,79:31,85:32,
        219:33,73:34,80:35,13:36,76:37,74:38,222:39,75:40,186:41,220:42,188:43,191:44,78:45,77:46,
        190:47,9:48,32:49,192:50,8:51,27:53,91:55,92:54,160:56,20:57,164:58,162:59,161:60,165:61,163:62,
        113:120,114:99,115:118,116:96,117:97,118:98,119:100,120:101,121:109,122:103,112:122,
        36:115,35:119,33:116,34:121,46:117,37:123,39:124,40:125,38:126,
        96:82,97:83,98:84,99:85,100:86,101:87,102:88,103:89,104:91,105:92,106:67,107:69,109:78,110:65,111:75}
MOD = {56:0x20000,60:0x20000,59:0x40000,62:0x40000,58:0x80000,61:0x80000,55:0x100000,54:0x100000}
DOUBLE_CLICK = .4

class CGPoint(C.Structure):
    _fields_=[("x",C.c_double),("y",C.c_double)]
class CGSize(C.Structure):
    _fields_=[("w",C.c_double),("h",C.c_double)]
class CGRect(C.Structure):
    _fields_=[("origin",CGPoint),("size",CGSize)]

class Quartz:
    def __init__(self, check=False):
        q=C.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        f=C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        def bind(lib,name,out,*args):
            fn=getattr(lib,name);fn.restype=out;fn.argtypes=args;return fn
        ref=C.c_void_p
        u32=C.c_uint32
        allowed=bind(q,"CGPreflightPostEventAccess",C.c_bool)()
        if not check and not allowed:
            raise PermissionError("当前启动的程序没有 macOS 辅助功能权限；未连接、未发送输入。")
        did=bind(q,"CGMainDisplayID",u32)()
        b=bind(q,"CGDisplayBounds",CGRect,u32)(did)
        self.left=b.origin.x;self.top=b.origin.y
        self.right=self.left+b.size.w-1;self.bottom=self.top+b.size.h-1
        if self.right-self.left<200 or self.bottom-self.top<200:raise RuntimeError("No active display")
        self.mk_mouse=bind(q,"CGEventCreateMouseEvent",ref,ref,u32,CGPoint,u32)
        self.mk_key=bind(q,"CGEventCreateKeyboardEvent",ref,ref,C.c_uint16,C.c_bool)
        self.mk_wheel=bind(q,"CGEventCreateScrollWheelEvent",ref,ref,u32,u32)
        self.set_flags=bind(q,"CGEventSetFlags",None,ref,C.c_uint64)
        self.set_type=bind(q,"CGEventSetType",None,ref,u32)
        self.set_field=bind(q,"CGEventSetIntegerValueField",None,ref,u32,C.c_int64)
        self.post=bind(q,"CGEventPost",None,u32,ref)
        self.release=bind(f,"CFRelease",None,ref)
        self.x=self.left+EDGE_INSET;self.y=(self.top+self.bottom)/2
        self.active=False
        self.side="left"
        self.keys=set();self.buttons=set();self.clicks={}
        self.wheel=[0,0]
        if check:print(f"Native check OK; main display {b.size.w:.0f}x{b.size.h:.0f}; app post-access={allowed}; no sockets or events.")

    def flags(self):
        v=0
        for k in self.keys:v|=MOD.get(k,0)
        return v

    def send(self,e):
        if not e:raise RuntimeError("Quartz could not create event")
        try:
            self.set_flags(e,self.flags());self.post(0,e)
        finally:
            self.release(e)

    def mouse(self,typ,btn=0,count=None):
        event=self.mk_mouse(None,typ,CGPoint(self.x,self.y),btn)
        if event and count is not None:
            self.set_field(event,1,count)
        self.send(event)
    def key(self, vk, extended, down):
        code=76 if vk==13 and extended else KEYS.get(vk)
        if code is None:return
        if not down and code not in self.keys:return
        repeat=down and code in self.keys
        if down:self.keys.add(code)
        else:self.keys.discard(code)
        event=self.mk_key(None,code,down)
        if event and code in MOD:
            self.set_type(event,12)
        if event and repeat:
            self.set_field(event,8,1)
        self.send(event)

    def button(self,n,down):
        if down:
            old=self.clicks.get(n)
            now=time.monotonic()
            count=(old[3]+1 if old and now-old[0]<=DOUBLE_CLICK and abs(self.x-old[1])<5 and abs(self.y-old[2])<5 else 1)
            self.clicks[n]=(now,self.x,self.y,count)
            self.buttons.add(n)
        else:
            if n not in self.buttons:return
            self.buttons.remove(n)
            count=self.clicks.get(n,(0,0,0,1))[3]
        self.mouse(((1,2),(3,4),(25,26))[n][0 if down else 1],n,count)

    def release_all(self):
        for btn in sorted(self.buttons):
            self.button(btn,False)
        for code in sorted(self.keys):
            self.keys.discard(code)
            event=self.mk_key(None,code,False)
            if event and code in MOD:self.set_type(event,12)
            self.send(event)
        self.active=False
        self.clicks.clear()
        self.wheel=[0,0]

    def apply(self,e):
        op=e[0]
        if op=="enter":
            self.release_all()
            self.active=True
            self.edge=ReturnEdge(self.side)
            self.x=self.right-EDGE_INSET if self.side=="left" else self.left+EDGE_INSET
            self.y=self.top+(self.bottom-self.top)*e[1]/10000
            self.mouse(5)
        elif op=="leave":
            self.release_all()
        elif not self.active:
            return False
        elif op=="move":
            dx,dy=e[1:]
            next_x=self.x+dx
            self.x=max(self.left,min(self.right,next_x))
            self.y=max(self.top,min(self.bottom,self.y+dy))
            if self.edge.moved(next_x,self.right if self.side=="left" else self.left,dx,not self.buttons):
                p=relative_y(self.y,self.top,self.bottom)
                self.mouse(5)
                self.release_all()
                return p
            b=min(self.buttons) if self.buttons else None
            self.mouse(5 if b is None else (6,7,27)[b],0 if b is None else b)
        elif op=="button":
            self.button(*e[1:])
        elif op=="key":
            self.key(*e[1:])
        elif op=="wheel":
            self.wheel=[self.wheel[0]+e[1],self.wheel[1]+e[2]]
            y,x=[int(t/120) for t in self.wheel]
            if y or x:
                self.wheel=[self.wheel[0]-y*120,self.wheel[1]-x*120]
                self.send(self.mk_wheel(None,1,2,C.c_int32(y),C.c_int32(x)))
        return False

def handle(sock, target):
    r=Reader()
    try:
        target.side,pending=paired_mac_layout(r,sock)
        last=time.monotonic()
        def apply(events):
            nonlocal last
            for e in events:
                if not valid_event(e) or e[0] in ("ready","layout","back","pong"):
                    raise ValueError("Unexpected Windows event")
                if e==["ping"]:
                    last=time.monotonic();sock.sendall(packet(["pong"]))
                else:
                    returned=target.apply(e)
                    if type(returned) is int:
                        sock.sendall(packet(["back",returned]))
                if time.monotonic()-last > DEAD:
                    raise TimeoutError("Heartbeat expired")
        apply(pending)
        while True:
            apply(r.read(sock))
    finally:
        target.release_all()

def main():
    p=argparse.ArgumentParser(description="OfficeInputBridge Mac | foreground, Ctrl+C stops")
    p.add_argument("--check-native", action="store_true", help="check Quartz bindings/display only; no listener/events")
    for a in ("host","bind","cert","key","peer-cert"):p.add_argument("--"+a)
    args=p.parse_args()
    if args.check_native:
        Quartz(check=True)
        return
    if not all((args.host,args.bind,args.cert,args.key,args.peer_cert)):
        p.error("host, bind, cert, key and peer-cert are required when starting")
    args.host=office_ip(args.host);args.bind=office_ip(args.bind)
    ctx=tls_context(False,args.peer_cert,args.cert,args.key)
    dest=Quartz()
    print("当前只与已配对的 Windows 办公主机连接；Ctrl+C 停止。",flush=True)
    try:
        with socket.create_connection((args.host,PORT),timeout=DEAD,source_address=(args.bind,0)) as raw:
            raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            with ctx.wrap_socket(raw,server_hostname=args.host) as sock:
                verify_peer(sock,args.peer_cert)
                print("双方证书验证成功。关闭窗口或 Ctrl+C 可结束。",flush=True)
                handle(sock,dest)
    except (KeyboardInterrupt,EOFError):
        pass
    finally:
        dest.release_all(); print("Mac 已断开。",flush=True)

if __name__=="__main__":
    main()
