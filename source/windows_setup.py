"""Single-screen settings. Calibration is always an explicit action while disconnected."""
import queue
import string
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from single_screen import Shortcut
from windows_display import DDC, INPUT_NAMES, calibrate, parse_code


def shortcut_text(shortcut):
    return "+".join([m for m in ("Ctrl","Shift","Alt") if m in shortcut.modifiers]+[shortcut.key])


def code_text(n):
    return next((key for key,value in INPUT_NAMES.items() if n==value),hex(n))


class DisplaySettings:
    def __init__(self,parent,profile,shortcut,save,offline):
        self.dialog=win=tk.Toplevel(parent)
        if offline:
            win.withdraw()
        win.title("单屏切换")
        win.transient(parent)
        self.busy=False
        self.save=save
        self.profile=profile
        self.offline=offline
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.bind("<Escape>",lambda _:self.close())
        panel=ttk.Frame(win,padding=(22,18))
        panel.pack(fill="both",expand=True)
        panel.columnconfigure(1,weight=1)
        ttk.Label(panel,text="共用一台显示器",font=("Microsoft YaHei UI",13,"bold")).grid(row=0,columnspan=2,sticky="w")
        ttk.Label(panel,wraplength=410,text="Windows 保留键鼠和蓝牙音箱。鼠标和文件都不能越界。先在主显示器菜单中开启 DDC/CI，核对实际端口。").grid(row=1,columnspan=2,pady=(5,12),sticky="w")
        self.fields=[]
        for row,(label,code) in enumerate([("Windows 输入",profile.windows if profile else 15),
                                          ("Mac 输入",profile.mac if profile else 18)],2):
            ttk.Label(panel,text=label).grid(row=row,column=0,sticky="w")
            pick=ttk.Combobox(panel,values=list(INPUT_NAMES))
            pick.set(code_text(code))
            pick.grid(row=row,column=1,sticky="ew",pady=3,padx=(12,0))
            self.fields.append(pick)
        ttk.Label(panel,text="切换快捷键").grid(row=4,column=0,sticky="w")
        hotkey=ttk.Frame(panel)
        hotkey.grid(row=4,column=1,sticky="ew",pady=5,padx=(12,0))
        self.mods=ttk.Combobox(hotkey,width=12,state="readonly",values=["Ctrl+Shift","Ctrl+Alt","Shift+Alt"])
        self.mods.set(shortcut_text(shortcut).rsplit("+",1)[0])
        self.mods.pack(side="left")
        self.key=ttk.Combobox(hotkey,width=5,state="readonly",values=[f"F{i}" for i in range(1,12)]+list(string.ascii_uppercase))
        self.key.set(shortcut.key)
        self.key.pack(side="left",padx=(8,0))
        self.note=tk.StringVar(value="可按显示器手册输入自定义代码，如 0x12。F12 始终收回键鼠。")
        ttk.Label(panel,textvariable=self.note,wraplength=410).grid(row=5,columnspan=2,sticky="w",pady=(7,15))
        self.test=ttk.Button(panel,text="测试往返切换…",command=self.test_switch)
        self.test.grid(row=6,column=0,sticky="w")
        self.apply=ttk.Button(panel,text="保存",command=self.commit)
        self.apply.grid(row=6,column=1,sticky="e")
        if not offline:
            win.grab_set()
            self.fields[0].focus_set()

    def close(self):
        if not self.busy:
            self.dialog.destroy()

    def commit(self):
        if self.busy:
            return
        try:
            shortcut=Shortcut(frozenset(self.mods.get().split("+")),self.key.get())
            codes=[parse_code(pick.get()) for pick in self.fields]
        except ValueError:
            self.note.set("请检查两个接口代码和快捷键。")
            return
        if not self.profile or not self.profile.automatic or codes!=[self.profile.windows,self.profile.mac]:
            self.note.set("需要先成功测试 Windows → Mac → Windows，才能开启单屏切换。")
            return
        if self.save(self.profile,shortcut):
            self.close()
        else:
            self.note.set("无法保存设置，请检查本机文件权限。")

    def test_switch(self):
        if self.offline or self.busy:
            return
        try:
            win,mac=(parse_code(pick.get()) for pick in self.fields)
            if win==mac:
                raise ValueError
        except ValueError:
            self.note.set("请选择两个不同的显示器输入源。")
            return
        if not messagebox.askokcancel("开始显示器测试？",
            "测试会实际切换主显示器到 Mac，再尝试自动返回 Windows。请先确认 Mac 正在输出画面，且你能用显示器上的按键手动切回。测试不转发键鼠或声音。",parent=self.dialog):
            return
        self.busy=True
        self.note.set("正在测试并核对回读。若画面没有切回，请用显示器按键选择 Windows。")
        for item in [*self.fields,self.test,self.apply,self.mods,self.key]:
            item.state(["disabled"])
        result=queue.SimpleQueue()

        def work():
            try:
                result.put(calibrate(DDC(),win,mac))
            except Exception:
                result.put(None)

        def observe():
            if result.empty():
                self.dialog.after(120,observe)
                return
            self.busy=False
            for item in [*self.fields,self.test,self.apply,self.mods,self.key]:
                item.state(["!disabled"])
            verified=result.get()
            if verified and messagebox.askyesno("确认画面","刚才是否看到了 Mac 画面，并且自动回到了 Windows？",parent=self.dialog):
                self.profile=verified
                self.note.set("来回切换均已确认。保存后可在两端选择单屏模式。")
            else:
                self.profile=None
                self.note.set("未确认双向切换。请核对接口和 DDC/CI，必要时用显示器按键切回 Windows。")
        threading.Thread(target=work,daemon=False).start()
        self.dialog.after(120,observe)
