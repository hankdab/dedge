"""Test-only entry point. Only the bundle-check build can invoke this fixture."""
# Production entry points accept private LAN addresses only. This fixture owns its own
# loopback socket, then uses the bundled workers after mutual TLS and exact pin verification.
import os,socket,sys
kind,port,server,cert,key=sys.argv[1:]
sys.path.insert(0,os.path.dirname(os.path.realpath(__file__)))
import mac_transport,mac_media
from bridge import tls_context,verify_peer,packet
from session import Options
from share_streams import exact,bound_client
ctx=tls_context(False,server,cert,key,follow_drop=kind in ("forward-files","file-sink"))
def output(event):
    sys.stdout.buffer.write(packet(event))
    sys.stdout.buffer.flush()
with socket.create_connection(("127.0.0.1",int(port)),timeout=3) as raw:
    raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    with ctx.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
        verify_peer(sock,server)
        if kind in ("input","forward","forward-files"):
            plan=Options() if kind=="forward" else Options("mac","dual",True,"mac",True)
            if kind=="forward-files":plan=Options(files=True)
            try:
                mac_transport.client_session(sock,plan,
                                             sys.stdin.buffer,output)
            except (EOFError,ConnectionError):
                pass
        else:
            token=exact(sys.stdin.buffer.read,16).hex()
            channel=bound_client(sock,server,kind,token)
            try:
                mac_media.run(channel,sys.stdin.buffer,mac_media.Output())
            except (EOFError,ConnectionError,OSError):
                pass
            finally:
                channel.close()
