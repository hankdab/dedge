"""Hide only the handing-off Windows pointer, without a global cursor change."""

import ctypes as C
import time
from ctypes import wintypes as W

# The raw input window normally stays hidden. While the Mac owns the mouse it
# can temporarily own the cursor over the parked desktop pixel. An alpha of
# zero makes a layered window click-through, defeating WM_SETCURSOR.
EX_STYLE = 0x08000000 | 0x00000080 | 0x00080000  # NOACTIVATE, TOOLWINDOW, LAYERED
POPUP = 0x80000000
TOPMOST = -1
SHOW_NO_ACTIVATE = 0x0040 | 0x0010 | 0x0200  # SHOWWINDOW, NOACTIVATE, NOOWNERZORDER
WM_SETCURSOR = 0x0020


class CursorInfo(C.Structure):
    _fields_ = [("size", W.DWORD), ("flags", W.DWORD),
                ("shape", W.HANDLE), ("point", W.POINT)]


class HandoffCursor:
    """One non-activating client pixel on the input thread, never a cursor scheme."""

    def __init__(self, user32, clock=time.monotonic):
        def bind(name, result, *args):
            api = getattr(user32, name)
            api.restype, api.argtypes = result, args
            return api

        self._layer = bind("SetLayeredWindowAttributes", W.BOOL, W.HWND, W.DWORD, W.BYTE, W.DWORD)
        self._position = bind("SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int,
                              C.c_int, C.c_int, W.UINT)
        self._show = bind("ShowWindow", W.BOOL, W.HWND, C.c_int)
        self._owner = bind("WindowFromPoint", W.HWND, W.POINT)
        self._get = bind("GetCursorPos", W.BOOL, C.POINTER(W.POINT))
        self._info = bind("GetCursorInfo", W.BOOL, C.POINTER(CursorInfo))
        self._set = bind("SetCursor", W.HANDLE, W.HANDLE)
        self._arrow = bind("LoadCursorW", W.HANDLE, W.HINSTANCE, C.c_void_p)(None, 32512)
        self._clock = clock
        self._zone = None
        self._retry_at = 0
        self._misses = 0
        self.hwnd = None
        self.active = False

    def attach(self, hwnd):
        if self._arrow and self._layer(hwnd, 0, 1, 2):  # LWA_ALPHA
            self.hwnd = hwnd

    def set_cursor(self, hwnd):
        if not self.active or hwnd != self.hwnd:
            return False
        self._set(None)
        return True

    def _owns_pointer(self):
        p = W.POINT()
        return self._get(C.byref(p)) and self._owner(p) == self.hwnd

    def park(self, x, y, inset_x=None):
        if self._zone is not None or not self.hwnd:
            return self.active
        # A final queued motion can change y (or slip a pixel inward)
        # between GetCursorPos and showing the window. Follow only the
        # narrow handoff strip, never a pointer moving across the desktop.
        inside = x if inset_x is None else inset_x
        self._zone = min(x, inside), max(x, inside)
        return self._place(x, y)

    def _place(self, x, y):
        was_active = self.active
        self.active = True
        if not self._position(self.hwnd, TOPMOST, x, y, 1, 1, SHOW_NO_ACTIVATE):
            self.active = was_active
            self._withdraw()
        elif self._owns_pointer():
            self._misses = self._retry_at = 0
            return self.set_cursor(self.hwnd)
        else:
            self._withdraw()
        # An occluding window may briefly win hit testing. Leave its
        # cursor alone. Limit retries when placement stays unavailable.
        self._misses += 1
        if self._misses >= 3:
            self._retry_at = self._clock() + 0.25
        return False

    def refresh(self):
        """Repair delayed placement and cursor redraws only during a handoff."""
        if self._zone is None or (self._retry_at and self._clock() < self._retry_at):
            return
        info = CursorInfo()
        info.size = C.sizeof(info)
        if not self._info(C.byref(info)):
            return
        point = info.point
        if not self._zone[0] <= point.x <= self._zone[1]:
            self._withdraw()
        elif not self.active or self._owner(point) != self.hwnd:
            self._place(point.x, point.y)
        elif info.flags & 1 and info.shape:  # CURSOR_SHOWING
            self.set_cursor(self.hwnd)

    def restore(self):
        # Cancel deferred placement even if we never owned the pixel.
        self._zone = None
        self._retry_at = self._misses = 0
        self._withdraw()

    def _withdraw(self):
        if not self.active:
            return
        self.active = False
        try:
            if self._owns_pointer():
                self._set(self._arrow)
        finally:
            self._show(self.hwnd, 0)  # SW_HIDE; normal hit testing resumes
