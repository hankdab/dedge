"""Validate the actual files consumed by the native builders without imaging dependencies."""
import struct
import unittest
from pathlib import Path

ART = Path(__file__).resolve().parents[1] / "assets"
PNG = b"\x89PNG\r\n\x1a\n"


class AppIcons(unittest.TestCase):
    def test_mac_standard_and_retina_frames(self):
        data = (ART / "dedge.icns").read_bytes()
        self.assertEqual(data[:4], b"icns")
        self.assertEqual(struct.unpack_from(">I", data, 4)[0], len(data))
        chunks = {}
        pos = 8
        while pos < len(data):
            name, length = struct.unpack_from(">4sI", data, pos)
            self.assertGreater(length, 8)
            self.assertLessEqual(pos + length, len(data))
            chunks[name.decode("ascii")] = data[pos + 8:pos + length]
            pos += length
        self.assertEqual(pos, len(data))
        frames = {"ic04":16, "ic11":32, "ic05":32, "ic12":64, "ic07":128, "ic13":256,
                  "ic08":256, "ic14":512, "ic09":512, "ic10":1024}
        for name, pixels in frames.items():
            content = chunks[name]
            if content.startswith(PNG):
                self.assertEqual(struct.unpack_from(">II", content, 16), (pixels, pixels))
            else:
                self.assertIn(name, ("ic04", "ic05"))
                self.assertTrue(content.startswith(b"ARGB"))

    def test_windows_legacy_and_hidpi_frames(self):
        data = (ART / "dedge.ico").read_bytes()
        sizes = [16, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 96, 128, 256]
        self.assertEqual(struct.unpack_from("<3H", data), (0, 1, len(sizes)))
        end = 6 + len(sizes) * 16
        for index, size in enumerate(sizes):
            entry = struct.unpack_from("<4B2H2I", data, 6 + index * 16)
            width, height, _, _, planes, depth, length, start = entry
            self.assertEqual((width or 256, height or 256, planes, depth), (size, size, 1, 32))
            self.assertEqual(start, end)
            frame = data[start:start + length]
            if size < 128:
                self.assertEqual(struct.unpack_from("<3I2H", frame), (40, size, size * 2, 1, 32))
                self.assertEqual(length, 40 + 4 * size * (size + (size + 31) // 32))
                alpha = frame[43:40+size*size*4:4]
                self.assertLess(alpha[0], 10)
                self.assertGreater(alpha[(size//2)*size+size//2], 245)
            else:
                self.assertEqual(frame[:8], PNG)
                self.assertEqual(struct.unpack_from(">II", frame, 16), (size, size))
            end = start + length
        self.assertEqual(end, len(data))
        self.assertEqual(frame, (ART / "dedge.png").read_bytes())
