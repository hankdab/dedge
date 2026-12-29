"""Windows presentation layer. No device control, clipboard access or network I/O."""
import ctypes
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk

import windows_art as art

INK = "#182740"
NOTE = "#52637B"
LINE = "#DCE3EF"
ACTIVE = "#244CCC"
PANEL = "#F4F7FC"
STAGE = "#EFF4FC"
WHITE = "#FFFFFF"
FONT = "Microsoft YaHei UI"
PAGES = (("devices", "设备布局"), ("network", "连接设置"), ("sharing", "共享选项"), ("guide", "设置引导"))
TITLES = dict(PAGES)
PHASE_COLOR = {"idle": NOTE, "error": "#AB3628", "paired": "#087955",
               "waiting": ACTIVE, "paused": "#895D0F"}


class Theme:
    def __init__(self, root, scale):
        self.root = root
        self.scale = scale
        self.images = {}
        self.icon = self.image("logo", art.logo(self.px(36)))
        if root.tk.call("tk", "windowingsystem") == "win32":
            # The native .ico supplies independent small and large icons to Windows
            # and establishes a default for every setup and confirmation window.
            root.iconbitmap(default=str(art.icon_path()))
            root.iconbitmap(str(art.icon_path()))
        else:
            root.iconphoto(True, self.icon)
        style = self.style = ttk.Style(root)
        style.theme_use("clam")
        font = (FONT, 10)
        root.option_add("*TCombobox*Listbox.font", font)
        root.option_add("*TCombobox*Listbox.selectBackground", "#E3ECFF")
        root.option_add("*TCombobox*Listbox.selectForeground", INK)
        style.configure(".", background=WHITE, foreground=INK, font=font, bordercolor=LINE,
                        selectbackground=ACTIVE, selectforeground=WHITE)
        style.configure("Line.TFrame", background=LINE)
        style.configure("Note.TLabel", foreground=NOTE, font=(FONT, 9))
        style.configure("Heavy.TLabel", font=(FONT, 10, "bold"))
        style.configure("Page.TLabel", font=(FONT, 16, "bold"))
        style.configure("Rail.TFrame", background=PANEL)
        style.configure("Rail.TLabel", background=PANEL, foreground=NOTE, font=(FONT, 9))
        style.configure("Brand.TLabel", background=PANEL, font=("Segoe UI", 19, "bold"))
        for name in ("TCombobox", "TEntry"):
            style.configure(name, background=WHITE, fieldbackground=WHITE, foreground=INK,
                            lightcolor=WHITE, darkcolor=WHITE, bordercolor="#B7C4D7",
                            arrowcolor=NOTE, arrowsize=self.px(15), padding=(self.px(8), self.px(6)))
            style.map(name, foreground=[("disabled", "#78879A"), ("readonly", INK)],
                      bordercolor=[("focus", ACTIVE), ("active", "#788DA9")],
                      background=[("disabled", PANEL), ("readonly", WHITE)],
                      fieldbackground=[("disabled", PANEL), ("readonly", WHITE)],
                      selectbackground=[("readonly", WHITE), ("focus", ACTIVE), ("!focus", WHITE)],
                      selectforeground=[("readonly", INK), ("focus", WHITE), ("!focus", INK)])
        self.button("TButton", WHITE, "#B9C5D6", "#F1F5FD", "#E1EAFE", INK)
        self.button("Primary.TButton", "#2856D7", "#254FCA", "#214AC0", "#153DA9", WHITE, large=True)
        self.button("Stop.TButton", "#B53A34", "#A6332E", "#A32F2A", "#862520", WHITE, large=True)
        self.button("Nav.TButton", PANEL, PANEL, "#E9EFFA", "#DCE7FF", NOTE, nav=True)
        self.button("Active.TButton", "#E3ECFF", "#E3ECFF", "#DCE7FF", "#D4E2FF", ACTIVE, nav=True)
        for page, _ in PAGES:
            for state, color in (("active", ACTIVE), ("idle", NOTE)):
                self.image((page, state), art.glyph(page, color, scale))
        for kind in ("Mac", "Windows", "Shared"):
            self.image(kind, art.device(kind, scale))
        self.switch_style()

    def px(self, n):
        return round(n * self.scale)

    def image(self, name, data):
        self.images[name] = ImageTk.PhotoImage(data, master=self.root)
        return self.images[name]

    def button(self, name, fill, edge, hover, pressed, ink, nav=False, large=False):
        style = self.style
        el = "Dedge." + name + ".edge"

        def tile(color, outline, weight=1):
            key = (color, outline, weight)
            if key not in self.images:
                self.image(key, art.field(color, outline, self.scale, thick=weight))
            return self.images[key]

        style.element_create(el, "image", tile(fill, edge),
                             ("disabled", tile("#F0F3F8", LINE)),
                             ("pressed", tile(pressed, pressed)),
                             ("focus", tile(fill, "#102963" if ink == WHITE else "#3E65E2", 2)),
                             ("active", tile(hover, hover if nav or large else edge)),
                             border=self.px(9), padding=0, sticky="nswe")
        style.layout(name, [(el, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.label", {"sticky": "nswe"})]})]})])
        style.configure(name, foreground=ink, anchor="w" if nav else "center",
                        font=(FONT, 10, "bold" if large or name == "Active.TButton" else "normal"),
                        width=-1, padding=(self.px(18 if large else 12), self.px(10 if nav or large else 6)))
        style.map(name, foreground=[("disabled", "#7D899C")])

    def switch_style(self):
        style = self.style
        for on in (False, True):
            for disabled in (False, True):
                self.image(("switch", on, disabled), art.track(on, disabled, self.scale))
        def track(on, disabled=False):
            return self.images["switch", on, disabled]
        style.element_create("Dedge.switch", "image", track(False),
                             ("disabled", "selected", track(True, True)),
                             ("disabled", track(False, True)), ("selected", track(True)), sticky="e")
        style.layout("Switch.TCheckbutton", [("Checkbutton.focus", {"sticky": "nswe", "children": [
            ("Dedge.switch", {"side": "right", "sticky": "e"}), ("Checkbutton.padding",
              {"sticky": "nswe", "children": [("Checkbutton.label", {"sticky": "w"})]})]})])
        style.configure("Switch.TCheckbutton", background=WHITE, foreground=INK,
                        padding=(0, self.px(5)), font=(FONT, 10, "bold"), focuscolor=ACTIVE)
        style.map("Switch.TCheckbutton", background=[("active", WHITE)],
                  foreground=[("disabled", "#778498"), ("active", ACTIVE)])


def work_area():
    from ctypes.wintypes import RECT
    area = RECT()
    if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
        return (area.left, area.top, area.right - area.left, area.bottom - area.top)
    return (0, 0, ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1))


class Window:
    """Keeps the shared status, primary action and escape key visible on every page."""

    def __init__(self, app, side_names, modes, sounds, sound_keys):
        self.app = a = app
        a.view = self
        root = a.root
        owner = root._root()
        if not hasattr(owner, "_dedge_theme"):
            owner._dedge_theme = Theme(owner, a.display_scale)
        self.theme = owner._dedge_theme
        self.px = p = self.theme.px
        self.images = self.theme.images
        self.pages = {}
        self.links = {}
        self.page = ""
        self.seen = False
        self.root = root
        root.configure(background=WHITE)
        a.frame = frame = ttk.Frame(root)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(2, weight=1)
        frame.rowconfigure(0, weight=1)

        left, top, aw, ah = work_area()
        # Keep the user's font and DPI settings. Reclaim space from navigation
        # when a short work area cannot accommodate the full two-column window.
        compact = self.compact = aw < p(720)
        if compact:
            for style in ("Nav.TButton", "Active.TButton"):
                self.theme.style.configure(style, anchor="center", padding=(p(4), p(4)))
        margins = (6, 12, 6, 8) if compact else (14, 23, 14, 16)
        rail = ttk.Frame(frame, style="Rail.TFrame", padding=tuple(map(p, margins)))
        rail.grid(row=0, column=0, sticky="nswe")
        rail.columnconfigure(0, weight=1, minsize=p(56 if compact else 144))
        rail.rowconfigure(5, weight=1)
        brand = ttk.Label(rail, text="" if compact else "  dedge", style="Brand.TLabel",
                          image=self.theme.icon, compound="left")
        brand.grid(row=0, column=0, sticky="" if compact else "w",
                   padx=0 if compact else p(7), pady=(0, p(12 if compact else 28)))
        for i, (key, label) in enumerate(PAGES, start=1):
            caption = ("布局", "连接", "共享", "引导")[i-1] if compact else "   " + label
            button = ttk.Button(rail, text=caption, image=self.images[key, "idle"],
                                compound="top" if compact else "left", style="Nav.TButton",
                                command=lambda key=key: self.go(key))
            button.grid(row=i, column=0, sticky="ew", pady=p(2 if compact else (3 if i != 4 else 8)))
            self.links[key] = button
            root.bind(f"<Alt-Key-{i}>", lambda _, key=key: self.go(key))
        version = ttk.Label(rail, text="0.4.13" if compact else "dedge  0.4.13", style="Rail.TLabel")
        version.grid(row=6, sticky="" if compact else "w", padx=0 if compact else p(10))
        ttk.Frame(frame, width=1, style="Rail.TFrame").grid(row=0, column=1, sticky="ns")
        main = ttk.Frame(frame)
        main.grid(row=0, column=2, sticky="nswe")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)
        inset = self.inset = p(14 if compact else 28)
        head = ttk.Frame(main)
        head.grid(row=0, sticky="ew", padx=inset, pady=(p(20), p(17)))
        head.columnconfigure(0, weight=1)
        self.title = ttk.Label(head, style="Page.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        self.state = ttk.Label(head, textvariable=a.status_title, style="Heavy.TLabel")
        self.state.grid(row=0, column=1, sticky="e")
        a.status_view = ttk.Label(head, textvariable=a.status, style="Note.TLabel", wraplength=p(466))
        a.status_view.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(p(6), 0))

        # On low-resolution displays only the content scrolls, never the stop button.
        host = ttk.Frame(main)
        host.grid(row=1, sticky="nswe")
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)
        self.viewport = tk.Canvas(host, width=p(444), height=p(260), bg=WHITE, highlightthickness=0,
                                  borderwidth=0, takefocus=False, yscrollincrement=p(12))
        self.viewport.grid(row=0, column=0, sticky="nswe")
        self.bar = ttk.Scrollbar(host, orient="vertical", command=self.viewport.yview, takefocus=False)
        self.viewport.configure(yscrollcommand=self.bar.set)
        self.viewport.bind("<Configure>", self.resize)
        for key, _ in PAGES:
            page = ttk.Frame(self.viewport, padding=(inset, 0, inset, p(8)))
            page.columnconfigure(0, weight=1)
            self.pages[key] = page
            page.bind("<Configure>", self.layout)

        self.device_page(side_names, modes)
        self.network_page()
        self.sharing_page(sounds, sound_keys)
        for box in (a.local_pick, a.mode, a.side_pick, a.sound):
            box.bind("<MouseWheel>", self.scroll_combo)
        self.guide_page()
        self.footer(main, inset)
        self.frame_id = self.viewport.create_window(0, 0, anchor="nw", window=self.pages["devices"])
        self.go("devices")
        root.bind("<F1>", lambda _: self.go("guide"))
        root.bind("<MouseWheel>", self.wheel, add="+")
        root.bind("<FocusIn>", self.reveal, add="+")
        root.bind("<Escape>", lambda _: self.go("devices") if self.page == "guide" else None)
        root.bind("<Return>", self.activate_button, add="+")
        root.update_idletasks()
        w = min(p(760), aw - p(16 if compact else 30))
        h = min(p(560), ah - p(42 if compact else 52))
        root.minsize(min(p(690), w), min(p(454), h))
        root.geometry(f"{w}x{h}+{max(0, left + (aw-w)//2)}+{max(0, top + (ah-h-p(36))//2)}")

    def activate_button(self, event):
        if isinstance(event.widget, ttk.Button) and event.widget.instate(["!disabled"]):
            event.widget.invoke()
            return "break"

    def device_page(self, sides, modes):
        a, p, page = self.app, self.px, self.pages["devices"]
        a.diagram = tk.Canvas(page, width=p(315 if self.compact else 380), height=p(166), bg=WHITE, bd=0,
                              highlightthickness=0, takefocus=False)
        a.diagram.grid(row=0, sticky="ew")
        a.diagram.bind("<Configure>", lambda _: a.draw_diagram())
        a.hint_view = ttk.Label(page, textvariable=a.hint, style="Note.TLabel",
                                wraplength=p(440), anchor="center", justify="center")
        a.hint_view.grid(row=1, sticky="ew", pady=(p(10), p(18)))
        controls = ttk.Frame(page)
        controls.grid(row=2, sticky="ew")
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(0, minsize=p(104 if self.compact else 126))
        ttk.Label(controls, text="共享模式", style="Heavy.TLabel").grid(row=0, column=0, sticky="w")
        a.mode = ttk.Combobox(controls, values=modes, width=20, font=(FONT, 10), state="readonly")
        a.mode.grid(row=0, column=1, sticky="ew")
        a.mode.bind("<<ComboboxSelected>>", a.change_sharing)
        a.arrangement = ttk.Label(controls, text="Mac 的位置", style="Heavy.TLabel")
        a.arrangement.grid(row=1, column=0, sticky="w", pady=(p(14), 0))
        a.calibrate = ttk.Button(controls, text="设置显示器和快捷键…", command=a.configure_display)
        a.side_pick = ttk.Combobox(controls, values=sides, state="readonly", width=20, font=(FONT, 10))
        for widget in (a.calibrate, a.side_pick):
            widget.grid(row=1, column=1, sticky="ew", pady=(p(14), 0))
        a.side_pick.current(0 if a.side == "left" else 1)
        a.side_pick.bind("<<ComboboxSelected>>", a.change_side)
        self.services = ttk.Label(page, style="Note.TLabel", wraplength=p(435))
        self.services.grid(row=3, sticky="w", pady=(p(16), 0))

    def network_page(self):
        a, p, page = self.app, self.px, self.pages["network"]
        ttk.Label(page, text="本机 Windows IPv4", style="Heavy.TLabel").grid(row=0, sticky="w")
        line = ttk.Frame(page)
        line.grid(row=1, sticky="ew", pady=(p(7), p(4)))
        line.columnconfigure(0, weight=1)
        a.local_pick = ttk.Combobox(line, textvariable=a.bind, width=16, font=("Segoe UI", 11))
        a.local_pick.grid(row=0, column=0, sticky="ew")
        a.detect = ttk.Button(line, text="自动识别", command=a.detect_local)
        a.detect.grid(row=0, column=1, sticky="e", padx=(p(10), 0))
        self.local_note = ttk.Label(page, style="Note.TLabel", text="把这个地址填到 Mac 的「Windows IPv4」。")
        self.local_note.grid(row=2, sticky="w")
        ttk.Label(page, text="对端 Mac IPv4", style="Heavy.TLabel").grid(row=3, sticky="w", pady=(p(18), 0))
        self.peer_entry = ttk.Entry(page, textvariable=a.peer, width=18, font=("Segoe UI", 11))
        self.peer_entry.grid(row=4, sticky="ew", pady=(p(7), p(4)))
        ttk.Label(page, text="从 Mac 的 dedge 窗口查看「本机 Mac IPv4」。",
                  style="Note.TLabel").grid(row=5, sticky="w")
        self.save = ttk.Button(page, text="保存地址", command=a.save_addresses)
        self.save.grid(row=6, sticky="e", pady=(p(10), p(12)))
        ttk.Frame(page, height=1, style="Line.TFrame").grid(row=7, sticky="ew")
        tools = ttk.Frame(page)
        tools.grid(row=8, sticky="ew", pady=(p(14), 0))
        tools.columnconfigure(0, weight=1)
        ttk.Label(tools, text="配对文件", style="Heavy.TLabel").grid(row=0, column=0, sticky="w")
        a.pair_label = tk.StringVar()
        ttk.Label(tools, textvariable=a.pair_label, wraplength=p(220),
                  style="Note.TLabel").grid(row=1, column=0, sticky="w", pady=(p(4), 0))
        a.default_path = ttk.Button(tools, text="恢复默认", command=a.reset_pairing)
        a.default_path.grid(row=0, rowspan=2, column=1, padx=(0, p(7)))
        a.pick = ttk.Button(tools, text="选择目录…", command=a.select)
        a.pick.grid(row=0, rowspan=2, column=2, sticky="e")
        a.entries = [a.local_pick, a.detect, self.peer_entry, self.save]

    def sharing_page(self, sounds, sound_keys):
        a, p, page = self.app, self.px, self.pages["sharing"]
        a.clip = tk.BooleanVar(value=a.options.clipboard)
        a.files = tk.BooleanVar(value=a.options.files)
        a.clip_box = ttk.Checkbutton(page, text="同步剪贴板", variable=a.clip, style="Switch.TCheckbutton",
                                     command=a.change_sharing)
        a.file_box = ttk.Checkbutton(page, text="跨屏拖文件", variable=a.files, style="Switch.TCheckbutton",
                                     command=a.change_sharing)
        a.clip_box.grid(row=0, sticky="ew")
        ttk.Label(page, text="同步连接后新复制的文字和图片，包括截图。",
                  style="Note.TLabel", wraplength=p(420)).grid(row=1, sticky="w", pady=(p(3), 0))
        ttk.Frame(page, height=1, style="Line.TFrame").grid(row=2, sticky="ew", pady=p(16))
        a.file_box.grid(row=3, sticky="ew")
        self.file_detail = ttk.Label(page, style="Note.TLabel", wraplength=p(420))
        self.file_detail.grid(row=4, sticky="w", pady=(p(3), 0))
        ttk.Frame(page, height=1, style="Line.TFrame").grid(row=5, sticky="ew", pady=p(16))
        line = ttk.Frame(page)
        line.grid(row=6, sticky="ew")
        line.columnconfigure(0, weight=1)
        ttk.Label(line, text="系统声音", style="Heavy.TLabel").grid(row=0, column=0, sticky="w")
        a.sound = ttk.Combobox(line, values=sounds, width=19, font=(FONT, 10), state="readonly")
        a.sound.current(sound_keys.index(a.options.sound))
        a.sound.grid(row=0, column=1, sticky="e")
        a.sound.bind("<<ComboboxSelected>>", a.change_sharing)
        self.audio_note = ttk.Label(page, style="Note.TLabel", wraplength=p(435))
        self.audio_note.grid(row=7, sticky="w", pady=(p(9), 0))
        ttk.Label(page, text="两端都开启才会共享。更改设置前请先停止共享。",
                  style="Note.TLabel", wraplength=p(435)).grid(row=8, sticky="w", pady=(p(18), 0))

    def guide_page(self):
        a, p, page = self.app, self.px, self.pages["guide"]
        self.steps = []
        for i, (title, action, dest) in enumerate((
                ("核对两台电脑的地址", "查看地址", "network"),
                ("选择相同的键鼠来源", "查看布局", "devices"),
                ("在 Mac 上允许设备控制", None, None),
                ("在 Windows 启用，再从 Mac 连接", None, None))):
            row = ttk.Frame(page)
            row.grid(row=i*2, sticky="ew", pady=p(6))
            row.columnconfigure(1, weight=1)
            number = ttk.Label(row, text=str(i+1), font=("Segoe UI", 12, "bold"),
                               foreground=ACTIVE, width=3)
            number.grid(row=0, column=0, sticky="nw")
            ttk.Label(row, text=title, style="Heavy.TLabel").grid(row=0, column=1, sticky="w")
            if action:
                ttk.Button(row, text=action, command=lambda key=dest: self.edit(key)).grid(
                    row=0, column=2, sticky="e", rowspan=2, padx=(p(10), 0))
            desc = ttk.Label(row, wraplength=p(334 if action else 404), style="Note.TLabel")
            desc.grid(row=1, column=1, sticky="w", pady=(p(3), p(2)))
            self.steps.append(desc)
            if i != 3:
                ttk.Frame(page, height=1, style="Line.TFrame").grid(row=i*2+1, sticky="ew", pady=p(4))

    def footer(self, main, inset):
        a, p = self.app, self.px
        ttk.Frame(main, height=1, style="Line.TFrame").grid(row=2, sticky="ew")
        footer = ttk.Frame(main)
        footer.grid(row=3, sticky="ew", padx=inset, pady=p(16))
        footer.columnconfigure(0, weight=1)
        a.escape = ttk.Label(footer, style="Heavy.TLabel")
        a.escape.grid(row=0, column=0, sticky="w")
        a.feature_note = ttk.Label(footer, style="Note.TLabel", wraplength=p(196 if self.compact else 277))
        a.feature_note.grid(row=1, column=0, sticky="w", pady=(p(3), 0))
        a.start = ttk.Button(footer, text="启用键鼠共享", style="Primary.TButton", command=a.enable)
        a.stop = ttk.Button(footer, text="停止共享", style="Stop.TButton", command=a.disable)
        for button in (a.start, a.stop):
            button.grid(row=0, column=1, rowspan=2, sticky="e", padx=(p(10), 0))

    def go(self, key):
        if key == self.page:
            if key == "guide":
                self.update_guide()
            return
        a = self.app
        if self.page == "guide" and not self.seen:
            self.seen = True
            a.mark_guide_seen()
        self.page = key
        if a.phase == "idle" and not a.last_address_hint:
            a.status.set(self.idle_hint())
        self.title.configure(text=TITLES[key])
        for k, button in self.links.items():
            state = "active" if k == key else "idle"
            button.configure(style="Active.TButton" if k == key else "Nav.TButton",
                             image=self.images[k, state])
        if key == "guide":
            self.update_guide()
        self.viewport.itemconfigure(self.frame_id, window=self.pages[key])
        self.viewport.yview_moveto(0)
        if self.root.winfo_ismapped():
            self.links[key].focus_set()
        self.resize()
        self.layout()

    def idle_hint(self):
        a = self.app
        if self.page == "network":
            return "本机地址自动识别。更换网络后，请核对两台电脑的地址。"
        if self.page == "sharing":
            return "选择要在两台电脑之间共享的内容。设置会自动保存。"
        if self.page == "guide":
            return "按下面的顺序完成首次连接。以后按 F1 可再次查看。"
        if not a.valid_addresses():
            return "到「连接设置」核对两端地址，或按 F1 查看首次连接步骤。"
        if a.options.mode == "single" and not a.monitor:
            return "请先设置并校准主显示器。"
        return "先在 Windows 启用共享，再到 Mac 点「连接到 Windows」。"

    def edit(self, key):
        self.go(key)
        if not self.app.active:
            (self.peer_entry if key == "network" else self.app.mode).focus_set()

    def update_guide(self):
        a = self.app
        if not a.valid_addresses():
            text = "在连接设置中填写 Mac 的本机 IPv4。两台电脑的地址必须不同。"
        elif not a.has_pairing():
            text = "地址已填。还需选择本机已有的配对目录，勿复制对方的私钥。"
        else:
            text = "已填两个地址，找到本机配对文件。连接时再核验对端身份。"
        self.steps[0].configure(text=text)
        if a.options.mode == "single":
            mode = "单屏不越界。先在 Windows 校准输入源和切换快捷键。"
        else:
            mode = "双屏使用 " + ("Mac" if a.options.source == "mac" else "Windows") + " 键鼠。在这里设置 Mac 的实际位置。"
        self.steps[1].configure(text=mode)
        permission = "在 Mac 点「设备控制和数据访问…」→「复制路径并打开设置」。点「+」后按 Command + Shift + G，粘贴并回车。"
        if a.options.source == "mac":
            permission += "还需开启输入监控。"
        self.steps[2].configure(text=permission)
        self.steps[3].configure(text="在 Mac 点「连接到 Windows」。按 F12 随时收回键鼠。可选功能需两端都开启。")

    def update_state(self):
        a = self.app
        self.state.configure(foreground=PHASE_COLOR[a.phase])
        single = a.options.mode == "single"
        self.file_detail.configure(text="单屏模式下文件不能越界。切回双屏后可开启。" if single
                                   else "在对方桌面或文件夹松手后复制，跳过同名文件。")
        self.audio_note.configure(text="单屏可把 Mac 的声音送到 Windows 音箱。两端选择相同方向。" if single
                                  else "两端选择相同的声音方向。仅传送系统播放的声音。")
        labels = []
        if a.options.clipboard:
            labels.append("剪贴板")
        if a.options.files:
            labels.append("文件")
        if a.options.sound != "off":
            labels.append("声音")
        self.services.configure(text=("已选共享项    " + "、".join(labels)) if labels
                                else "仅共享键鼠。如需同步剪贴板、文件或声音，请打开「共享选项」。")
        if self.page == "guide":
            self.update_guide()

    def resize(self, event=None):
        w = event.width if event else self.viewport.winfo_width()
        if w < 12:
            return
        self.viewport.itemconfigure(self.frame_id, width=w)
        width = max(150, w - 2 * self.inset - self.px(4))
        for label in (self.app.status_view, self.app.hint_view, self.services, self.file_detail,
                      self.audio_note, *self.steps):
            wrap = width
            if label in self.steps:
                wrap = max(80, width - self.px(132 if label in self.steps[:2] else 40))
            if int(float(str(label.cget("wraplength")))) != wrap:
                label.configure(wraplength=wrap)
        self.layout()

    def layout(self, event=None):
        if not self.page or (event and event.widget is not self.pages[self.page]):
            return
        canvas = self.viewport
        height = self.pages[self.page].winfo_reqheight()
        canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))
        if height > canvas.winfo_height()+1:
            self.bar.grid(row=0, column=1, sticky="ns")
        else:
            self.bar.grid_remove()
            canvas.yview_moveto(0)

    def scroll_combo(self, event):
        # Scrolling over a closed field must never opt the user into audio sharing.
        if self.bar.winfo_ismapped():
            self.viewport.yview_scroll(-3 if event.delta > 0 else 3, "units")
        return "break"

    def wheel(self, event):
        if isinstance(event.widget, ttk.Combobox):
            return
        if self.bar.winfo_ismapped():
            self.viewport.yview_scroll(-3 if event.delta > 0 else 3, "units")

    def reveal(self, event):
        if not self.page or not str(event.widget).startswith(str(self.pages[self.page]) + "."):
            return
        c = self.viewport
        y = event.widget.winfo_rooty() - c.winfo_rooty()
        bottom = y + event.widget.winfo_height()
        if y < 0 or bottom > c.winfo_height():
            diff = y - self.px(12) if y < 0 else bottom - c.winfo_height() + self.px(12)
            c.yview_moveto((c.canvasy(0)+diff) / max(self.pages[self.page].winfo_reqheight(), 1))

    def draw(self):
        a, p = self.app, self.px
        c = a.diagram
        c.delete("all")
        w, h = max(c.winfo_width(), p(315)), p(166)
        r = p(14)
        c.create_rectangle(r, 0, w-r, h, fill=STAGE, outline="")
        c.create_rectangle(0, r, w, h-r, fill=STAGE, outline="")
        for x in (0, w-2*r):
            for y in (0, h-2*r):
                c.create_oval(x, y, x+2*r, y+2*r, fill=STAGE, outline="")
        if a.options.mode == "single":
            c.create_image(w//2, p(54), image=self.images["Shared"])
            c.create_text(w//2, p(114), text="Windows    /    Mac", fill=INK, font=("Segoe UI", 11, "bold"))
            c.create_text(w//2, p(138), text="共用一台显示器", fill=NOTE, font=(FONT, 9))
            return
        left, right = w*.255, w*.745
        paired = a.phase == "paired"
        gap = max(p(15), (right-left)/2-p(82))
        c.create_line(w/2-gap, p(57), w/2+gap, p(57), width=p(2), fill="#178166" if paired else "#8599B7",
                      dash=None if paired else (p(4), p(5)), arrow="both" if paired else "none",
                      arrowshape=(p(8), p(9), p(4)))
        order = ("Mac", "Windows") if a.side == "left" else ("Windows", "Mac")
        for x, name in zip((left, right), order):
            source = (name == "Mac") == (a.options.source == "mac")
            c.create_image(x, p(54), image=self.images[name])
            c.create_text(x, p(113), text=name, fill=INK, font=("Segoe UI", 11, "bold"))
            c.create_text(x, p(137), text="键鼠来源" if source else "接收键鼠",
                          fill=ACTIVE if source else NOTE, font=(FONT, 9))
