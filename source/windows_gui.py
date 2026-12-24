"""Click-to-start Windows GUI, separate from any real startup service."""
import argparse
import ctypes
import json
from pathlib import Path
import os
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from types import SimpleNamespace
import windows
from bridge import SIDES, office_ip

SIDE_LABELS={"left":"Mac 在 Windows 左侧","right":"Mac 在 Windows 右侧"}
def load_layout(path):
    try:
        saved=json.loads(path.read_text(encoding="utf-8"))
        return saved if isinstance(saved,dict) else {}
    except (OSError,ValueError):
        return {}


def load_side(path):
    side=load_layout(path).get("side")
    return side if side in SIDES else "left"


def save_layout(path, updates):
    try:
        current=json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        current={}
    except ValueError as e:
        raise OSError("Existing layout could not be decoded") from e
    if not isinstance(current,dict):
        raise OSError("Existing layout is not a settings object")
    current.update(updates)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump(current,f,ensure_ascii=False)
        os.replace(tmp,path)
        tmp=None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def save_side(path,side):
    if side not in SIDES:
        raise ValueError("Invalid layout")
    save_layout(path,{"side":side})


def saved_pair(saved):
    try:
        bind,peer=map(office_ip,(saved.get("bind",""),saved.get("peer","")))
        return (bind,peer) if bind!=peer else ("","")
    except (TypeError,ValueError):
        return "",""


PHASES = {
    "idle": "未启用",
    "waiting": "等待配对",
    "paired": "已连接",
    "paused": "已暂停",
    "error": "共享未完成",
}
DEFAULT_DETAIL = "先确认办公网和屏幕位置，再启用共享；Mac 上选择连接。"


