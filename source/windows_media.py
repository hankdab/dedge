"""Adapters activated only after the parent TLS pair negotiates explicit consent."""
from pathlib import Path
import sys
import subprocess
import threading
from bridge import can_follow_drop
from file_bridge import EventPort, file_sink, file_source
from audio_stream import send_audio, receive_audio
from share_streams import SideStreams, sync_clipboard
from windows_clipboard import WinBoard


def select_focus(state,target):
    if target not in ("mac","windows"):
        raise ValueError("Unknown input focus")
    # Never reuse a previous Mac audio grant, even on a very fast round trip.
    state.update(focus=target,audio_focus=object() if target=="mac" else None)


def optional_streams(listener,ctx,args,state,stop,status,session):
    def audio_focus():
        return state.get("audio_focus") if session.options.mode=="single" else None

    def allowed(mode):
        return (not stop.is_set() and not state.get("locked") and state.get("connected") is True
                and state.get("session") is session
                and (not mode.startswith("audio") or session.options.mode!="single"
                     or (state.get("focus")=="mac" and audio_focus() is not None)))

    def clipboard(channel,done,live):
        board=WinBoard(args.hwnd,live)
        sync_clipboard(channel,board,done,live)

    def audio(channel,done,live):
        directory=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))
        adapter=directory/"DedgeAudio.exe"
        if not adapter.is_file():
            status("共享提示 · 缺少系统声音组件，仍可使用键鼠。")
            return
        source=channel.mode=="audio-source"
        with subprocess.Popen([str(adapter),"loopback" if source else "render"],
                stdin=subprocess.DEVNULL if source else subprocess.PIPE,
                stdout=subprocess.PIPE if source else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,bufsize=0,creationflags=subprocess.CREATE_NO_WINDOW) as child:
            def enabled():
                if child.poll() is not None:
                    raise EOFError("Native audio ended")
                return live()
            try:
                if source:
                    send_audio(channel,child.stdout.read,enabled)
                else:
                    def write(block):
                        if enabled() and child.stdin.write(block)!=len(block):
                            raise EOFError("Short PCM write")
                    receive_audio(channel,write,enabled)
            finally:
                if child.poll() is None:
                    child.terminate()
    def files(channel,done,live):
        directory=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))
        adapter=directory/"DedgeFiles.exe"
        if not adapter.is_file():
            status("共享提示 · 缺少拖动组件，仍可使用键鼠。")
            return
        source=channel.mode=="file-source"
        role="source" if source else "sink"
        side=session.side if source else session.windows_side
        with subprocess.Popen([str(adapter),role,side],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,bufsize=65536,creationflags=subprocess.CREATE_NO_WINDOW) as child:
            def notify(frame):
                if frame[0]=="space":
                    status("共享提示 · 目标磁盘空间不足，本次未复制。")
                    return
                if frame[0]=="finish" and len(frame)==4:
                    status(f"共享提示 · 已复制 {frame[2]} 项，跳过 {frame[3]} 项。")
                if (frame[0] not in {"show","stop","armed","move","release","progress","finish"}
                        or not all(type(x) is int for x in frame[1:])):
                    raise ValueError("Invalid native UI command")
                child.stdin.write((" ".join(map(str,frame))+"\n").encode("ascii"))
                child.stdin.flush()
            port=EventPort(notify,follow=bool(source and state.get("follow_drop")
                                             and can_follow_drop(channel.stream)))
            reader=threading.Thread(target=port.read_pipe,args=(child.stdout,),daemon=True,name="native-drag")
            reader.start()
            if source:
                state["file_port"]=port
                if not port.follow:
                    status("共享提示 · 两端未协商松手接管，鼠标将留在 Windows。")
            try:
                worker=file_source if source else file_sink
                worker(channel,port,live)
            finally:
                if state.get("file_port") is port:
                    state["file_port"]=None
                port.ended.set()
                if child.poll() is None:
                    child.terminate()
                reader.join(timeout=1)
    handlers={"clipboard":clipboard,"audio":audio,"files":files}
    return SideStreams(listener,ctx,args.peer,args.peer_cert,session,handlers,status,allowed,audio_focus=audio_focus)
