"""Deterministic cursor handoff stress test. No Win32 calls or device access."""
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))
from windows_cursor import HandoffCursor


class Function:
    """Accept ctypes prototypes while forwarding calls to an in-memory model."""

    def __init__(self, invoke):
        self.invoke = invoke

    def __call__(self, *args):
        return self.invoke(*args)


class Desktop:
    def __init__(self):
        self.now = 0.0
        self.visible = True
        self.pointer = (0, 500)
        self.pixel = None
        self.busy = 0
        self.SetLayeredWindowAttributes = Function(lambda *_: 1)
        self.SetWindowPos = Function(self.place)
        self.ShowWindow = Function(self.hide)
        self.WindowFromPoint = Function(self.owner)
        self.GetCursorPos = Function(self.get)
        self.GetCursorInfo = Function(self.info)
        self.SetCursor = Function(self.set_cursor)
        self.LoadCursorW = Function(lambda *_: 15)

    def place(self, handle, z, x, y, width, height, flags):
        assert width == height == 1 and flags & 0x10
        if self.busy > 0:
            self.busy -= 1
            return 0
        self.pixel = (x, y)
        return 1

    def hide(self, handle, command):
        assert command == 0
        self.pixel = None
        self.visible = True

    def owner(self, point):
        return 42 if self.pixel == (point.x, point.y) else 55

    def get(self, data):
        data._obj.x, data._obj.y = self.pointer
        return 1

    def info(self, data):
        item = data._obj
        item.point.x, item.point.y = self.pointer
        item.shape = 15 if self.visible else None
        item.flags = int(self.visible)
        return 1

    def set_cursor(self, shape):
        assert self.pixel == self.pointer
        self.visible = bool(shape)


def main():
    if not __debug__:
        raise SystemExit("Run without optimization so all assertions are active.")
    desktop = Desktop()
    cover = HandoffCursor(desktop, clock=lambda: desktop.now)
    cover.attach(42)
    rng = random.Random(407)
    cancelled = 0
    for trial in range(10000):
        x, inward = rng.choice(((0, 1), (3839, -1)))
        y = rng.randrange(40, 2120)
        desktop.pointer = x + inward * rng.randrange(3), y + rng.randrange(-12, 13)
        desktop.busy = rng.randrange(5)
        cover.park(x, y, x + 2 * inward)
        if rng.randrange(4) == 0:
            cancelled += 1
        else:
            for tick in range(70):
                if tick in (7, 31, 53):
                    desktop.visible = True
                desktop.now += 0.016
                cover.refresh()
            assert not desktop.visible, trial
        cover.restore()
        desktop.now += 0.30
        cover.refresh()
        assert desktop.visible and desktop.pixel is None, trial
    print(f"10,000 synthetic handoffs passed, including {cancelled} early returns.")


if __name__ == "__main__":
    main()
