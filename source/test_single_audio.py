"""One-display focus grants, real paired loopback and synthetic PCM, no hardware."""
from contextlib import contextmanager
import queue
import socket
import threading
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4

from audio_stream import receive_audio
from bridge import tls_context
from session import Options, Session
from share_channel import AUDIO_BYTES, SILENCE
from share_streams import bound_client
from single_screen import MonitorMap, Shortcut, Focus
from test_tls import LoopbackFixture
from test_windows_display import Worker
from windows_display import DisplaySession
from windows_media import optional_streams, select_focus


class SingleAudio(LoopbackFixture):
    def setUp(self):
        super().setUp()
        self.profile=MonitorMap("fixture",15,18,True,True)
        self.worker=Worker()
        self.paused=threading.Event()
        self.events=queue.SimpleQueue()
        self.messages=[]
        self.session=Session("left",Options(mode="single",sound="mac",clipboard=True),uuid4().hex)
        self.state=dict(session=self.session,connected=True,locked=False)
        select_focus(self.state,"windows")
        self.router=DisplaySession(self.profile,Shortcut(),self.worker,
                                  lambda:select_focus(self.state,"mac") or True,
                                  lambda:select_focus(self.state,"windows"),self.messages.append)

    def toggle(self):
        for vk,down in [(162,True),(160,True),(121,True),(121,False),(160,False),(162,False)]:
            self.router.chord.key(vk,down)
        self.router.tick(False)
        self.assertTrue(self.worker.jobs)

    def confirm(self,code):
        request=self.worker.jobs[-1]
        self.assertEqual(request.target,code)
        self.worker.results.put((request,True))
        self.router.tick(False)

    def wait_quiet(self,manager):
        until=time.monotonic()+1
        while time.monotonic()<until:
            with manager.guard:
                if "audio-sink" not in manager.running:
                    return
            time.sleep(.005)
        self.fail("Outdated sound stream was not retired")

    @contextmanager
    def server(self,play):
        context=tls_context(True,self.c[0],*self.s)
        self.client=tls_context(False,self.s[0],*self.c)
        config=SimpleNamespace(peer="127.0.0.1",peer_cert=self.c[0])
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(4)
            self.address=listener.getsockname()
            manager=optional_streams(listener,context,config,self.state,self.paused,
                                     self.messages.append,self.session)
            self.assertEqual(set(manager.handlers),{"audio-sink","clipboard"})
            manager.handlers["audio-sink"]=play
            # This fixture never instantiates any native endpoint.
            manager.handlers["clipboard"]=lambda ch,stop,live:self.fail("unexpected clipboard data")
            with manager:
                yield manager

    @contextmanager
    def connect(self,mode="audio-source"):
        with socket.create_connection(self.address,timeout=2) as raw:
            with self.client.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
                ch=bound_client(sock,self.s[0],mode,self.session.token)
                try:
                    yield ch
                finally:
                    ch.close()

    def rejected(self,mode="audio-source"):
        with self.assertRaises((EOFError,OSError,ValueError)),self.connect(mode):
            self.fail("Audio accepted before the display grant")

    def test_dp_hdmi2_and_immediate_local_rescue(self):
        def play(ch,stop,live):
            def capture(block):
                if block!=SILENCE:
                    self.events.put(block)
            receive_audio(ch,capture,live)
        with self.server(play) as manager:
            self.rejected()
            self.toggle()
            self.assertEqual(self.router.core.phase,Focus.TO_MAC)
            self.rejected()
            self.confirm(18)
            self.assertEqual(self.router.core.phase,Focus.MAC)
            self.assertFalse(self.router.core.allow_file_crossing)
            self.rejected("file-source")
            with self.connect() as ch:
                frame=bytes([87])*AUDIO_BYTES
                for _ in range(4):
                    ch.send(frame)
                self.assertEqual(self.events.get(timeout=1),frame)
                self.router.emergency()
                self.assertEqual(self.state["focus"],"windows")
                self.assertIsNone(self.state["audio_focus"])
                self.wait_quiet(manager)
                self.rejected()
                self.confirm(15)
            self.assertEqual(self.router.core.phase,Focus.WINDOWS)

    def test_previous_audio_cannot_resume_after_another_toggle(self):
        released=threading.Event()
        admitted=threading.Event()
        def play(ch,stop,live):
            admitted.set()
            released.wait(1)
            self.events.put(live())
        with self.server(play) as manager:
            self.toggle();self.confirm(18)
            old=self.state["audio_focus"]
            with self.connect():
                self.assertTrue(admitted.wait(1))
                self.toggle();self.confirm(15)
                self.toggle();self.confirm(18)
                self.assertIsNot(self.state["audio_focus"],old)
                released.set()
                self.assertFalse(self.events.get(timeout=1))
                self.wait_quiet(manager)
            with self.connect():
                self.assertTrue(self.events.get(timeout=1))
            self.wait_quiet(manager)
            self.state["locked"]=True
            self.rejected()

    def test_pending_tls_connection_does_not_gain_focus_retroactively(self):
        with self.server(lambda *args:self.fail("unexpected old channel")):
            with socket.create_connection(self.address,timeout=2) as raw:
                with self.client.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
                    self.toggle();self.confirm(18)
                    with self.assertRaises((EOFError,OSError,ValueError)):
                        bound_client(sock,self.s[0],"audio-source",self.session.token)
