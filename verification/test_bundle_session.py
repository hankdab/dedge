"""Launch the bundled Python workers in isolation with simulated OS endpoints on loopback."""
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"source"))
from bridge import Queue, packet, tls_context, verify_peer
from clipboard_image import Bitmap, from_dib, to_dibv5
from file_bridge import EventPort, file_sink
from audio_stream import receive_audio
from session import Options
from session_io import server_session
from share_channel import AUDIO_BYTES, SILENCE
from share_streams import sync_clipboard
from test_reverse_input import Device
from test_tls import LoopbackFixture
from windows_media import optional_streams

# Production entry points accept private LAN addresses only. This fixture owns its own
# loopback socket, then uses the bundled workers after mutual TLS and exact pin verification.
WORKER=r"""
import socket,sys
directory,kind,port,server,cert,key=sys.argv[1:]
sys.path.insert(0,directory)
import mac_transport,mac_media
from bridge import tls_context,verify_peer,packet
from session import Options
from share_streams import exact,bound_client
ctx=tls_context(False,server,cert,key)
def output(event):
    sys.stdout.buffer.write(packet(event))
    sys.stdout.buffer.flush()
with socket.create_connection(("127.0.0.1",int(port)),timeout=3) as raw:
    raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    with ctx.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
        verify_peer(sock,server)
        if kind=="input":
            try:
                mac_transport.client_session(sock,Options("mac","dual",True,"mac",True),
                                             sys.stdin.buffer,output)
            except (EOFError,ConnectionError):
                pass
        else:
            token=exact(sys.stdin.buffer.read,16).hex()
            channel=bound_client(sock,server,kind,token)
            try:
                mac_media.run(channel,sys.stdin.buffer,mac_media.Output())
            except (EOFError,ConnectionError,OSError):
                pass
            finally:
                channel.close()
"""


@unittest.skipUnless(os.environ.get("DEDGE_MAC_PROBE") and os.environ.get("DEDGE_CHECK_BUNDLE"),
                     "requires an offline bundle and a private AppKit pasteboard")
