"""Copy only after a native drop. Never send a filesystem path to the peer.

The caller must provide the user-selected files, receiving folder and current
session authorization. Every gesture has a unique, single-use ticket.
"""
from dataclasses import dataclass
import hashlib
import os
import re
from pathlib import Path
import struct
import tempfile
import unicodedata
from uuid import UUID

CHUNK = 256 * 1024
REQUEST_WINDOW = 16
REQUEST = struct.Struct("!16sI")
SIZE = struct.Struct("!I")
DONE = 0xffffffff


@dataclass(frozen=True)
class Entry:
    name: str
    size: int

    def __post_init__(self):
        if (type(self.name) is not str or not self.name or self.name.endswith((" ", ".")) or
                len(self.name.encode("utf-8")) > 255 or
                re.fullmatch(r"(?i)(?:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])",self.name.split(".",1)[0].rstrip()) or
                any(c in '/\\:*?"<>|' or ord(c)<32 for c in self.name) or
                type(self.size) is not int or not 0 <= self.size <= 2**63-1):
            raise ValueError("Unsupported file metadata")


@dataclass(frozen=True)
class Progress:
    total: int
    written: int
    count: int
    completed: int
    skipped: tuple

    @property
    def percent(self):
        if self.completed == self.count:
            return 100
        return min(99, self.written * 100 // self.total) if self.total else 0


class Cancelled(RuntimeError):
    pass


class Drop:
    """A single-use transfer ticket minted by the paired drag controller."""
    def __init__(self, ticket, entries, *, handoff=False, physical_up=False, enabled=False, permitted=lambda:True):
        if (not isinstance(ticket, UUID) or not 0 < len(entries) <= 4096 or
                not all(isinstance(item,Entry) for item in entries) or
                sum(item.size for item in entries)>2**63-1):
            raise ValueError("Invalid file offer")
        self.ticket = ticket.bytes
        self.entries = tuple(entries)
        self.ready = all(v is True for v in (handoff,physical_up,enabled))
        self.started = False
        self.permitted = permitted

    def _begin(self, channel, mode):
        if not self.ready or self.started or not channel.active or channel.mode != mode or not self.permitted():
            raise Cancelled()
        self.started = True

    def cancel(self):
        self.ready = False

    def _check(self, channel):
        if not self.ready or not channel.active or not self.permitted():
            raise Cancelled()

    def serve(self, channel, open_selected):
        self._begin(channel, "file-source")
        previous = -1
        while True:
            ticket, index = REQUEST.unpack(channel._read(REQUEST.size))
            if ticket != self.ticket:
                raise ValueError("Wrong gesture")
            if index == DONE:
                return
            self._check(channel)
            if index <= previous or index >= len(self.entries):
                raise ValueError("Unknown or repeated item")
            previous = index
            left = self.entries[index].size
            digest = hashlib.sha256()
            with open_selected(index) as reader:
                while left:
                    self._check(channel)
                    block = reader.read(min(CHUNK,left))
                    if not block or len(block) > min(CHUNK,left):
                        raise ValueError("Source length changed")
                    left -= len(block)
                    digest.update(block)
                    channel.stream.sendall(SIZE.pack(len(block))+block)
                if reader.read(1):
                    raise ValueError("Source grew during transfer")
            # A local reader may recheck the original file at close. Never commit before that.
            self._check(channel)
            channel.stream.sendall(SIZE.pack(0)+digest.digest())

    def _requests(self,targets):
        """Group consecutive small-file requests using the original wire format.

        No more than one chunk or 16 files are requested ahead. Larger files
        are requested alone. The sender still checks and opens one at a time.
        None skips a collision, empty bytes consume an already requested item.
        """
        seen=set()
        index=0
        while index<len(targets):
            start=index
            group=bytearray()
            size=0
            while index<min(len(targets),start+REQUEST_WINDOW):
                entry=self.entries[index]
                if group and size+entry.size>CHUNK:
                    break
                target=targets[index]
                identity=unicodedata.normalize("NFC",str(target)).casefold()
                if identity in seen or os.path.lexists(target):
                    break
                seen.add(identity)
                group.extend(REQUEST.pack(self.ticket,index))
                size+=entry.size
                index+=1
            if not group:
                # An existing target reserves its case- and Unicode-folded
                # name too, including on a case-sensitive destination.
                seen.add(identity)
                yield index,None
                index+=1
            else:
                yield start,bytes(group)
                for queued in range(start+1,index):
                    yield queued,b""

    def receive(self, channel, native_urls, private_root, report):
        self._begin(channel, "file-sink")
        if len(native_urls) != len(self.entries):
            raise ValueError("Incomplete native drop")
        root = Path(private_root).resolve(strict=True)
        total = sum(item.size for item in self.entries)
        targets = []
        for item,url in zip(self.entries,native_urls):
            path = Path(url)
            parent = path.parent.resolve(strict=True)
            if (not path.is_absolute() or path.name != item.name or path.parent != parent or
                    not parent.is_relative_to(root) or not parent.is_dir()):
                raise ValueError("Destination not approved")
            targets.append(path)

        copied = written = 0
        skipped = []
        def emit():
            progress = Progress(total,written,len(self.entries),copied,tuple(skipped))
            report(progress)
            return progress

        emit()
        for index,requests in self._requests(targets):
            self._check(channel)
            if requests is None:
                skipped.append(index)
                emit()
                continue
            item,target=self.entries[index],targets[index]
            tmp = None
            temporary_id = None
            def still_ours():
                if tmp is None or temporary_id is None:
                    return False
                try:
                    now=os.stat(tmp,follow_symlinks=False)
                except FileNotFoundError:
                    return False
                return (now.st_dev,now.st_ino)==temporary_id
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent,prefix=".dedge-",delete=False) as f:
                    tmp = f.name
                    meta=os.fstat(f.fileno())
                    temporary_id=(meta.st_dev,meta.st_ino)
                    self._check(channel)
                    if requests:
                        channel.stream.sendall(requests)
                    left = item.size
                    digest = hashlib.sha256()
                    while True:
                        self._check(channel)
                        length, = SIZE.unpack(channel._read(SIZE.size))
                        if length == 0:
                            break
                        if length > CHUNK or length > left:
                            raise ValueError("Unexpected file length")
                        block = channel._read(length)
                        self._check(channel)
                        digest.update(block)
                        f.write(block)
                        left -= length
                        written += length
                        emit()
                    if left or digest.digest() != channel._read(32):
                        raise ValueError("File verification failed")
                    f.flush()
                    os.fsync(f.fileno())
                self._check(channel)
                if not still_ours():
                    raise Cancelled("Temporary file changed")
                try:
                    os.link(tmp,target)  # no-replace even if the name appeared after preflight
                except FileExistsError:
                    skipped.append(index)
                else:
                    copied += 1
            finally:
                if still_ours():
                    os.unlink(tmp)
            emit()
        channel.stream.sendall(REQUEST.pack(self.ticket,DONE))
        return Progress(total,written,len(self.entries),copied,tuple(skipped))
