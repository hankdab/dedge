"""Isolated candidate data channels. Never opens a socket, device or clipboard.

One fresh, authenticated TLS stream per feature and opt-in epoch, separate from
protocol 3. A single worker owns each stream. A disconnect discards that stream.
"""
from collections import deque
from contextlib import suppress
import socket
import ssl
import struct
import time
import zlib

from bridge import verify_peer
from clipboard_image import Bitmap, pixel_bytes

TEXT_LIMIT = 64 * 1024
IMAGE_LIMIT = 40 * 1024 * 1024
AUDIO_FRAMES = 240
AUDIO_BYTES = AUDIO_FRAMES * 2 * 2  # 5 ms, 48 kHz, stereo signed little-endian 16-bit
SILENCE = bytes(AUDIO_BYTES)
HEADER = struct.Struct("!4sBQHHI")
TEXT, IMAGE, AUDIO = 1, 2, 3
MAGIC = b"DS01"
MODES = {"clipboard": 1, "audio-source": 2, "audio-sink": 3, "file-source": 4, "file-sink": 5}
PEER_MODE = {1: 1, 2: 3, 3: 2, 4: 5, 5: 4}


def valid_content(value):
    if isinstance(value, Bitmap):
        return True
    if type(value) is not str or not value or "\0" in value or len(value) > TEXT_LIMIT:
        return False
    try:
        return len(value.encode("utf8")) <= TEXT_LIMIT
    except UnicodeError:
        return False


class ImageTooLarge(ValueError):
    """A single item can exceed the wire budget without invalidating the session."""


