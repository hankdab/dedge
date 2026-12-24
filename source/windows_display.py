"""User-initiated DDC/CI input switching. No monitor is opened at import or startup."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import queue
import threading
import time

from single_screen import Focus, MonitorMap, Shortcut, SingleScreen

INPUT_SELECT = 0x60
INPUT_NAMES = {"DP 1":0x0f, "DP 2":0x10, "HDMI 1":0x11, "HDMI 2":0x12}
MODIFIERS = {0x10:"Shift",0xa0:"Shift",0xa1:"Shift",0x11:"Ctrl",0xa2:"Ctrl",0xa3:"Ctrl",
             0x12:"Alt",0xa4:"Alt",0xa5:"Alt"}


def parse_code(text):
    n = INPUT_NAMES[text] if text in INPUT_NAMES else int(text,0)
    if not 1 <= n <= 255:
        raise ValueError("Invalid input code")
    return n


def load_profile(value):
    if not isinstance(value,dict):
        return None
    try:
        profile=MonitorMap(**value)
        return profile if profile.automatic else None
    except (TypeError,ValueError):
        return None


def load_shortcut(value):
    try:
        if not isinstance(value,list) or len(value)!=3:
            raise ValueError
        return Shortcut(frozenset(value[:2]),value[2])
    except (TypeError,ValueError):
        return Shortcut()


def as_settings(profile,shortcut):
    return {"monitor":asdict(profile) if profile else None,
            "shortcut":[*sorted(shortcut.modifiers),shortcut.key]}


def _api(lib,name,result,*args):
    fn=getattr(lib,name)
    fn.restype=result
    fn.argtypes=args
    return fn


class DDC:
    """Bind the current primary monitor to a specific display interface, never a model name alone."""
    @contextmanager
    def physical(self):
        class Monitor(C.Structure):
            _fields_=[("size",W.DWORD),("rect",W.RECT),("work",W.RECT),("flags",W.DWORD),("device",W.WCHAR*32)]
        class Device(C.Structure):
            _fields_=[("size",W.DWORD),("name",W.WCHAR*32),("description",W.WCHAR*128),("flags",W.DWORD),
                      ("id",W.WCHAR*128),("key",W.WCHAR*128)]
        class Physical(C.Structure):
            _fields_=[("handle",W.HANDLE),("label",W.WCHAR*128)]
        user=C.WinDLL("user32",use_last_error=True)
        dx=C.WinDLL("dxva2",use_last_error=True)
        h=_api(user,"MonitorFromPoint",W.HANDLE,W.POINT,W.DWORD)(W.POINT(0,0),1)
        m=Monitor();m.size=C.sizeof(m)
        if not h or not _api(user,"GetMonitorInfoW",W.BOOL,W.HANDLE,C.POINTER(Monitor))(h,C.byref(m)) or not m.flags&1:
            raise OSError("Primary display not available")
        device=Device();device.size=C.sizeof(device)
        enum=_api(user,"EnumDisplayDevicesW",W.BOOL,W.LPCWSTR,W.DWORD,C.POINTER(Device),W.DWORD)
        if not enum(m.device,0,C.byref(device),1) or not device.id:
            raise OSError("No stable display identity")
        second=Device();second.size=C.sizeof(second)
        if enum(m.device,1,C.byref(second),1):
            raise OSError("Ambiguous monitor")
        count=W.DWORD()
        if not _api(dx,"GetNumberOfPhysicalMonitorsFromHMONITOR",W.BOOL,W.HANDLE,C.POINTER(W.DWORD))(h,C.byref(count)) or count.value!=1:
            raise OSError("Select one physical primary monitor")
        p=Physical()
        release=_api(dx,"DestroyPhysicalMonitor",W.BOOL,W.HANDLE)
        if not _api(dx,"GetPhysicalMonitorsFromHMONITOR",W.BOOL,W.HANDLE,W.DWORD,C.POINTER(Physical))(h,1,C.byref(p)):
            raise OSError("Cannot access physical monitor")
        try:
            identity=hashlib.sha256((device.id+"\0"+p.label).encode("utf-8")).hexdigest()
            yield identity,dx,p.handle
        finally:
            release(p.handle)

    @staticmethod
    def _value(dx,h):
        current=W.DWORD()
        read=_api(dx,"GetVCPFeatureAndVCPFeatureReply",W.BOOL,W.HANDLE,C.c_ubyte,C.c_void_p,C.POINTER(W.DWORD),C.c_void_p)
        if not read(h,INPUT_SELECT,None,C.byref(current),None) or not 1<=current.value<=255:
            raise OSError("DDC/CI cannot read the current input")
        return current.value

    def read(self):
        with self.physical() as (name,dx,h):
            return name,self._value(dx,h)

    def write(self,identity,expected,target):
        with self.physical() as (name,dx,h):
            if name!=identity or self._value(dx,h)!=expected:
                raise OSError("Display or active input changed")
            if not _api(dx,"SetVCPFeature",W.BOOL,W.HANDLE,C.c_ubyte,W.DWORD)(h,INPUT_SELECT,target):
                raise OSError("DDC/CI input change not acknowledged")


def verify_change(driver,identity,expected,target,expires,*,cancelled=lambda:False,
                  clock=time.monotonic,wait=time.sleep):
    """A successful SetVCPFeature call does not guarantee that the input actually changed."""
    if cancelled() or clock()>=expires:
        return False
    name,value=driver.read()
    if name!=identity or value!=expected or cancelled() or clock()>=expires:
        return False
    if target!=expected:
        driver.write(identity,expected,target)
    while not cancelled() and clock()<expires:
        wait(.12)
        try:
            name,current=driver.read()
        except OSError:
            continue
        if name!=identity:
            return False
        if current==target and not cancelled() and clock()<expires:
            return True
    return False


def local(driver,profile,expires,**kwargs):
    name,value=driver.read()
    if name!=profile.identity:
        return False
    if value==profile.windows:
        return True
    if value!=profile.mac:
        return False
    return verify_change(driver,name,value,profile.windows,expires,**kwargs)


def calibrate(driver,windows,mac,*,clock=time.monotonic,wait=time.sleep):
    # The settings UI obtains explicit consent and explains the hardware-button fallback.
    identity,current=driver.read()
    profile=MonitorMap(identity,windows,mac)
    if current!=windows:
        raise ValueError("Windows input does not match the active display")
    there=back=False
    try:
        there=verify_change(driver,identity,windows,mac,clock()+5,clock=clock,wait=wait)
        if there:
            wait(2.5)
    finally:
        if there:
            back=verify_change(driver,identity,mac,windows,clock()+5,clock=clock,wait=wait)
        else:
            local(driver,profile,clock()+5,clock=clock,wait=wait)
    if not there or not back:
        raise OSError("Cannot confirm both directions")
    return MonitorMap(identity,windows,mac,True,True)


class Chord:
    """Consume only the trigger key. Let held modifiers finish on the old machine."""
    def __init__(self,shortcut):
        self.shortcut=shortcut
        self.held=set()
        self.suppressed=None
        self.intent=False
        self.ready=False
        self.vk=111+int(shortcut.key[1:]) if shortcut.key.startswith("F") and len(shortcut.key)>1 else ord(shortcut.key)

    def cancel(self):
        self.intent=self.ready=False

    def key(self,vk,down,*,blocked=False,composing=False):
        repeat=vk in self.held
        if down:
            self.held.add(vk)
        else:
            self.held.discard(vk)
        if down and not repeat and self.intent:
            self.cancel()
        mods={MODIFIERS.get(k) for k in self.held if k!=vk}
        if (down and vk==self.vk and not blocked and not repeat and len(self.held)==3
                and self.shortcut.matches(mods,self.shortcut.key,composing=composing,alt_graph=0xa5 in self.held)):
            self.suppressed=vk
            self.intent=True
        consume=vk==self.suppressed
        if consume and not down:
            self.suppressed=None
        if not self.held and self.intent:
            self.intent=False
            self.ready=not blocked
        return consume

    def take(self):
        ready=self.ready and not self.held
        self.ready=False
        return ready


class SwitchWorker:
    """One serialized hardware worker. Stale jobs cannot grant input focus."""
    def __init__(self,driver,profile):
        self.driver=driver
        self.profile=profile
        self.items=queue.SimpleQueue()
        self.results=queue.SimpleQueue()
        self.cancelled=threading.Event()
        self.thread=threading.Thread(target=self._run,name="dedge-display",daemon=True)
        self.thread.start()

    def cancel(self):
        self.cancelled.set()

    def submit(self,request):
        self.cancel()
        self.cancelled=threading.Event()
        self.items.put((request,self.cancelled))

    def _run(self):
        while True:
            item=self.items.get()
            if item is None:
                return
            request,guard=item
            if guard.is_set():
                continue
            try:
                if request.target==self.profile.windows:
                    ok=local(self.driver,self.profile,request.expires,cancelled=guard.is_set)
                else:
                    ok=verify_change(self.driver,request.monitor,self.profile.windows,
                                     request.target,request.expires,cancelled=guard.is_set)
            except (OSError,ValueError):
                ok=False
            if not guard.is_set():
                self.results.put((request,ok))

    def close(self):
        self.items.put(None)
        self.thread.join()


class DisplaySession:
    """Run on the input owner thread. No DDC reads or writes on the input path."""
    def __init__(self,profile,shortcut,worker,enter,leave,status):
        if not profile or not profile.automatic:
            raise ValueError("完成显示器双向校准后才可使用单屏模式。")
        self.core=SingleScreen(profile)
        self.core.accept_session(paired=True,remote_ready=True,agreed_single_screen=True,windows_owns_input=True)
        self.chord=Chord(shortcut)
        self.worker=worker
        self.enter=enter
        self.leave=leave
        self.status=status

    def emergency(self,*,connected=True):
        self.chord.cancel()
        self.leave()
        self.worker.cancel()
        req=self.core.return_local(time.monotonic(),connected=connected,monitor_reachable=True)
        if req:
            self.worker.submit(req)
        self.status("显示器 · 键鼠已收回 Windows。如未显示 Windows，请用显示器按键切回。")

    def tick(self,blocked):
        c=self.core
        phase=c.phase
        c.tick(time.monotonic())
        if phase!=c.phase and c.phase==Focus.RECOVERY:
            if phase==Focus.TO_MAC:
                self.emergency()
            else:
                self.worker.cancel()
                self.status("显示器 · 回读超时，请用显示器按键切回 Windows。")
        if self.chord.take() and not blocked:
            current=c.profile.windows if c.phase==Focus.WINDOWS else c.profile.mac
            req=c.toggle(time.monotonic(),observed_monitor=c.profile.identity,observed_input=current)
            if req:
                if req.target==c.profile.windows:
                    self.leave()
                self.worker.submit(req)
                self.status("显示器 · 正在确认实际输入源…")
        while not self.worker.results.empty():
            req,ok=self.worker.results.get()
            if c.pending!=req:
                continue
            if (not ok or not c.observed(req.id,time.monotonic(),req.monitor,req.target)):
                c.recover()
                if req.target==c.profile.mac:
                    self.emergency()
                else:
                    self.leave()
                    self.status("显示器 · 未确认 Windows 信号，请用显示器上的按键切回。")
                continue
            if c.phase==Focus.MAC and (blocked or not self.enter()):
                self.emergency()
            else:
                self.status("显示器 · "+("Mac 已接管显示，按 F12 收回键鼠。" if c.phase==Focus.MAC else "已确认 Windows 信号。"))
