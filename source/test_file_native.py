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

from bridge import tls_context
from file_bridge import EventPort, Selection, file_sink, file_source
from session import Options,Session
from share_streams import SideStreams,bound_client
from test_tls import LoopbackFixture


def helper():
    import mac_media
    _,_,kind,port,token,server,cert,key=sys.argv
    ctx=tls_context(False,server,cert,key)
    with socket.create_connection(("127.0.0.1",int(port)),timeout=3) as raw:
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
    def pair(self,mac_source,notify):
        handlers={}
        opt=Options("mac" if mac_source else "windows",files=True)
        session=Session("left",opt,uuid4().hex)
        context=tls_context(True,self.c[0],*self.s)
        self.events=EventPort(notify)
        def handle(channel,stop,allowed):
            worker=file_sink if mac_source else file_source
            worker(channel,self.events,allowed)
        handlers["files"]=handle
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0));listener.listen(3)
            mode="file-source" if mac_source else "file-sink"
            args=[sys.executable,"-B","-u",str(Path(__file__).resolve()),"--helper",mode,
                  str(listener.getsockname()[1]),session.token,self.s[0],*self.c]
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