class ReverseSession(LoopbackFixture):
    def launch(self,args,**options):
        child=subprocess.Popen(args,cwd=self.root,stderr=subprocess.PIPE,bufsize=0,**options)
        def close():
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=2)
            for handle in (child.stdin,child.stdout,child.stderr):
                if handle:handle.close()
        self.addCleanup(close)
        return child

    def worker(self,mode):
        cmd=[sys.executable,"-I","-S","-B","-u","-c",WORKER,str(self.resources),
             mode,str(self.address[1]),self.s[0],*self.c]
        child=self.launch(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        if mode!="input":
            child.stdin.write(self.token)
        return child

    def read(self,child,byte=False):
        self.assertTrue(select.select([child.stdout],[],[],4)[0],"helper response timed out")
        line=child.stdout.read(1) if byte else child.stdout.readline(2048)
        if not line:self.fail(f"worker stopped before reply: {child.stderr.read(512)!r}")
        return line if byte else json.loads(line)

    def wait_for(self,predicate):
        end=time.monotonic()+4
        while not predicate():
            if self.errors:raise self.errors[0]
            if time.monotonic()>end:self.fail("missing event in bundled session")
            time.sleep(.003)

    def test_real_helpers_share_one_reverse_session_until_lock(self):
        app=Path(os.environ["DEDGE_CHECK_BUNDLE"]).resolve()
        self.assertEqual(app.name,"dedge-bundle-check.app")
        self.assertTrue(app.is_relative_to((ROOT/"dist").resolve()))
        self.resources=app/"Contents"/"Resources"
        display=Device()
        config=SimpleNamespace(peer="127.0.0.1",peer_cert=self.c[0])
        plan=Options("mac","dual",True,"mac",True)
        server=tls_context(True,self.c[0],*self.s)
        stop=threading.Event()
        state={"locked":False}
        self.errors=[]
        logs=[]
        drag=[]
        pcm=[]
        replies=[]
        src=self.root.resolve()/"离线样本.bin"
        src.write_bytes(bytes(range(256))*8192)
        dest=self.root.resolve()/"chosen"
        dest.mkdir()
        target=dest/src.name
        image=Bitmap(3,2,bytes([30,60,120,255])*6)
        class WindowsBoard:
            sent=False
            def collect(self):
                if self.sent:return 1,None
                self.sent=True
                return 1,from_dib(to_dibv5(image))
            def publish(self,ticket,item):
                replies.append(item)
                return True
        def show(event):
            drag.append(event)
            if event[0]=="show":port.event(["ready",event[1]])
            if event[0]=="release":port.event(["folder",event[1],str(dest)])
        port=EventPort(show)
        def player(block):
            if block!=SILENCE:pcm.append(block)
        def media(session):
            manager=optional_streams(listener,server,config,state,stop,logs.append,session)
            if set(manager.handlers)!={"file-sink","audio-sink","clipboard"}:
                raise AssertionError("wrong reverse feature roles")
            manager.handlers={
                "file-sink":lambda ch,done,live:file_sink(ch,port,live),
                "audio-sink":lambda ch,done,live:receive_audio(ch,player,live),
                "clipboard":lambda ch,done,live:sync_clipboard(ch,WindowsBoard(),done,live),
            }
            return manager
        def windows():
            try:
                conn,_=listener.accept()
                with conn:
                    conn.settimeout(4)
                    with server.wrap_socket(conn,server_side=True) as sock:
                        verify_peer(sock,self.c[0])
                        server_session(sock,plan,"left",Queue(),state,stop,logs.append,
                                       sink_factory=lambda:display,auxiliary=media)
            except Exception as exc:
                self.errors.append(exc)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(6)
            listener.settimeout(4)
            self.address=listener.getsockname()
            owner=threading.Thread(target=windows,daemon=True)
            owner.start()
            try:
                keys=self.worker("input")
                status=self.read(keys)
                self.assertEqual(status[:8],["status","connected","left",*plan.fields])
                self.token=bytes.fromhex(status[8])
                files=self.worker("file-source")
                self.assertEqual(self.read(files),["connected"])
                files.stdin.write(packet(["down",91,3700,1]))
                self.assertEqual(self.read(files),["armed",91])
                files.stdin.write(packet(["motion",91,40,8]))
                self.wait_for(lambda:any(row[0]=="move" for row in drag))
                self.assertEqual(list(dest.iterdir()),[])
                audio=self.worker("audio-source")
                self.assertEqual(self.read(audio,True),b"R")
                clip=self.worker("clipboard")
                board=self.launch([os.environ["DEDGE_MAC_PROBE"],"stream"],
                                  stdin=clip.stdout,stdout=clip.stdin)
                clip.stdout.close()
                clip.stdin.close()
                sample=struct.pack("<hh",34,-34)*(AUDIO_BYTES//4)
                for n in range(28):
                    audio.stdin.write(sample)
                    if n==5:
                        files.stdin.write(packet(["up",91,[str(src)]]))
                    time.sleep(.005)
                self.wait_for(lambda:bool(pcm) and bool(replies) and any(r[0]=="finish" for r in drag))
                self.assertTrue(all(frame==sample for frame in pcm))
                self.assertEqual(replies,["来自 Mac 的文字 🧭"])
                self.assertEqual(drag[-1][2:],[1,0])
                self.assertEqual(target.read_bytes(),src.read_bytes())
                self.assertEqual(self.read(files),["stop",91])
                keys.stdin.write(packet(["enter",5000])+packet(["motion",30,15])+
                                 packet(["key",56,True])+packet(["button",0,True]))
                self.wait_for(lambda:display.keys and display.buttons)
                self.assertIn(("motion",42,414),display.calls)
                self.assertEqual(board.wait(timeout=3),0)
                self.assertTrue(state["connected"])
                state["locked"]=True
                owner.join(4)
                self.assertFalse(owner.is_alive())
                self.assertFalse(state["connected"] or display.keys or display.buttons)
                self.assertIsNone(state["session"])
                for child in (keys,files,audio,clip):
                    code=child.wait(timeout=3)
                    self.assertEqual(code,0,child.stderr.read(512))
                self.assertFalse(self.errors,self.errors)
            finally:
                stop.set()
                owner.join(4)
        print("Reverse bundled session passed with synthetic input, private clipboard, PCM, file drop and lock.")