class UI:
    def __init__(self, root, layout_path=None, offline=False, pairing_path=None):
        self.root = root
        self.active = None
        self.closing = False
        self.stopping = False
        self.offline = offline
        self.messages = queue.SimpleQueue()
        appdata = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        default_pairing = appdata / "OfficeInputBridge" / "pairing"
        self.pairing = default_pairing if pairing_path is None else pairing_path
        self.custom_pairing = pairing_path is not None and not offline
        self.layout_path = layout_path if layout_path is not None else (
            appdata / "OfficeInputBridge" / "layout.json"
        )
        saved=load_layout(self.layout_path)
        self.side=saved.get("side") if saved.get("side") in SIDES else "left"
        saved_directory=saved.get("pairing")
        if pairing_path is None and isinstance(saved_directory,str):
            candidate=Path(saved_directory)
            if candidate.is_absolute():
                self.pairing=candidate
                self.custom_pairing=True
        self.phase = "idle"
        self.display_scale=max(1.0,min(2.5,float(root.tk.call("tk","scaling"))/(96/72)))
        self.guide_window=None
        root.title("dedge")
        root.protocol("WM_DELETE_WINDOW", self.close)
        frame = ttk.Frame(root, padding=(26, 20, 26, 16))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        self.frame = frame
        styles = ttk.Style(root)
        self.surface = styles.lookup("TFrame", "background") or root.cget("background")
        self.ink = styles.lookup("TLabel", "foreground") or "#1b2525"
        self.status_title = tk.StringVar(value=PHASES["idle"])
        self.status = tk.StringVar(value=DEFAULT_DETAIL)
        self.hint = tk.StringVar()
        old_bind,old_peer=saved_pair(saved)
        self.bind = tk.StringVar(value=old_bind)
        self.peer = tk.StringVar(value=old_peer)

        def title(parent, text):
            return ttk.Label(parent,text=text,font=("Microsoft YaHei UI",10,"bold"))

        ttk.Label(frame,text="dedge",font=("Segoe UI",24,"bold")).grid(row=0,column=0,sticky="w")
        ttk.Label(frame,text="v0.3.2 候选").grid(row=0,column=1,sticky="e")
        ttk.Label(frame,text="消除边界，一套键鼠跨两屏").grid(row=1,column=0,columnspan=2,sticky="w",pady=(0,11))
        ttk.Label(frame,textvariable=self.status_title,font=("Microsoft YaHei UI",12,"bold")).grid(row=2,column=0,columnspan=2,sticky="w")
        self.status_view=ttk.Label(frame,textvariable=self.status,wraplength=500)
        self.status_view.grid(row=3,column=0,columnspan=2,sticky="w",pady=(2,12))
        ttk.Separator(frame).grid(row=4,column=0,columnspan=2,sticky="ew")

        title(frame,"屏幕位置").grid(row=5,column=0,columnspan=2,sticky="w",pady=(10,6))
        self.diagram=tk.Canvas(frame,height=round(65*self.display_scale),bg=self.surface,highlightthickness=1,highlightbackground="#87948f",takefocus=False)
        self.diagram.grid(row=6,column=0,columnspan=2,sticky="ew")
        self.diagram.bind("<Configure>",lambda _:self.draw_diagram())
        self.hint_view=ttk.Label(frame,textvariable=self.hint,wraplength=500)
        self.hint_view.grid(row=7,column=0,columnspan=2,sticky="w",pady=(5,5))
        ttk.Label(frame,text="Mac 的位置").grid(row=8,column=0,sticky="w",pady=3)
        self.side_pick=ttk.Combobox(frame,values=list(SIDE_LABELS.values()),state="readonly")
        self.side_pick.current(SIDES.index(self.side))
        self.side_pick.grid(row=8,column=1,sticky="ew",padx=(14,0),pady=3)
        self.side_pick.bind("<<ComboboxSelected>>",self.change_side)

        title(frame,"共享设置").grid(row=9,column=0,sticky="w",pady=(12,4))
        ttk.Button(frame,text="设置引导…",command=self.show_guide).grid(row=9,column=1,sticky="e",pady=(8,4))
        self.entries=[]
        for row,(label,variable) in enumerate((("本机 Windows IPv4",self.bind),("指定 Mac IPv4",self.peer)),start=10):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky="w",pady=3)
            field=ttk.Entry(frame,textvariable=variable)
            field.grid(row=row,column=1,sticky="ew",padx=(14,0),pady=3)
            self.entries.append(field)
        self.pair_label=tk.StringVar()
        self.update_path()
        tools=ttk.Frame(frame)
        tools.grid(row=12,column=0,columnspan=2,sticky="ew",pady=(6,11))
        self.pick=ttk.Button(tools,text="选择配对目录…",command=self.select)
        self.pick.pack(side="left",padx=(0,11))
        ttk.Label(tools,textvariable=self.pair_label).pack(side="left")
        ttk.Separator(frame).grid(row=13,column=0,columnspan=2,sticky="ew")

        footer=ttk.Frame(frame)
        footer.grid(row=14,column=0,columnspan=2,sticky="ew",pady=(9,0))
        footer.columnconfigure(0,weight=1)
        title(footer,"F12  返回 Windows").grid(row=0,column=0,sticky="w")
        ttk.Label(footer,text="仅共享键鼠，暂不支持拖文件").grid(row=1,column=0,sticky="w",pady=(1,0))
        self.start=ttk.Button(footer,text="启用键鼠共享",command=self.enable)
        self.stop=ttk.Button(footer,text="停止共享",command=self.disable)
        self.start.grid(row=0,column=1,rowspan=2,sticky="e")
        self.stop.grid(row=0,column=1,rowspan=2,sticky="e")
        frame.bind("<Configure>",self.fit_messages)
        self.set_running(False)
        self.show("idle",DEFAULT_DETAIL)
        root.update_idletasks()
        min_w=max(round(548*self.display_scale),frame.winfo_reqwidth())
        min_h=max(round(512*self.display_scale),frame.winfo_reqheight())
        root.minsize(min_w,min_h)
        root.geometry(f"{max(round(632*self.display_scale),min_w+8)}x{max(round(552*self.display_scale),min_h+8)}")
        root.after(60,self.refresh)

    def show_guide(self):
        if self.guide_window and self.guide_window.winfo_exists():
            self.guide_window.lift()
            return
        guide=tk.Toplevel(self.root)
        guide.title("dedge 设置引导")
        guide.transient(self.root)
        self.guide_window=guide
        inside=ttk.Frame(guide,padding=18)
        inside.pack(fill="both",expand=True)
        ttk.Label(inside,text="第一次共享键鼠",font=("Microsoft YaHei UI",12,"bold")).pack(anchor="w",pady=(0,8))
        for step in (
            "1. 在 Windows 填办公网地址、选择 Mac 的位置。",
            "2. 在 Mac 的设备控制和数据访问中授权 dedge。",
            "3. Windows 启用键鼠共享，Mac 连接。推过边缘试一下；F12 可返回。",
        ):
            ttk.Label(inside,text=step,wraplength=430).pack(anchor="w",pady=(0,6))
        ttk.Button(inside,text="关闭",command=guide.destroy).pack(anchor="e",pady=(6,0))


    def fit_messages(self,event):
        width=max(275,event.width-52)
        for label in (self.status_view,self.hint_view):
            if int(label.cget("wraplength")) != width:
                label.configure(wraplength=width)

    def show(self,phase,detail):
        self.phase=phase
        self.status_title.set(PHASES[phase])
        self.status.set(detail)
        self.draw_diagram()

    def draw_diagram(self):
        mac_left=self.side=="left"
        self.hint.set(
            "Windows "+("左缘" if mac_left else "右缘")+"进入 Mac；Mac "+
            ("右缘" if mac_left else "左缘")+"返回 Windows。"
        )
        c=self.diagram
        c.delete("all")
        width=max(c.winfo_width(),260)
        k=self.display_scale
        y=16*k
        a,b=width*.31,width*.69
        if self.phase=="paired":
            # Connected direction is stated in text as well as shown graphically.
            c.create_line(a+25*k,y+6*k,b-25*k,y+6*k,arrow="both",fill="#2b7165",width=2)
        else:
            c.create_line(a+25*k,y+6*k,b-25*k,y+6*k,dash=(3,5),fill="#687674")
        for x,device in ((a,"Mac" if mac_left else "Windows"),(b,"Windows" if mac_left else "Mac")):
            is_mac=device=="Mac"
            c.create_rectangle(x-13*k,y-7*k,x+13*k,y+10*k,outline=self.ink,width=2)
            if is_mac:
                c.create_line(x-18*k,y+12*k,x+18*k,y+12*k,fill=self.ink,width=2)
            else:
                c.create_line(x,y+10*k,x,y+15*k,fill=self.ink,width=2)
                c.create_line(x-7*k,y+15*k,x+7*k,y+15*k,fill=self.ink,width=2)
            c.create_text(x,y+23*k,text=device,anchor="n",fill=self.ink,font=("Segoe UI",9,"bold"))
            c.create_text(x,y+36*k,text="接收键鼠" if is_mac else "键鼠来源",anchor="n",fill=self.ink,font=("Microsoft YaHei UI",8))

    def update_path(self):
        name=self.pairing.name
        self.pair_label.set(("已选目录："+name[:22]+("…" if len(name)>22 else ""))
                            if self.custom_pairing else "使用默认配对目录")

    def change_side(self,event=None):
        index=self.side_pick.current()
        if self.active or index not in range(len(SIDES)):
            return
        side=SIDES[index]
        try:
            save_side(self.layout_path,side)
        except OSError:
            self.side_pick.current(SIDES.index(self.side))
            self.show("error","无法保存屏幕摆放。仍使用之前的位置。")
            return
        self.side=side
        phase="paused" if self.phase=="paused" else "idle"
        self.show(phase,SIDE_LABELS[side]+"。可以启用共享。")

    def select(self):
        if self.active or self.offline:
            return
        d=filedialog.askdirectory(parent=self.root,title="选择配对目录",mustexist=True)
        if d:
            try:
                save_layout(self.layout_path,{"pairing":d})
            except OSError:
                self.show("error","无法保存配对目录，仍使用原目录。")
                return
            self.pairing=Path(d)
            self.custom_pairing=True
            self.update_path()

    def set_running(self,yes):
        self.stopping=False
        self.start.state(["disabled"] if yes else ["!disabled"])
        self.stop.state(["!disabled"] if yes else ["disabled"])
        self.pick.state(["disabled"] if yes else ["!disabled"])
        self.side_pick.state(["disabled","!readonly"] if yes else ["!disabled","readonly"])
        for entry in self.entries:
            entry.state(["disabled"] if yes else ["!disabled"])
        if yes:
            self.start.grid_remove()
            self.stop.grid()
            if not self.offline:
                self.stop.focus_set()
        else:
            self.stop.grid_remove()
            self.start.grid()

    def enable(self):
        if self.active:
            return
        try:
            bind,peer=map(office_ip,(self.bind.get().strip(),self.peer.get().strip()))
            if bind==peer:
                raise ValueError
        except ValueError:
            self.show("error","请填写两个不同的办公网 IPv4 地址，再启用共享。")
            return
        try:
            save_layout(self.layout_path,{"bind":bind,"peer":peer})
        except OSError:
            self.show("error","无法保存连接设置。请检查本机文件权限后再启用。")
            return
        paths=[self.pairing/f for f in ("win.crt","win.key","mac.crt")]
        if not all(p.is_file() for p in paths):
            self.show("error","未找到完整配对材料。请选择 Windows 端原有的配对目录。")
            return
        if self.offline:
            self.show("idle","离线自检模式不启动共享。")
            return
        cert,key,peer_cert=map(str,paths)
        args=SimpleNamespace(bind=bind,peer=peer,cert=cert,key=key,peer_cert=peer_cert,check_native=False,side=self.side)
        stop=threading.Event()
        self.active=stop
        self.set_running(True)
        self.show("waiting","正在检查配对材料。验证通过前不会共享键鼠。")

        def worker():
            try:
                windows.run(args,stop,lambda message:self.messages.put(("status",message)))
            except (OSError,ValueError,RuntimeError):
                self.messages.put(("error","初始化未完成。请核对配对材料和本机设置，再试一次。"))
            finally:
                self.messages.put(("done",""))
        threading.Thread(target=worker,daemon=False).start()

    def disable(self):
        if self.active:
            if self.stopping:
                return
            self.stopping=True
            self.status.set("正在停止共享…")
            self.stop.state(["disabled"])
            self.active.set()
        else:
            self.show("paused","已停止共享；键鼠留在 Windows。可随时重新启用。")

    def close(self):
        if self.active:
            self.closing=True
            self.disable()
        else:
            self.root.destroy()

    def handle_status(self,message):
        if message.startswith("已停止"):
            if self.phase!="error":
                self.show("paused","已停止共享；键鼠留在 Windows。可随时重新启用。")
        elif self.stopping:
            return
        elif message.startswith("已加密连接"):
            self.show("paired","Mac 已验证。网络质量 · 采样中")
        elif message.startswith("网络质量 · ") and self.phase=="paired":
            self.status.set(message)
        elif message.startswith("心跳超时"):
            self.show("waiting","心跳超时，键鼠已收回。等待 Mac 重新连接。")
        elif "等待已配对的 Mac" in message:
            detail=("共享已启用。在 Mac 打开 dedge 并连接。"
                    if message.startswith("已启用") else
                    "暂未完成配对。检查 Mac 的连接状态与配对材料。")
            self.show("waiting",detail)
        elif message.startswith("无法监听"):
            self.show("error",message)

    def flush_messages(self):
        try:
            while True:
                op,data=self.messages.get_nowait()
                if op=="status":
                    self.handle_status(data)
                elif op=="error":
                    self.show("error",data)
                elif op=="done":
                    self.active=None
                    if self.phase not in ("error","paused"):
                        self.show("paused","连接已结束；键鼠留在 Windows。")
                    self.set_running(False)
                    if self.closing:
                        self.root.destroy()
                        return False
        except queue.Empty:
            return True

    def refresh(self):
        if self.flush_messages():
            self.root.after(60,self.refresh)

    def dry_run(self):
        assert self.offline and self.phase=="idle" and self.root.title()=="dedge"
        assert self.active is None and self.start.winfo_manager()=="grid" and not self.stop.winfo_manager()
        assert self.side=="left" and self.side_pick.current()==0 and self.side_pick.instate(["readonly","!disabled"])
        assert "Mac 右缘" in self.hint.get()
        self.side_pick.current(1)
        self.change_side()
        assert self.side=="right" and load_side(self.layout_path)=="right" and "Mac 左缘" in self.hint.get()
        self.active=threading.Event()
        self.set_running(True)
        assert self.side_pick.instate(["disabled","!readonly"])
        assert not self.start.winfo_manager() and self.stop.winfo_manager()=="grid"
        assert self.pick.instate(["disabled"]) and all(e.instate(["disabled"]) for e in self.entries)
        self.change_side()
        assert self.side=="right"
        self.handle_status("已启用：等待已配对的 Mac。")
        assert self.phase=="waiting"
        self.handle_status("已加密连接。Windows 右侧移入 Mac，F12 可切回。")
        assert self.phase=="paired"
        self.handle_status("网络质量 · 稳定 · 往返中位数 6 ms · 抖动 2 ms")
        assert "抖动" in self.status.get()
        self.handle_status("心跳超时；等待已配对的 Mac。")
        assert self.phase=="waiting" and "超时" in self.status.get()
        self.handle_status("已加密连接。")
        assert "采样中" in self.status.get()
        signal=self.active
        self.disable()
        assert signal.is_set() and self.stop.instate(["disabled"])
        self.handle_status("已加密连接。Windows 右侧移入 Mac，F12 可切回。")
        assert "停止" in self.status.get()
        self.handle_status("已停止，键鼠留在 Windows。")
        self.messages.put(("done",""))
        assert self.flush_messages()
        assert self.phase=="paused" and self.active is None and self.side_pick.instate(["!disabled","readonly"])
        self.side_pick.current(0)
        self.change_side()
        assert load_side(self.layout_path)=="left"
        self.bind.set("8.8.8.8")
        self.enable()
        assert self.phase=="error" and "IPv4" in self.status.get()
        self.bind.set("192.168.50.10")
        self.peer.set("192.168.50.20")
        self.enable()
        assert self.phase=="error" and "配对" in self.status.get() and self.active is None
        self.handle_status("无法监听：请核对 Windows 办公网 IP，或检查端口是否已占用。")
        self.handle_status("已停止，键鼠留在 Windows。")
        assert self.phase=="error" and "无法监听" in self.status.get()
        fixture_pairing=self.layout_path.parent/"example-pairing"
        save_layout(self.layout_path,{"pairing":str(fixture_pairing),"future":"keep"})
        save_side(self.layout_path,"right")
        saved=load_layout(self.layout_path)
        assert saved_pair(saved)==("192.168.50.10","192.168.50.20")
        assert saved["pairing"]==str(fixture_pairing) and saved["future"]=="keep"
        again=tk.Toplevel(self.root)
        again.withdraw()
        reopened=UI(again,self.layout_path,offline=True)
        assert reopened.side=="right" and reopened.side_pick.current()==1 and reopened.pairing==fixture_pairing
        assert (reopened.bind.get(),reopened.peer.get())==("192.168.50.10","192.168.50.20")
        self.root.update_idletasks()
        min_w,min_h=self.root.minsize()
        assert self.frame.winfo_reqwidth()<=min_w and self.frame.winfo_reqheight()<=min_h
        self.show_guide()
        assert self.guide_window.title()=="dedge 设置引导"
        self.guide_window.destroy()
        corrupt=self.layout_path.parent/"corrupt.json"
        corrupt.write_text("not json",encoding="utf-8")
        try:
            save_side(corrupt,"left")
        except OSError:
            assert corrupt.read_text(encoding="utf-8")=="not json"
        else:
            raise AssertionError("corrupt settings unexpectedly overwritten")
        self.root.destroy()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--ui-self-test",metavar="DEDGE_MARKER")
    args=parser.parse_args()
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root=tk.Tk()
    if args.ui_self_test:
        root.withdraw()
        with tempfile.TemporaryDirectory(prefix="dedge-ui-check-") as temp:
            sandbox=Path(temp)
            UI(root,sandbox/"layout.json",offline=True,pairing_path=sandbox/"no-pairing").dry_run()
        with open(args.ui_self_test,"x",encoding="utf-8") as marker:
            marker.write("dedge Windows GUI: native layout, mirrored sides, phases, single action, disabled/readonly semantics and failed pairing verified. No network/input.\n")
    else:
        UI(root)
        root.mainloop()


if __name__=="__main__":
    main()
