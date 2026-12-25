"""A copy-only, held drag across a paired stream.

The local OS still owns the drag until its real drop callback. While held, only a
nonce, count, relative height and deltas can cross the wire. A destination path
can enter only through the receiving process's local native port, never TLS.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import queue
import select
import shutil
import stat
import unicodedata
import struct
import threading
import time
from uuid import UUID,uuid4

from drop_batch import Drop,Entry

SIZE=struct.Struct("!I")
MAX_MESSAGE=2*1024*1024
MAX_LOCAL=8*1024*1024


def number(n,low,high):
    return type(n) is int and low<=n<=high


def pack(message):
    raw=json.dumps(message,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
    if len(raw)>MAX_MESSAGE:
        raise ValueError("Oversized drag frame")
    return SIZE.pack(len(raw))+raw


def receive(channel):
    size,=SIZE.unpack(channel._read(SIZE.size))
    if not 0<size<=MAX_MESSAGE:
        raise ValueError("Invalid drag frame")
    value=json.loads(channel._read(size))
    if type(value) is not list or not value or type(value[0]) is not str:
        raise ValueError("Unknown drag frame")
    return value


def available(channel,t):
    return channel.stream.pending() or select.select([channel.stream],[],[],t)[0]


def local_path(raw,folder=False):
    if not isinstance(raw,str) or not raw or "\0" in raw or raw.startswith(("//","\\\\")):
        raise ValueError("Local file or folder required")
    path=Path(raw)
    if not path.is_absolute() or path.resolve(strict=True)!=path or path.is_symlink():
        raise ValueError("Non-canonical local URL")
    info=path.stat(follow_symlinks=False)
    if (getattr(info,"st_file_attributes",0) & (0x400|0x1000|0x40000|0x400000)
            or not (stat.S_ISDIR if folder else stat.S_ISREG)(info.st_mode)):
        raise ValueError("Unsupported local object")
    return path,info


if os.name=="nt":
    import ctypes as C
    from ctypes import wintypes as W
    import msvcrt

    class _BasicInfo(C.Structure):
        _fields_=[("created",C.c_int64),("accessed",C.c_int64),("written",C.c_int64),
                  ("changed",C.c_int64),("attributes",W.DWORD)]

    _kernel=C.WinDLL("kernel32",use_last_error=True)
    _metadata=_kernel.GetFileInformationByHandleEx
    _metadata.argtypes=[W.HANDLE,C.c_int,C.c_void_p,W.DWORD]
    _metadata.restype=W.BOOL
    _create=_kernel.CreateFileW
    _create.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
    _create.restype=W.HANDLE
    _close=_kernel.CloseHandle
    _close.argtypes=[W.HANDLE]
    _close.restype=W.BOOL

    def _changed(handle):
        info=_BasicInfo()
        if not _metadata(handle,0,C.byref(info),C.sizeof(info)):  # FileBasicInfo
            raise C.WinError(C.get_last_error())
        if info.attributes & (0x400|0x1000|0x40000|0x400000):
            raise ValueError("Unsupported local object")
        return info.changed

    def _selected_change(path):
        # Attributes only, shared read/write/delete, OPEN_EXISTING, do not follow reparse points.
        # No file data is opened until the destination confirms a specific request.
        handle=_create(str(path),0x80,7,None,3,0x00200000,None)
        if handle==W.HANDLE(-1).value:
            raise C.WinError(C.get_last_error())
        try:
            return _changed(handle)
        finally:
            _close(handle)


@dataclass(frozen=True)
class Selection:
    path:Path
    entry:Entry
    fingerprint:tuple
    windows_change:int|None=None

    @staticmethod
    def identity(st):
        # On Windows 3.12, path stat may report creation time as ctime
        # while fstat reports metadata change time. Compare like with like.
        stamp=getattr(st,"st_birthtime_ns",st.st_ctime_ns) if os.name=="nt" else st.st_ctime_ns
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,stamp

    def _matches_handle(self,fd):
        return (self.identity(os.fstat(fd))==self.fingerprint and
                (self.windows_change is None or _changed(msvcrt.get_osfhandle(fd))==self.windows_change))

    @classmethod
    def from_local(cls,raw):
        path,info=local_path(raw)
        if path.suffix.casefold() in (".url",".lnk",".scf",".webloc",".pif",".alias"):
            raise ValueError("Shortcut not permitted")
        change=_selected_change(path) if os.name=="nt" else None
        return cls(path,Entry(path.name,info.st_size),cls.identity(info),change)

    def open(self):
        path,info=local_path(str(self.path))
        if self.identity(info)!=self.fingerprint:
            raise ValueError("Selection changed")
        fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
        try:
            if not self._matches_handle(fd):
                raise ValueError("Selection replaced")
            return os.fdopen(fd,"rb")
        except BaseException:
            os.close(fd)
            raise


    @contextmanager
    def verified_reader(self):
        with self.open() as reader:
            yield reader
            _,info=local_path(str(self.path))
            if (self.identity(info)!=self.fingerprint or
                    not self._matches_handle(reader.fileno())):
                raise ValueError("Source changed while copying")


def required_space(folder,entries):
    """Count only the unique destination names that would actually be written."""
    names=set()
    needed=0
    for item in entries:
        key=unicodedata.normalize("NFC",item.name).casefold()
        if key not in names and not os.path.lexists(folder/item.name):
            names.add(key)
            needed+=item.size
    return needed


class EventPort:
    """Native UI -> worker queue. Coalesce only adjacent motion for the same held drag."""
    def __init__(self,notify):
        self.notify=notify
        self.events=queue.Queue(256)
        self.motion=None
        self.cancelled=set()
        self.lock=threading.Lock()
        self.ended=threading.Event()
        self.current=None
        self.held=None

    def _put(self,event):
        try:self.events.put_nowait(event)
        except queue.Full:self.ended.set()

    def event(self,msg):
        if type(msg) is not list or len(msg)<2 or not number(msg[1],1,2**63-1):
            self.ended.set()
            return
        key,seq=msg[:2]
        with self.lock:
            if key=="down" and begin_event(msg):
                self.held=seq
            elif key in ("up","cancel") and self.held==seq:
                self.held=None
            if key=="cancel":
                self.cancelled.add(seq)
                self.motion=None
                if len(self.cancelled)>1024:
                    self.ended.set()
            if key=="motion" and len(msg)==4 and all(number(d,-16384,16384) for d in msg[2:]):
                if self.motion and self.motion[1]==seq:
                    msg=["motion",seq,*[max(-16384,min(16384,a+b)) for a,b in zip(msg[2:],self.motion[2:])]]
                self.motion=msg
                return
            if self.motion:
                self._put(self.motion);self.motion=None
            self._put(msg)

    def relay_motion(self,dx,dy):
        seq=self.held
        if seq is None or not self.live(seq):
            return False
        self.event(["motion",seq,max(-16384,min(16384,dx)),max(-16384,min(16384,dy))])
        return True

    def abort(self):
        seq=self.held or self.current
        if seq is not None:
            self.event(["cancel",seq])

    def read_pipe(self,reader):
        try:
            while not self.ended.is_set():
                raw=reader.readline(MAX_LOCAL+1)
                if not raw or len(raw)>MAX_LOCAL or not raw.endswith(b"\n"):
                    break
                self.event(json.loads(raw))
        except (ValueError,OSError,EOFError):
            pass
        finally:
            self.ended.set()

    def poll(self):
        with self.lock:
            try:return self.events.get_nowait()
            except queue.Empty:
                event=self.motion
                self.motion=None
                return event

    def live(self,seq=None):
        return not self.ended.is_set() and (seq is None or seq not in self.cancelled)

    def wait(self,seq,timeout,allowed):
        deadline=time.monotonic()+timeout
        while allowed() and self.live(seq) and time.monotonic()<deadline:
            msg=self.poll()
            if msg and msg[1]==seq:
                return msg
            self.ended.wait(.003)
        return None


def begin_event(event):
    return (len(event)==4 and event[0]=="down" and number(event[1],1,2**63-1)
            and number(event[2],0,10000) and number(event[3],1,4096))


def manifest(value,count):
    if (type(value) is not list or len(value)!=count or
            any(type(pair) is not list or len(pair)!=2 for pair in value)):
        raise ValueError("Invalid offer")
    result=[Entry(*pair) for pair in value]
    if any(Path(entry.name).suffix.casefold() in (".url",".lnk",".scf",".webloc",".pif",".alias") for entry in result):
        raise ValueError("Shortcut not permitted")
    return result


def file_source(channel,port,allowed):
    def send(msg):channel.stream.sendall(pack(msg))
    while allowed() and port.live():
        event=port.poll()
        if not event:
            if available(channel,.005):
                raise EOFError("Peer ended file channel")
            continue
        if not begin_event(event):
            continue
        _,seq,y,count=event
        if not port.live(seq) or port.held!=seq:
            continue
        gesture=uuid4()
        key=gesture.hex
        port.current=seq
        send(["take",key,y,count])
        response=receive(channel)
        if response==["reject",key]:
            port.notify(["stop",seq])
            port.current=None
            continue
        if response!=["ready",key]:
            raise ValueError("Missing native handoff")
        port.notify(["armed",seq])
        try:
            while allowed() and port.live(seq):
                if available(channel,0):
                    if receive(channel)!=["reject",key]:
                        raise ValueError("Stale drag cancellation")
                    break
                msg=port.poll()
                if not msg:
                    port.ended.wait(.004)
                    continue
                if msg[1]!=seq:
                    continue
                if msg[0]=="motion" and len(msg)==4 and all(number(n,-16384,16384) for n in msg[2:]):
                    send(["move",key,*msg[2:]])
                    continue
                if msg[0]!="up" or len(msg)!=3 or type(msg[2]) is not list or len(msg[2])!=count:
                    send(["cancel",key])
                    break
                try:
                    picks=[Selection.from_local(raw) for raw in msg[2]]
                except (ValueError,OSError):
                    send(["cancel",key])
                    break
                if not allowed() or not port.live(seq):
                    send(["cancel",key])
                    break
                send(["drop",key,[[pick.entry.name,pick.entry.size] for pick in picks]])
                response=receive(channel)
                if response==["reject",key]:
                    break
                if response!=["accept",key]:
                    raise ValueError("No confirmed native folder")
                transfer=Drop(gesture,[p.entry for p in picks],handoff=True,physical_up=True,
                              enabled=True,permitted=lambda:allowed() and port.live(seq))
                transfer.serve(channel,lambda index:picks[index].verified_reader())
                break
            else:
                if channel.active:
                    send(["cancel",key])
        finally:
            port.current=None
            port.notify(["stop",seq])


def file_sink(channel,port,allowed):
    def send(msg):channel.stream.sendall(pack(msg))
    while allowed() and port.live():
        if not available(channel,.04):
            continue
        frame=receive(channel)
        if (len(frame)!=4 or frame[0]!="take" or not isinstance(frame[1],str)
                or len(frame[1])!=32 or not number(frame[2],0,10000) or not number(frame[3],1,4096)):
            raise ValueError("Missing held-file offer")
        _,key,y,count=frame
        gesture=UUID(hex=key)
        if gesture.hex!=key:
            raise ValueError("Invalid drag ID")
        seq=uuid4().int%(2**31-1)+1
        port.current=seq
        port.notify(["show",seq,y,count])
        finished=False
        try:
            if port.wait(seq,1.5,allowed)!=["ready",seq]:
                send(["reject",key])
                continue
            send(["ready",key])
            while allowed() and port.live(seq):
                if not available(channel,.008):
                    continue
                msg=receive(channel)
                if msg==["cancel",key]:
                    break
                if (len(msg)==4 and msg[:2]==["move",key]
                        and all(number(n,-16384,16384) for n in msg[2:])):
                    port.notify(["move",seq,*msg[2:]])
                    continue
                if len(msg)!=3 or msg[:2]!=["drop",key]:
                    raise ValueError("No matching physical drop")
                entries=manifest(msg[2],count)
                port.notify(["release",seq])
                reply=port.wait(seq,2,allowed)
                if not reply or len(reply)!=3 or reply[:2]!=["folder",seq]:
                    send(["reject",key])
                    break
                try:
                    folder,folder_info=local_path(reply[2],folder=True)
                except (OSError,ValueError):
                    send(["reject",key])
                    break
                def permitted():
                    if not allowed() or not port.live(seq):
                        return False
                    try:
                        check=folder.stat(follow_symlinks=False)
                    except OSError:
                        return False
                    return (check.st_dev,check.st_ino)==(folder_info.st_dev,folder_info.st_ino)
                if not permitted():
                    send(["reject",key])
                    break
                try:
                    needed=required_space(folder,entries)
                    if needed>shutil.disk_usage(folder).free:
                        port.notify(["space",seq])
                        send(["reject",key])
                        break
                except OSError:
                    send(["reject",key])
                    break
                if not permitted():
                    send(["reject",key])
                    break
                transfer=Drop(gesture,entries,handoff=True,physical_up=True,enabled=True,permitted=permitted)
                last=0.
                def report(p):
                    nonlocal last
                    now=time.monotonic()
                    if now-last>=.05 or p.completed+len(p.skipped)==p.count:
                        last=now
                        port.notify(["progress",seq,p.total,p.written,p.count,p.completed,len(p.skipped),p.percent])
                send(["accept",key])
                result=transfer.receive(channel,[folder/e.name for e in entries],folder,report)
                port.notify(["finish",seq,result.completed,len(result.skipped)])
                finished=True
                break
            else:
                if channel.active:
                    send(["reject",key])
        finally:
            port.current=None
            if not finished:
                port.notify(["stop",seq])
