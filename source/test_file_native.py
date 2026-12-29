"""Real Mac helper over a disposable TLS pair and OS pipes. No registration or user documents."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from bridge import can_follow_drop,tls_context
from file_bridge import EventPort, Selection, file_sink, file_source
from session import Options,Session
from share_streams import SideStreams,bound_client
from test_tls import LoopbackFixture


def helper():
    import mac_media
    _,_,kind,port,token,server,cert,key,capability=sys.argv
    ctx=tls_context(False,server,cert,key,follow_drop=capability=="follow")
    with socket.create_connection(("127.0.0.1",int(port)),timeout=3) as raw:
        raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        with ctx.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
            channel=bound_client(sock,server,kind,token)
            try:
                mac_media.run(channel,sys.stdin.buffer,mac_media.Output())
            except (ValueError,OSError,EOFError,RuntimeError):
                return
            finally:
                channel.close()


@unittest.skipIf(os.name=="nt","Mac helper pipe test")
class NativeFilePipe(LoopbackFixture):
    def setUp(self):
        super().setUp()
        self.folder=self.root.resolve()/"new destination"
        self.folder.mkdir()
        self.file=self.root.resolve()/"会议 测试.txt"
        self.file.write_text("本地样本",encoding="utf8")
        self.result=self.folder/self.file.name

    def send(self,event):
        self.proc.stdin.write(json.dumps(event,ensure_ascii=False).encode()+b"\n")

    def read(self):
        if not select.select([self.proc.stdout],[],[],3)[0]:
            self.fail("Timeout waiting for native callback")
        frame=self.proc.stdout.readline(4096)
        self.assertTrue(frame)
        return json.loads(frame)

    @contextmanager
    def pair(self,mac_source,notify,*,follow=False,client_follow=None):
        if client_follow is None:client_follow=follow
        handlers={}
        opt=Options("mac" if mac_source else "windows",files=True)
        session=Session("left",opt,uuid4().hex)
        context=tls_context(True,self.c[0],*self.s,follow_drop=follow)
        self.events=EventPort(notify)
        def handle(channel,stop,allowed):
            self.events.follow=follow and not mac_source and can_follow_drop(channel.stream)
            worker=file_sink if mac_source else file_source
            worker(channel,self.events,allowed)
        handlers["files"]=handle
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0));listener.listen(3)
            mode="file-source" if mac_source else "file-sink"
            args=[sys.executable,"-B","-u",str(Path(__file__).resolve()),"--helper",mode,
                  str(listener.getsockname()[1]),session.token,self.s[0],*self.c,"follow" if client_follow else "classic"]
            with SideStreams(listener,context,"127.0.0.1",self.c[0],session,handlers,lambda _:None,lambda _:True):
                with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as proc:
                    self.proc=proc
                    try:
                        self.assertEqual(self.read(),["connected"])
                        yield
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                        proc.wait(timeout=3)

    def test_cancel_then_copy_and_skip_same_channel(self):
        done=threading.Event()
        replies=[]
        def sink(note):
            if note[0]=="show":
                self.events.event(["ready",note[1]])
            elif note[0]=="release":
                self.events.event(["folder",note[1],str(self.folder)])
            elif note[0] in ("finish","stop"):
                replies.append(note)
                done.set()
        with self.pair(True,sink):
            for seq in (1,2,3):
                done.clear()
                self.send(["down",seq,5000,1])
                self.assertEqual(self.read(),["armed",seq])
                self.send(["motion",seq,32,6])
                if seq==1:
                    self.send(["cancel",seq])
                else:
                    self.send(["up",seq,[str(self.file)]])
                self.assertTrue(done.wait(2))
                self.assertEqual(self.read(),["stop",seq])
                if seq==1:
                    self.assertEqual(replies[-1][0],"stop")
                    self.assertFalse(self.result.exists())
                else:
                    self.assertEqual(replies[-1][2:],[1,0] if seq==2 else [0,1])
                    self.assertEqual(self.result.read_bytes(),self.file.read_bytes())
        self.assertEqual(list(self.folder.iterdir()),[self.result])

    def receive_drop(self):
        self.events.event(["down",44,2100,1])
        start=self.read()
        self.assertEqual(start[0],"show")
        seq=start[1]
        self.send(["ready",seq])
        self.assertEqual(self.read(),["move",seq,-60,5])
        self.assertEqual(self.read(),["release",seq])
        self.assertFalse(self.result.exists())
        self.send(["folder",seq,str(self.folder)])
        return seq

    def source(self,note):
        if note[0]=="armed":
            self.events.relay_motion(-60,5)
            self.events.event(["up",44,[str(self.file)]])

    def test_real_helper_receives_only_at_chosen_destination(self):
        with self.pair(False,self.source):
            seq=self.receive_drop()
            events=[]
            while True:
                note=self.read()
                events.append(note)
                if note[0]=="finish":break
            self.assertEqual(events[-1],["finish",seq,1,0])
            self.assertEqual(events[-2][-1],100)
        self.assertEqual(self.result.read_bytes(),self.file.read_bytes())

    def test_follow_before_slow_selection_and_copy(self):
        # Simulate an expensive metadata check after the real up. Even if
        # this stalls, the input pump must already have the confirmed point.
        from windows import DropContinuation
        from queue import Queue
        held=Queue()
        enumerating=threading.Event()
        release=threading.Event()
        original=Selection.from_local
        def slow(path):
            enumerating.set()
            if not release.wait(3):raise TimeoutError()
            return original(path)
        with self.pair(False,held.put,follow=True),patch.object(Selection,"from_local",side_effect=slow):
            p=self.events
            p.event(["down",7,2200,1])
            _,seq,y,count=self.read()
            self.assertEqual((y,count),(2200,1))
            self.send(["ready",seq])
            self.assertEqual(held.get(timeout=2),["armed",7])
            self.assertTrue(p.follow)
            self.assertTrue(p.relay_motion(-260,30))
            control=DropContinuation()
            control.begin(p,420,1000)
            start=time.monotonic()
            p.event(["up",7,[str(self.file)]])
            self.assertEqual(self.read(),["move",seq,-260,30])
            op,which,ticket=self.read()
            self.assertEqual((op,which,len(ticket)),("release",seq,32))
            self.assertFalse(enumerating.is_set())
            self.assertIsNone(p.landed)
            self.assertTrue(control.motion(p,-6,8,1001,1002))
            self.send(["folder",seq,str(self.folder)])
            try:
                self.assertTrue(enumerating.wait(2))
                latency=(time.monotonic()-start)*1000
                self.assertEqual(control.take(p,1010),(ticket,420,1000,[["move",-6,8]]))
                self.assertIsNone(control.take(p,1011))
                self.assertFalse(self.result.exists())
                self.assertTrue(held.empty())
            finally:release.set()
            while True:
                event=self.read()
                if event[0]!="progress":break
            self.assertEqual(event,["finish",seq,1,0])
            self.assertEqual(held.get(timeout=2),["stop",7])
            self.assertEqual(self.result.read_bytes(),self.file.read_bytes())
            print(f"Landing available before source preflight: {latency:.2f} ms (loopback)")

    def test_physical_up_resolves_folder_before_ole_but_cannot_start_copy(self):
        from queue import Queue
        from windows import DropContinuation
        messages=Queue()
        with self.pair(False,messages.put,follow=True):
            p=self.events
            for seq,action in enumerate(("cancel","bad-count","ok"),11):
                p.event(["down",seq,5000,1])
                _,rid,_,_=self.read()
                self.send(["ready",rid])
                self.assertEqual(messages.get(timeout=2),["armed",seq])
                self.assertTrue(p.relay_motion(-195,17))
                control=DropContinuation()
                control.begin(p,40,999,now=1000)
                self.assertEqual(self.read(),["move",rid,-195,17])
                op,native,ticket=self.read()
                self.assertEqual((op,native),("release",rid))
                # No OLE reply yet. The verified Finder folder alone cannot
                # authorize a mouse handoff or even a source metadata lookup.
                with patch.object(Selection,"from_local",wraps=Selection.from_local) as inspect:
                    self.send(["folder",rid,str(self.folder)])
                    self.assertFalse(select.select([self.proc.stdout],[],[],.03)[0])
                    self.assertFalse(self.result.exists())
                    self.assertIsNone(control.take(p,1030))
                    self.assertIsNone(p.landed)
                    inspect.assert_not_called()
                    if action=="cancel":
                        p.event(["cancel",seq])
                    else:
                        p.event(["up",seq,[] if action=="bad-count" else [str(self.file)]])
                    frame=self.read()
                    if action!="ok":
                        self.assertEqual(frame,["stop",rid])
                        self.assertFalse(self.result.exists())
                        inspect.assert_not_called()
                        self.assertIsNone(control.take(p,1040))
                    else:
                        self.assertEqual(control.take(p,1040),(ticket,40,999,[]))
                        while frame[0]=="progress":frame=self.read()
                        self.assertEqual(frame,["finish",rid,1,0])
                        self.assertEqual(self.result.read_bytes(),self.file.read_bytes())
                        inspect.assert_called_once()
                self.assertEqual(messages.get(timeout=2),["stop",seq])

    def test_invalid_target_does_not_resume_or_enumerate(self):
        from queue import Queue
        replies=Queue()
        with self.pair(False,replies.put,follow=True),patch.object(Selection,"from_local") as inspect:
            for seq in (2,3):
                p=self.events
                p.event(["down",seq,1000,1])
                _,rid,_,_=self.read()
                self.send(["ready",rid])
                self.assertEqual(replies.get(timeout=2),["armed",seq])
                p.event(["up",seq,[str(self.file)]])
                self.assertEqual(self.read()[:2],["release",rid])
                self.send(["cancel",rid] if seq==2 else ["folder",rid,str(self.file)])
                self.assertEqual(self.read(),["stop",rid])
                self.assertEqual(replies.get(timeout=2),["stop",seq])
                self.assertIsNone(p.landed)
            inspect.assert_not_called()
            self.assertFalse(self.result.exists())

    def test_mixed_versions_keep_original_release(self):
        for current,peer in ((True,False),(False,True)):
            with self.subTest(windows=current,mac=peer),self.pair(False,self.source,follow=current,client_follow=peer):
                self.folder=self.root.resolve()/("old-client" if current else "old-server")
                self.folder.mkdir()
                self.result=self.folder/self.file.name
                seq=self.receive_drop()
                self.assertFalse(self.events.follow)
                while True:
                    note=self.read()
                    if note[0]!="progress":break
                self.assertEqual(note[:2],["finish",seq])
                self.assertIsNone(self.events.landed)
                self.assertEqual(self.result.read_bytes(),self.file.read_bytes())

    def test_stop_mid_copy_unlinks_only_temporary_file(self):
        self.file.write_bytes(bytes(8*1024*1024))
        other=self.folder/"other.txt"
        other.write_bytes(b"keep")
        original=Selection.open
        class Slow:
            def __init__(self,o):self.fp=original(o)
            def read(self,n):
                time.sleep(.013)
                return self.fp.read(n)
            def __enter__(self):return self
            def __exit__(self,*_):self.fp.close()
        with patch.object(Selection,"open",lambda selection:Slow(selection)),self.pair(False,self.source):
            self.receive_drop()
            note=self.read()
            while note[0]=="progress" and note[3]==0:
                note=self.read()
            self.assertEqual(note[0],"progress")
            self.assertLess(note[3],note[2])
            self.assertTrue(any(p.name.startswith(".dedge-") for p in self.folder.iterdir()))
            self.proc.terminate()
            self.assertEqual(self.proc.wait(timeout=3),0)
        self.assertEqual(list(self.folder.iterdir()),[other])
        self.assertEqual(other.read_bytes(),b"keep")


if __name__=="__main__" and len(sys.argv)>1 and sys.argv[1]=="--helper":
    helper()
