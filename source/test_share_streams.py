"""Same Windows TLS listener, private Mac pasteboard, no LAN or user data."""
from contextlib import contextmanager
import io
import os
import socket
import subprocess
import threading
import time
import unittest
from uuid import uuid4

from bridge import tls_context
from clipboard_image import Bitmap, from_dib, to_dibv5
from session import Options, Session
from share_streams import (NativePort, SideStreams, bound_client, clipboard_turn,
                           mode_for, payload, read_payload, sync_clipboard)
from test_tls import LoopbackFixture
from windows_clipboard import WinBoard, native_value, decode_text


class TestFrames(unittest.TestCase):
    def test_text_and_bitmap(self):
        for entry in ("你好\nΔ 🖱", Bitmap(2,1,bytes(range(8))),None):
            self.assertEqual(read_payload(io.BytesIO(payload(entry)).read),entry)
        self.assertEqual(decode_text(native_value("A\nB 🖱")[1]),"A\nB 🖱")
        self.assertIsNone(decode_text(b"\x00"))
        with self.assertRaises(ValueError):payload("\0")
        with self.assertRaises(ValueError):read_payload(io.BytesIO(b"\x02"+b"\xff"*8).read)

    def test_file_and_private_markers_excluded(self):
        board=object.__new__(WinBoard)
        board.exclude=[15,300]
        board.private=[400]
        formats={13:"test\0".encode("utf-16-le")}
        board.has=lambda fmt:fmt in formats
        board.read=lambda fmt,n:formats[fmt][:n]
        self.assertEqual(board.convert(board.snapshot()),"test")
        for marker in (15,300,400):
            formats[marker]=b"\0"*4
            self.assertIsNone(board.convert(board.snapshot()))
            formats.pop(marker)
        image=Bitmap(2,1,bytes(range(8)))
        formats[17]=to_dibv5(image)
        self.assertEqual(board.convert(board.snapshot()),image)
        self.assertEqual(from_dib(native_value(image)[1]),image)

    def test_clipboard_lock_retries_are_bounded_and_cancel_on_new_copy(self):
        from unittest.mock import patch
        board=object.__new__(WinBoard)
        board.hwnd=1
        board.live=lambda:True
        state=[13]
        board.sequence=lambda:state[0]
        attempts=[]
        def open_board(hwnd):
            attempts.append(hwnd)
            return len(attempts)==3
        board.open=open_board
        with patch("windows_clipboard.time.sleep") as wait:
            self.assertTrue(board.open_for_publish(13))
            self.assertEqual(len(attempts),3)
            self.assertEqual(wait.call_count,2)
            attempts.clear()
            wait.side_effect=lambda _:state.__setitem__(0,14)
            self.assertFalse(board.open_for_publish(13))
            self.assertEqual(len(attempts),1)
            attempts.clear()
            board.open=lambda owner:attempts.append(owner)
            self.assertFalse(board.open_for_publish(14))
            self.assertEqual(len(attempts),5)
            board.live=lambda:False
            self.assertFalse(board.open_for_publish(14))
            self.assertEqual(len(attempts),5)

    def test_windows_clipboard_released_before_pixel_conversion(self):
        board=object.__new__(WinBoard)
        board.hwnd=12
        board.seen=1
        board.sequence=lambda:2
        board.live=lambda:True
        pending=[]
        board.open=lambda _:pending.append(True) or True
        board.close=lambda:pending.pop()
        image=Bitmap(4,2,bytes(range(32)))
        board.snapshot=lambda:to_dibv5(image)
        def convert(raw):
            self.assertFalse(pending)
            return from_dib(raw)
        board.convert=convert
        self.assertEqual(board.collect(),(2,image))
        self.assertEqual(board.collect(),(2,None))

    def test_direction_bound_to_consent(self):
        self.assertIsNone(mode_for("clipboard",Options(),"mac"))
        self.assertIsNone(mode_for("files",Options(mode="single"),"mac"))
        choice=Options("mac","dual",True,"windows",True)
        self.assertEqual(mode_for("audio",choice,"windows"),"audio-source")
        self.assertEqual(mode_for("files",choice,"windows"),"file-sink")
        self.assertEqual(mode_for("audio",choice,"mac"),"audio-sink")


