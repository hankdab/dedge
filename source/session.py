"""Negotiated v4. Network roles are fixed. Input ownership is independent of TLS roles."""
from dataclasses import dataclass
import json
import re
import uuid

from bridge import Reader, first_messages, packet, SIDES


class Disagreement(ValueError):
    pass


@dataclass(frozen=True)
class Options:
    source: str = "windows"
    mode: str = "dual"
    clipboard: bool = False
    sound: str = "off"
    files: bool = False

    def __post_init__(self):
        if (self.source not in ("windows", "mac") or self.mode not in ("dual", "single")
                or type(self.clipboard) is not bool or type(self.files) is not bool
                or self.sound not in ("off","windows","mac")):
            raise ValueError("Invalid sharing options")
        if self.mode=="single" and (self.source!="windows" or self.files or self.sound=="windows"):
            raise ValueError("Single-display uses Windows input, no edges, and optional Mac sound")

    @property
    def fields(self):
        return [self.source,self.mode,self.clipboard,self.sound,self.files]

    @classmethod
    def parse(cls,fields):
        if type(fields) is not list or len(fields)!=5:
            raise ValueError("Invalid feature list")
        return cls(*fields)

    @classmethod
    def from_saved(cls, value):
        try:
            return cls.parse(value)
        except ValueError:
            return cls()

    def negotiate(self, other):
        if (self.source,self.mode)!=(other.source,other.mode):
            raise Disagreement("两端的模式或键鼠来源不同，请断开后选成一致。")
        return Options(self.source, self.mode, self.clipboard and other.clipboard,
                       self.sound if self.sound==other.sound else "off", self.files and other.files)


@dataclass(frozen=True)
class Session:
    side: str  # Mac relative to Windows, including when the Mac is the source.
    options: Options
    token: str

    def __post_init__(self):
        if self.side not in SIDES or not isinstance(self.token,str) or not re.fullmatch("[0-9a-f]{32}",self.token):
            raise ValueError("Invalid session identity")

    @property
    def reverse(self):
        return self.options.source=="mac"

    @property
    def windows_side(self):
        return "right" if self.side=="left" else "left"

    @property
    def local_frame(self):
        return ["status","connected",self.side,*self.options.fields,self.token]


def accept_options(sock, local, side):
    reader=Reader()
    batch=first_messages(reader,sock)
    msg=batch[0]
    if (len(batch)!=1 or reader.buffer or len(msg)!=3 or msg[0]!="dedge"
            or type(msg[1]) is not int or msg[1]!=4):
        raise Disagreement("需要两端使用同一候选版。")
    try:
        accepted=local.negotiate(Options.parse(msg[2]))
    except Disagreement:
        sock.sendall(packet(["decline",4]))
        raise
    active=Session(side,accepted,uuid.uuid4().hex)
    sock.sendall(packet(["accept",4,active.side,accepted.fields,active.token]))
    return active,reader


def request_options(sock, local):
    reader=Reader()
    sock.sendall(packet(["dedge",4,local.fields]))
    batch=first_messages(reader,sock)
    msg=batch[0]
    if (len(msg)!=5 or msg[0]!="accept" or type(msg[1]) is not int or msg[1]!=4):
        raise Disagreement("请检查两端的版本、模式和键鼠来源。")
    result=Options.parse(msg[3])
    if local.negotiate(result)!=result:
        raise Disagreement("对方请求了未授权的共享功能。")
    return Session(msg[2],result,msg[4]),reader,batch[1:]
