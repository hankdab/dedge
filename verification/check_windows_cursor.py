"""One supervised, sub-second HandoffCursor smoke test with the stationary pointer."""
import ctypes as C
from ctypes import wintypes as W
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
from windows_cursor import HandoffCursor, EX_STYLE, POPUP, WM_SETCURSOR


def main():
    if not __debug__ or sys.platform != "win32":
        raise SystemExit("Run with standard Windows Python and assertions enabled.")
    if sys.argv[1:] != ["--check-stationary-cursor"]:
        raise SystemExit("Manual check only. Keep the pointer still. Use --check-stationary-cursor "
                         "to briefly hide the pointer for less than a second.")
    u=C.WinDLL("user32",use_last_error=True)
    k=C.WinDLL("kernel32",use_last_error=True)
    P=C.c_ssize_t
    U=C.c_size_t
    WPROC=C.WINFUNCTYPE(P,W.HWND,W.UINT,U,P)
    class WC(C.Structure):
        _fields_=[("style",W.UINT),("proc",WPROC),("cls",C.c_int),("wnd",C.c_int),
            ("instance",W.HINSTANCE),("icon",W.HANDLE),("cursor",W.HANDLE),("background",W.HANDLE),("menu",W.LPCWSTR),("name",W.LPCWSTR)]

    class INFO(C.Structure):
        _fields_=[("size",W.DWORD),("flags",W.DWORD),("shape",W.HANDLE),("point",W.POINT)]

    def sig(lib,name,restype,*types):
        fn=getattr(lib,name)
        fn.restype=restype
        fn.argtypes=types
        return fn

    module=sig(k,"GetModuleHandleW",W.HMODULE,W.LPCWSTR)(None)
    defproc=sig(u,"DefWindowProcW",P,W.HWND,W.UINT,U,P)
    create=sig(u,"CreateWindowExW",W.HWND,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p)
    assert sig(u,"SetThreadDpiAwarenessContext",C.c_void_p,C.c_void_p)(C.c_void_p(-4))
    info=sig(u,"GetCursorInfo",W.BOOL,C.POINTER(INFO))
    focus=sig(u,"GetForegroundWindow",W.HWND)
    pump=sig(u,"PeekMessageW",W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
    dispatch=sig(u,"DispatchMessageW",P,C.POINTER(W.MSG))
    cover=HandoffCursor(u)

    def visible():
        result=INFO()
        result.size=C.sizeof(INFO)
        if not info(C.byref(result)):
            raise C.WinError(C.get_last_error())
        return bool(result.flags & 1 and result.shape),result.point

    @WPROC
    def wnd(hwnd,msg,wp,lp):
        if msg==WM_SETCURSOR and cover.set_cursor(hwnd):
            return 1
        return defproc(hwnd,msg,wp,lp)

    cls=WC()
    cls.proc=wnd
    cls.instance=module
    cls.name="DedgeCursorCheck"+str(os.getpid())
    assert sig(u,"RegisterClassW",W.ATOM,C.POINTER(WC))(C.byref(cls))
    hwnd=create(EX_STYLE,cls.name,cls.name,POPUP,0,0,1,1,None,None,module,None)
    assert hwnd
    msg=W.MSG()

    def cycle():
        while pump(C.byref(msg),None,0,0,1):
            dispatch(C.byref(msg))

    try:
        cover.attach(hwnd)
        start=time.monotonic()
        original=focus()
        before,anchor=visible()
        assert before,"Existing pointer hidden. No test started."
        if not cover.park(anchor.x,anchor.y):
            raise RuntimeError("Could not own the parked pixel")
        hidden=[]
        same_focus=True
        stable=True
        while time.monotonic()-start<0.84:
            cycle()
            cover.refresh()
            on,p=visible()
            stable=stable and (p.x,p.y)==(anchor.x,anchor.y)
            same_focus=same_focus and original==focus()
            if not stable or not same_focus:
                break
            if time.monotonic()-start>0.035:
                hidden.append(not on)
            time.sleep(0.012)
    finally:
        cover.restore()
        sig(u,"DestroyWindow",W.BOOL,W.HWND)(hwnd)
        sig(u,"UnregisterClassW",W.BOOL,W.LPCWSTR,W.HINSTANCE)(cls.name,module)
    time.sleep(0.06)
    after,p=visible()
    print("Visible before:",before,"hidden samples:",sum(hidden),"/",len(hidden),"visible after:",after,
          "stationary:",stable and (p.x,p.y)==(anchor.x,anchor.y),"focus unchanged:",same_focus and original==focus())
    assert len(hidden)>8 and all(hidden) and after and stable and same_focus and original==focus()
    assert (p.x,p.y)==(anchor.x,anchor.y)


if __name__ == "__main__":
    main()