def image_body(pixels):
    """Select a lossless zlib strategy without changing the on-wire image format."""
    length=len(pixels)
    if length>=512*1024:
        # Non-overlapping areas across a screenshot avoid classifying a blank title bar alone.
        size=8192
        sample=b"".join(pixels[offset:offset+size] for offset in
                        ((length-size)*i//5 for i in range(6)))
        ratio=len(zlib.compress(sample,1))/len(sample)
        if ratio>.98 and length+8192<=IMAGE_LIMIT:
            return zlib.compress(pixels,0)
        if ratio>.81:
            # Mostly photographic RGB with a constant alpha channel. Avoid match searches.
            encoder=zlib.compressobj(1,zlib.DEFLATED,zlib.MAX_WBITS,9,zlib.Z_RLE)
            body=encoder.compress(pixels)+encoder.flush()
            if len(body)<=IMAGE_LIMIT:
                return body
    return zlib.compress(pixels,1)


def encode(value, sequence, audio=False):
    w = h = 0
    if audio:
        if type(value) is not bytes or len(value) != AUDIO_BYTES:
            raise ValueError("Expected one PCM block")
        kind, body = AUDIO, value
    elif not valid_content(value):
        raise ValueError("Unsupported clipboard item")
    elif isinstance(value, Bitmap):
        kind, w, h = IMAGE, value.width, value.height
        body = image_body(value.rgba)
        if len(body) > IMAGE_LIMIT:
            raise ImageTooLarge("Image exceeds wire limit")
    else:
        kind, body = TEXT, value.encode("utf8")
    return HEADER.pack(MAGIC, kind, sequence, w, h, len(body)), body


def decode(read_exact, sequence, audio=False):
    magic, kind, seq, w, h, length = HEADER.unpack(read_exact(HEADER.size))
    if magic != MAGIC or seq != sequence or (kind == AUDIO) != audio:
        raise ValueError("Wrong channel or sequence")
    if kind == AUDIO and not w and not h and length == AUDIO_BYTES:
        return read_exact(length)
    if kind == TEXT and not w and not h and 0 < length <= TEXT_LIMIT:
        value = read_exact(length).decode("utf8")
        if valid_content(value):
            return value
    if kind == IMAGE and 0 < length <= IMAGE_LIMIT:
        size = pixel_bytes(w, h)
        inflater = zlib.decompressobj()
        try:
            pixels = inflater.decompress(read_exact(length), size + 1)
        except zlib.error:
            raise ValueError("Invalid image stream") from None
        if inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail:
            return Bitmap(w, h, pixels)
    raise ValueError("Invalid shared content")


class Channel:
    """Open only on an established, paired TLS stream, after local opt-in."""
    def __init__(self, stream, peer_cert, mode, *, enabled=False):
        self.stream = stream
        self.mode = mode
        self.sent = self.received = 0
        self.active = False
        try:
            if (enabled is not True or mode not in MODES or
                    stream.version() != "TLSv1.3" or stream.context.verify_mode != ssl.CERT_REQUIRED):
                raise ValueError("Unavailable channel")
            verify_peer(stream, peer_cert)
            local = MODES[mode]
            stream.sendall(MAGIC + bytes([local]))
            if self._read(5) != MAGIC + bytes([PEER_MODE[local]]):
                raise ValueError("Different feature or conflicting audio direction")
            self.active = True
        except Exception:
            self.close()
            raise

    def _read(self, length):
        parts = bytearray()
        while len(parts) < length:
            part = self.stream.recv(min(65536, length-len(parts)))
            if not part:
                raise EOFError("Incomplete frame")
            parts.extend(part)
        return bytes(parts)

    def prepare(self, value):
        if not self.active or self.mode not in ("audio-source","clipboard"):
            raise ValueError("Sending disabled")
        number=self.sent+1
        header,body=encode(value,number,self.mode=="audio-source")
        return lambda: self._transmit(number,header,body)

    def send(self, value):
        self.prepare(value)()

    def _transmit(self, number, header, body):
        try:
            if not self.active or self.sent+1!=number:
                raise ValueError("Sending cancelled")
            if len(body)<=1024:
                self.stream.sendall(header+body)
            else:
                self.stream.sendall(header)
                self.stream.sendall(body)
            self.sent += 1
        except Exception:
            self.close()
            raise

    def receive(self):
        if not self.active or self.mode not in ("audio-sink","clipboard"):
            raise ValueError("Receiving disabled")
        try:
            item = decode(self._read, self.received+1, self.mode == "audio-sink")
            if not self.active:
                raise ValueError("Receiving cancelled")
            self.received += 1
            return item
        except Exception:
            self.close()
            raise

    def close(self):
        self.active = False
        with suppress(OSError):
            self.stream.shutdown(socket.SHUT_RDWR)
        self.stream.close()


class Playout:
    """Per-session, single-owner PCM queue. Bounded backlog, never loop old sound."""
    def __init__(self,*,start=3,capacity=10,lifetime=None,clock=time.monotonic):
        if not 1<=start<=capacity<=20:
            raise ValueError("Invalid audio queue")
        if lifetime is not None and lifetime<=0:
            raise ValueError("Invalid audio lifetime")
        self.start=start
        self.lifetime=lifetime
        self.clock=clock
        self.queue = deque(maxlen=capacity)
        self.playing = self.closed = False
        self.underruns = self.dropped = 0

    def _expire(self,now):
        if self.lifetime is None:
            return
        while self.queue and now-self.queue[0][0]>=self.lifetime:
            self.queue.popleft()
            self.dropped+=1
        if not self.queue:
            self.playing=False

    def push(self, pcm):
        if self.closed:
            return
        if type(pcm) is not bytes or len(pcm) != AUDIO_BYTES:
            raise ValueError("Invalid audio block")
        now=self.clock()
        if self.queue:
            self._expire(now)
        if len(self.queue) == self.queue.maxlen:
            self.dropped += 1
        self.queue.append((now,pcm))

    def catch_up(self):
        """After a device pause, resume near the configured start depth."""
        self._expire(self.clock())
        while len(self.queue)>self.start:
            self.queue.popleft()
            self.dropped+=1
        self.playing=False

    def pull(self):
        if self.queue:
            self._expire(self.clock())
        if not self.playing and len(self.queue) >= self.start:
            self.playing = True
        if self.playing and self.queue:
            return self.queue.popleft()[1]
        if self.playing:
            self.underruns += 1
            self.playing = False
        return SILENCE

    def stop(self):
        self.closed = True
        self.playing = False
        self.queue.clear()
