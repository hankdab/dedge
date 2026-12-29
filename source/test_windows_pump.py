"""Test the Windows event loop with synthetic messages and no real Win32 calls."""
import ctypes as C
from ctypes import wintypes as W
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import windows
from bridge import relative_y
from file_bridge import EventPort


@unittest.skipUnless(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8, "Needs 64-bit Windows")
class WindowsPumpTests(unittest.TestCase):
    def drive(self, side, reason):
        api = Mock()
        native = {}
        state = {}
        outward = -1 if side == "left" else 1
        edge = 0 if side == "left" else 3839
        # Function signatures and callbacks come from windows._run. Only
        # ctypes memory layout is real. There is no OS input or networking.
        api.GetModuleHandleW.return_value = 1
        api.CreateWindowExW.return_value = 1
        api.WindowFromPoint.return_value = 1
        api.LoadCursorW.return_value = 32512
        api.CallNextHookEx.return_value = 0
        api.DefWindowProcW.return_value = 0
        api.MonitorFromPoint.side_effect = lambda p, flag: 1 if 0 <= p.x <= 3839 else None

        def geometry(handle, data):
            data._obj.monitor = W.RECT(0, 0, 3840, 2160)
            data._obj.flags = 1
            return 1

        def register(data):
            native["wnd"] = data._obj.proc
            return 1

        def callback(kind, func, module, ident):
            native[kind] = func
            return kind

        def cursor(data):
            data._obj.x, data._obj.y = edge, 1080
            return 1

        def redrawn_cursor(data):
            info = data._obj
            info.flags, info.shape = 1, 32512
            info.point.x, info.point.y = edge, 1080
            return 1

        def read_raw(handle, command, buf, size, header_size):
            payload = bytes(header_size) + struct.pack("<12xiiI", outward*5, 2, 0)
            size._obj.value = len(payload)
            if buf is None:
                return 0
            C.memmove(buf, payload, len(payload))
            return len(payload)

        api.GetMonitorInfoW.side_effect = geometry
        api.RegisterClassW.side_effect = register
        api.SetWindowsHookExW.side_effect = callback
        api.GetRawInputData.side_effect = read_raw
        api.GetCursorPos.side_effect = cursor
        api.GetCursorInfo.side_effect = redrawn_cursor

        def thread(*, target, args, daemon):
            state["queue"], state["session"] = args[2:4]
            state["session"].update(connected=True, session=object())
            worker = Mock()
            if reason.startswith("drop-"):
                def alive():
                    if "entered" in state:return False
                    if "running" not in state:
                        state["running"]=True
                        return True
                    session=state["session"]
                    state["entered"]=session["focus"]
                    state["held"]=state["queue"].drain()
                    if reason=="drop-f12":
                        for flags in (0,128):
                            msg=C.create_string_buffer(struct.pack("<IIIIQ",123,0,flags,155,0))
                            self.assertEqual(native[13](0,0x101 if flags else 0x100,C.addressof(msg)),1)
                    elif reason=="drop-return":
                        session.update(back=True,back_y=1500)
                        native["wnd"](1,0x0113,0,0)
                        self.assertEqual(session["focus"],"windows")
                    return False
                worker.is_alive.side_effect=alive
            else:
                worker.is_alive.side_effect = [True, False]
            return worker

        def move(t, x, injected=0):
            api.GetMessageTime.return_value = api.GetTickCount64.return_value = t
            msg = C.create_string_buffer(struct.pack("<iiIII4xQ", x, 1080, 0, injected, t, 0))
            return native[14](0, 0x0200, C.addressof(msg))

        def pump(*_):
            wnd = native["wnd"]
            for t in (40, 48, 56):
                move(t, edge, 1)
                wnd(1, 0x00FF, 0, 1)
            self.assertEqual(state["queue"].drain(), [])
            api.SetWindowPos.assert_not_called()
            for t in (100, 108, 116):
                self.assertEqual(move(t, edge + outward*12), 0)
                wnd(1, 0x00FF, 0, 1)
            self.assertEqual(state["session"]["focus"], "mac")
            api.SetWindowPos.assert_called_once_with(1, -1, edge, 1080, 1, 1, 0x250)
            api.SetCursor.assert_called_once_with(None)
            self.assertEqual(wnd(1, 0x0020, 1, 1), 1)
            api.SetCursor.assert_called_with(None)
            before = api.SetCursor.call_count
            wnd(1, 0x0113, 0, 0)
            self.assertEqual(api.SetCursor.call_count, before + 1)
            api.SetCursor.assert_called_with(None)
            self.assertEqual(move(124, edge + outward*4), 1)
            wnd(1, 0x00FF, 0, 1)
            self.assertEqual(state["queue"].drain(),
                             [["enter", relative_y(1080, 0, 2159)], ["move", outward*5, 2]])
            if reason == "exit":
                return 0
            if reason in ("lock", "display"):
                if reason == "lock":
                    wnd(1, 0x02B1, 7, 0)
                else:
                    wnd(1, 0x007E, 0, 0)
                self.assertEqual(state["queue"].drain(), [["leave"]])
            elif reason == "F12":
                for flags in (0, 128):
                    event = C.create_string_buffer(struct.pack("<IIIIQ", 123, 0, flags, 132, 0))
                    self.assertEqual(native[13](0, 0x0101 if flags else 0x0100, C.addressof(event)), 1)
                self.assertEqual(state["queue"].drain(), [["leave"]])
            else:
                if reason == "disconnect":
                    state["session"].update(connected=False)
                else:
                    state["session"].update(back=True, back_y=2500)
                wnd(1, 0x0113, 0, 0)
                self.assertEqual(state["queue"].drain(), [])
            self.assertEqual(state["session"]["focus"], "windows")
            wnd(1, 0x0113, 0, 0)
            self.assertEqual(api.GetCursorInfo.call_count, 1)
            api.SetCursorPos.assert_called_once_with(edge - 2*outward, 540 if reason=="return" else 1080)
            return 0

        def file_pump(*_):
            # Drive the same hooks, OLE-side port and WM_INPUT branches with
            # synthetic reports. No system hooks or input devices are used.
            wnd=native["wnd"]
            port=EventPort(lambda _:None,follow=True)
            session=state["session"]
            session.update(file_port=port,follow_drop=True,focus="windows")
            def button(t,down):
                api.GetMessageTime.return_value=api.GetTickCount64.return_value=t
                data=C.create_string_buffer(struct.pack("<iiIII4xQ",edge,1080,0,0,t,0))
                return native[14](0,0x0201 if down else 0x0202,C.addressof(data))
            def key(t,vk,flags=0):
                data=C.create_string_buffer(struct.pack("<IIIIQ",vk,0,flags,t,0))
                return native[13](0,0x0101 if flags else 0x0100,C.addressof(data))
            self.assertEqual(button(90,True),0)
            port.event(["down",73,5000,1])
            port.armed=port.current=73
            self.assertEqual(move(95,edge),1)
            wnd(1,0x00FF,0,1)
            # Test both callback orders and an F12 during Explorer validation.
            if reason=="drop-native-first":
                port.event(["up",73,["test"]])
            self.assertEqual(button(97,False),0)  # OLE must see the real up
            if reason=="drop-f12-ole":
                self.assertEqual(key(98,123),1)
                self.assertEqual(key(99,123,128),1)
                self.assertTrue(port.live(73))
                port.event(["up",73,["test"]])
                self.assertTrue(port.confirm_landing(73,"a"*32))
                return 0
            if reason!="drop-native-first":
                port.event(["up",73,["test"]])
            self.assertEqual(move(98,edge),1)
            wnd(1,0x00FF,0,1)
            self.assertEqual(session["focus"],"windows")
            self.assertEqual(state["queue"].drain(),[])
            self.assertEqual([port.poll()[0] for _ in range(3)],["down","motion","up"])
            if reason=="drop-f12-before":
                self.assertEqual(key(99,123),1)
                self.assertEqual(key(100,123,128),1)
            elif reason=="drop-esc":
                key(99,27);key(100,27,128)
                self.assertFalse(port.live(73))
            elif reason=="drop-click":
                self.assertEqual(button(99,True),0)
                self.assertEqual(button(100,False),0)
            elif reason=="drop-lock":wnd(1,0x02B1,7,0)
            elif reason=="drop-disconnect":session["connected"]=False
            elif reason=="drop-replace":session["file_port"]=EventPort(lambda _:None,follow=True)
            elif reason=="drop-expire":api.GetTickCount64.return_value=97+windows.DropContinuation.LIMIT_MS
            elif reason=="drop-slow":api.GetTickCount64.return_value=97+115
            elif reason=="drop-key":key(99,65);key(100,65,128)
            if reason!="drop-esc":port.landed=(73,"a"*32)
            if reason=="drop-tiny":port.stopped(73)
            return 0

        if reason.startswith("drop-"):
            api.PeekMessageW.side_effect=file_pump
        else:
            api.PeekMessageW.side_effect=pump
        args = SimpleNamespace(side=side, bind="192.168.50.10", peer="192.168.50.20",
                               check_native=False, peer_cert=None, cert=None, key=None)
        with patch.object(windows.C, "WinDLL", return_value=api, create=True), \
             patch.object(windows, "tls_context", return_value=None), \
             patch.object(windows.threading, "Thread", side_effect=thread):
            notes=[]
            windows._run(args, status=notes.append)
        if reason.startswith("drop-"):
            if reason=="drop-expire":
                self.assertTrue(any("等待访达确认超时" in line for line in notes))
            if reason=="drop-slow":
                self.assertTrue(any("115 ms" in line for line in notes))
            if reason in ("drop-copy","drop-tiny","drop-f12","drop-return","drop-native-first","drop-slow"):
                self.assertEqual(state["entered"],"mac")
                height=relative_y(1080,0,2159)
                self.assertEqual(state["held"],[["drop-enter","a"*32,height],["move",outward*5,2]])
                self.assertEqual(state["session"]["focus"],"windows")
                api.SetWindowPos.assert_called_once()
                if reason=="drop-f12":
                    self.assertEqual(state["queue"].drain(),[["leave"]])
                    self.assertTrue(state["session"]["file_port"].live(73))
            else:
                self.assertEqual(state["entered"],"windows")
                self.assertEqual(state["held"],[])
                api.SetWindowPos.assert_not_called()
            return
        api.SetCursor.assert_called_with(32512)
        api.ShowWindow.assert_called_once_with(1, 0)
        self.assertEqual(api.UnhookWindowsHookEx.call_count, 2)
        self.assertEqual(api.PeekMessageW.call_count, 1)

    def test_both_sides_and_return_paths(self):
        for side in ("left", "right"):
            for reason in ("return", "F12", "disconnect", "lock", "display", "exit"):
                with self.subTest(side=side, reason=reason):
                    self.drive(side, reason)


