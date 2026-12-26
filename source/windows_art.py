"""Original vector-like artwork for the Windows controls, drawn at the current DPI."""
from functools import lru_cache
from pathlib import Path
import sys
from PIL import Image, ImageDraw


class Paint:
    """Supersample just the small bitmaps. Text and input remain real Tk controls."""

    def __init__(self, width, height, scale):
        self.size = (round(width * scale), round(height * scale))
        self.unit = 4 * scale
        self.canvas = Image.new("RGBA", tuple(x * 4 for x in self.size))
        self.pen = ImageDraw.Draw(self.canvas)

    def coords(self, xy):
        return tuple(round(p * self.unit) for p in xy)

    def box(self, xy, radius, color, stroke=None, weight=1):
        self.pen.rounded_rectangle(self.coords(xy), round(radius * self.unit),
                                   color, stroke, max(1, round(weight * self.unit)))

    def line(self, xy, color, weight=1.6):
        self.pen.line(self.coords(xy), color, round(weight * self.unit), joint="curve")

    def polygon(self, xy, color):
        self.pen.polygon(self.coords(xy), color)

    def dot(self, x, y, r, color):
        self.pen.ellipse(self.coords((x-r, y-r, x+r, y+r)), color)

    def image(self):
        return self.canvas.resize(self.size, Image.Resampling.LANCZOS)


def icon_path():
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return root / "assets" / "dedge.ico"


@lru_cache(maxsize=1)
def icon_frames():
    with Image.open(icon_path()) as ico:
        return {w: ico.ico.getimage((w, h)).convert("RGBA").copy()
                for w, h in ico.ico.sizes() if w == h}


def logo(size=64):
    frames = icon_frames()
    best = next((s for s in sorted(frames) if s >= size), max(frames))
    if best == size:
        return frames[best].copy()
    return frames[best].resize((size, size), Image.Resampling.LANCZOS)


def write_icon(path):
    with path.open("xb") as output:
        output.write(icon_path().read_bytes())


def glyph(name, color, scale):
    p = Paint(22, 22, scale)
    if name == "devices":
        p.box((2, 4, 16, 15), 2, None, color, 1.7)
        p.line((7, 15, 7, 18, 4, 18, 11, 18), color)
        p.box((12, 9, 20, 18.5), 1.2, "#E3ECFF" if color == "#244CCC" else "#F4F7FC", color, 1.7)
    elif name == "network":
        p.line((3, 7.5, 5, 6, 8, 4.9, 11, 4.5, 14, 4.9, 17, 6, 19, 7.5), color, 1.9)
        p.line((5.6, 10.6, 8.5, 9, 11, 8.6, 13.5, 9, 16.4, 10.6), color, 1.9)
        p.line((8, 13.7, 9.6, 12.9, 11, 12.7, 12.4, 12.9, 14, 13.7), color, 1.9)
        p.dot(11, 17, 1.3, color)
    elif name == "sharing":
        p.line((6.5, 10, 15, 5), color)
        p.line((6.5, 12, 15, 17), color)
        for x, y in ((4.5, 11), (17, 5), (17, 17)):
            p.box((x-2.5, y-2.5, x+2.5, y+2.5), 2.5, None, color, 1.55)
    elif name == "guide":
        p.box((4, 3, 18, 19), 2.4, None, color, 1.7)
        p.line((4, 15, 18, 15), color)
        p.line((7.5, 7.5, 14.5, 7.5), color)
        p.line((7.5, 11, 12, 11), color)
    return p.image()


def track(on, disabled, scale):
    p = Paint(40, 22, scale)
    color = "#BCC5D4" if disabled else "#2958DB" if on else "#707D91"
    p.box((0.5, .5, 39.5, 21.5), 10.5, color)
    p.dot(29 if on else 11, 11, 7.4, "#FFFFFF")
    return p.image()


def field(fill, edge, scale, radius=7, thick=1):
    p = Paint(24, 24, scale)
    p.box((.5, .5, 23.5, 23.5), radius, fill, edge, thick)
    return p.image()


def device(name, scale):
    """The two halves of one landscape identify Mac and Windows at a glance."""
    p = Paint(142, 88, scale)
    mac, single = name == "Mac", name == "Shared"
    left, top, right, bottom = (15, 7, 127, 76) if mac else (8, 4, 134, 70)
    p.box((left, top, right, bottom), 5.4, "#293A58")
    x, y, w, h = left + 3.5, top + 3.5, right - 3.5, bottom - 4
    base = "#D9DDFC" if mac else "#C3E9FF"
    p.box((x, y, w, h), 2, base)
    mid = (x+w)/2
    if single:
        p.polygon((mid, y, w, y, w, h, mid, h), "#D9DDFC")
    p.dot(x+28 if mac else w-28, y+16, 7, "#FEFAF1")
    p.polygon((x, h-20, x+24, h-30, mid+3, h-14, w-17, h-34, w, h-26, w, h, x, h),
              "#9495F1" if mac else "#70C4F2")
    p.polygon((x, h-12, mid-10, h-27, w, h-8, w, h, x, h), "#7066E1" if mac else "#358BE6")
    p.polygon((x, h-5, mid+5, h-14, w, h-21, w, h, x, h), "#504BC6" if mac else "#2A5CC9")
    if single:
        p.line((mid, y, mid, h), "#FFFFFF", 2)
    if mac:
        p.box((64, top+1, 78, y+2.1), 1.6, "#293A58")
        p.polygon((5, 76, 137, 76, 132, 81, 10, 81), "#7185A4")
        p.box((3, 75, 139, 78), 1.2, "#B1C2DB")
        p.box((60, 75, 82, 77.2), .9, "#7289AB")
    else:
        p.polygon((65, 70, 77, 70, 80, 81, 62, 81), "#859AB9")
        p.box((48, 80, 94, 83), 1.5, "#586F92")
    return p.image()
