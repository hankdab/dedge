"""OfficeInputBridge wire, secure connection and pure edge logic (standard library only)."""
from collections import deque
import hashlib
import hmac
import json
import socket
import ssl
import threading
import time

PORT = 24911
LIMIT = 512
HEARTBEAT = .30
DEAD = 1.25
PROTOCOL = 3
SIDES = ("left", "right")
READY = ["ready", PROTOCOL]

# Optional v4 extension. Peers without ALPN support keep the original v4
# handshake, file messages and keyboard/mouse behavior unchanged.
DROP_FOLLOW = "dedge/4-drop-follow-1"

def can_follow_drop(sock):
    return getattr(sock, "selected_alpn_protocol", lambda: None)() == DROP_FOLLOW

def tls_context(server, peer_pem, my_pem, my_key, *, follow_drop=False):
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    c.minimum_version = ssl.TLSVersion.TLSv1_3
    c.verify_mode = ssl.CERT_REQUIRED
    if follow_drop and ssl.HAS_ALPN:
        c.set_alpn_protocols([DROP_FOLLOW])
    c.load_verify_locations(cafile=peer_pem)
    c.load_cert_chain(my_pem, my_key)
    return c

def verify_peer(sock, peer_pem):
    with open(peer_pem, "r", encoding="ascii") as f:
        wanted = ssl.PEM_cert_to_DER_cert(f.read())
    got = sock.getpeercert(binary_form=True)
    if not got or not hmac.compare_digest(hashlib.sha256(got).digest(), hashlib.sha256(wanted).digest()):
        raise ssl.SSLError("Peer certificate did not exactly match paired certificate")

