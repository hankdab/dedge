import unittest
from clipboard_model import Bitmap, ClipboardPair


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        self.pair = ClipboardPair()
        self.pair.connect(True)

    def arm(self):
        for side in ("windows", "mac"):
            self.pair.toggle(side, True)

    def test_independent_consent(self):
        self.assertFalse(any(self.pair.enabled.values()))
        self.pair.toggle("mac", True)
        self.assertIsNone(self.pair.copy("mac", "sample"))
        self.assertIsNone(self.pair.copy("windows", "sample"))

    def test_both_directions_no_echo_or_duplicate(self):
        self.arm()
        for src, dst in (("mac", "windows"), ("windows", "mac")):
            text = "测试 🧭\nsecond line"
            change = self.pair.copy(src, text)
            self.assertNotIn(text, repr(change))
            self.assertIsNone(self.pair.deliver(src, change))
            self.assertEqual(self.pair.deliver(dst, change), text)
            self.assertIsNone(self.pair.copy(dst, text, remote_write=True))
            self.assertIsNone(self.pair.deliver(dst, change))

    def test_no_backfill_on_reconnection_or_reenable(self):
        self.arm()
        for switch in (self.pair.connect, lambda on: self.pair.toggle("mac", on),
                       lambda on: self.pair.toggle("windows", on)):
            change = self.pair.copy("mac", "before")
            switch(False)
            self.assertIsNone(self.pair.copy("mac", "during"))
            switch(True)
            self.assertIsNone(self.pair.deliver("windows", change))

    def test_newer_local_copy_wins(self):
        self.arm()
        old = self.pair.copy("windows", "old")
        new = self.pair.copy("mac", "new")
        self.assertIsNone(self.pair.deliver("mac", old))
        self.assertEqual(self.pair.deliver("windows", new), "new")

    def test_images_share_consent_order_and_echo_protection_with_text(self):
        pixels=Bitmap(1,1,bytes([2,3,4,255]))
        self.assertIsNone(self.pair.copy("windows",pixels))
        self.arm()
        frame=self.pair.copy("windows",pixels)
        self.assertEqual(self.pair.deliver("mac",frame),pixels)
        self.assertIsNone(self.pair.copy("mac",pixels,remote_write=True))
        frame=self.pair.copy("mac",pixels)
        self.pair.copy("windows","newer")
        self.assertIsNone(self.pair.deliver("windows",frame))
        frame=self.pair.copy("windows",pixels)
        self.pair.toggle("mac",False)
        self.assertIsNone(self.pair.deliver("mac",frame))

    def test_plain_text_limits(self):
        self.arm()
        for value in (b"image", ["file"], "", "a\0b", "字"*22000, "\ud800"):
            self.assertIsNone(self.pair.copy("mac", value))
        self.assertIsNone(self.pair.copy("mac", "private", sensitive=True))
        self.assertIsNotNone(self.pair.copy("mac", "a"*65536))


if __name__ == "__main__":
    unittest.main()
