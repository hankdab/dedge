"""Both directed roles over the existing TLS identities. Never touch device input."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import io
import os
import queue
import socket
import threading
import time
import unittest

from bridge import Queue, packet, tls_context, verify_peer
from session import Options, Session, Disagreement, request_options
from session_io import Pulse,server_session,client_session,from_app
from test_reverse_input import Device
from test_tls import LoopbackFixture


class Agreement(unittest.TestCase):
    def test_explicit_opt_in_only(self):
        all_on=Options("mac","dual",True,"windows",True)
        self.assertEqual(all_on.negotiate(Options("mac")),Options("mac"))
        self.assertEqual(all_on.negotiate(Options("mac","dual",True,"mac",True)),
                         Options("mac","dual",True,"off",True))
        for fields in [["mac","single",True,"mac",False],
                       ["windows","single",True,"windows",False],
                       ["windows","single",True,"mac",True],
                       ["windows","dual",1,"off",False]]:
            with self.assertRaises(ValueError):Options.parse(fields)
        for bad in [[],None,{},["windows","dual",True,1,True]]:
            self.assertEqual(Options.from_saved(bad),Options())

    def test_unoffered_capability_fails(self):
        a,b=socket.socketpair()
        with a,b:
            a.sendall(packet(["accept",4,"left",Options(clipboard=True).fields,"0"*32]))
            with self.assertRaises(Disagreement):request_options(b,Options())

    def test_measured_round_trips_and_unmatched_echo(self):
        server=Pulse()
        client=Pulse()
        for i in range(5):
            ping=server.send(i)
            pong=client.send(i+134,ping)  # intentionally different system clocks
            a=server.confirm(i+.009,pong,"pong")
            b=client.confirm(i+134.025,["echo",pong[1]],"echo")
        self.assertIn("往返中位数 9 ms · P95 9 ms",a)
        self.assertIn("往返中位数 25 ms · P95 25 ms",b)
        for event in [["echo",True],["echo",5],["echo",0],["echo"],["echo","6"]]:
            with self.assertRaises(ValueError):client.confirm(150,event,"echo")
        with self.assertRaises(ValueError):client.send(150,["ping",4])
        with self.assertRaises(ValueError):client.send(150,["ping",7])

    def test_wrong_local_input_type(self):
        for opts, frame in [(Options(),b'["key",42,true]'),
                            (Options(mode="single"),b'back 5000'),
                            (Options("mac"),b'back 42'),
                            (Options("mac"),b'["ping"]')]:
            with self.assertRaises(ValueError):
                from_app(frame,Session("right",opts,"1"*32))


class Paired(LoopbackFixture):
    @contextmanager
    def pair(self,server,client,side="left",*,follow=(False,False)):
        sc=tls_context(True,self.c[0],*self.s,follow_drop=follow[0])
        cc=tls_context(False,self.s[0],*self.c,follow_drop=follow[1])
        self.inputs=Queue()
        self.state={"locked":False}
        self.sink=Device()
        self.frames=queue.Queue()
        self.messages=[]
        self.stop=threading.Event()
        reader,writer=os.pipe()
        with socket.socket() as listen, ThreadPoolExecutor(2) as workers, \
             os.fdopen(reader,"rb",buffering=0) as control, os.fdopen(writer,"wb",buffering=0) as self.pipe:
            listen.bind(("127.0.0.1",0))
            listen.listen(1)
            listen.settimeout(4)
            def win():
                conn,_=listen.accept()
                with conn:
                    conn.settimeout(4)
                    with sc.wrap_socket(conn,server_side=True) as s:
                        verify_peer(s,self.c[0])
                        try:
                            server_session(s,server,side,self.inputs,self.state,self.stop,self.messages.append,
                                           sink_factory=lambda:self.sink)
                        except EOFError:
                            pass
            def mac():
                with socket.create_connection(listen.getsockname(),timeout=4) as raw:
                    with cc.wrap_socket(raw,server_hostname="127.0.0.1") as s:
                        verify_peer(s,self.s[0])
                        client_session(s,client,control,self.frames.put)
            a,b=workers.submit(win),workers.submit(mac)
            try:
                yield a,b
            finally:
                self.pipe.close()
                self.stop.set()

    def wait_for(self,test):
        limit=time.monotonic()+2.5
        while not test():
            if time.monotonic()>limit:self.fail("Missing event")
            time.sleep(.005)

    def test_drop_entry_only_when_both_versions_and_settings_allow(self):
        for support,files in [((True,True),True),((True,False),True),((False,True),True),((True,True),False)]:
            with self.subTest(support=support,files=files):
                opt=Options(files=files)
                with self.pair(opt,opt,follow=support) as (a,b):
                    self.assertEqual(self.frames.get(timeout=2)[0],"status")
                    self.wait_for(lambda:self.state.get("connected"))
                    modern=all(support) and files
                    self.assertEqual(self.state["follow_drop"],modern)
                    entry=["drop-enter","d"*32,4250] if modern else ["enter",4250]
                    for ev in (entry,["move",25,3],["leave"]):
                        self.inputs.push(ev)
                        self.assertEqual(self.frames.get(timeout=2),ev)
                    self.pipe.close()
                    b.result(timeout=2);a.result(timeout=2)
                    self.assertFalse(self.state["follow_drop"])

    def test_forward_and_quality(self):
        with self.pair(Options(),Options()) as (a,b):
            event=self.frames.get(timeout=2)
            self.assertEqual(event[:8],["status","connected","left","windows","dual",False,"off",False])
            self.inputs.push(["enter",5000])
            self.assertEqual(self.frames.get(timeout=2),["enter",5000])
            self.pipe.write(b"back 6300\n")
            self.wait_for(lambda:self.state.get("back_y")==6300)
            self.assertIn("往返中位数",self.frames.get(timeout=3)[1])
            self.wait_for(lambda:any("往返中位数" in s for s in self.messages))
            self.pipe.close()
            b.result(3);a.result(3)
        self.assertFalse(self.state["connected"])

    def test_lock_releases_held_reverse_input_before_next_session(self):
        with self.pair(Options("mac"),Options("mac")) as (a,b):
            self.frames.get(timeout=2)
            self.pipe.write(packet(["enter",4200])+packet(["key",56,True])+packet(["button",0,True]))
            self.wait_for(lambda:self.sink.keys and self.sink.buttons)
            self.state["locked"]=True
            a.result(3)
            self.assertFalse(self.sink.buttons)
            self.assertFalse(self.sink.keys)
            self.assertFalse(self.state["connected"])
            with self.assertRaises((EOFError,OSError)):
                b.result(3)

    def test_reverse_inverts_placement_and_releases(self):
        for side,x in (("left",12),("right",987)):
            with self.pair(Options("mac"),Options("mac"),side) as (a,b):
                frame=self.frames.get(timeout=2)
                self.assertEqual(frame[3],"mac")
                self.pipe.write(packet(["enter",5000])+packet(["key",56,True])+packet(["button",0,True]))
                self.wait_for(lambda:bool(self.sink.buttons))
                self.assertEqual(self.sink.calls[0],("motion",x,399))
                self.pipe.close()
                b.result(3);a.result(3)
                self.assertEqual(self.sink.keys,set())
                self.assertEqual(self.sink.buttons,set())

    def test_conflicting_mode_or_source_never_arms(self):
        for rejected in (Options("mac"),Options(mode="single")):
            with self.pair(Options(),rejected) as (a,b):
                with self.assertRaises(Disagreement):a.result(3)
                with self.assertRaises(Disagreement):b.result(3)
                self.assertFalse(self.state.get("connected"))
                self.assertFalse(self.sink.calls)
