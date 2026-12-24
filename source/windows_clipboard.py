"""A paired clipboard port. Constructed only in an explicitly agreed clipboard session."""
import ctypes as C
from ctypes import wintypes as W
import time

from clipboard_image import Bitmap, dib_layout, from_dib, to_dibv5
from share_channel import valid_content, TEXT_LIMIT

CF_UNICODETEXT=13  # CF_UNICODETEXT
CF_DIB=8
CF_DIBV5=17
CF_HDROP=15
EXCLUDE=("FileGroupDescriptorW","FileGroupDescriptor","FileContents",
         "ExcludeClipboardContentFromMonitorProcessing","Clipboard Viewer Ignore",
         "DataObjectAttributes","Shell IDList Array")
PRIVACY=("CanIncludeInClipboardHistory","CanUploadToCloudClipboard")


def decode_text(data):
    if len(data)%2:
        return None
    try:
        text=data.decode("utf-16-le").split("\0",1)[0].replace("\r\n","\n")
        return text if valid_content(text) else None
    except UnicodeError:
        return None


def native_value(item):
    if not valid_content(item):
        raise ValueError("Unsupported clipboard value")
    if isinstance(item,Bitmap):
        return CF_DIBV5,to_dibv5(item)
    return CF_UNICODETEXT,(item.replace("\r\n","\n").replace("\n","\r\n")+"\0").encode("utf-16-le")


class WinBoard:
    def __init__(self,hwnd,live):
        self.live=live
        if not hwnd:
            raise ValueError("A clipboard owner is required")
        self.hwnd=hwnd
        u=C.WinDLL("user32",use_last_error=True)
        k=C.WinDLL("kernel32",use_last_error=True)
        def api(lib,name,result,*params):
            f=getattr(lib,name)
            f.restype=result
            f.argtypes=params
            return f
        self.sequence=api(u,"GetClipboardSequenceNumber",W.DWORD)
        self.open=api(u,"OpenClipboard",W.BOOL,W.HWND)
        self.close=api(u,"CloseClipboard",W.BOOL)
        self.empty=api(u,"EmptyClipboard",W.BOOL)
        self.has=api(u,"IsClipboardFormatAvailable",W.BOOL,W.UINT)
        self.get=api(u,"GetClipboardData",W.HANDLE,W.UINT)
        self.put=api(u,"SetClipboardData",W.HANDLE,W.UINT,W.HANDLE)
        register=api(u,"RegisterClipboardFormatW",W.UINT,W.LPCWSTR)
        self.exclude=[CF_HDROP]+[register(name) for name in EXCLUDE]
        self.private=[register(name) for name in PRIVACY]
        if not all(self.exclude+self.private):
            raise OSError("Unavailable clipboard formats")
        self.alloc=api(k,"GlobalAlloc",W.HANDLE,W.UINT,C.c_size_t)
        self.free=api(k,"GlobalFree",W.HANDLE,W.HANDLE)
        self.size=api(k,"GlobalSize",C.c_size_t,W.HANDLE)
        self.lock=api(k,"GlobalLock",C.c_void_p,W.HANDLE)
        self.unlock=api(k,"GlobalUnlock",W.BOOL,W.HANDLE)
        self.seen=self.sequence()

    def read(self,fmt,limit):
        handle=self.get(fmt)
        if not handle:
            return b""
        n=self.size(handle)
        if not 0<n<=limit:
            return b""
        ptr=self.lock(handle)
        if not ptr:
            return b""
        try:
            return C.string_at(ptr,n)
        finally:
            self.unlock(handle)

    def snapshot(self):
        if any(self.has(fmt) for fmt in self.exclude):
            return None
        for fmt in self.private:
            if self.has(fmt):
                data=self.read(fmt,16)
                if len(data)<4 or int.from_bytes(data[:4],"little")!=1:
                    return None
        for fmt in [CF_DIBV5,CF_DIB]:
            if self.has(fmt):
                try:
                    raw=self.read(fmt,68*1024*1024)
                    dib_layout(raw)
                    return raw
                except ValueError:
                    continue
        if self.has(CF_UNICODETEXT):
            return decode_text(self.read(CF_UNICODETEXT,4*TEXT_LIMIT+16))
        return None

    @staticmethod
    def convert(snapshot):
        return from_dib(snapshot) if isinstance(snapshot,bytes) else snapshot

    def collect(self):
        current=self.sequence()
        if current==self.seen:
            return current,None
        if not self.open(self.hwnd):
            return None,None
        try:
            token=self.sequence()
            snapshot=self.snapshot()
            if token!=self.sequence():
                return None,None
            self.seen=token
        finally:
            self.close()
        # Convert pixels outside the system-wide clipboard lock.
        item=self.convert(snapshot)
        if not self.current(token):
            return None,None
        return token if item is not None else None,item

    def current(self,ticket):
        return self.live() and self.sequence()==ticket

    def open_for_publish(self,ticket):
        # Clipboard managers and office apps may hold the lock for a few milliseconds.
        for delay in (0,.002,.004,.008,.012):
            if delay:
                time.sleep(delay)
            if not self.current(ticket):
                return False
            if self.open(self.hwnd):
                return True
        return False

    def publish(self,ticket,item):
        if not self.current(ticket):
            return False
        fmt,data=native_value(item)
        handle=self.alloc(0x42,len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
        if not handle:
            return False
        try:
            pointer=self.lock(handle)
            if not pointer:
                return False
            try:
                C.memmove(pointer,data,len(data))
            finally:
                self.unlock(handle)
            if not self.open_for_publish(ticket):
                return False
            try:
                if not self.live() or self.sequence()!=ticket or not self.empty() or not self.put(fmt,handle):
                    return False
                handle=None  # ownership transferred to Windows
                self.seen=self.sequence()
                return True
            finally:
                self.close()
        finally:
            if handle:
                self.free(handle)
