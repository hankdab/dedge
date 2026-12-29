"""Input, file, clipboard and PCM on one port with separate authenticated streams."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from io import BytesIO
import os
import socket
import struct
import threading
import time
from uuid import uuid4

from clipboard_image import Bitmap
from audio_stream import send_audio,receive_audio
from bridge import Queue,tls_context,verify_peer
from drop_batch import Drop,Entry
from session import Options
from session_io import client_session,server_session
from share_streams import SideStreams,bound_client,sync_clipboard
from share_channel import SILENCE
from test_latency import Board,report
from test_tls import LoopbackFixture


class Integrated(LoopbackFixture):
    def test_shared_listener_keyboard_clipboard_audio_and_copy(self):
        opt=Options(clipboard=True,sound="windows",files=True)
        state={"locked":False}
        messages=[]
        server=tls_context(True,self.c[0],*self.s)
        client=tls_context(False,self.s[0],*self.c)
        stop=threading.Event()
        connected=threading.Event()
        entered=threading.Event()
        copying=threading.Event()
        live=lambda:not stop.is_set()
        events=Queue()
        win=Board();mac=Board()
        clocks=[];seqs=[];text_times=[];inputs=[]
        gesture=uuid4()
        fixture=bytes(2*1024*1024)
        entries=[Entry(f"fixture-{i}.bin",len(fixture)) for i in range(20)]
        chosen=self.root.resolve()/"chosen"
        chosen.mkdir()
        finished=[]
        def batch():
            return Drop(gesture,entries,handoff=True,physical_up=True,enabled=True)
        class SlowFile(BytesIO):
            def read(self,n):
                copying.set()
                time.sleep(.004)
                return super().read(n)
        def send_files(ch,done,active):
            batch().serve(ch,lambda i:SlowFile(fixture))
        def send_pcm(ch,done,active):
            started=time.monotonic();seq=0
            def reader(n):
                nonlocal seq
                seq+=1
                time.sleep(max(0,started+.005*seq-time.monotonic()))
                return struct.pack("<Qd",seq,time.monotonic())+bytes(n-16)
            send_audio(ch,reader,active)
        def board(ch,done,active):
            sync_clipboard(ch,win,done,active)
        def output(frame):
            if frame[0]=="status":
                self.token=frame[8]
                connected.set()
            elif frame[0]=="enter":
                entered.set()
            elif frame[0]=="move":
                inputs.append(frame[1])
        handlers={"audio":send_pcm,"files":send_files,"clipboard":board}
        r,w=os.pipe()
        with socket.socket() as listener,os.fdopen(r,"rb",buffering=0) as reader,os.fdopen(w,"wb",buffering=0) as control,ThreadPoolExecutor(5) as pool:
            listener.bind(("127.0.0.1",0));listener.listen(5);listener.settimeout(3)
            address=listener.getsockname()
            def manager(session):
                return SideStreams(listener,server,"127.0.0.1",self.c[0],session,handlers,
                    messages.append,lambda _:live() and state.get("session") is session)
            def windows():
                conn,_=listener.accept()
                with conn,server.wrap_socket(conn,server_side=True) as sock:
                    verify_peer(sock,self.c[0])
                    with suppress(EOFError,OSError):
                        server_session(sock,opt,"left",events,state,stop,messages.append,auxiliary=manager)
            @contextmanager
            def socket_pair(mode=None):
                with socket.create_connection(address,timeout=4) as raw:
                    raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    with client.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
                        verify_peer(sock,self.s[0])
                        if mode:
                            ch=bound_client(sock,self.s[0],mode,self.token)
                            try:yield ch
                            finally:ch.close()
                        else:yield sock
            def apple():
                with socket_pair() as sock:
                    with suppress(EOFError,OSError):
                        client_session(sock,opt,reader,output)
            def clip():
                with socket_pair("clipboard") as ch:
                    with suppress(EOFError,OSError):
                        sync_clipboard(ch,mac,stop,live)
            def sound():
                def play(block):
                    if block!=SILENCE:
                        seq,stamp=struct.unpack_from("<Qd",block)
                        seqs.append(seq);clocks.append(time.monotonic()-stamp)
                with socket_pair("audio-sink") as ch:
                    with suppress(EOFError,OSError):
                        receive_audio(ch,play,live)
            def files():
                with socket_pair("file-sink") as ch:
                    result=batch().receive(ch,[chosen/e.name for e in entries],chosen,lambda _:None)
                    finished.append(result.percent)
            try:
                jobs=[pool.submit(windows),pool.submit(apple)]
                self.assertTrue(connected.wait(2))
                jobs.extend(pool.submit(task) for task in (clip,sound,files))
                self.assertTrue(copying.wait(2))
                events.push(["enter",5000])
                self.assertTrue(entered.wait(1))
                content=Bitmap(1920,1080,os.urandom(1920*1080*4))
                started=time.monotonic()
                win.out.put(content)
                ended,received=mac.received.get(timeout=4)
                self.assertEqual(content,received)
                report("mixed high-entropy 1080p image",[ended-started])
                for i in range(28):
                    a,b=(win,mac) if i%2==0 else (mac,win)
                    stamp=time.monotonic()
                    events.push(["move",1,1])
                    a.out.put(str(i))
                    end,value=b.received.get(timeout=1)
                    self.assertEqual(value,str(i))
                    text_times.append(end-stamp)
                    time.sleep(.007)
                jobs[-1].result(timeout=5)
                control.write(b"back 4720\n")
                deadline=time.monotonic()+1
                while not state.get("back") and time.monotonic()<deadline:
                    time.sleep(.005)
                self.assertEqual(state["back_y"],4720)
                self.assertEqual(sum(inputs),28)
                self.assertEqual(finished,[100])
                self.assertGreater(len(clocks),60)
                self.assertTrue(state["connected"])
            finally:
                stop.set()
                control.close()
            for job in jobs:
                job.result(timeout=4)
        self.assertFalse(state.get("connected"))
        report("mixed text",text_times)
        report("mixed PCM",clocks)
        print(f"Mixed workload: PCM gaps={seqs[-1]-seqs[0]+1-len(seqs)}, files={len(list(chosen.iterdir()))}, motion={sum(inputs)}")
