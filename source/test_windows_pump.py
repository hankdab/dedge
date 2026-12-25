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

        api.PeekMessageW.side_effect = pump
        args = SimpleNamespace(side=side, bind="192.168.50.10", peer="192.168.50.20",
                               check_native=False, peer_cert=None, cert=None, key=None)
        with patch.object(windows.C, "WinDLL", return_value=api), \
             patch.object(windows, "tls_context", return_value=None), \
             patch.object(windows.threading, "Thread", side_effect=thread):
            windows._run(args, status=lambda _: None)
        api.SetCursor.assert_called_with(32512)
        api.ShowWindow.assert_called_once_with(1, 0)
        self.assertEqual(api.UnhookWindowsHookEx.call_count, 2)
        self.assertEqual(api.PeekMessageW.call_count, 1)

    def test_both_sides_and_return_paths(self):
        for side in ("left", "right"):
            for reason in ("return", "F12", "disconnect", "lock", "display", "exit"):
                with self.subTest(side=side, reason=reason):
                    self.drive(side, reason)


if __name__ == "__main__":
    unittest.main()
