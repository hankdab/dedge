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
from tkinter import filedialog
from windows_view import Window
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
DEFAULT_DETAIL = "先在 Windows 启用共享，再到 Mac 点「连接到 Windows」。"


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
        self.default_pairing=default_pairing
        self.guide_seen=saved.get("guide_seen") is True
        root.title("dedge")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.status_title = tk.StringVar(value=PHASES["idle"])
        self.status = tk.StringVar(value=DEFAULT_DETAIL)
        self.hint = tk.StringVar()
        old_bind,old_peer=saved_pair(saved)
        self.bind = tk.StringVar(value=old_bind)
        self.peer = tk.StringVar(value=old_peer)

        self.view = Window(self, list(SIDE_LABELS.values()), MODE_LABELS, SOUND_LABELS, SOUND_KEYS)
        self.update_path()
        self.bind.trace_add("write",self.edited_local)
        self.peer.trace_add("write",lambda *_:self.identify(False))
        if not self.offline:
            self.identify(True)
            root.bind("<FocusIn>",lambda e:self.identify(True) if e.widget is root else None,add="+")
        self.set_running(False)
        self.show("idle",self.view.idle_hint())
        root.update_idletasks()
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
            self.status.set(self.view.idle_hint())
        self.last_address_hint=hint
        if self.view.page == "guide":
            self.view.update_guide()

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
            self.show("idle", "显示器和切换快捷键已保存。")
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
            if single and not self.monitor:
                detail = "请先设置并校准主显示器。"
            elif self.view.page == "sharing":
                detail = "选项已保存。请在 Mac 开启相同的共享项。"
            else:
                detail = "已保存。请在 Mac 选择相同的模式和键鼠来源。"
            self.show("idle", detail)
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
        self.view.go("guide")

    def mark_guide_seen(self):
        if self.guide_seen or self.active:
            return
        try:
            save_layout(self.layout_path, {"guide_seen": True})
            self.guide_seen = True
        except OSError:
            self.show("error", "无法保存引导状态。原设置已保留。")

    def show(self,phase,detail):
        self.phase=phase
        self.status_title.set(PHASES[phase])
        self.status.set(detail)
        self.view.update_state()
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
        if self.options.mode == "single":
            self.hint.set(shortcut_text(self.shortcut)+" 切换 · 鼠标和文件都不能越界 · "+
                          ("已校准" if self.monitor else "需先进行往返测试"))
        self.view.draw()

    def update_path(self):
        name=self.pairing.name
        self.pair_label.set(("已选目录："+name[:22]+("…" if len(name)>22 else ""))
                            if self.custom_pairing else "使用默认配对目录")
        self.default_path.state(["!disabled"] if self.custom_pairing and not self.active else ["disabled"])

    def reset_pairing(self):
        if self.active or not self.custom_pairing:
            return
        try:
            save_layout(self.layout_path, {"pairing": None})
        except OSError:
            self.show("error", "默认目录未能保存，继续使用原目录。")
            return
        self.custom_pairing = False
        self.pairing = self.default_pairing
        self.update_path()
        self.show("idle", "已恢复默认配对目录。原配对文件未移动。")

    def valid_addresses(self):
        try:
            bind, peer = map(office_ip, (self.bind.get().strip(), self.peer.get().strip()))
        except (TypeError, ValueError):
            return None
        if bind == peer or any(peer == ip for ip, _ in self.adapters):
            return None
        return bind, peer

    def has_pairing(self):
        return all((self.pairing/name).is_file() for name in ("win.crt", "win.key", "mac.crt"))

    def save_addresses(self, *, starting=False):
        if self.active:
            return None
        if not self.offline:
            self.identify(True)
        pair = self.valid_addresses()
        if pair is None:
            self.view.edit("network")
            self.show("error", "请填写两个不同的局域网 IPv4 地址。Mac 地址不能是本机地址。")
            if not self.bind.get().strip():
                self.local_pick.focus_set()
            return None
        bind, peer = pair
        try:
            save_layout(self.layout_path, {"bind": bind, "peer": peer,
                        "automatic_local": self.automatic_local, "sharing": self.options.fields})
        except OSError:
            self.show("error", "无法保存连接设置。请检查本机文件权限后再试。")
            return None
        if not starting:
            self.show("idle", "地址已保存在本机。连接时会核验配对身份。")
            self.refresh_address_hint()
        return pair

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
            self.show("idle", "已选择配对目录。连接时会核验身份。" if self.has_pairing() else "所选目录缺少配对文件，请重新选择。")

    def set_running(self,yes):
        self.stopping=False
        self.refresh_sharing(yes)
        self.start.state(["disabled"] if yes else ["!disabled"])
        self.stop.state(["!disabled"] if yes else ["disabled"])
        self.pick.state(["disabled"] if yes else ["!disabled"])
        self.default_path.state(["disabled"] if yes or not self.custom_pairing else ["!disabled"])
        self.view.update_state()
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
            self.view.go("devices")
            self.calibrate.focus_set()
            self.show("error","请先校准显示器，确认从 Mac 和 Windows 能双向切回。")
            return
        pair = self.save_addresses(starting=True)
        if pair is None:
            return
        bind, peer = pair
        paths = [self.pairing/f for f in ("win.crt", "win.key", "mac.crt")]
        if not self.has_pairing():
            self.view.go("network")
            self.pick.focus_set()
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
            self.show("paused","共享已停止。可随时重新启用。")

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
                self.show("paused","共享已停止。可随时重新启用。")
        elif self.stopping:
            return
        elif message.startswith("已加密连接"):
            self.show("paired","Mac 已验证。网络质量 · 采样中")
        elif message.startswith("网络质量 · ") and self.phase=="paired":
            self.status.set(message)
        elif message.startswith("模式不符 · "):
            self.show("waiting",message)
        elif message.startswith(("共享提示 · ","显示器 · ")):
            self.feature_note.configure(text=message.split(" · ",1)[-1],wraplength=self.view.px(275))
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
                        self.show("paused","连接已结束，键鼠已回到来源电脑。")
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
        self.show_guide()
        assert self.view.page == "guide" and "配对" in self.view.steps[0].cget("text")
        assert "Command + Shift + G" in self.view.steps[2].cget("text")
        for key in ("network","sharing","devices","guide"):
            self.view.links[key].invoke()
            assert self.view.page == key and self.active is None
        assert load_layout(self.layout_path)["guide_seen"] is True
        reopened.view.go("network")
        reopened.default_path.invoke()
        assert not reopened.custom_pairing and reopened.pairing == reopened.default_pairing
        assert load_layout(self.layout_path)["future"]=="keep"
        reopened.peer.set(reopened.bind.get())
        assert reopened.save_addresses() is None and reopened.phase=="error"
        assert saved_pair(load_layout(self.layout_path))==("192.168.50.10","192.168.50.20")
        reopened.peer.set("192.168.50.30")
        reopened.view.save.invoke()
        assert saved_pair(load_layout(self.layout_path))==("192.168.50.10","192.168.50.30")
        assert reopened.active is None and reopened.phase=="idle"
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
