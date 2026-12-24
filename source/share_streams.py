"""Session-bound side streams, multiplexed by the existing paired Windows port.

One owner per TLS connection. The data workers cannot stall the input heartbeat.
No filenames, settings or clipboard contents are included in status messages.
"""
from contextlib import suppress
import hmac
import select
import socket
import struct
import threading

from bridge import DEAD, verify_peer
from clipboard_image import Bitmap, pixel_bytes
from share_channel import Channel, ImageTooLarge, MODES, PEER_MODE, TEXT, IMAGE, TEXT_LIMIT, valid_content

BINDING = struct.Struct("!4s16sB")
LOCAL = struct.Struct("!BHHI")
POLL = b"P"
PUBLISH = b"W"
CONFIRM = b"C"
READY = b"R"
EMPTY = b"\x00"
OFFER = b"\x01"
SKIP = b"\x02"


def exact(read,n):
    data=bytearray()
    while len(data)<n:
        piece=read(min(65536,n-len(data)))
        if not piece:
            raise EOFError
        data.extend(piece)
    return bytes(data)


def payload(item):
    if item is None:
        return EMPTY
    if not valid_content(item):
        raise ValueError("Invalid clipboard value")
    if isinstance(item,Bitmap):
        return LOCAL.pack(IMAGE,item.width,item.height,len(item.rgba))+item.rgba
    body=item.encode("utf-8")
    return LOCAL.pack(TEXT,0,0,len(body))+body


def read_payload(read):
    kind=exact(read,1)
    if kind==EMPTY:
        return None
    k,w,h,n=LOCAL.unpack(kind+exact(read,LOCAL.size-1))
    if k==TEXT and w==h==0 and 0<n<=TEXT_LIMIT:
        item=exact(read,n).decode("utf-8")
        if valid_content(item):
            return item
    if k==IMAGE and n==pixel_bytes(w,h):
        return Bitmap(w,h,exact(read,n))
    raise ValueError("Invalid clipboard frame")


class NativePort:
    """Mac AppKit adapter. Native clipboard ownership stays in the user-facing app."""
    def __init__(self,reader,writer):
        self.read,self.write=reader.read,writer.write

    def collect(self):
        self.write(POLL)
        return True,read_payload(self.read)

    def current(self,ticket):
        self.write(CONFIRM)
        return exact(self.read,1)==READY

    def publish(self,ticket,item):
        self.write(PUBLISH+payload(item))
        return exact(self.read,1)==READY


def clipboard_turn(channel,port,live,*,poll_only=False):
    if not live():
        return
    ticket,item=port.collect()
    if not live():
        return
    prepared=None
    if isinstance(item,Bitmap):
        # No offer or sequence number on the wire until the image is ready and still current.
        try:
            prepared=channel.prepare(item)
        except ImageTooLarge:
            ticket,item=None,None
        if prepared and (not live() or not getattr(port,"current",lambda _:True)(ticket)):
            ticket,item=None,None
    if not live() or (poll_only and item is None):
        return
    # Exchange intent before any large body. Concurrent local copies survive on both sides.
    disposition=OFFER if item is not None else EMPTY if ticket is not None else SKIP
    channel.stream.sendall(disposition)
    other=channel._read(1)
    if other not in (EMPTY,OFFER,SKIP):
        raise ValueError("Unexpected clipboard handshake")
    if not live():
        return
    if disposition==OFFER and other==EMPTY:
        if prepared is None:
            channel.send(item)
        else:
            prepared()
        if isinstance(item,Bitmap):
            # Do not publish an image that was superseded while encoding or sending it.
            current=live() and getattr(port,"current",lambda _:True)(ticket)
            channel.stream.sendall(READY if current else SKIP)
    elif disposition==EMPTY and other==OFFER:
        incoming=channel.receive()
        if isinstance(incoming,Bitmap):
            decision=channel._read(1)
            if decision==SKIP:
                return
            if decision!=READY:
                raise ValueError("Missing image commit")
        if live():
            port.publish(ticket,incoming)


