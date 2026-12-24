"""Normal interactive Windows desktop only. No global registration at import."""
import ctypes as C
from ctypes import wintypes as W

# Physical locations: Mac virtual keycode -> (Windows Set 1 scan code, E0 prefix).
codes={0:0x1e,1:0x1f,2:0x20,3:0x21,4:0x23,5:0x22,6:0x2c,7:0x2d,8:0x2e,9:0x2f,11:0x30,
12:0x10,13:0x11,14:0x12,15:0x13,16:0x15,17:0x14,18:0x02,19:0x03,20:0x04,21:0x05,
22:0x07,23:0x06,24:0x0d,25:0x0a,26:0x08,27:0x0c,28:0x09,29:0x0b,30:0x1b,31:0x18,32:0x16,
33:0x1a,34:0x17,35:0x19,36:0x1c,37:0x26,38:0x24,39:0x28,40:0x25,41:0x27,42:0x2b,
43:0x33,44:0x35,45:0x31,46:0x32,47:0x34,48:0x0f,49:0x39,50:0x29,51:0x0e,53:0x01,
54:0xe05c,55:0xe05b,56:0x2a,57:0x3a,58:0x38,59:0x1d,60:0x36,61:0xe038,62:0xe01d,
65:0x53,67:0x37,69:0x4e,75:0xe035,76:0xe01c,78:0x4a,
82:0x52,83:0x4f,84:0x50,85:0x51,86:0x4b,87:0x4c,88:0x4d,89:0x47,91:0x48,92:0x49,
96:0x3f,97:0x40,98:0x41,99:0x3d,100:0x42,101:0x43,103:0x57,109:0x44,111:0x58,
115:0xe047,116:0xe049,117:0xe053,118:0x3e,119:0xe04f,120:0x3c,121:0xe051,122:0x3b,
123:0xe04b,124:0xe04d,125:0xe050,126:0xe048}
ULONG_PTR=C.c_size_t
class MI(C.Structure):
    _fields_=[("x",W.LONG),("y",W.LONG),("data",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",ULONG_PTR)]
class KI(C.Structure):
    _fields_=[("vk",W.WORD),("scan",W.WORD),("flags",W.DWORD),("time",W.DWORD),("extra",ULONG_PTR)]
class HI(C.Structure):
    _fields_=[("message",W.DWORD),("lo",W.WORD),("hi",W.WORD)]
class Payload(C.Union):
    _fields_=[("m",MI),("k",KI),("h",HI)]
class INPUT(C.Structure):
    _fields_=[("type",W.DWORD),("i",Payload)]
def mouse(x,y,data,flags):return INPUT(0,Payload(m=MI(x,y,data&0xffffffff,flags,0,0)))
def keyboard(code,down):
    s=codes.get(code)
    if s is None:return None
    return INPUT(1,Payload(k=KI(0,s&255,8|(1 if s>>8 else 0)|(0 if down else 2),0,0)))

class WindowsSink:
    def __init__(self,library=None,emit=None,bounds=None,permitted=None):
        self._fake_permitted=permitted
        self._emit=emit
        self._local_keys=set();self._local_buttons=set()
        if library is None and emit is not None:
            self.u=None;self.b=bounds;return
        self.u=library or C.WinDLL("user32",use_last_error=True)
        u=self.u
        u.SetProcessDpiAwarenessContext.argtypes=[C.c_void_p]
        u.SetProcessDpiAwarenessContext.restype=W.BOOL
        u.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        u.GetSystemMetrics.argtypes=[C.c_int];u.GetSystemMetrics.restype=C.c_int
        u.SendInput.argtypes=[W.UINT,C.POINTER(INPUT),C.c_int];u.SendInput.restype=W.UINT
        u.OpenInputDesktop.argtypes=[W.DWORD,W.BOOL,W.DWORD];u.OpenInputDesktop.restype=W.HANDLE
        u.GetUserObjectInformationW.argtypes=[W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.POINTER(W.DWORD)]
        u.GetUserObjectInformationW.restype=W.BOOL
        u.CloseDesktop.argtypes=[W.HANDLE];u.CloseDesktop.restype=W.BOOL
        u.MapVirtualKeyW.argtypes=[W.UINT,W.UINT];u.MapVirtualKeyW.restype=W.UINT
        u.GetAsyncKeyState.argtypes=[C.c_int];u.GetAsyncKeyState.restype=C.c_short
        self.b=(u.GetSystemMetrics(0),u.GetSystemMetrics(1))
        self._desktop_until=0;self._desktop=False
    def bounds(self):return self.b
    def permitted(self):
        if self._fake_permitted is not None:return self._fake_permitted()
        import time
        now=time.monotonic()
        if now<self._desktop_until:return self._desktop
        self._desktop_until=now+.20
        h=self.u.OpenInputDesktop(0,False,0x0001) # only read desktop object name
        if not h:
            self._desktop=False;return False
        try:
            buf=C.create_unicode_buffer(128);n=W.DWORD()
            self._desktop=bool(self.u.GetUserObjectInformationW(h,2,buf,C.sizeof(buf),C.byref(n))) and buf.value=="Default"
        finally:self.u.CloseDesktop(h)
        return self._desktop
    def push(self,e):
        if self._emit is not None:return bool(self._emit(e))
        return self.u.SendInput(1,C.byref(e),C.sizeof(INPUT))==1
    def motion(self,x,y):
        w,h=self.b
        if not self.push(mouse(round(65535*x/(w-1)),round(65535*y/(h-1)),0,0x8001)):
            raise OSError("Windows SendInput blocked or desktop changed")
    def button(self,idx,down):
        if down and idx not in self._local_buttons and self.u is not None and self.u.GetAsyncKeyState((1,2,4)[idx])&0x8000:
            return False # don't take ownership of an existing physical press
        ok=self.push(mouse(0,0,0,((2,4),(8,16),(32,64))[idx][0 if down else 1]))
        if ok:
            if down:self._local_buttons.add(idx)
            else:self._local_buttons.discard(idx)
        return ok
    def key(self,code,down):
        event=keyboard(code,down)
        if event is None:return False
        if down and code not in self._local_keys and self.u is not None:
            vk=self.u.MapVirtualKeyW(codes[code],3)
            if vk and self.u.GetAsyncKeyState(vk)&0x8000:return False
        ok=self.push(event)
        if ok:
            if down:self._local_keys.add(code)
            else:self._local_keys.discard(code)
        return ok
    def scroll(self,v,h):
        if v:self.push(mouse(0,0,120*v,0x0800))
        if h:self.push(mouse(0,0,120*h,0x1000))
