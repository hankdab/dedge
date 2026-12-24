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
import local_ipv4
from session import Options
from windows_display import load_profile, load_shortcut, as_settings
from windows_setup import DisplaySettings, shortcut_text

MODE_LABELS=("双屏 · Windows 键鼠","双屏 · Mac 键鼠","单屏 · Windows 键鼠")
SOUND_LABELS=("声音关闭","Mac → Windows","Windows → Mac")
SOUND_KEYS=("off","mac","windows")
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
DEFAULT_DETAIL = "本机地址自动识别。首次填写对端地址，在两端选择相同的共享模式。"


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
        self.automatic_local=saved.get("automatic_local") is not False
        self.adapters=[]
        self.auto_writing=False
        self.last_address_hint=None
        self.options=Options.from_saved(saved.get("sharing"))
        self.monitor=load_profile(saved.get("monitor"))
        self.shortcut=load_shortcut(saved.get("shortcut"))
        self.display_dialog=None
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
        ttk.Label(frame,text="v0.4 候选").grid(row=0,column=1,sticky="e")
        ttk.Label(frame,text="消除边界，一套键鼠，两台电脑").grid(row=1,column=0,columnspan=2,sticky="w",pady=(0,11))
        ttk.Label(frame,textvariable=self.status_title,font=("Microsoft YaHei UI",12,"bold")).grid(row=2,column=0,columnspan=2,sticky="w")
        self.status_view=ttk.Label(frame,textvariable=self.status,wraplength=500)
        self.status_view.grid(row=3,column=0,columnspan=2,sticky="w",pady=(2,12))
        ttk.Separator(frame).grid(row=4,column=0,columnspan=2,sticky="ew")

        title(frame,"共享模式").grid(row=5,column=0,sticky="w",pady=(10,6))
        self.mode=ttk.Combobox(frame,values=MODE_LABELS,state="readonly",width=23)
        self.mode.current(2 if self.options.mode=="single" else 1 if self.options.source=="mac" else 0)
        self.mode.grid(row=5,column=1,sticky="ew",padx=(14,0),pady=(9,6))
        self.mode.bind("<<ComboboxSelected>>",self.change_sharing)
        self.diagram=tk.Canvas(frame,height=round(65*self.display_scale),bg=self.surface,highlightthickness=1,highlightbackground="#87948f",takefocus=False)
        self.diagram.grid(row=6,column=0,columnspan=2,sticky="ew")
        self.diagram.bind("<Configure>",lambda _:self.draw_diagram())
        self.hint_view=ttk.Label(frame,textvariable=self.hint,wraplength=500)
        self.hint_view.grid(row=7,column=0,columnspan=2,sticky="w",pady=(5,5))
        self.arrangement=ttk.Label(frame,text="Mac 的位置")
        self.arrangement.grid(row=8,column=0,sticky="w",pady=3)
        self.calibrate=ttk.Button(frame,text="设置显示器和快捷键…",command=self.configure_display)
        self.calibrate.grid(row=8,column=1,sticky="ew",padx=(14,0),pady=3)
        self.side_pick=ttk.Combobox(frame,values=list(SIDE_LABELS.values()),state="readonly")
        self.side_pick.current(SIDES.index(self.side))
        self.side_pick.grid(row=8,column=1,sticky="ew",padx=(14,0),pady=3)
        self.side_pick.bind("<<ComboboxSelected>>",self.change_side)

        title(frame,"共享设置").grid(row=9,column=0,sticky="w",pady=(12,4))
        ttk.Button(frame,text="设置引导…",command=self.show_guide).grid(row=9,column=1,sticky="e",pady=(8,4))
        self.entries=[]
        for row,(label,variable) in enumerate((("本机 Windows IPv4",self.bind),("指定 Mac IPv4",self.peer)),start=10):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky="w",pady=3)
            if row==10:
                local=ttk.Frame(frame)
                local.grid(row=row,column=1,sticky="ew",padx=(14,0),pady=3)
                field=ttk.Combobox(local,textvariable=variable,width=16)
                field.pack(side="left",fill="x",expand=True)
                self.detect=ttk.Button(local,text="自动识别",command=self.detect_local)
                self.detect.pack(side="left",padx=(6,0))
                self.entries.append(self.detect)
                self.local_pick=field
            else:
                field=ttk.Entry(frame,textvariable=variable)
                field.grid(row=row,column=1,sticky="ew",padx=(14,0),pady=3)
            self.entries.append(field)
        self.bind.trace_add("write",self.edited_local)
        self.peer.trace_add("write",lambda *_:self.identify(False))
        if not self.offline:
            self.identify(True)
            root.bind("<FocusIn>",lambda e:self.identify(True) if e.widget is root else None,add="+")
        self.pair_label=tk.StringVar()
        self.update_path()
        tools=ttk.Frame(frame)
        tools.grid(row=12,column=0,columnspan=2,sticky="ew",pady=(6,11))
        self.pick=ttk.Button(tools,text="选择配对目录…",command=self.select)
        self.pick.pack(side="left",padx=(0,11))
        ttk.Label(tools,textvariable=self.pair_label).pack(side="left")
        share=ttk.Frame(frame)
        share.grid(row=13,column=0,columnspan=2,sticky="ew",pady=(0,9))
        self.clip=tk.BooleanVar(value=self.options.clipboard)
        self.files=tk.BooleanVar(value=self.options.files)
        self.clip_box=ttk.Checkbutton(share,text="剪贴板",variable=self.clip,command=self.change_sharing)
        self.file_box=ttk.Checkbutton(share,text="拖文件",variable=self.files,command=self.change_sharing)
        self.clip_box.pack(side="left",padx=(0,12))
        self.file_box.pack(side="left")
        self.sound=ttk.Combobox(share,values=SOUND_LABELS,state="readonly",width=17)
        self.sound.current(SOUND_KEYS.index(self.options.sound))
        self.sound.pack(side="right")
        ttk.Label(share,text="系统声音").pack(side="right",padx=8)
        self.sound.bind("<<ComboboxSelected>>",self.change_sharing)
        ttk.Separator(frame).grid(row=14,column=0,columnspan=2,sticky="ew")

        footer=ttk.Frame(frame)
        footer.grid(row=15,column=0,columnspan=2,sticky="ew",pady=(9,0))
        footer.columnconfigure(0,weight=1)
        self.escape=title(footer,"F12  返回 Windows")
        self.escape.grid(row=0,column=0,sticky="w")
        self.feature_note=ttk.Label(footer,text="共享功能需两端同时开启")
        self.feature_note.grid(row=1,column=0,sticky="w",pady=(1,0))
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
        if not offline:
            self.refresh_address_hint()
            root.after(4000,self.check_network)
        if not offline and saved.get("guide_seen") is not True and not old_peer:
            root.after_idle(self.show_guide)

    def check_network(self):
        if self.active is None and not self.offline and self.root.focus_displayof() is not None:
            links=local_ipv4.interfaces()
            if self.adapters!=links:
                self.adapters=links
                self.local_pick.configure(values=sorted({ip for ip,_ in links}))
                self.identify(False)
        self.root.after(4000,self.check_network)

    def refresh_address_hint(self):
        if self.active or self.phase!="idle":
            return
        hint=local_ipv4.hint(self.adapters,self.bind.get().strip(),self.peer.get().strip())
        if hint:
            self.status.set(hint)
        elif self.status.get()==self.last_address_hint:
            self.status.set(DEFAULT_DETAIL)
        self.last_address_hint=hint

    def edited_local(self,*_):
        if not self.auto_writing:
            self.automatic_local=False
            self.refresh_address_hint()

    def identify(self,refresh):
        if self.active:
            return
        if refresh:
            if not self.offline:
                self.adapters=local_ipv4.interfaces()
            self.local_pick.configure(values=sorted({ip for ip,_ in self.adapters}))
        if self.automatic_local:
            self.auto_writing=True
            try:
                self.bind.set(local_ipv4.choose(self.adapters,self.peer.get().strip()) or "")
            finally:
                self.auto_writing=False
        self.refresh_address_hint()

    def detect_local(self):
        if self.active:
            return
        self.automatic_local=True
        self.identify(True)
        self.show("idle","已自动填写本机 IPv4。" if self.bind.get() else
                  "请填写对端地址或选择本机网卡。" if self.adapters else "未识别到可用地址，请手动填写。")
        self.refresh_address_hint()

    def configure_display(self):
        if self.active:
            return
        if self.display_dialog and self.display_dialog.dialog.winfo_exists():
            self.display_dialog.dialog.lift()
            return
        def save(profile,shortcut):
            try:
                save_layout(self.layout_path,as_settings(profile,shortcut))
            except OSError:
                return False
            self.monitor,self.shortcut=profile,shortcut
            self.draw_diagram()
            return True
        self.display_dialog=DisplaySettings(self.root,self.monitor,self.shortcut,save,self.offline)

    def change_sharing(self,event=None):
        if self.active:
            return
        single=self.mode.current()==2
        options=Options("mac" if self.mode.current()==1 else "windows","single" if single else "dual",
                        bool(self.clip.get()),"off" if single and self.sound.current()==2 else SOUND_KEYS[self.sound.current()],
                        bool(self.files.get()) and not single)
        try:
            save_layout(self.layout_path,{"sharing":options.fields})
            self.options=options
            self.show("idle","请先设置并校准主显示器。" if single and not self.monitor else "两端请使用相同的模式和键鼠来源。")
        except OSError:
            self.show("error","未能保存共享选项，已恢复原设置。")
        self.set_running(False)

    def refresh_sharing(self,running):
        s=self.options
        single=s.mode=="single"
        self.mode.current(2 if single else 1 if s.source=="mac" else 0)
        self.sound.configure(values=SOUND_LABELS[:2] if single else SOUND_LABELS)
        self.sound.current(SOUND_KEYS.index(s.sound))
        self.clip.set(s.clipboard);self.files.set(s.files)
        for pick in [self.mode,self.sound]:
            pick.state(["disabled","!readonly"] if running else ["!disabled","readonly"])
        for control in [self.clip_box,self.calibrate]:
            control.state(["disabled"] if running else ["!disabled"])
        self.file_box.state(["disabled"] if running or single else ["!disabled"])
        self.escape.configure(text="F12  返回 Mac" if s.source=="mac" else "F12  返回 Windows")
        self.feature_note.configure(text="停止后可更改设置" if running else "共享功能需两端同时开启")
        self.arrangement.configure(text="单屏切换" if single else "Mac 的位置")
        if single:
            self.side_pick.grid_remove()
            self.calibrate.grid()
        else:
            self.calibrate.grid_remove()
            self.side_pick.grid()


    def show_guide(self):
        if self.guide_window and self.guide_window.winfo_exists():
            self.guide_window.lift()
            return
        guide=tk.Toplevel(self.root)
        if self.offline:
            guide.withdraw()
        guide.title("dedge 设置引导")
        guide.transient(self.root)
        self.guide_window=guide
        inside=ttk.Frame(guide,padding=18)
        inside.pack(fill="both",expand=True)
        ttk.Label(inside,text="第一次共享键鼠",font=("Microsoft YaHei UI",12,"bold")).pack(anchor="w",pady=(0,8))
        for step in (
            "1. 本机地址会自动识别，首次填写对端地址。多网卡时可从列表选。",
            "2. 两端选择相同的模式和键鼠来源。双屏设置左右位置，单屏请先校准显示器。",
            "3. 在 Mac 的「设备控制和数据访问」授权 dedge，用 Mac 键鼠时还需要输入监控。",
            "4. Windows 启用共享，Mac 连接。双屏可推过边缘，单屏只用快捷键。F12 返回键鼠所在电脑。",
            "5. 剪贴板、文件和系统声音需两端分别开启，声音方向要一致。",
        ):
            ttk.Label(inside,text=step,wraplength=430).pack(anchor="w",pady=(0,6))
        def dismiss():
            try:
                save_layout(self.layout_path,{"guide_seen":True})
            except OSError:
                self.show("error","无法保存引导状态。")
            guide.destroy()
        guide.protocol("WM_DELETE_WINDOW",dismiss)
        guide.bind("<Escape>",lambda _:dismiss())
        close=ttk.Button(inside,text="知道了",command=dismiss)
        close.pack(anchor="e",pady=(6,0))
        if not self.offline:
            guide.grab_set()
            close.focus_set()


    def fit_messages(self,event):
        width=max(275,event.width-52)
        for label in (self.status_view,self.hint_view):
            if label.winfo_pixels(str(label.cget("wraplength"))) != width:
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
        if self.options.source=="mac":
            self.hint.set("从 Mac "+("右缘" if mac_left else "左缘")+"进入 Windows，Windows "+
                          ("左缘" if mac_left else "右缘")+"返回 Mac。")
        c=self.diagram
        c.delete("all")
        width=max(c.winfo_width(),260)
        k=self.display_scale
        y=16*k
        if self.options.mode=="single":
            self.hint.set(shortcut_text(self.shortcut)+" 切换 · 鼠标和文件都不能越界 · "+
                          ("已校准" if self.monitor else "需先进行往返测试"))
            c.create_rectangle(width/2-28*k,7*k,width/2+28*k,36*k,outline=self.ink,width=2)
            c.create_line(width/2,36*k,width/2,41*k,fill=self.ink,width=2)
            c.create_text(width/2,52*k,text="Windows   /   Mac    ·    共用一台显示器",fill=self.ink,font=("Microsoft YaHei UI",9))
            return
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
            c.create_text(x,y+36*k,text="键鼠来源" if is_mac==(self.options.source=="mac") else "接收键鼠",anchor="n",fill=self.ink,font=("Microsoft YaHei UI",8))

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
        self.refresh_sharing(yes)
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
        if self.options.mode=="single" and not self.monitor:
            self.show("error","请先校准显示器，确认从 Mac 和 Windows 能双向切回。")
            return
        if not self.offline:
            self.identify(True)
        try:
            bind,peer=map(office_ip,(self.bind.get().strip(),self.peer.get().strip()))
            if bind==peer or any(peer==ip for ip,_ in self.adapters):
                raise ValueError
        except ValueError:
            self.show("error","请填写两个不同的局域网 IPv4 地址，再启用共享。")
            return
        try:
            save_layout(self.layout_path,{"bind":bind,"peer":peer,"automatic_local":self.automatic_local,
                                            "sharing":self.options.fields})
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
        args=SimpleNamespace(bind=bind,peer=peer,cert=cert,key=key,peer_cert=peer_cert,check_native=False,side=self.side,options=self.options,
                             monitor=self.monitor,shortcut=self.shortcut,hwnd=self.root.winfo_id())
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
        if self.display_dialog and self.display_dialog.busy:
            return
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
        elif message.startswith("模式不符 · "):
            self.show("waiting",message)
        elif message.startswith(("共享提示 · ","显示器 · ")):
            self.feature_note.configure(text=message.split(" · ",1)[-1],wraplength=290)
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
        self.adapters=[("192.168.50.10",24)]
        self.detect_local()
        assert self.bind.get()=="192.168.50.10"
        self.peer.set("192.168.50.20")
        original=load_layout(self.layout_path)
        old_pairing=self.pairing
        self.adapters=[("192.168.1.10",24)];self.identify(True)
        assert self.bind.get()=="192.168.1.10" and "不在同一网段" in self.status.get()
        assert self.peer.get()=="192.168.50.20" and self.active is None
        assert self.pairing==old_pairing and original==load_layout(self.layout_path)
        self.adapters=[];self.identify(True)
        assert not self.bind.get() and "未识别" in self.status.get()
        self.adapters=[("192.168.50.10",24)];self.identify(True)
        assert self.bind.get()=="192.168.50.10" and self.last_address_hint is None
        self.peer.set("")
        self.adapters.append(("10.1.2.3",24))
        self.detect_local()
        assert not self.bind.get()
        self.peer.set("10.1.2.8")
        assert self.bind.get()=="10.1.2.3"
        self.bind.set("192.168.50.10");self.identify(True)
        assert self.bind.get()=="192.168.50.10"
        self.peer.set("");self.adapters=[]
        self.mode.current(1);self.clip.set(True);self.files.set(True);self.sound.current(2)
        self.change_sharing()
        assert self.options==Options("mac","dual",True,"windows",True)
        assert self.hint.get().startswith("从 Mac 右缘")
        self.mode.current(2);self.change_sharing()
        assert not self.options.files and self.options.sound=="off" and self.file_box.instate(["disabled"])
        assert "不能越界" in self.hint.get()
        self.enable()
        assert self.phase=="error" and "校准" in self.status.get()
        self.configure_display()
        self.display_dialog.test_switch()
        assert not self.display_dialog.busy
        self.display_dialog.close()
        self.mode.current(0);self.clip.set(False);self.change_sharing()
        assert self.options==Options()
        assert load_layout(self.layout_path)["sharing"]==self.options.fields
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
        self.handle_status("无法监听：请核对 Windows 局域网 IP，或检查端口是否已占用。")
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
        errors=[]
        root.report_callback_exception=lambda kind,value,tb:errors.append(value)
        root.withdraw()
        with tempfile.TemporaryDirectory(prefix="dedge-ui-check-") as temp:
            sandbox=Path(temp)
            UI(root,sandbox/"layout.json",offline=True,pairing_path=sandbox/"no-pairing").dry_run()
        if errors:
            raise errors[0]
        with open(args.ui_self_test,"x",encoding="utf-8") as marker:
            marker.write("dedge Windows GUI: native layout, mirrored sides, phases, single action, disabled/readonly semantics and failed pairing verified. No network/input.\n")
    else:
        UI(root)
        root.mainloop()


if __name__=="__main__":
    main()