def sync_clipboard(channel,port,stop,allowed,*,period=.012):
    def live():
        return not stop.is_set() and allowed()
    while live():
        incoming=bool(channel.stream.pending() or select.select([channel.stream],[],[],period)[0])
        clipboard_turn(channel,port,live,poll_only=not incoming)


def mode_for(feature,options,local):
    if feature=="clipboard" and options.clipboard:
        return "clipboard"
    if feature=="audio" and options.sound!="off":
        return "audio-source" if options.sound==local else "audio-sink"
    if feature=="files" and options.files and options.mode=="dual":
        return "file-source" if options.source==local else "file-sink"
    return None


def bound_client(sock,peer_cert,mode,token):
    verify_peer(sock,peer_cert)
    if mode not in MODES or len(token)!=32:
        raise ValueError("Missing active session")
    sock.sendall(BINDING.pack(b"DS04",bytes.fromhex(token),MODES[mode]))
    return Channel(sock,peer_cert,mode,enabled=True)


class SideStreams:
    def __init__(self,listener,ctx,peer,peer_cert,session,handlers,status,allowed,*,audio_focus=lambda:None):
        self.listener,self.ctx=listener,ctx
        self.peer,self.peer_cert=peer,peer_cert
        self.session,self.status=session,status
        self.handlers={mode_for(k,session.options,"windows"):v for k,v in handlers.items()
                       if mode_for(k,session.options,"windows")}
        self.allowed=allowed
        self.audio_focus=audio_focus
        self.stop=threading.Event()
        self.owner=threading.Thread(target=self.accept,name="dedge-share",daemon=True)
        self.running={}
        self.guard=threading.Lock()
        self.workers=[]

    def __enter__(self):
        if self.handlers:
            self.owner.start()
        return self

    def __exit__(self,*_):
        self.stop.set()
        if self.owner.ident is not None:
            self.owner.join()
        with self.guard:
            for sock in self.running.values():
                with suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
        for w in self.workers:
            w.join()

    def accept(self):
        while not self.stop.is_set():
            try:
                if not select.select([self.listener],[],[],.08)[0]:
                    continue
                raw,addr=self.listener.accept()
            except (OSError,ValueError):
                continue
            self.workers=[w for w in self.workers if w.is_alive()]
            if self.stop.is_set() or addr[0]!=self.peer or len(self.workers)>=len(self.handlers)+1:
                raw.close()
                continue
            worker=threading.Thread(target=self.handle,args=(raw,self.audio_focus()),name="dedge-feature",daemon=True)
            self.workers.append(worker)
            worker.start()

    def handle(self,raw,grant):
        mode=None
        bound=False
        def active():
            return (not self.stop.is_set() and mode is not None and self.allowed(mode)
                    and (not mode.startswith("audio") or self.audio_focus() is grant))

        try:
            with raw:
                raw.settimeout(DEAD+1)
                raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                with self.ctx.wrap_socket(raw,server_side=True) as sock:
                    verify_peer(sock,self.peer_cert)
                    tag,token,client=BINDING.unpack(exact(sock.recv,BINDING.size))
                    if tag!=b"DS04" or not hmac.compare_digest(token,bytes.fromhex(self.session.token)):
                        return
                    mode=next((m for m in self.handlers if PEER_MODE[MODES[m]]==client),None)
                    with self.guard:
                        if mode in self.running or not active():
                            return
                        self.running[mode]=sock
                        bound=True
                    channel=Channel(sock,self.peer_cert,mode,enabled=True)
                    try:
                        sock.settimeout(12 if mode=="clipboard" else 4)
                        if active():
                            self.handlers[mode](channel,self.stop,active)
                    finally:
                        channel.close()
        except (OSError,EOFError,ValueError,RuntimeError,BufferError):
            if bound and active():
                feature="剪贴板" if mode=="clipboard" else "声音" if mode.startswith("audio") else "文件"
                self.status("共享提示 · "+feature+"通道已断开，键鼠仍可使用。")
        finally:
            if bound:
                with self.guard:
                    self.running.pop(mode,None)
