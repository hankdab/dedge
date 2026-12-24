"""Clipboard bitmap conversion. Never reads a path, clipboard or display."""
from dataclasses import dataclass, field
import struct

MAX_SIDE = 8192
MAX_PIXELS = 16_777_216
MASKS = (0xff0000, 0xff00, 0xff)
HEADER = struct.Struct("<IiiHHIIiiII")


def pixel_bytes(width, height):
    if (type(width) is not int or type(height) is not int or
            not 0 < width <= MAX_SIDE or not 0 < height <= MAX_SIDE or
            width * height > MAX_PIXELS):
        raise ValueError("Unsupported image dimensions")
    return width * height * 4


@dataclass(frozen=True)
class Bitmap:
    """Top-down 8-bit straight-alpha RGBA. No filename, profile or EXIF attached."""
    width: int
    height: int
    rgba: bytes = field(repr=False)

    def __post_init__(self):
        if type(self.rgba) is not bytes or len(self.rgba) != pixel_bytes(self.width, self.height):
            raise ValueError("Incomplete image")


def dib_layout(data):
    """Packed Windows CF_DIB or CF_DIBV5, uncompressed screenshots only."""
    if type(data) is not bytes or len(data) < HEADER.size:
        raise ValueError("Incomplete DIB header")
    size, w, h, planes, bits, kind, length, _, _, colors, _ = HEADER.unpack_from(data)
    count = pixel_bytes(w, abs(h))
    if (size not in (40, 108, 124) or size > len(data) or planes != 1 or colors or
            bits not in (24, 32) or kind not in (0, 3)):
        raise ValueError("Unsupported DIB layout")
    if size == 124 and any(data[112:124]):
        raise ValueError("Embedded or linked profile not supported")
    alpha = False
    start = size
    if kind == 3:
        if bits != 32 or len(data) < 52 or struct.unpack_from("<III",data,40) != MASKS:
            raise ValueError("Unsupported DIB bitfields")
        if size == 40:
            start += 12
        else:
            mask = struct.unpack_from("<I",data,52)[0]
            if mask not in (0, 0xff000000):
                raise ValueError("Unsupported alpha mask")
            alpha = bool(mask)
    stride = ((w * bits + 31) // 32) * 4
    expected = stride * abs(h)
    if length not in (0, expected) or len(data) < start + expected:
        raise ValueError("Incomplete DIB pixels")
    return count,w,h,start,stride,bits,alpha


def from_dib(data):
    count,w,h,start,stride,bits,alpha=dib_layout(data)
    out = bytearray(count)
    step = bits // 8
    for y in range(abs(h)):
        offset = start + (y if h < 0 else h - 1 - y) * stride
        row = data[offset:offset + w * step]
        i = y * w * 4
        end = i + w * 4
        out[i:end:4] = row[2::step]
        out[i+1:end:4] = row[1::step]
        out[i+2:end:4] = row[0::step]
        out[i+3:end:4] = row[3::step] if alpha else b"\xff" * w
    return Bitmap(w, abs(h), bytes(out))


def to_dibv5(bitmap):
    """Native Windows clipboard payload with explicit alpha and sRGB masks."""
    data = bytearray(124 + len(bitmap.rgba))
    HEADER.pack_into(data, 0, 124, bitmap.width, -bitmap.height, 1, 32, 3,
                     len(bitmap.rgba), 0, 0, 0, 0)
    struct.pack_into("<IIIII", data, 40, *MASKS, 0xff000000, 0x73524742)
    struct.pack_into("<I", data, 108, 4)  # LCS_GM_IMAGES
    for target, source in enumerate((2, 1, 0, 3)):
        data[124+target::4] = bitmap.rgba[source::4]
    return bytes(data)


def windows_image(formats):
    """Use exact clipboard formats, never a file selection with a thumbnail."""
    if 15 in formats or "FileGroupDescriptorW" in formats or "FileContents" in formats:
        return None
    for fmt in (17, 8):
        if fmt in formats:
            try:
                return from_dib(formats[fmt])
            except ValueError:
                continue
    return None
