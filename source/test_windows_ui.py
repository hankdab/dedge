"""Windows-only UI checks with synthetic settings and no transport or real pairing."""
import ctypes
from pathlib import Path
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "win32", "Needs the Windows Tk runtime")
class WindowChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

    def fixture(self, scale):
        import tkinter as tk
        from windows_gui import UI, save_layout
        temp = tempfile.TemporaryDirectory(prefix="dedge-layout-")
        self.addCleanup(temp.cleanup)
        data = Path(temp.name)
        layout = data/"layout.json"
        save_layout(layout, {"bind": "192.168.50.10", "peer": "192.168.50.20",
                             "side": "left", "unknown": "keep"})
        root = tk.Tk()
        root.withdraw()
        def close():
            for callback in root.tk.call("after", "info"):
                root.after_cancel(callback)
            root.destroy()
        self.addCleanup(close)
        root.tk.call("tk", "scaling", scale*96/72)
        errors = []
        root.report_callback_exception = lambda kind, value, tb: errors.append(value)
        app = UI(root, layout, offline=True, pairing_path=data/"no-keys")
        root.attributes("-alpha", 0)
        root.deiconify()
        root.update()
        return app, errors

    def assert_window_art(self, handle, expected, kind):
        # A nonzero WM_GETICON result can still be Tk's default icon. Read only
        # the HICON's own color bitmap, never the desktop or the window surface.
        from ctypes import wintypes as W
        class IconInfo(ctypes.Structure):
            _fields_ = [("icon", W.BOOL), ("x", W.DWORD), ("y", W.DWORD),
                        ("mask", W.HBITMAP), ("color", W.HBITMAP)]
        class Bitmap(ctypes.Structure):
            _fields_ = [("kind", W.LONG), ("w", W.LONG), ("h", W.LONG), ("stride", W.LONG),
                        ("planes", W.WORD), ("bits", W.WORD), ("ptr", ctypes.c_void_p)]
        user = ctypes.WinDLL("user32")
        gdi = ctypes.WinDLL("gdi32")
        info = IconInfo()
        self.assertTrue(user.GetIconInfo(W.HICON(handle), ctypes.byref(info)))
        try:
            self.assertTrue(info.icon and info.color)
            bitmap = Bitmap()
            raw = W.HBITMAP(info.color)
            self.assertTrue(gdi.GetObjectW(raw, ctypes.sizeof(bitmap), ctypes.byref(bitmap)))
            self.assertEqual(bitmap.w, bitmap.h)
            self.assertIn(bitmap.w, expected)
            self.assertEqual((bitmap.bits, bitmap.stride), (32, bitmap.w * 4))
            data = ctypes.create_string_buffer(bitmap.stride * bitmap.h)
            self.assertEqual(gdi.GetBitmapBits(raw, len(data), data), len(data))
            # GetBitmapBits returns BGRA for this 32-bit DDB. Compare near-opaque
            # pixels to avoid driver-specific differences at translucent edges.
            rgba = expected[bitmap.w].convert("RGBA").tobytes()
            offsets = [i for i in range(0, len(rgba), 4) if rgba[i+3] >= 250]
            self.assertGreater(len(offsets), bitmap.w * bitmap.h // 2)
            bgra = data.raw
            # Some 32-bit icon handles are premultiplied. At alpha >= 250
            # this can change a channel by at most five levels.
            matches = sum(all(abs(bgra[i+c] - rgba[i+2-c]) <= 5 for c in range(3))
                          for i in offsets)
            self.assertGreater(matches / len(offsets), 0.98, (kind, bitmap.w, matches, len(offsets)))
            print(f"Window icon {kind}: {bitmap.w}px, {matches}/{len(offsets)} near-opaque pixels match")
        finally:
            for item in (info.mask, info.color):
                if item:
                    gdi.DeleteObject(W.HBITMAP(item))

    def test_icons_for_window_and_title_bar(self):
        import windows_art
        app, errors = self.fixture(1)
        self.assertEqual(app.view.theme.icon.width(), app.view.px(36))
        self.assertTrue({16, 20, 24, 32, 40, 48, 64, 128, 256} <= windows_art.icon_frames().keys())
        frame = ctypes.c_void_p(int(str(app.root.wm_frame()), 0))
        user = ctypes.WinDLL("user32")
        user.SendMessageW.restype = ctypes.c_void_p
        user.GetClassLongPtrW.restype = ctypes.c_void_p
        for kind, index in ((0, -34), (1, -14)):  # WM_GETICON, then class default.
            icon = user.SendMessageW(frame, 0x007F, kind, 0) or user.GetClassLongPtrW(frame, index)
            self.assertTrue(icon, f"Missing Windows icon {kind}")
            self.assert_window_art(icon, windows_art.icon_frames(), kind)
        self.assertFalse(errors)

    def check_size(self, scale):
        a, errors = self.fixture(scale)
        r, v = a.root, a.view
        for size in [(760, 560), (690, 454), (868, 615)]:
            r.geometry(f"{v.px(size[0])}x{v.px(size[1])}+0+0")
            for key in v.pages:
                v.links[key].invoke()
                r.update()
                page = v.pages[key]
                self.assertTrue(page.winfo_ismapped())
                self.assertEqual(sum(x.winfo_ismapped() for x in v.pages.values()), 1)
                self.assertTrue(a.start.winfo_ismapped() and not a.stop.winfo_ismapped())
                self.assertLessEqual(a.start.winfo_rooty()+a.start.winfo_height(), r.winfo_rooty()+r.winfo_height())
                self.assertTrue(v.title.winfo_ismapped() and v.state.winfo_ismapped())
                self.assertLess(v.title.winfo_rootx()+v.title.winfo_width(), v.state.winfo_rootx())
                self.assertGreaterEqual(page.winfo_width()+1, page.winfo_reqwidth(),
                    (scale, size, key, "width", page.winfo_width(), page.winfo_reqwidth()))
                if page.winfo_reqheight() > v.viewport.winfo_height()+1:
                    self.assertTrue(v.bar.winfo_ismapped())
                if size == (760,560):
                    print(scale, key, "body", page.winfo_width(), v.viewport.winfo_height(),
                          "requested",page.winfo_reqwidth(),page.winfo_reqheight(),
                          "scroll",v.bar.winfo_ismapped())
        self.assertFalse(errors, errors)

    def test_compact_rail_on_narrow_display(self):
        from unittest.mock import patch
        with patch("windows_view.work_area", return_value=(0, 0, 520, 392)):
            app, errors = self.fixture(1)
        view = app.view
        self.assertTrue(view.compact)
        for key, page in view.pages.items():
            view.links[key].invoke()
            app.root.update()
            self.assertEqual(view.page, key)
            self.assertGreaterEqual(page.winfo_width()+1, page.winfo_reqwidth(), key)
            self.assertLessEqual(app.start.winfo_rootx()+app.start.winfo_width(),
                                 app.root.winfo_rootx()+app.root.winfo_width())
        self.assertFalse(errors)

    def test_100(self): self.check_size(1)
    def test_125(self): self.check_size(1.25)
    def test_150(self): self.check_size(1.5)
    def test_200(self): self.check_size(2)

    def test_keyboard_and_recovery(self):
        from windows_gui import load_layout, Options
        a, errors = self.fixture(1.25)
        r, v = a.root, a.view
        a.show_guide()
        self.assertEqual(v.page, "guide")
        v.edit("network")
        self.assertEqual(v.page, "network")
        self.assertIn("guide_seen", load_layout(a.layout_path))
        a.bind.set("192.168.50.10")
        a.peer.set("192.168.50.10")
        a.enable()
        self.assertFalse(a.active)
        self.assertEqual(a.phase, "error")
        self.assertEqual(v.page, "network")
        a.peer.set("192.168.50.20")
        a.save_addresses()
        self.assertEqual(a.phase, "idle")
        v.go("sharing")
        r.update()
        a.sound.event_generate("<MouseWheel>", delta=-120)
        r.update()
        self.assertEqual(a.options.sound, "off")
        self.assertEqual(a.sound.current(), 0)
        a.clip_box.invoke()
        a.file_box.invoke()
        self.assertEqual(a.options, Options("windows", "dual", True, "off", True))
        a.mode.current(2)
        a.change_sharing()
        self.assertTrue(a.file_box.instate(["disabled"]) and not a.options.files)
        self.assertIn("不能越界", v.file_detail.cget("text"))
        a.enable()
        self.assertEqual(v.page, "devices")
        self.assertEqual(a.phase, "error")
        a.mode.current(1)
        a.change_sharing()
        a.show_guide()
        self.assertIn("输入监控", v.steps[2].cget("text"))
        self.assertEqual(load_layout(a.layout_path)["unknown"], "keep")
        self.assertIsNone(a.active)
        self.assertFalse(errors, errors)


if __name__ == "__main__":
    unittest.main()
