"""Launch the bundled Python workers in isolation with simulated OS endpoints on loopback."""
import json
import os
from pathlib import Path
import select
import shlex
import socket
import struct
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"source"))
from bridge import Queue, can_follow_drop, packet, tls_context, verify_peer
from clipboard_image import Bitmap, from_dib, to_dibv5
from file_bridge import EventPort, Selection, file_sink, file_source
from windows import DropContinuation
from audio_stream import receive_audio
from session import Options
from session_io import server_session
from share_channel import AUDIO_BYTES, SILENCE
from share_streams import sync_clipboard
from test_reverse_input import Device
from test_tls import LoopbackFixture
from windows_media import optional_streams

@unittest.skipUnless(os.environ.get("DEDGE_MAC_PROBE") and os.environ.get("DEDGE_CHECK_BUNDLE"),
                     "requires an offline bundle and a private AppKit pasteboard")
class BundledSessions(LoopbackFixture):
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
        cmd=[self.helper,"loopback",mode,str(self.address[1]),self.s[0],*self.c]
        child=self.launch(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          env={"PATH":"","HOME":str(self.root),"LANG":"en_US.UTF-8"})
        if mode not in ("input","forward","forward-files"):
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

    def setUp(self):
        super().setUp()
        app=Path(os.environ["DEDGE_CHECK_BUNDLE"]).resolve()
        self.assertEqual(app.name,"dedge-bundle-check.app")
        self.assertTrue(app.is_relative_to((ROOT/"dist").resolve()))
        self.helper=app/"Contents"/"Helpers"/"dedge-runtime"
        self.errors=[]

    def test_windows_source_enters_returns_and_disconnects(self):
        # Exercise the exact first-pair commands printed in the DMG. Never execute
        # documentation as code. Only the disposable loopback addresses differ.
        guide=(ROOT/"INSTALL.txt").read_text(encoding="utf8")
        client='/usr/bin/openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -sha256 -days 365 -subj "/CN=dedge-mac" -addext "extendedKeyUsage=clientAuth" -keyout mac.key -out mac.crt'
        host='openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc -days 365 -subj "/CN=dedge-windows" -addext "subjectAltName=IP:192.168.50.10" -addext "extendedKeyUsage=serverAuth" -keyout win.key -out win.crt'
        self.assertIn(client,guide)
        self.assertIn(host,guide)
        server_command=shlex.split(host.replace("192.168.50.10","127.0.0.1"))
        server_command[0]=os.environ.get("OFFICEBRIDGE_TEST_OPENSSL","openssl")
        for command in (server_command,shlex.split(client)):
            subprocess.run(command,cwd=self.root,umask=0o077,check=True,capture_output=True,timeout=10)
        self.s=(str(self.root/"win.crt"),str(self.root/"win.key"))
        self.c=(str(self.root/"mac.crt"),str(self.root/"mac.key"))
        for item in self.s[0],self.c[0]:
            def fingerprint(tool):
                result=subprocess.check_output([tool,"x509","-in",item,"-noout","-fingerprint","-sha256"],
                                               text=True,timeout=5)
                return result.strip().split("=")[-1].upper()
            actual=fingerprint("/usr/bin/openssl")
            self.assertEqual(len(actual.split(":")),32)
            self.assertEqual(actual,fingerprint(server_command[0]))
        server=tls_context(True,self.c[0],*self.s)
        state={"locked":False}
        stop=threading.Event()
        events=Queue()
        logs=[]
        def windows():
            try:
                conn,_=listener.accept()
                with conn:
                    conn.settimeout(4)
                    with server.wrap_socket(conn,server_side=True) as sock:
                        verify_peer(sock,self.c[0])
                        self.assertEqual(sock.version(),"TLSv1.3")
                        server_session(sock,Options(),"left",events,state,stop,logs.append)
            except Exception as exc:
                self.errors.append(exc)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(4)
            self.address=listener.getsockname()
            owner=threading.Thread(target=windows,daemon=True)
            owner.start()
            try:
                keys=self.worker("forward")
                self.assertEqual(self.read(keys)[:8],["status","connected","left",*Options().fields])
                self.wait_for(lambda:state.get("connected"))
                events.push(["enter",5000])
                self.assertEqual(self.read(keys),["enter",5000])
                keys.stdin.write(b"back 6300\n")
                self.wait_for(lambda:state.get("back_y")==6300)
                self.assertEqual(self.read(keys)[0],"quality")
                stop.set()
                owner.join(4)
                self.assertFalse(owner.is_alive())
                self.assertFalse(state["connected"])
                self.assertFalse(self.errors,self.errors)
                self.assertEqual(keys.wait(timeout=3),0,keys.stderr.read(512))
            finally:
                stop.set()
                owner.join(4)
        print("Windows-source bundled session passed with synthetic enter, return, quality and disconnect.")

    def test_windows_drag_reaches_bundled_mac_receiver_only_after_release(self):
        # Real loopback TLS and the app's file worker. Native Explorer and
        # Finder gestures are simulated here and must also be checked by hand.
        plan=Options("windows","dual",False,"off",True)
        server=tls_context(True,self.c[0],*self.s,follow_drop=True)
        inputs=Queue()
        config=SimpleNamespace(peer="127.0.0.1",peer_cert=self.c[0])
        stop=threading.Event()
        state={"locked":False}
        gestures=[]
        port=EventPort(gestures.append)
        logs=[]
        dest=self.root.resolve()/"drop here · 新建"
        dest.mkdir()
        chosen=self.root.resolve()/"跨屏样本.bin"
        chosen.write_bytes(bytes(range(256))*8192)
        target=dest/chosen.name

        def media(session):
            manager=optional_streams(listener,server,config,state,stop,logs.append,session)
            self.assertEqual(set(manager.handlers),{"file-source"})
            def source(ch,done,live):
                port.follow=state["follow_drop"] and can_follow_drop(ch.stream)
                file_source(ch,port,live)
            manager.handlers={"file-source":source}
            return manager

        def windows():
            try:
                conn,_=listener.accept()
                with conn:
                    conn.settimeout(4)
                    with server.wrap_socket(conn,server_side=True) as sock:
                        verify_peer(sock,self.c[0])
                        server_session(sock,plan,"left",inputs,state,stop,logs.append,auxiliary=media)
            except Exception as exc:
                self.errors.append(exc)

        def drag(seq):
            port.event(["down",seq,3600,1])
            shown=self.read(files)
            self.assertEqual(shown[0],"show")
            self.assertEqual(shown[2:],[3600,1])
            transfer=shown[1]
            files.stdin.write(packet(["ready",transfer]))
            self.wait_for(lambda:["armed",seq] in gestures)
            self.assertTrue(port.relay_motion(-95,4))
            self.assertEqual(self.read(files),["move",transfer,-95,4])
            return transfer

        def drop(seq,transfer):
            follow=DropContinuation()
            self.assertTrue(port.follow)
            follow.begin(port,625,1000)
            began=time.monotonic()
            port.event(["up",seq,[str(chosen)]])
            release=self.read(files)
            self.assertEqual(release[:2],["release",transfer])
            self.assertEqual(len(release[2]),32)
            follow.motion(port,-8,11,1001,1002)
            self.assertIsNone(follow.take(port,1002))
            # Keep all file bytes behind a gate while the bundled input worker
            # consumes the continuation, movement and return on another stream.
            gate=threading.Event()
            waiting=threading.Event()
            open_selected=Selection.open
            def slow(item):
                waiting.set()
                if not gate.wait(3):raise TimeoutError()
                return open_selected(item)
            with patch.object(Selection,"open",slow):
                try:
                    files.stdin.write(packet(["folder",transfer,str(dest)]))
                    self.wait_for(lambda:port.landed is not None)
                    observed=follow.take(port,1015)
                    self.assertEqual(observed,(release[2],625,1000,[["move",-8,11]]))
                    entry=["drop-enter",release[2],3600]
                    state.update(back=False,back_y=None)
                    inputs.push(entry)
                    inputs.push(observed[-1][0])
                    def read_control():
                        value=self.read(keys)
                        while value[0]=="quality":value=self.read(keys)
                        return value
                    self.assertEqual(read_control(),entry)
                    self.assertEqual(read_control(),["move",-8,11])
                    elapsed=1000*(time.monotonic()-began)
                    if seq==30:
                        self.assertTrue(waiting.wait(1))
                        self.assertFalse(target.exists())
                        print(f"Bundled drop-to-motion {elapsed:.2f} ms before first file byte (loopback, simulated desktop)")
                    keys.stdin.write(b"back 6100\n")
                    self.wait_for(lambda:state.get("back_y")==6100)
                    self.assertTrue(state["connected"])
                finally:
                    gate.set()
            while True:
                reply=self.read(files)
                self.assertEqual(reply[1],transfer)
                if reply[0]=="finish":break
                self.assertEqual(reply[0],"progress")
            self.wait_for(lambda:["stop",seq] in gestures)
            return reply[2:]

        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(4)
            listener.settimeout(4)
            self.address=listener.getsockname()
            owner=threading.Thread(target=windows,daemon=True)
            owner.start()
            try:
                keys=self.worker("forward-files")
                status=self.read(keys)
                self.assertEqual(status[:8],["status","connected","left",*plan.fields])
                self.token=bytes.fromhex(status[8])
                files=self.worker("file-sink")
                self.assertEqual(self.read(files),["connected"])
                transfer=drag(29)
                self.assertEqual(list(dest.iterdir()),[])
                port.abort()
                self.assertEqual(self.read(files),["stop",transfer])
                self.wait_for(lambda:["stop",29] in gestures)
                transfer=drag(30)
                self.assertEqual(list(dest.iterdir()),[])
                self.assertEqual(drop(30,transfer),[1,0])
                self.assertEqual(target.read_bytes(),chosen.read_bytes())
                target.write_bytes(b"Keep this existing file.")
                self.assertEqual(drop(31,drag(31)),[0,1])
                self.assertEqual(target.read_bytes(),b"Keep this existing file.")
                self.assertEqual(list(dest.iterdir()),[target])
                self.assertTrue(state["connected"])
                stop.set()
                owner.join(4)
                self.assertFalse(owner.is_alive())
                self.assertFalse(self.errors,self.errors)
                for child in (keys,files):
                    code=child.wait(timeout=4)
                    self.assertEqual(code,0,child.stderr.read(512))
            finally:
                stop.set()
                owner.join(4)
        print("Windows-source to Mac file worker passed: simulated cancel, no early data, 2 MiB and duplicate skip.")

    def test_real_helpers_share_one_reverse_session_until_lock(self):
        display=Device()
        config=SimpleNamespace(peer="127.0.0.1",peer_cert=self.c[0])
        plan=Options("mac","dual",True,"mac",True)
        server=tls_context(True,self.c[0],*self.s)
        stop=threading.Event()
        state={"locked":False}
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
