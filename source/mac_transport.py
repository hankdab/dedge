"""Bundled internal TLS transport. No Quartz, keyboard or mouse APIs."""
import os
import json
from pathlib import Path
import select
import socket
import ssl
import sys
import time
# In isolated mode only this app's sealed Resources directory is added.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from link_quality import LinkQuality
from session import Options, Disagreement
from role_lease import hold_role, RoleBusy
from session_io import client_session
from bridge import DEAD, PORT, Reader, office_ip, packet, paired_mac_layout, tls_context, valid_event, verify_peer

def main():
    if len(sys.argv) not in (6,7):
        raise ValueError("Invalid transport arguments")
    host, bind, cert, key, peer_cert=sys.argv[1:6]
    options=Options.parse(json.loads(sys.argv[6])) if len(sys.argv)==7 else None
    directory=Path.home()/"Library"/"Application Support"/"OfficeInputBridge"
    directory.mkdir(parents=True,exist_ok=True)
    with hold_role(directory,options.source if options else "windows"):
        connect(host,bind,cert,key,peer_cert,options)


def connect(host,bind,cert,key,peer_cert,options):
    host=office_ip(host); bind=office_ip(bind)
    if host==bind:raise ValueError("Invalid addresses")
    ctx=tls_context(False,peer_cert,cert,key,
                    follow_drop=bool(options and options.files and options.source=="windows"))
    def output(e):
        sys.stdout.buffer.write(packet(e));sys.stdout.buffer.flush()
    with socket.create_connection((host,PORT),timeout=DEAD,source_address=(bind,0)) as raw:
        raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        with ctx.wrap_socket(raw,server_hostname=host) as sock:
            verify_peer(sock,peer_cert)
            if options is not None:
                return client_session(sock,options,sys.stdin,output)
            r=Reader()
            side, pending=paired_mac_layout(r,sock)
            output(["status","connected",side])
            quality=LinkQuality()
            last=time.monotonic(); ctl=b""
            def receive(events):
                nonlocal last
                for ev in events:
                    if not valid_event(ev) or ev[0] in ("ready","layout","back","pong"):
                        raise ValueError("Invalid event")
                    if ev==["ping"]:
                        last=time.monotonic()
                        sock.sendall(packet(["pong"]))
                        report=quality.incoming(last)
                        if report:output(["quality",report])
                    else:
                        output(ev)
            receive(pending)
            while True:
                if time.monotonic()-last>DEAD:
                    output(["heartbeat-timeout"])
                    raise TimeoutError
                ready=select.select([sock,sys.stdin],[],[],.12)[0]
                if sys.stdin in ready:
                    b=os.read(sys.stdin.fileno(),128)
                    if not b:return
                    ctl+=b
                    while b"\n" in ctl:
                        line,ctl=ctl.split(b"\n",1)
                        if not line.startswith(b"back ") or not line[5:].isdigit() or len(line[5:])>5:
                            raise ValueError("Invalid local control")
                        frame=["back",int(line[5:])]
                        if not valid_event(frame):
                            raise ValueError("Invalid return height")
                        sock.sendall(packet(frame))
                    if len(ctl)>16:raise ValueError("Invalid local control")
                if sock in ready or sock.pending():
                    receive(r.read(sock))

if __name__=="__main__":
    try:main()
    except ssl.SSLCertVerificationError:
        sys.stdout.buffer.write(packet(["decline","certificate"]))
        sys.stdout.buffer.flush()
        sys.exit(2)
    except (Disagreement,RoleBusy) as exc:
        sys.stdout.buffer.write(packet(["decline","busy" if isinstance(exc,RoleBusy) else "mode"]))
        sys.stdout.buffer.flush()
        sys.exit(2)
    except (OSError, ValueError, EOFError):
        sys.exit(2)
