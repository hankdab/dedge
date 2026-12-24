"""Synthetic frames only. Tests bind 127.0.0.1 with fresh temporary certificates."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import math
import os
import socket
import struct
import subprocess
import unittest
import zlib

import test_tls
from bridge import tls_context
from clipboard_image import Bitmap, HEADER as DIB, from_dib, to_dibv5, windows_image
from share_channel import (AUDIO_FRAMES, AUDIO_BYTES, Channel, HEADER, IMAGE, MAGIC, Playout,
                           SILENCE, decode, encode)


def screenshot():
    # Windows bottom-up BGR. Row padding is deliberately non-zero.
    return (DIB.pack(40, 3, 2, 1, 24, 0, 24, 0, 0, 0, 0) +
            bytes.fromhex("ffffff 000000 00ffff aabbcc 0000ff 00ff00 ff0000 aabbcc"))


def tone(block):
    # Distinct L/R synthetic samples, never played to an output device.
    return b"".join(struct.pack("<hh", *(round(8000 * math.sin(2*math.pi*f*i/48000))
                       for f in (440, 660))) for i in range(AUDIO_FRAMES*block, AUDIO_FRAMES*(block+1)))


class FormatTests(unittest.TestCase):
    def test_windows_orientation_padding_and_rgb(self):
        bitmap = from_dib(screenshot())
        self.assertEqual(bitmap.rgba, bytes.fromhex(
            "ff0000ff 00ff00ff 0000ffff ffffffff 000000ff ffff00ff"))
        self.assertEqual(windows_image({8:screenshot()}), bitmap)
        self.assertEqual(windows_image({17:to_dibv5(bitmap)}), bitmap)
        self.assertIsNone(windows_image({15:b"file list",8:screenshot()}))
        self.assertIsNone(windows_image({"FileContents":b"",17:to_dibv5(bitmap)}))
        self.assertEqual(windows_image({17:b"bad",8:screenshot()}), bitmap)

    def test_alpha_and_reserved_byte(self):
        rgb = DIB.pack(40, 1, -1, 1, 32, 0, 0, 0, 0, 0, 0) + bytes.fromhex("03020100")
        self.assertEqual(from_dib(rgb).rgba, bytes.fromhex("010203ff"))
        bitmap = Bitmap(1, 1, bytes.fromhex("12345680"))
        self.assertEqual(from_dib(to_dibv5(bitmap)), bitmap)
        self.assertNotIn("123456", repr(bitmap))

    def test_reject_incomplete_or_unsupported_layouts(self):
        for data in [screenshot()[:-1], b"no", DIB.pack(40,8192,8192,1,32,0,0,0,0,0,0),
                     DIB.pack(40,2,2,1,32,5,4,0,0,0,0)+bytes(16)]:
            with self.assertRaises(ValueError):
                from_dib(data)
        with self.assertRaises(ValueError):
            Bitmap(1,1,b"abc")

    def test_malformed_image_budget_and_stale_sequence(self):
        for w,h,payload in [(1,1,zlib.compress(bytes(300000))),
                            (8192,8192,b""),(1,1,b"bad"),
                            (1,1,zlib.compress(bytes(4))+b"x"),
                            (1,1,zlib.compress(bytes(4))[:-1])]:
            frame = HEADER.pack(MAGIC,IMAGE,1,w,h,len(payload)) + payload
            with self.assertRaises(ValueError):
                decode(io.BytesIO(frame).read,1)
        header, body = encode("clip", 3)
        with self.assertRaises(ValueError):
            decode(io.BytesIO(header+body).read,4)
        with self.assertRaises(ValueError):
            decode(io.BytesIO(header+body).read,3,audio=True)
        with self.assertRaises(ValueError):
            encode(b"file data",1)

    def test_4k_screenshot(self):
        w,h=3840,2160
        value=Bitmap(w,h,bytes.fromhex("283644ff 9c73eeff")*(w*h//2))
        self.assertEqual(from_dib(to_dibv5(value)),value)
        header,data=encode(value,1)
        self.assertEqual(decode(io.BytesIO(header+data).read,1),value)

    def test_lossless_photo_noise_and_compressible_screen(self):
        pixels=bytearray(os.urandom(512*384*4))
        for kind in ("noise","photo","screen"):
            if kind=="photo":
                pixels[3::4]=bytes([255])*(512*384)
            if kind=="screen":
                pixels=bytearray(bytes([0,122,255,255])*(512*384))
            image=Bitmap(512,384,bytes(pixels))
            header,body=encode(image,7)
            self.assertEqual(decode(io.BytesIO(header+body).read,7),image)
            self.assertEqual(zlib.decompress(body),image.rgba)
            if kind=="screen":
                self.assertLess(len(body),len(pixels)//10)

    def test_audio_underrun_late_and_disabled(self):
        q = Playout()
        q.push(tone(0))
        self.assertEqual(q.pull(), SILENCE)
        q.push(tone(1))
        q.push(tone(2))
        self.assertEqual([q.pull() for _ in range(3)], [tone(i) for i in range(3)])
        self.assertEqual(q.pull(), SILENCE)
        self.assertEqual(q.underruns, 1)
        for i in range(16):
            q.push(tone(i))
        self.assertEqual(q.dropped, 6)
        self.assertEqual(q.pull(), tone(6))
        q.stop()
        q.push(tone(17))
        self.assertEqual(q.pull(), SILENCE)
        self.assertFalse(q.queue)
        with self.assertRaises(ValueError):
            encode(bytes(AUDIO_BYTES-1),1,audio=True)


@unittest.skipUnless(test_tls.OPENSSL, "Local OpenSSL required")
class PairFixture(test_tls.LoopbackFixture):
    def run_pair(self, mode_a, mode_b, a, b, *, enabled=True):
        sc=tls_context(True,self.c[0],*self.s)
        cc=tls_context(False,self.s[0],*self.c)
        with socket.socket() as listener, ThreadPoolExecutor(max_workers=1) as pool:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(5)
            def server():
                raw,_=listener.accept()
                with raw:
                    raw.settimeout(5)
                    with sc.wrap_socket(raw,server_side=True) as tls:
                        with closing(Channel(tls,self.c[0],mode_a,enabled=enabled)) as channel:
                            return a(channel)
            future=pool.submit(server)
            try:
                with socket.create_connection(listener.getsockname(),timeout=5) as raw:
                    with cc.wrap_socket(raw,server_hostname="127.0.0.1") as tls:
                        with closing(Channel(tls,self.s[0],mode_b,enabled=True)) as channel:
                            result=b(channel)
            finally:
                other=future.result(timeout=6)
            return other,result


class StreamTests(PairFixture):
    def test_screenshot_and_newer_text_both_ways(self):
        bitmap=from_dib(screenshot())
        def windows(ch):
            ch.send(bitmap)
            self.assertEqual(from_dib(to_dibv5(ch.receive())),bitmap)
            ch.send("新复制的文字 🧭")
            self.assertEqual(ch.receive(),"收到")
        def mac(ch):
            value=ch.receive()
            self.assertEqual(value,bitmap)
            ch.send(value)
            self.assertEqual(ch.receive(),"新复制的文字 🧭")
            ch.send("收到")
        self.run_pair("clipboard","clipboard",windows,mac)

    def test_audio_both_directions_separate_sessions(self):
        samples=[tone(i) for i in range(20)]
        def source(ch):
            with self.assertRaises(ValueError):
                ch.receive()
            for block in samples:
                ch.send(block)
        def sink(ch):
            with self.assertRaises(ValueError):
                ch.send(samples[0])
            q=Playout()
            received=[]
            for i in range(len(samples)):
                q.push(ch.receive())
                if i>=2:
                    received.append(q.pull())
            received.extend([q.pull(),q.pull()])
            self.assertEqual(samples,received)
            q.stop()
        self.run_pair("audio-source","audio-sink",source,sink)
        self.run_pair("audio-sink","audio-source",sink,source)

    def test_different_modes_and_opt_out_refused(self):
        for a,b,enabled in [("audio-source","audio-source",True),
                            ("clipboard","audio-sink",True),
                            ("clipboard","clipboard",False)]:
            with self.subTest(a=a,b=b,enabled=enabled), self.assertRaises(ValueError):
                self.run_pair(a,b,self.fail,self.fail,enabled=enabled)

    def test_mid_image_disconnect_no_delivery(self):
        def sender(ch):
            header,body=encode(from_dib(screenshot()),1)
            ch.stream.sendall(header+body[:3])
        def receiver(ch):
            with self.assertRaises((EOFError,OSError)):
                ch.receive()
            self.assertFalse(ch.active)
        self.run_pair("clipboard","clipboard",sender,receiver)

    @unittest.skipUnless(os.getenv("DEDGE_MAC_PROBE"), "Build the Mac private pasteboard probe")
    def test_dib_to_private_mac_pasteboard_and_back(self):
        expected=from_dib(screenshot())
        def windows(ch):
            ch.send(expected)
            self.assertEqual(from_dib(to_dibv5(ch.receive())),expected)
        def mac(ch):
            image=ch.receive()
            result=subprocess.run([os.environ["DEDGE_MAC_PROBE"],"image",
                                   str(image.width),str(image.height)],
                                  input=image.rgba,capture_output=True,timeout=8)
            self.assertEqual(result.returncode,0,result.stderr[:300])
            ch.send(Bitmap(image.width,image.height,result.stdout))
        self.run_pair("clipboard","clipboard",windows,mac)


if __name__=="__main__":
    unittest.main()