def office_ip(s):
    import ipaddress
    a = ipaddress.IPv4Address(s)
    allowed = any(a in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
    if not allowed:
        raise ValueError("Only a private IPv4 address is accepted")
    return str(a)

def packet(event):
    data = json.dumps(event, separators=(",", ":"), allow_nan=False).encode("ascii")
    if len(data) > LIMIT:
        raise ValueError("Oversized event")
    return data + b"\n"

class Reader:
    def __init__(self):
        self.buffer = bytearray()
    def read(self, sock):
        chunk = sock.recv(4096)
        if not chunk:
            raise EOFError()
        self.buffer.extend(chunk)
        while True:
            i = self.buffer.find(b"\n")
            if i < 0:
                if len(self.buffer) > LIMIT:
                    raise ValueError("Oversized event")
                return
            if not 1 <= i <= LIMIT:
                raise ValueError("Invalid event size")
            event = json.loads(bytes(self.buffer[:i]))
            del self.buffer[:i+1]
            if not isinstance(event,list):
                raise ValueError("Invalid event")
            yield event

def isint(v, lo, hi):
    return type(v) is int and lo <= v <= hi

def valid_event(e):
    if not e or not isinstance(e[0], str):
        return False
    k = e[0]
    if k in {"ping", "pong", "leave"}:
        return len(e) == 1
    if k in {"enter", "back"}:
        return len(e) == 2 and isint(e[1],0,10000)
    if k == "ready":
        return len(e) == 2 and type(e[1]) is int and e[1] == PROTOCOL
    if k == "layout":
        return len(e) == 2 and e[1] in SIDES
    if k == "move":
        return len(e) == 3 and all(isint(x,-16384,16384) for x in e[1:])
    if k == "button":
        return len(e) == 3 and isint(e[1],0,2) and type(e[2]) is bool
    if k == "wheel":
        return len(e) == 3 and all(isint(x,-12000,12000) for x in e[1:])
    if k == "key":
        return len(e) == 4 and isint(e[1],0,255) and all(type(v) is bool for v in e[2:])
    return False

class Queue:
    """Merge adjacent motion only. Never reorder or silently discard button/key events."""
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = deque()
        self.overflow = False
    def push(self, event):
        with self.lock:
            if self.overflow:
                return False
            if event[0] == "move" and self.pending and self.pending[-1][0] == "move":
                last = self.pending[-1]
                x,y = last[1]+event[1], last[2]+event[2]
                # Preserve horizontal reversals: net movement can otherwise hide
                # the retreat/reversal that re-arms the receiving screen.
                if last[1]*event[1] >= 0 and -16384 <= x <= 16384 and -16384 <= y <= 16384:
                    self.pending[-1] = ["move",x,y]
                    return True
            if len(self.pending) >= 128:
                self.overflow = True
                return False
            self.pending.append(event)
            return True
    def drain(self):
        with self.lock:
            if self.overflow:
                raise BufferError("Event backlog, keyboard and mouse returned locally")
            out = list(self.pending)
            self.pending.clear()
            return out
    def reset(self):
        with self.lock:
            self.pending.clear()
            self.overflow = False

def first_messages(reader, sock):
    start = time.monotonic()
    while True:
        batch = list(reader.read(sock))
        if batch:
            return batch
        if time.monotonic()-start > DEAD:
            raise TimeoutError("Initial message incomplete")

def paired_mac_layout(reader, sock):
    sock.sendall(packet(READY))
    batch = first_messages(reader, sock)
    e = batch[0]
    if not valid_event(e) or e[0] != "layout":
        raise ValueError("Peer does not support the authenticated layout protocol")
    return e[1], batch[1:]

EDGE_INSET = 2
EDGE_REARM = 5
RAW_MAX_AGE_MS = 100
PRESSURE_GAP_MS = 80

def relative_y(y, top, bottom):
    return round(10000 * max(0,min(1,(y-top)/(bottom-top))))

def native_y(p, top, bottom):
    return top+round((bottom-top)*p/10000)

def win_return_x(side, right, left=0):
    if side not in SIDES:
        raise ValueError("Unknown direction")
    return left+EDGE_INSET if side == "left" else right-EDGE_INSET

def elapsed32(now, then):
    return (now-then) & 0xffffffff

class Edge:
    """Physical contact from the hook, then two fresh outward raw movement reports."""
    def __init__(self, side="right", *, crossing=True):
        self.crossing = crossing
        if side not in SIDES:
            raise ValueError("Unknown direction")
        self.sign = -1 if side == "left" else 1
        self.reset()

    def clear_contact(self):
        self.contact = self.last_pressure = None
        self.pressure = self.samples = 0

    def reset(self):
        self.ready = True
        self.clear_contact()

    def returned(self):
        self.ready = False
        self.clear_contact()

    def observe(self,x,boundary,stamp,eligible):
        gap = self.sign*(boundary-x)
        if not self.crossing or not eligible or gap != 0:
            self.clear_contact()
            if eligible and gap >= EDGE_REARM:
                self.ready = True
        elif self.ready and self.contact is None:
            self.contact = stamp

    def push(self,x,boundary,dx,dy,stamp,now,eligible):
        if not self.crossing or not eligible or x != boundary:
            self.clear_contact()
            return False
        if (not self.ready or self.contact is None or
                not 0 < elapsed32(stamp,self.contact) < 0x80000000 or
                elapsed32(now,stamp) > RAW_MAX_AGE_MS):
            return False
        outward=self.sign*dx
        if outward <= 0 or outward <= abs(dy)/2:
            self.last_pressure=None
            self.pressure=self.samples=0
            return False
        if self.last_pressure is not None:
            gap=elapsed32(stamp,self.last_pressure)
            if gap >= 0x80000000:  # old message, not a continuation
                return False
            if gap > PRESSURE_GAP_MS:
                self.pressure=self.samples=0
        self.last_pressure=stamp
        self.pressure+=outward
        self.samples+=1
        if self.samples<2 or self.pressure<2:
            return False
        self.clear_contact()
        return True

class ReturnEdge:
    """Return after moving a few units inside, then deliberately pushing past edge."""
    def __init__(self, mac_side="right", *, crossing=True):
        self.crossing = crossing
        if mac_side not in SIDES:
            raise ValueError("Unknown direction")
        self.away = False
        self.sign = 1 if mac_side == "right" else -1

    def moved(self,x,boundary,dx,eligible):
        inward = self.sign*(x-boundary)
        if inward >= EDGE_REARM:
            self.away = True
        return self.crossing and eligible and self.away and self.sign*dx < 0 and inward < 0