class MockPort:
    def __init__(self,values=()):
        self.values=iter(values)
        self.received=[]
        self.epoch=0

    def collect(self):
        return self.epoch,next(self.values,None)

    def publish(self,ticket,item):
        if ticket!=self.epoch:
            return False
        self.received.append(item)
        return True


class Streams(LoopbackFixture):
    @contextmanager
    def listener(self,handler,feature="clipboard",options=Options(clipboard=True)):
        self.token=uuid4().hex
        self.session=Session("left",options,self.token)
        sc=tls_context(True,self.c[0],*self.s)
        self.cc=tls_context(False,self.s[0],*self.c)
        self.notes=[]
        self.permit=True
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(4)
            self.address=listener.getsockname()
            with SideStreams(listener,sc,"127.0.0.1",self.c[0],self.session,
                             {feature:handler},self.notes.append,lambda _:self.permit) as manager:
                yield manager

    @contextmanager
    def open_channel(self,token=None,mode="clipboard"):
        with socket.create_connection(self.address,timeout=3) as raw:
            with self.cc.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
                channel=bound_client(sock,self.s[0],mode,token or self.token)
                try:yield channel
                finally:channel.close()

    def test_paired_turns_and_concurrent_copies(self):
        image=Bitmap(700,420,os.urandom(700*420*4))
        a=MockPort([image,None,"preserve Win",None])
        b=MockPort([None,"from Mac","preserve Mac",None])
        def handler(chan,stop,allowed):
            for _ in range(4):clipboard_turn(chan,a,allowed)
        with self.listener(handler),self.open_channel() as chan:
            for _ in range(4):clipboard_turn(chan,b,lambda:True)
        self.assertEqual(a.received,["from Mac"])
        self.assertEqual(b.received,[image])

    def test_superseded_screenshot_is_not_published(self):
        a=MockPort([Bitmap(64,64,bytes(64*64*4)),"new text",None])
        a.current=lambda ticket:False
        b=MockPort()
        def handler(chan,stop,allowed):
            for _ in range(3):clipboard_turn(chan,a,allowed)
        with self.listener(handler),self.open_channel() as chan:
            for _ in range(3):clipboard_turn(chan,b,lambda:True)
        self.assertEqual(b.received,["new text"])

    def test_oversized_image_does_not_break_following_copy(self):
        from unittest.mock import patch
        a=MockPort([Bitmap(4,2,bytes(range(32))),"still live"])
        b=MockPort()
        def handler(chan,stop,allowed):
            for _ in range(2):clipboard_turn(chan,a,allowed)
        with patch("share_channel.IMAGE_LIMIT",4),self.listener(handler),self.open_channel() as chan:
            for _ in range(2):clipboard_turn(chan,b,lambda:True)
            self.assertEqual(chan.received,1)
        self.assertEqual(b.received,["still live"])

    def test_newer_copy_after_encoding_wins_at_commit(self):
        a=MockPort([Bitmap(4,2,bytes(range(32))),"latest"])
        checks=iter((True,False))
        a.current=lambda ticket:next(checks)
        b=MockPort()
        def handler(chan,stop,allowed):
            for _ in range(2):clipboard_turn(chan,a,allowed)
        with self.listener(handler),self.open_channel() as chan:
            for _ in range(2):clipboard_turn(chan,b,lambda:True)
            self.assertEqual(chan.received,2)
        self.assertEqual(b.received,["latest"])

    def test_reject_duplicate_expired_wrong_mode_and_parent_stop(self):
        ready=threading.Event()
        def handler(channel,stop,allowed):
            ready.set()
            channel._read(1)
        with self.listener(handler) as manager:
            for opts in ({"token":uuid4().hex},{"mode":"audio-source"}):
                with self.assertRaises((EOFError,ValueError,OSError)),self.open_channel(**opts):
                    self.fail()
            with self.open_channel():
                self.assertTrue(ready.wait(1))
                with self.assertRaises((EOFError,ValueError,OSError)),self.open_channel():
                    self.fail()
        self.assertFalse(manager.owner.is_alive())
        self.assertFalse(any(w.is_alive() for w in manager.workers))

    def test_off_starts_no_acceptor(self):
        with self.listener(None,options=Options()) as manager:
            self.assertFalse(manager.owner.is_alive())

    @unittest.skipUnless(os.environ.get("DEDGE_MAC_PROBE"),"requires private AppKit test board")
    def test_windows_dib_through_tls_mac_appkit_and_return_text(self):
        image=Bitmap(3,2,bytes([30,60,120,255])*6)
        fixture=MockPort([from_dib(to_dibv5(image))])
        def handler(channel,stop,allowed):
            sync_clipboard(channel,fixture,stop,allowed,period=.035)
        with self.listener(handler),self.open_channel() as chan,subprocess.Popen(
                [os.environ["DEDGE_MAC_PROBE"],"stream"],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,bufsize=0) as app:
            try:
                class Output:
                    def write(self,data):
                        view=memoryview(data)
                        while view:
                            view=view[app.stdin.write(view):]
                mac=NativePort(app.stdout,Output())
                deadline=time.monotonic()+3
                sync_clipboard(chan,mac,threading.Event(),
                               lambda:not fixture.received and time.monotonic()<deadline)
                self.assertEqual(fixture.received,["来自 Mac 的文字 🧭"])
                self.assertEqual(decode_text(native_value(fixture.received[0])[1]),fixture.received[0])
                self.assertEqual(app.wait(timeout=3),0)
            finally:
                if app.poll() is None:
                    app.terminate()

    @unittest.skipUnless(os.environ.get("DEDGE_MAC_PROBE"),"requires private AppKit test board")
    def test_full_hd_dib_private_paste_and_png_round_trip(self):
        # Opaque non-uniform rows detect flipped coordinates and channel swaps.
        rows=[]
        for y in range(1080):
            row=bytes([y%256,120,50,255])*1280 + bytes([230,220,(7*y)%256,255])*640
            rows.append(row)
        original=Bitmap(1920,1080,b"".join(rows))
        dib=to_dibv5(original)
        measured=[]
        class Fixture(MockPort):
            started=None
            def collect(self):
                if self.epoch==0:
                    self.epoch=1
                    return 1,"prepare"
                if self.started is None and self.received==["ready"]:
                    self.started=time.monotonic()
                    return 1,from_dib(dib)
                return 1,None
        fixture=Fixture()
        def handler(channel,stop,allowed):
            sync_clipboard(channel,fixture,stop,allowed)
        with self.listener(handler),self.open_channel() as chan,subprocess.Popen(
                [os.environ["DEDGE_MAC_PROBE"],"large-stream"],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,bufsize=0) as app:
            try:
                class Output:
                    def write(self,data):
                        view=memoryview(data)
                        while view:
                            count=app.stdin.write(view)
                            if not count:
                                raise EOFError
                            view=view[count:]
                class PrivateBoard(NativePort):
                    def publish(self,ticket,item):
                        ok=super().publish(ticket,item)
                        if ok and isinstance(item,Bitmap):
                            measured.append(time.monotonic()-fixture.started)
                        return ok
                mac=PrivateBoard(app.stdout,Output())
                deadline=time.monotonic()+8
                sync_clipboard(chan,mac,threading.Event(),
                               lambda:len(fixture.received)<2 and time.monotonic()<deadline)
                self.assertEqual(fixture.received,["ready",original])
                self.assertEqual(native_value(fixture.received[1])[1],dib)
                self.assertEqual(len(measured),1)
                print(f"Loopback 1080p DIB to private AppKit publish {measured[0]*1000:.2f}ms",flush=True)
                self.assertEqual(app.wait(timeout=3),0)
            finally:
                if app.poll() is None:
                    app.terminate()