class DropClockTests(unittest.TestCase):
    def setUp(self):
        self.p=EventPort(lambda _:None,follow=True)
        self.p.event(["down",7,5000,1])
        self.assertTrue(self.p.activate(7,source=True))
        self.p.armed=7
        self.d=windows.DropContinuation()

    def test_event_time_ahead_and_rollover_do_not_cancel_local_deadline(self):
        self.d.begin(self.p,99,1,now=0xfffffffb)
        self.assertTrue(self.d.motion(self.p,10,6,2,0xfffffffc))
        self.assertTrue(self.d.motion(self.p,5,1,0xffffffff,3)) # before the up
        self.assertTrue(self.d.motion(self.p,0,8,3,120)) # stale queued motion
        self.assertTrue(self.d.motion(self.p,0,12,500,121)) # not clock granularity
        self.p.event(["up",7,["sample"]])
        self.assertTrue(self.p.confirm_landing(7,"a"*32))
        self.assertEqual(self.d.take(self.p,125),("a"*32,99,1,[["move",10,6]]))
        self.assertIsNone(self.d.take(self.p,126))

    def test_delayed_message_is_not_used_as_a_clock(self):
        self.d.begin(self.p,99,42,now=190)
        self.assertIsNone(self.d.take(self.p,194))
        self.assertTrue(self.d.motion(self.p,0,7,191,194))
        self.p.event(["up",7,["sample"]])
        self.assertTrue(self.p.confirm_landing(7,"b"*32))
        self.assertEqual(self.d.take(self.p,200),("b"*32,99,42,[["move",0,7]]))

    def test_late_drop_cannot_take_over_or_reuse_previous_press(self):
        self.d.begin(self.p,99,12,now=12)
        self.assertFalse(self.d.pending(self.p,12+self.d.LIMIT_MS))
        self.assertIn("Windows 拖放超时",self.d.notice)
        self.p.event(["up",7,["sample"]])
        self.assertTrue(self.p.confirm_landing(7,"b"*32))
        self.assertIsNone(self.d.take(self.p,700))
        for observed in (None,(self.p,6),(EventPort(lambda _:None),7)):
            self.d.begin(self.p,99,701,now=701,observed=observed)
            self.assertIsNone(self.d.take(self.p,702))

    def test_second_press_does_not_claim_a_still_busy_explorer_drop(self):
        self.d.begin(self.p,99,12,now=12)
        self.d.cancel()
        self.d.begin(self.p,99,13,now=13)
        self.assertIsNone(self.d.port)
        self.p.event(["up",7,["sample"]])
        self.assertTrue(self.p.confirm_landing(7,"b"*32))
        self.d.begin(self.p,99,14,now=14,observed=(self.p,7))
        self.assertIsNone(self.d.take(self.p,15))
        self.p.stopped(7)
        self.p.event(["down",8,5000,1])
        self.assertTrue(self.p.activate(8,source=True))
        self.p.armed=8
        self.d.begin(self.p,99,24,now=24)
        self.p.event(["up",8,["sample"]])
        self.assertTrue(self.p.confirm_landing(8,"c"*32))
        self.assertEqual(self.d.take(self.p,25),("c"*32,99,24,[]))

    def test_hook_does_not_wait_for_native_reader(self):
        with self.p.lock:
            self.d.begin(self.p,99,12,now=12)
        self.assertIsNone(self.p.lift_hint)
        self.p.event(["up",7,["sample"]])
        self.assertTrue(self.p.confirm_landing(7,"a"*32))
        self.assertIsNotNone(self.d.take(self.p,13))


class SimulatedDropPump(unittest.TestCase):
    def test_up_ack_and_all_local_escape_paths(self):
        # Use the fixed Win64 input record sizes even on an LP64 Mac.
        # The platform-only test above continues to check actual Windows ctypes.
        class Point(C.Structure):
            _fields_=[("x",C.c_int32),("y",C.c_int32)]
        class Rect(C.Structure):
            _fields_=[(name,C.c_int32) for name in ("left","top","right","bottom")]
        with patch.multiple(W,DWORD=C.c_uint32,LONG=C.c_int32,ULONG=C.c_uint32,POINT=Point,RECT=Rect), \
             patch.object(C,"WINFUNCTYPE",getattr(C,"WINFUNCTYPE",C.CFUNCTYPE),create=True):
            for side in ("left","right"):
                for reason in ("drop-copy","drop-tiny","drop-f12","drop-return","drop-f12-before",
                               "drop-esc","drop-click","drop-lock","drop-disconnect","drop-replace",
                               "drop-expire","drop-key","drop-native-first","drop-slow","drop-f12-ole"):
                    with self.subTest(side=side,reason=reason):
                        WindowsPumpTests.drive(self,side,reason)


if __name__ == "__main__":
    unittest.main()
