"""Corks' UOAM Bridge: the window

A Windows front end for the bridge (uoam_bridge.py): pick how to link to the
UOAM hub, fill in your name and group password, and start or stop the bridge.
It shows whether the EC is running, your position, the hub link and the
group, with the bridge's messages below.

Settings are kept in CorksUOAMBridge.ini next to the bridge, the same file
--direct uses. Standard library only (tkinter), so it builds into
CorksUOAMBridge.exe with build_exe.bat.

    py uoam_bridge_gui.py
"""

import configparser
import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import uoam_bridge as ub
from uoam_hub_client import HubClient
from uoam_relay import Capture, PlayersFile, Relay

APP = "Corks' UOAM Bridge"
README_URL = "https://github.com/DaggerfordTechnologies/CorksUI_UltimaOnline_EnhancedClient#uoam-bridge"
MAPS = {0: "Felucca", 1: "Trammel", 2: "Ilshenar", 3: "Malas", 4: "Tokuno", 5: "Ter Mur"}

MODES = [
    ("direct", "Direct link", "The bridge links to the UOAM hub itself. UOAM isn't needed."),
    ("relay", "Through UOAM", "Link UOAM to 127.0.0.1; the bridge passes it on to the hub."),
    ("follow", "UOAM follows only", "UOAM tracks you. The group isn't shown on the EC map."),
]

C = {
    "bg": "#101218", "panel": "#181b24", "card": "#20242f", "field": "#272c39", "line": "#323848",
    "text": "#e8ebf1", "muted": "#8b93a7", "faint": "#5d6579",
    "accent": "#4fb3ff", "accent_hover": "#78c5ff", "accent_dim": "#1f4f73",
    "green": "#3ecf8e", "amber": "#f5b342", "red": "#ef5b5b", "red_hover": "#f47c7c",
}
FONT = "Segoe UI"
MONO = "Consolas"
SCALE = 1.0  # display scaling (1.5 at 150%), set when the window opens


def px(n):
    """n pixels at 100% scaling, in real pixels."""
    return int(round(n * SCALE))

DEFAULTS = {
    "mode": "direct", "hub": ub.DEFAULT_HUB, "listen_port": str(ub.DEFAULT_LISTEN_PORT),
    "log": ub.default_log_path(), "autostart": "no", "capture": "no", "verbose": "no",
}


# --- settings -------------------------------------------------------------------

def settings_path():
    return os.path.join(ub.bridge_folder(), ub.SETTINGS_FILE)


def load_settings():
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(settings_path(), encoding="utf-8")
    except configparser.Error:
        pass
    settings = dict(DEFAULTS)
    if config.has_section("bridge"):
        settings.update({k: v for k, v in config.items("bridge") if k in DEFAULTS})
    settings["name"] = config.get("hub", "name", fallback="").strip()
    settings["password"] = config.get("hub", "password", fallback="").strip()
    if settings["mode"] not in {m[0] for m in MODES}:
        settings["mode"] = DEFAULTS["mode"]
    return settings


def save_settings(settings):
    config = configparser.ConfigParser(interpolation=None)
    config["hub"] = {"name": settings["name"], "password": settings["password"]}
    config["bridge"] = {k: settings[k] for k in DEFAULTS}
    with open(settings_path(), "w", encoding="utf-8") as f:
        f.write("; Corks' UOAM Bridge settings. Keep this file to yourself: it holds your UOAM group password.\n")
        config.write(f)


