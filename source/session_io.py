"""Input-plane workers shared by GUI and offline loopback tests."""
import json
from collections import deque
import os
import select
import time
from contextlib import nullcontext

from bridge import DEAD, HEARTBEAT, can_follow_drop, isint, packet, valid_event
from link_quality import LinkQuality
from reverse_input import Receive, valid as reverse_valid
from session import accept_options, request_options


class Pulse:
    """Independent monotonic measurements. No synchronized clocks or external probes."""
    def __init__(self):
        self.issued=0
        self.waiting=deque()
        self.quality=LinkQuality()

    @staticmethod
    def check(event,kind):
        if (len(event)!=2 or event[0]!=kind or type(event[1]) is not int or
                not 1<=event[1]<2**63):
            raise ValueError("Invalid timing frame")

    def send(self,now,incoming=None):
        if incoming is not None:
            self.check(incoming,"ping")
            if incoming[1]!=self.issued+1:
                raise ValueError("Repeated or missing pulse")
        self.issued+=1
        if len(self.waiting)>=6:
            raise TimeoutError("Peer did not acknowledge heartbeat")
        self.waiting.append(self.issued)
        self.quality.sent(now)
        return ["pong" if incoming is not None else "ping",self.issued]

    def confirm(self,now,event,kind):
        self.check(event,kind)
        if not self.waiting or self.waiting.popleft()!=event[1]:
            raise ValueError("Unexpected timing acknowledgment")
        if self.quality.pong(now):
            return self.quality.summary(detail=True)


def follows_files(sock, session):
    return (session.options.files and not session.reverse and session.options.mode=="dual"
            and can_follow_drop(sock))


def drop_entry(event):
    return (len(event)==3 and event[0]=="drop-enter" and type(event[1]) is str
            and len(event[1])==32 and all(c in "0123456789abcdef" for c in event[1])
            and isint(event[2],0,10000))


def sharing_description(options):
    labels=[]
    if options.clipboard:labels.append("剪贴板")
    if options.files:labels.append("文件")
    if options.sound!="off":labels.append("声音")
    return "本次共享 · "+"、".join(labels) if labels else "本次仅共享键鼠"


def server_session(sock, options, side, outgoing, state, stop, status, *,
                   sink_factory=None, auxiliary=None, clock=time.perf_counter):
    session, reader = accept_options(sock, options, side)
    receiver = None
    if session.reverse:
        if sink_factory is None:
            from windows_sink import WindowsSink
            sink_factory = WindowsSink
        sink = sink_factory()
        if not sink.permitted():
            raise InterruptedError("Ordinary desktop required")
        receiver = Receive(sink,session.windows_side,clock)
    manager = auxiliary(session) if auxiliary else nullcontext()
    with manager as extra:
        outgoing.reset()
        state.update(back=False,back_y=None,session=session,auxiliary=extra,
                     connected=True,focus="windows",audio_focus=None,follow_drop=follows_files(sock,session))
        last = clock()
        beat = last
        pulse = Pulse()
        try:
            status("已加密连接。"+("Mac 键鼠控制 Windows。" if receiver else
                               "单屏模式，仅快捷键切换。" if options.mode=="single" else "Windows 键鼠控制 Mac。"))
            status("共享提示 · "+sharing_description(session.options))
            while not stop.is_set() and not state.get("locked",False):
                now=clock()
                if now-last > DEAD:
                    status("心跳超时；等待已配对的 Mac。")
                    return
                if receiver and not sink.permitted():
                    raise InterruptedError("Desktop changed")
                events=outgoing.drain()
                if now>=beat:
                    events.insert(0,pulse.send(now))
                    beat=now+HEARTBEAT
                if events:
                    sock.sendall(b"".join(packet(e) for e in events))
                if sock.pending() or select.select([sock],[],[],.008)[0]:
                    for event in reader.read(sock):
                        if stop.is_set() or state.get("locked",False):
                            return
                        if event and event[0]=="pong":
                            last=clock()
                            report=pulse.confirm(last,event,"pong")
                            sock.sendall(packet(["echo",event[1]]))
                            if report:
                                status(report)
                        elif receiver and reverse_valid(event,True) and event[0]!="ping":
                            if not sink.permitted():
                                raise InterruptedError("Desktop changed")
                            reply=receiver.apply(event)
                            if reply:
                                sock.sendall(packet(reply))
                        elif (not receiver and options.mode=="dual" and valid_event(event)
                              and event[0]=="back"):
                            state.update(back_y=event[1],back=True)
                        else:
                            raise ValueError("Unexpected input for selected role")
        finally:
            state.update(connected=False,back=True,session=None,auxiliary=None,focus="windows",audio_focus=None,follow_drop=False)
            outgoing.reset()
            if receiver:
                receiver.cleanup()


def from_app(line, session):
    if session.reverse:
        event=json.loads(line)
        if not reverse_valid(event,True) or event[0]=="ping":
            raise ValueError("Invalid Mac input")
        return event
    if session.options.mode=="dual" and line.startswith(b"back ") and line[5:].isdigit() and len(line)<=10:
        event=["back",int(line[5:])]
        if valid_event(event):
            return event
    raise ValueError("Unexpected return")


def client_session(sock,options,control,output,*,clock=time.perf_counter):
    session, reader, pending = request_options(sock,options)
    output(session.local_frame)
    follow_drop=follows_files(sock,session)
    last=clock()
    pulse=Pulse()
    buf=bytearray()
    while True:
        for event in pending:
            if event and event[0]=="ping":
                last=clock()
                sock.sendall(packet(pulse.send(last,event)))
            elif event and event[0]=="echo":
                report=pulse.confirm(clock(),event,"echo")
                if report:
                    output(["quality",report])
            elif session.reverse:
                if not reverse_valid(event,False) or event[0]!="return":
                    raise ValueError("Unexpected reply to source")
                output(event)
            elif follow_drop and drop_entry(event):
                output(event)
            elif valid_event(event) and event[0] in ("enter","leave","move","button","key","wheel"):
                output(event)
            else:
                raise ValueError("Unexpected message from Windows")
        pending=[]
        if clock()-last>DEAD:
            output(["heartbeat-timeout"])
            raise TimeoutError
        ready=select.select([sock,control],[],[],.03)[0]
        if control in ready:
            data=os.read(control.fileno(),4096)
            if not data:
                return
            buf.extend(data)
            batch=[]
            while b"\n" in buf:
                i=buf.index(10)
                if not 0<i<=512:
                    raise ValueError("Oversized native message")
                batch.append(packet(from_app(bytes(buf[:i]),session)))
                del buf[:i+1]
            if len(buf)>512:
                raise ValueError("Invalid native frame")
            if batch:
                sock.sendall(b"".join(batch))
        if sock in ready or sock.pending():
            pending=list(reader.read(sock))
