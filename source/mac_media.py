"""Bundled helper for a single optional channel. Session token travels over a private pipe."""
import os
import json
import socket
import signal
from contextlib import suppress
import sys
import threading
sys.path.insert(0,os.path.dirname(os.path.realpath(__file__)))

from file_bridge import EventPort,file_source,file_sink
from audio_stream import send_audio,receive_audio
from bridge import PORT, DEAD, can_follow_drop, office_ip, tls_context
from share_streams import bound_client, NativePort, sync_clipboard, exact


class Output:
    def write(self,data):
        view=memoryview(data)
        while view:
            n=os.write(1,view)
            if n<=0:
                raise EOFError
            view=view[n:]


def run(channel,reader,writer):
    stop=threading.Event()
    if channel.mode in ("file-source","file-sink"):
        def send(msg):
            writer.write(json.dumps(msg,separators=(",",":")).encode()+b"\n")
        port=EventPort(send,follow=channel.mode=="file-sink" and can_follow_drop(channel.stream))
        input_pipe=os.fdopen(os.dup(reader.fileno()),"rb")
        threading.Thread(target=port.read_pipe,args=(input_pipe,),daemon=True).start()
        send(["connected"])
        try:
            role=file_source if channel.mode=="file-source" else file_sink
            def finish(*_):
                # Let Drop unwind and unlink its unfinished temporary file on disconnect.
                port.ended.set()
                with suppress(OSError):
                    channel.stream.shutdown(socket.SHUT_RDWR)
            if threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGTERM,finish)
            role(channel,port,port.live)
        finally:
            port.ended.set()
    elif channel.mode in ("audio-source","audio-sink"):
        writer.write(b"R")
        if channel.mode=="audio-source":
            send_audio(channel,lambda n:os.read(0,n),lambda:True)
        else:
            receive_audio(channel,writer.write,lambda:True)
    elif channel.mode=="clipboard":
        sync_clipboard(channel,NativePort(reader,writer),stop,lambda:True)


def main():
    if len(sys.argv)!=7:
        raise ValueError("Invalid feature arguments")
    host,bind,cert,key,peer_cert,mode=sys.argv[1:]
    if mode not in ("clipboard","audio-source","audio-sink","file-source","file-sink"):
        raise ValueError("Unknown feature")
    host=office_ip(host);bind=office_ip(bind)
    if host==bind:
        raise ValueError("Bad endpoints")
    token=exact(sys.stdin.buffer.read,16).hex()
    ctx=tls_context(False,peer_cert,cert,key,follow_drop=mode=="file-sink")
    with socket.create_connection((host,PORT),timeout=DEAD+1,source_address=(bind,0)) as raw:
        raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        with ctx.wrap_socket(raw,server_hostname=host) as sock:
            channel=bound_client(sock,peer_cert,mode,token)
            try:
                sock.settimeout(12)
                run(channel,sys.stdin.buffer,Output())
            finally:
                channel.close()


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,EOFError,RuntimeError,BufferError):
        sys.exit(2)