def read_pos_log(path):
    """The last (map, x, y) in pos.log, or None."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    text = raw.decode("utf-16", errors="ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") \
        else raw.decode("utf-8", errors="ignore")
    matches = ub.POS_PATTERN.findall(text)
    return tuple(int(n) for n in matches[-1]) if matches else None


# --- the bridge, run behind the window --------------------------------------------

class Session:
    """One run of the bridge with the chosen settings."""

    def __init__(self, settings):
        self.s = settings
        self.mode = settings["mode"]
        self.bridge = self.relay = self.hub_client = self.capture = self.file = None
        self.thread = None

    def start(self):
        s = self.s
        host, _, port = s["hub"].strip().rpartition(":")
        if not host or not port.isdigit() or not 0 < int(port) < 65536:
            raise ValueError(f"The hub should be host:port, like {ub.DEFAULT_HUB}")
        listen_port = s["listen_port"].strip()
        if self.mode == "relay" and (not listen_port.isdigit() or not 0 < int(listen_port) < 65536):
            raise ValueError("The UOAM port should be a number, like 2000")
        log_path = s["log"].strip()
        if not log_path:
            raise ValueError("Choose the EC's logs\\pos.log")
        verbose = s["verbose"] == "yes"
        out = os.path.join(os.path.dirname(os.path.abspath(log_path)), ub.PLAYERS_FILE)

        if self.mode == "direct":
            if not s["name"] or not s["password"]:
                raise ValueError("A direct link needs your UOAM name and group password")
            if len(s["password"].encode("latin-1", errors="replace")) > 19:
                raise ValueError("UOAM passwords are at most 19 characters")
            self.file = PlayersFile(out, ub.log, verbose)
            self.hub_client = HubClient(host, int(port), s["name"], s["password"], self.file, ub.log, verbose)
            self.hub_client.start()
        elif self.mode == "relay":
            if s["capture"] == "yes":
                self.capture = Capture(os.path.join(os.path.dirname(os.path.abspath(log_path)),
                                                    ub.CAPTURE_FILE), ub.log)
            self.relay = Relay(host, int(port), int(listen_port), out, ub.log, verbose, self.capture)
            self.file = self.relay.file
            self.relay.start()

        self.bridge = ub.Bridge(log_path, verbose, self.relay, self.hub_client)
        self.bridge.stop_hint = ""
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            self.bridge.run()
        except Exception as e:  # shown in the window rather than lost
            ub.log(f"The bridge stopped: {e}")

    def alive(self):
        return bool(self.thread and self.thread.is_alive())

    def stop(self):
        if self.bridge:
            self.bridge.stopping = True
        if self.thread:
            self.thread.join(timeout=3)
        if self.hub_client:
            self.hub_client.stop()  # leaves the hub, so you drop off the group's maps
        if self.relay:
            self.relay.stop()
        if self.capture:
            self.capture.close()


# --- widgets ----------------------------------------------------------------------

class FlatButton(tk.Label):
    """A flat, coloured button with a hover colour."""

    def __init__(self, parent, text, command, bg, hover, fg="#0b1220", font=None, padx=18, pady=8):
        super().__init__(parent, text=text, bg=bg, fg=fg, cursor="hand2", padx=padx, pady=pady,
                         font=font or (FONT, 10, "bold"))
        self.command = command
        self.colors = (bg, hover)
        self.enabled = True
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=self.colors[1]))
        self.bind("<Leave>", lambda e: self.config(bg=self.colors[0]))
        self.bind("<Button-1>", lambda e: self.enabled and self.command())

    def set_colors(self, bg, hover, fg=None):
        self.colors = (bg, hover)
        self.config(bg=bg)
        if fg:
            self.config(fg=fg)

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.config(cursor="hand2" if enabled else "arrow")


class StatusCard(tk.Frame):
    def __init__(self, parent, caption):
        super().__init__(parent, bg=C["card"], padx=16, pady=12, highlightthickness=1,
                         highlightbackground=C["line"])
        tk.Label(self, text=caption.upper(), bg=C["card"], fg=C["muted"],
                 font=(FONT, 8, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        self.dot = tk.Canvas(self, width=px(12), height=px(12), bg=C["card"], highlightthickness=0)
        self.dot.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.oval = self.dot.create_oval(px(1), px(1), px(11), px(11), fill=C["faint"], outline="")
        self.value = tk.Label(self, text="", bg=C["card"], fg=C["text"], font=(FONT, 13, "bold"))
        self.value.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(6, 0))
        self.detail = tk.Label(self, text="", bg=C["card"], fg=C["muted"], font=(FONT, 9), anchor="w")
        self.detail.grid(row=2, column=0, columnspan=2, sticky="we", pady=(2, 0))
        self.columnconfigure(1, weight=1)
        self.shown = None

    def set(self, color, value, detail=""):
        if self.shown == (color, value, detail):
            return
        self.shown = (color, value, detail)
        self.dot.itemconfig(self.oval, fill=color)
        self.value.config(text=value)
        self.detail.config(text=detail)


class ModeCard(tk.Frame):
    def __init__(self, parent, key, title, description, on_pick):
        super().__init__(parent, bg=C["card"], padx=px(12), pady=px(7), highlightthickness=2,
                         highlightbackground=C["card"], cursor="hand2")
        self.key = key
        self.radio = tk.Canvas(self, width=px(16), height=px(16), bg=C["card"], highlightthickness=0, cursor="hand2")
        self.radio.grid(row=0, column=0, rowspan=2, sticky="n", pady=(2, 0))
        self.ring = self.radio.create_oval(px(2), px(2), px(14), px(14), outline=C["muted"], width=2)
        self.fill = self.radio.create_oval(px(5), px(5), px(11), px(11), fill="", outline="")
        self.title = tk.Label(self, text=title, bg=C["card"], fg=C["text"], font=(FONT, 10, "bold"),
                              cursor="hand2")
        self.title.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.desc = tk.Label(self, text=description, bg=C["card"], fg=C["muted"], font=(FONT, 9),
                             wraplength=px(300), justify="left", cursor="hand2")
        self.desc.grid(row=1, column=1, sticky="w", padx=(10, 0))
        for w in (self, self.radio, self.title, self.desc):
            w.bind("<Button-1>", lambda e: on_pick(self.key))

    def set_selected(self, selected):
        self.config(highlightbackground=C["accent"] if selected else C["card"])
        self.radio.itemconfig(self.ring, outline=C["accent"] if selected else C["muted"])
        self.radio.itemconfig(self.fill, fill=C["accent"] if selected else "")


# --- the window -------------------------------------------------------------------

class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.session = None
        self.busy = False  # starting or stopping
        self.closing = False
        self.logq = queue.Queue()
        self.calls = queue.Queue()  # functions for the window's thread to run
        self.destroyed = False
        self.timers = {}  # after() ids, cancelled when the window closes
        self.pos_cache = (None, None)  # (mtime, position) of pos.log while stopped
        self.ec = None
        self.ec_checked = 0.0
        self.shown_players = None
        ub.LOG_SINK = self.logq.put

        self.style()
        self.build_menu()
        self.build()
        self.load_into_form()
        self.pick_mode(self.settings["mode"])
        self.update_running_state()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.pump_log)
        root.after(300, self.refresh)
        self.log_line(f"Settings: {settings_path()}", "muted")
        if self.settings["autostart"] == "yes":
            root.after(500, self.start)

    # --- look ---------------------------------------------------------------

    def style(self):
        r = self.root
        r.title(APP)
        r.configure(bg=C["bg"])
        global SCALE
        SCALE = r.winfo_fpixels("1i") / 96.0
        width = min(px(1120), int(r.winfo_screenwidth() * 0.92))
        height = min(px(820), int(r.winfo_screenheight() * 0.88))
        r.geometry(f"{width}x{height}")
        r.minsize(min(px(960), width), min(px(700), height))
        s = ttk.Style(r)
        s.theme_use("clam")
        s.configure(".", background=C["panel"], foreground=C["text"], font=(FONT, 10))
        s.configure("Dark.TEntry", fieldbackground=C["field"], foreground=C["text"], insertcolor=C["text"],
                    bordercolor=C["line"], lightcolor=C["field"], darkcolor=C["field"], padding=6)
        s.map("Dark.TEntry",
              fieldbackground=[("disabled", C["panel"]), ("readonly", C["panel"])],
              foreground=[("disabled", C["faint"])],
              bordercolor=[("focus", C["accent"])], lightcolor=[("focus", C["accent"])])
        s.configure("Dark.TCheckbutton", background=C["panel"], foreground=C["text"],
                    indicatorbackground=C["field"], indicatorforeground=C["accent"],
                    upperbordercolor=C["line"], lowerbordercolor=C["line"], focuscolor=C["panel"])
        s.map("Dark.TCheckbutton", background=[("active", C["panel"])],
              foreground=[("disabled", C["faint"])],
              indicatorbackground=[("disabled", C["panel"]), ("pressed", C["accent_dim"])])
        s.configure("Dark.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                    bordercolor=C["line"], lightcolor=C["card"], darkcolor=C["card"], rowheight=26,
                    font=(FONT, 10))
        s.map("Dark.Treeview", background=[("selected", C["accent_dim"])],
              foreground=[("selected", C["text"])])
        s.configure("Dark.Treeview.Heading", background=C["panel"], foreground=C["muted"], relief="flat",
                    bordercolor=C["line"], lightcolor=C["panel"], darkcolor=C["panel"], font=(FONT, 9, "bold"))
        s.map("Dark.Treeview.Heading", background=[("active", C["card"])])
        s.configure("Dark.Vertical.TScrollbar", background=C["line"], troughcolor=C["card"],
                    bordercolor=C["card"], arrowcolor=C["muted"], lightcolor=C["line"], darkcolor=C["line"])
        s.map("Dark.Vertical.TScrollbar", background=[("active", C["faint"])])

    def section(self, parent, text, right=None):
        row = tk.Frame(parent, bg=parent["bg"])
        tk.Label(row, text=text.upper(), bg=parent["bg"], fg=C["muted"], font=(FONT, 8, "bold")).pack(side="left")
        if right is not None:
            right.pack(in_=row, side="right")
        return row

    def build_menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label="Open settings file", command=self.open_settings_file)
        f.add_command(label="Open EC logs folder", command=self.open_logs_folder)
        f.add_separator()
        f.add_command(label="Exit", command=self.on_close, accelerator="Alt+F4")
        m.add_cascade(label="File", menu=f)
        b = tk.Menu(m, tearoff=False)
        b.add_command(label="Start", command=self.start, accelerator="F5")
        b.add_command(label="Stop", command=self.stop, accelerator="Shift+F5")
        b.add_separator()
        b.add_command(label="Copy UOAM link address", command=self.copy_link_address)
        m.add_cascade(label="Bridge", menu=b)
        self.bridge_menu = b
        v = tk.Menu(m, tearoff=False)
        self.on_top = tk.BooleanVar(value=False)
        v.add_checkbutton(label="Always on top", variable=self.on_top,
                          command=lambda: self.root.attributes("-topmost", self.on_top.get()))
        v.add_command(label="Clear activity", command=self.clear_log)
        m.add_cascade(label="View", menu=v)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label="How the modes work", command=self.show_help, accelerator="F1")
        h.add_command(label="Open the README online", command=lambda: webbrowser.open(README_URL))
        h.add_separator()
        h.add_command(label=f"About {APP}", command=self.show_about)
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)
        self.root.bind("<F5>", lambda e: self.start())
        self.root.bind("<Shift-F5>", lambda e: self.stop())
        self.root.bind("<F1>", lambda e: self.show_help())

    def build(self):
        r = self.root
        # Header
        head = tk.Frame(r, bg=C["panel"], padx=24, pady=16)
        head.pack(fill="x")
        logo = tk.Canvas(head, width=px(44), height=px(44), bg=C["panel"], highlightthickness=0)
        logo.pack(side="left")
        draw_logo(logo, px(44))
        titles = tk.Frame(head, bg=C["panel"])
        titles.pack(side="left", padx=(14, 0))
        tk.Label(titles, text=APP, bg=C["panel"], fg=C["text"], font=(FONT, 18, "bold")).pack(anchor="w")
        tk.Label(titles, text="Your EC player on UOAM, and your UOAM group on the EC map",
                 bg=C["panel"], fg=C["muted"], font=(FONT, 10)).pack(anchor="w")
        self.go = FlatButton(head, "Start bridge", self.toggle, C["accent"], C["accent_hover"],
                             font=(FONT, 11, "bold"), padx=26, pady=10)
        self.go.pack(side="right")
        tk.Frame(r, bg=C["line"], height=1).pack(fill="x")

        # Status cards
        cards = tk.Frame(r, bg=C["bg"], padx=20, pady=16)
        cards.pack(fill="x")
        self.card_ec = StatusCard(cards, "Enhanced Client")
        self.card_pos = StatusCard(cards, "Your position")
        self.card_hub = StatusCard(cards, "UOAM hub")
        self.card_group = StatusCard(cards, "Group on the EC map")
        for i, card in enumerate((self.card_ec, self.card_pos, self.card_hub, self.card_group)):
            card.grid(row=0, column=i, sticky="nsew", padx=6)
            cards.columnconfigure(i, weight=1, uniform="cards")

        # Body: settings on the left, group and activity on the right
        body = tk.Frame(r, bg=C["bg"], padx=26)
        body.pack(fill="both", expand=True, pady=(0, 6))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=C["panel"], padx=18, pady=16, highlightthickness=1,
                        highlightbackground=C["line"])
        left.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.section(left, "How to link").pack(fill="x")
        self.mode_cards = {}
        for key, title, desc in MODES:
            card = ModeCard(left, key, title, desc, self.pick_mode)
            card.pack(fill="x", pady=(8, 0))
            self.mode_cards[key] = card

        self.section(left, "Your UOAM details").pack(fill="x", pady=(18, 6))
        form = tk.Frame(left, bg=C["panel"])
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.v = {k: tk.StringVar() for k in ("name", "password", "hub", "listen_port", "log")}
        self.fields = {}

        def field(row, label, key, **kw):
            tk.Label(form, text=label, bg=C["panel"], fg=C["muted"], font=(FONT, 9)).grid(
                row=row, column=0, sticky="w", pady=4, padx=(0, 10))
            e = ttk.Entry(form, textvariable=self.v[key], style="Dark.TEntry", **kw)
            e.grid(row=row, column=1, sticky="we", pady=4)
            self.fields[key] = e
            return e

        field(0, "Name", "name")
        field(1, "Password", "password", show="•")
        self.show_pw = tk.BooleanVar(value=False)
        self.show_pw_box = ttk.Checkbutton(form, text="Show", variable=self.show_pw, style="Dark.TCheckbutton",
                                           command=lambda: self.fields["password"].config(
                                               show="" if self.show_pw.get() else "•"))
        self.show_pw_box.grid(row=1, column=2, padx=(8, 0))
        field(2, "Hub", "hub")
        field(3, "UOAM port", "listen_port", width=8)
        field(4, "pos.log", "log")
        self.browse = FlatButton(form, "Browse", self.browse_log, C["field"], C["line"], fg=C["text"],
                                 font=(FONT, 9), padx=10, pady=4)
        self.browse.grid(row=4, column=2, padx=(8, 0))

        self.section(left, "Options").pack(fill="x", pady=(18, 4))
        self.opt = {k: tk.BooleanVar() for k in ("autostart", "capture", "verbose")}
        self.opt_boxes = {}
        for key, text in (("autostart", "Start the bridge when this window opens"),
                          ("capture", "Record UOAM's hub traffic (troubleshooting)"),
                          ("verbose", "Detailed activity")):
            box = ttk.Checkbutton(left, text=text, variable=self.opt[key], style="Dark.TCheckbutton")
            box.pack(anchor="w", pady=2)
            self.opt_boxes[key] = box

        right = tk.Frame(body, bg=C["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=3)
        right.rowconfigure(3, weight=2)
        right.columnconfigure(0, weight=1)

        self.group_count = tk.Label(right, text="", bg=C["bg"], fg=C["muted"], font=(FONT, 9))
        self.section(right, "Your group", self.group_count).grid(row=0, column=0, sticky="we", pady=(0, 6))
        tree_box = tk.Frame(right, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
        tree_box.grid(row=1, column=0, sticky="nsew")
        tree_box.rowconfigure(0, weight=1)
        tree_box.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(tree_box, columns=("name", "facet", "x", "y"), show="headings",
                                 style="Dark.Treeview", selectmode="browse")
        for col, text, width, anchor in (("name", "Name", 220, "w"), ("facet", "Facet", 120, "w"),
                                         ("x", "X", 70, "e"), ("y", "Y", 70, "e")):
            self.tree.heading(col, text=text, anchor=anchor)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "name"))
        self.tree.tag_configure("here", foreground=C["accent"])
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview, style="Dark.Vertical.TScrollbar")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.empty = tk.Label(tree_box, text="", bg=C["card"], fg=C["faint"], font=(FONT, 10))
        self.empty.place(relx=0.5, rely=0.55, anchor="center")

        self.section(right, "Activity").grid(row=2, column=0, sticky="we", pady=(14, 6))
        log_box = tk.Frame(right, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
        log_box.grid(row=3, column=0, sticky="nsew")
        log_box.rowconfigure(0, weight=1)
        log_box.columnconfigure(0, weight=1)
        self.log = tk.Text(log_box, bg=C["card"], fg=C["text"], font=(MONO, 9), relief="flat", wrap="word",
                           padx=10, pady=8, height=8, state="disabled", insertbackground=C["text"],
                           selectbackground=C["accent_dim"], borderwidth=0)
        self.log.grid(row=0, column=0, sticky="nsew")
        lsb = ttk.Scrollbar(log_box, orient="vertical", command=self.log.yview, style="Dark.Vertical.TScrollbar")
        lsb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=lsb.set)
        for tag, color in (("time", C["faint"]), ("good", C["green"]), ("warn", C["amber"]),
                           ("bad", C["red"]), ("muted", C["muted"]), ("text", C["text"])):
            self.log.tag_configure(tag, foreground=color)

        # Status bar
        bar = tk.Frame(r, bg=C["panel"], padx=26, pady=6)
        bar.pack(fill="x", side="bottom")
        self.status = tk.Label(bar, text="", bg=C["panel"], fg=C["muted"], font=(FONT, 9))
        self.status.pack(side="left")
        tk.Label(bar, text="F5 start  ·  Shift+F5 stop  ·  F1 help", bg=C["panel"], fg=C["faint"],
                 font=(FONT, 9)).pack(side="right")

    # --- settings in the form -------------------------------------------------

    def load_into_form(self):
        for k in self.v:
            self.v[k].set(self.settings.get(k, ""))
        for k in self.opt:
            self.opt[k].set(self.settings.get(k) == "yes")

    def form_settings(self):
        s = {k: self.v[k].get().strip() for k in self.v}
        s.update({k: "yes" if self.opt[k].get() else "no" for k in self.opt})
        s["mode"] = self.mode
        return s

    def save(self):
        self.settings = self.form_settings()
        try:
            save_settings(self.settings)
        except OSError as e:
            self.log_line(f"Couldn't save {settings_path()}: {e}", "bad")

    def pick_mode(self, key):
        if self.session or self.busy:
            return
        self.mode = key
        for k, card in self.mode_cards.items():
            card.set_selected(k == key)
        self.update_running_state()

    def update_running_state(self):
        running = bool(self.session) or self.busy
        state = "disabled" if running else "!disabled"
        needs = {"name": self.mode == "direct", "password": self.mode == "direct",
                 "hub": self.mode != "follow", "listen_port": self.mode == "relay", "log": True}
        for key, entry in self.fields.items():
            entry.state([state if needs[key] and not running else "disabled"])
        self.show_pw_box.state(["!disabled" if self.mode == "direct" and not running else "disabled"])
        self.opt_boxes["capture"].state(["!disabled" if self.mode == "relay" and not running else "disabled"])
        self.opt_boxes["verbose"].state([state])
        self.browse.set_enabled(not running)
        for card in self.mode_cards.values():
            card.config(cursor="arrow" if running else "hand2")
        if self.busy:
            self.go.config(text="Please wait…")
            self.go.set_colors(C["line"], C["line"], fg=C["muted"])
            self.go.set_enabled(False)
        elif self.session:
            self.go.config(text="Stop bridge")
            self.go.set_colors(C["red"], C["red_hover"], fg="#1a0b0b")
            self.go.set_enabled(True)
        else:
            self.go.config(text="Start bridge")
            self.go.set_colors(C["accent"], C["accent_hover"], fg="#0b1220")
            self.go.set_enabled(True)
        self.bridge_menu.entryconfig("Start", state="disabled" if running else "normal")
        self.bridge_menu.entryconfig("Stop", state="normal" if self.session and not self.busy else "disabled")
        self.status.config(text={
            True: f"Running · {dict((m[0], m[1]) for m in MODES)[self.mode]}",
            False: "Stopped"}[bool(self.session)] if not self.busy else "Working…")

    # --- start and stop -------------------------------------------------------

    def toggle(self):
        if self.session:
            self.stop()
        else:
            self.start()

    def start(self):
        if self.session or self.busy:
            return
        self.save()
        session = Session(dict(self.settings))
        try:
            session.start()
        except ValueError as e:
            self.log_line(str(e), "bad")
            messagebox.showwarning(APP, str(e), parent=self.root)
            session.stop()
            return
        self.session = session
        self.shown_players = None
        self.update_running_state()

    def stop(self, then=None):
        if not self.session or self.busy:
            return
        session = self.session
        self.busy = True
        self.update_running_state()

        def work():
            session.stop()
            self.calls.put(done)  # run on the window's thread (tkinter isn't thread-safe)

        def done():
            self.session = None
            self.busy = False
            self.update_running_state()
            self.log_line("Stopped", "muted")
            if then:
                then()

        threading.Thread(target=work, daemon=True).start()

    def on_close(self):
        if self.closing:
            return
        self.save()
        if self.session:
            self.closing = True
            self.stop(then=self.destroy)
        else:
            self.destroy()

    def destroy(self):
        self.destroyed = True
        ub.LOG_SINK = None
        for timer in self.timers.values():
            try:
                self.root.after_cancel(timer)
            except tk.TclError:
                pass
        self.root.destroy()

    # --- live state -----------------------------------------------------------

    def refresh(self):
        try:
            self.refresh_cards()
            self.refresh_players()
            if self.session and not self.busy and not self.session.alive():
                self.log_line("The bridge has stopped", "warn")
                self.stop()
        finally:
            if not self.destroyed:
                self.timers["refresh"] = self.root.after(500, self.refresh)

    def position(self):
        if self.session and self.session.bridge and self.session.bridge.position:
            return self.session.bridge.position
        path = self.v["log"].get().strip()
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return None
        if self.pos_cache[0] != mtime:
            self.pos_cache = (mtime, read_pos_log(path))
        return self.pos_cache[1]

    def refresh_cards(self):
        now = time.monotonic()
        if now - self.ec_checked > 2:
            self.ec_checked = now
            hwnd = ub.find_ec_window()
            self.ec = ub.window_title(hwnd) if hwnd else None
        if self.ec is not None:
            self.card_ec.set(C["green"], "Running", self.ec[:40] or "Enhanced Client")
        else:
            self.card_ec.set(C["amber"], "Not found", "Start the Enhanced Client")

        pos = self.position()
        if pos:
            self.card_pos.set(C["green"] if self.session else C["accent"], MAPS.get(pos[0], f"Map {pos[0]}"),
                              f"{pos[1]}, {pos[2]}")
        else:
            self.card_pos.set(C["amber"], "Unknown", "Log in and move to write pos.log")

        s = self.session
        if self.busy:
            self.card_hub.set(C["faint"], "Stopping…", "Leaving the hub")
        elif not s:
            self.card_hub.set(C["faint"], "Stopped", "Press Start bridge")
        elif s.mode == "direct":
            hub = s.s["hub"]
            if s.hub_client.joined:
                self.card_hub.set(C["green"], "Linked", f"as {s.s['name']}")
            else:
                self.card_hub.set(C["amber"], "Linking…", hub)
        elif s.mode == "relay":
            port = s.s["listen_port"]
            if s.relay.connections:
                self.card_hub.set(C["green"], "UOAM linked", f"through 127.0.0.1:{port}")
            elif s.relay.listening:
                self.card_hub.set(C["amber"], "Waiting for UOAM", f"Link UOAM to 127.0.0.1 port {port}")
            else:
                self.card_hub.set(C["red"], "Not listening", f"Port {port} is busy?")
        else:
            following = bool(s.bridge and s.bridge.listeners)
            self.card_hub.set(C["green"] if following else C["amber"],
                              "UOAM following" if following else "Waiting for UOAM",
                              "UOAM links to the hub itself")

        if s and s.file is not None:
            n = len(s.file.players)
            self.card_group.set(C["accent"] if n else C["faint"], f"{n} player{'s' if n != 1 else ''}",
                                "on the Atlas and radar")
        elif s:
            self.card_group.set(C["faint"], "Not shown", "Only in UOAM in this mode")
        else:
            self.card_group.set(C["faint"], "—", "")

    def refresh_players(self):
        s = self.session
        players = sorted(s.file.players, key=lambda p: p[3].lower()) if s and s.file is not None else []
        pos = self.position()
        here = pos[0] if pos else None
        key = (tuple(players), here)
        if key == self.shown_players:
            return
        self.shown_players = key
        self.tree.delete(*self.tree.get_children())
        for facet, x, y, name in players:
            self.tree.insert("", "end", values=(name, MAPS.get(facet, facet), x, y),
                             tags=("here",) if facet == here else ())
        self.group_count.config(text=f"{len(players)} shown" if s and s.file is not None else "")
        if players:
            self.empty.config(text="")
        elif not s:
            self.empty.config(text="Start the bridge to see your UOAM group")
        elif s.file is None:
            self.empty.config(text="The group isn't shown in this mode")
        else:
            self.empty.config(text="Nobody else in the group yet")

    # --- activity -------------------------------------------------------------

    def pump_log(self):
        """Every 100 ms: the bridge's messages, and work handed back by other threads."""
        try:
            while True:
                self.log_line(self.logq.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                self.calls.get_nowait()()
        except queue.Empty:
            pass
        if not self.destroyed:
            self.timers["pump"] = self.root.after(100, self.pump_log)

    def log_line(self, msg, tag=None):
        if tag is None:
            low = msg.lower()
            if any(w in low for w in ("couldn't", "lost", "refused", "error", "didn't", "already open")):
                tag = "bad"
            elif any(w in low for w in ("isn't sent", "not shown", "doesn't know", "full", "has you on")):
                tag = "warn"
            elif any(w in low for w in ("linked", "ready", "connected", "found the ec")):
                tag = "good"
            else:
                tag = "text"
        self.log.config(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S  "), "time")
        self.log.insert("end", msg + "\n", tag)
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > 2000:
            self.log.delete("1.0", f"{lines - 2000}.0")
        self.log.see("end")
        self.log.config(state="disabled")

    def clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    # --- menu actions -----------------------------------------------------------

    def browse_log(self):
        current = self.v["log"].get().strip()
        path = filedialog.askopenfilename(
            parent=self.root, title="The Enhanced Client's logs\\pos.log",
            initialdir=os.path.dirname(current) if current else None, initialfile="pos.log",
            filetypes=[("pos.log", "pos.log"), ("Log files", "*.log"), ("All files", "*.*")])
        if path:
            self.v["log"].set(os.path.normpath(path))
            self.pos_cache = (None, None)

    def open_settings_file(self):
        self.save()
        try:
            os.startfile(settings_path())
        except OSError as e:
            self.log_line(f"Couldn't open {settings_path()}: {e}", "bad")

    def open_logs_folder(self):
        folder = os.path.dirname(os.path.abspath(self.v["log"].get().strip() or ub.default_log_path()))
        try:
            os.startfile(folder)
        except OSError as e:
            self.log_line(f"Couldn't open {folder}: {e}", "bad")

    def copy_link_address(self):
        port = self.v["listen_port"].get().strip() or str(ub.DEFAULT_LISTEN_PORT)
        self.root.clipboard_clear()
        self.root.clipboard_append(f"127.0.0.1:{port}")
        self.log_line(f"Copied 127.0.0.1:{port}. In UOAM, link to server 127.0.0.1, port {port}.", "muted")

    def show_help(self):
        messagebox.showinfo(f"{APP}: how the modes work", (
            "Direct link\n"
            "The bridge logs into the UOAM hub with your name and group password, "
            "sends your EC position and puts the group on the EC map. UOAM isn't needed; "
            "if you run it too, don't link it to the hub, or you'll be there twice.\n\n"
            "Through UOAM\n"
            "Start UOAM and link it to server 127.0.0.1, port 2000 (Bridge > Copy UOAM "
            "link address). The bridge passes the link on to the hub, fixes your facet, "
            "and puts the group on the EC map.\n\n"
            "UOAM follows only\n"
            "UOAM tracks your EC player through the UOAssist window and links to the hub "
            "itself. The group only shows in UOAM.\n\n"
            "In every mode, the EC writes your position to logs\\pos.log. Only one UOAssist "
            "window can be open, so close UOAssist or Razor first."), parent=self.root)

    def show_about(self):
        messagebox.showinfo(f"About {APP}", (
            f"{APP}\nPart of CorksUI for the Ultima Online Enhanced Client.\n\n"
            "Puts Enhanced Client players on UOAM's shared map, and the UOAM group on the "
            "EC's Atlas and radar.\n\n" + README_URL), parent=self.root)


def draw_logo(canvas, size):
    """A small radar: rings, a sweep and a blip."""
    s = size
    canvas.create_oval(2, 2, s - 2, s - 2, fill=C["card"], outline=C["accent_dim"], width=2)
    canvas.create_oval(s * .27, s * .27, s * .73, s * .73, outline=C["accent_dim"], width=1)
    canvas.create_arc(4, 4, s - 4, s - 4, start=35, extent=55, fill=C["accent_dim"], outline="")
    canvas.create_line(s / 2, s / 2, s * .78, s * .2, fill=C["accent"], width=2)
    canvas.create_oval(s * .62, s * .26, s * .74, s * .38, fill=C["green"], outline="")
    canvas.create_oval(s / 2 - 3, s / 2 - 3, s / 2 + 3, s / 2 + 3, fill=C["accent"], outline="")


def window_icon(root):
    """The radar logo as the window and taskbar icon."""
    size = 32
    img = tk.PhotoImage(width=size, height=size)
    c = (size - 1) / 2
    for y in range(size):
        row = []
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            if d > c:
                row.append("#000000")  # made transparent below
            elif d > c - 2.2:
                row.append(C["accent"])
            elif abs(d - c * 0.5) < 0.8:
                row.append(C["accent_dim"])
            else:
                row.append(C["card"])
        img.put("{" + " ".join(row) + "}", to=(0, y))
    for y in range(size):
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            if d > c:
                img.transparency_set(x, y, True)
            elif ((x - 21) ** 2 + (y - 10) ** 2) <= 6:
                img.put(C["green"], (x, y))
            elif ((x - c) ** 2 + (y - c) ** 2) <= 4:
                img.put(C["accent"], (x, y))
    root.iconphoto(True, img)
    return img


def dark_title_bar(root):
    """Windows 10/11: a dark title bar to match."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                                          ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def main():
    if sys.platform != "win32":
        print("Windows only.")
        return 1
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CorksUI.UOAMBridge")
    except Exception:
        pass
    root = tk.Tk()
    root.withdraw()
    icon = window_icon(root)  # noqa: F841 (kept alive with the window)
    App(root)
    dark_title_bar(root)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
