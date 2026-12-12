# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Thomas
"""
Built-in plugin: Online Stream (host side)
Lets another device with Webcam-Cloner watch one of your copies over the internet.
The other device chooses "Join online stream ..." and enters the session ID. After a code check
(the viewer shows a code, you type it here) the picture is sent end-to-end encrypted through a relay server.
See ONLINE.md.
"""
import threading
import time

import cv2

from webcam_cloner_plugin import Plugin
from online_protocol import DEFAULT_SERVER, HostSession, format_id

TEXTS = {
    "en": {
        "title": "Online Stream",
        "connecting": "Online stream: connecting to the server ...",
        "running": "Online stream ID: {id} (copied to clipboard)",
        "viewers": " - viewers: {n}",
        "lost": "Online stream: connection to the server lost, trying again ...",
        "dlg_title": "Someone wants to watch",
        "dlg_text": ("Someone wants to watch your camera. Only continue if you know them: ask for the "
                     "6-digit code on their screen and enter it here."),
        "connect": "Connect",
        "deny": "Deny",
        "copy": "Copy to stream",
        "width": "Max. width (pixels)",
        "fps": "Frames per second",
        "quality": "JPEG quality",
        "max_viewers": "Max. viewers",
        "save": "Save",
        "invalid": "Please enter valid numbers.",
        "note": ("The picture is encrypted end to end. The relay server only forwards data it cannot read. "
                 "Higher width, frame rate and viewer count use more of your upload bandwidth."),
    },
    "de": {
        "title": "Online-Stream",
        "connecting": "Online-Stream: Verbindung zum Server wird aufgebaut ...",
        "running": "Online-Stream-ID: {id} (in die Zwischenablage kopiert)",
        "viewers": " - Zuschauer: {n}",
        "lost": "Online-Stream: Verbindung zum Server verloren, versuche es erneut ...",
        "dlg_title": "Jemand möchte zuschauen",
        "dlg_text": ("Jemand möchte deine Kamera ansehen. Fahre nur fort, wenn du die Person kennst: Lass dir den "
                     "6-stelligen Code auf ihrem Bildschirm sagen und gib ihn hier ein."),
        "connect": "Verbinden",
        "deny": "Ablehnen",
        "copy": "Kopie, die gestreamt wird",
        "width": "Max. Breite (Pixel)",
        "fps": "Bilder pro Sekunde",
        "quality": "JPEG-Qualität",
        "max_viewers": "Max. Zuschauer",
        "save": "Speichern",
        "invalid": "Bitte gültige Zahlen eingeben.",
        "note": ("Das Bild ist Ende-zu-Ende verschlüsselt. Der Relay-Server leitet nur Daten weiter, die er nicht "
                 "lesen kann. Mehr Breite, Bildrate und Zuschauer brauchen mehr Upload-Bandbreite."),
    },
}


class OnlineStream(Plugin):
    id = "online_stream"
    name = {"en": "Online Stream", "de": "Online-Stream"}
    description = {
        "en": "Let a friend watch a copy over the internet. Pairing with a code, end-to-end encrypted.",
        "de": "Einen Freund eine Kopie über das Internet ansehen lassen. Kopplung per Code, Ende-zu-Ende verschlüsselt.",
    }
    version = "1.0"
    priority = 100  # after effect plugins, so viewers see the final picture

    def __init__(self, api):
        super().__init__(api)
        self.session = None
        self.sender = None
        self.stop_flag = threading.Event()
        self.latest = None
        self.counter = 0
        self.sid = None
        self.viewers = 0
        self._load()

    def tr(self, key, **kw):
        s = TEXTS.get(self.api.lang, TEXTS["en"]).get(key) or TEXTS["en"][key]
        return s.format(**kw) if kw else s

    def _load(self):
        g = self.api.get_setting
        self.copy = int(g("copy", 1))
        self.width = int(g("width", 640))
        self.fps = max(1, int(g("fps", 12)))
        self.quality = int(g("quality", 60))
        self.max_viewers = int(g("max_viewers", 2))

    # ---- plugin hooks
    def on_start(self, info):
        self._load()
        self.latest, self.counter, self.sid, self.viewers = None, 0, None, 0
        self.stop_flag.clear()
        server = self.api.app_setting("online_server") or DEFAULT_SERVER
        self.session = HostSession(server, self._ask_code, self._event, max_viewers=self.max_viewers)
        self.session.start()
        self.api.set_info(self.tr("connecting"))
        self.sender = threading.Thread(target=self._send_loop, daemon=True)
        self.sender.start()

    def on_frame(self, copy_index, frame):
        if copy_index == self.copy - 1:
            self.counter += 1
            self.latest = (self.counter, frame)
        return None

    def on_stop(self):
        self.stop_flag.set()
        if self.session is not None:
            self.session.stop()
            self.session = None
        self.api.set_info(None)

    # ---- sending
    def _send_loop(self):
        last = 0
        interval = 1.0 / self.fps
        while not self.stop_flag.is_set():
            t0 = time.time()
            session, latest = self.session, self.latest
            if session is not None and latest is not None and latest[0] != last and session.approved_count():
                last = latest[0]
                img = latest[1]
                if self.width and img.shape[1] > self.width:
                    img = cv2.resize(img, (self.width, int(img.shape[0] * self.width / img.shape[1])))
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
                if ok:
                    session.send_frame(buf.tobytes())
            wait = interval - (time.time() - t0)
            self.stop_flag.wait(max(wait, 0.02))

    # ---- events from the session
    def _event(self, kind, **kw):
        if kind == "registered":
            self.sid = kw["id"]
            sid = self.sid
            self.api.ui(lambda root: (root.clipboard_clear(), root.clipboard_append(format_id(sid))))
            self._show()
        elif kind == "viewers":
            self.viewers = kw["count"]
            self._show()
        elif kind == "lost":
            self.api.set_info(self.tr("lost"))

    def _show(self):
        if self.sid:
            text = self.tr("running", id=format_id(self.sid))
            if self.viewers:
                text += self.tr("viewers", n=self.viewers)
            self.api.set_info(text)

    # ---- asking the host for the code
    def _ask_code(self, vid, done):
        self.api.ui(lambda root: self._dialog(root, done))

    def _dialog(self, root, done):
        import tkinter as tk
        from tkinter import ttk

        win = tk.Toplevel(root)
        win.title(self.tr("dlg_title"))
        win.resizable(False, False)
        win.attributes("-topmost", True)
        ttk.Label(win, text=self.tr("dlg_text"), wraplength=360, justify="left")\
            .grid(row=0, column=0, columnspan=2, padx=14, pady=(14, 8))
        code = tk.StringVar()
        entry = ttk.Entry(win, textvariable=code, width=10, justify="center", font=("Segoe UI", 16))
        entry.grid(row=1, column=0, columnspan=2, pady=6)
        state = {"done": False}

        def finish(value):
            if state["done"]:
                return
            state["done"] = True
            win.destroy()
            done(value)

        ttk.Button(win, text=self.tr("connect"), command=lambda: finish(code.get())).grid(row=2, column=0, pady=12)
        ttk.Button(win, text=self.tr("deny"), command=lambda: finish(None)).grid(row=2, column=1, pady=12)
        win.protocol("WM_DELETE_WINDOW", lambda: finish(None))
        win.bind("<Return>", lambda e: finish(code.get()))
        win.after(120000, lambda: finish(None))
        win.bell()
        win.lift()
        entry.focus_force()

    # ---- settings window
    def settings_ui(self, parent):
        import tkinter as tk
        from tkinter import ttk

        parent.title(self.tr("title"))
        parent.resizable(False, False)
        pad = {"padx": 10, "pady": 5}
        vars_ = {k: tk.StringVar(value=str(v)) for k, v in
                 dict(copy=self.copy, width=self.width, fps=self.fps, quality=self.quality,
                      max_viewers=self.max_viewers).items()}
        rows = [("copy", ttk.Spinbox(parent, from_=1, to=10, textvariable=vars_["copy"], width=8)),
                ("width", ttk.Combobox(parent, values=["320", "480", "640", "960"],
                                       textvariable=vars_["width"], width=8)),
                ("fps", ttk.Spinbox(parent, from_=1, to=20, textvariable=vars_["fps"], width=8)),
                ("quality", ttk.Spinbox(parent, from_=30, to=90, textvariable=vars_["quality"], width=8)),
                ("max_viewers", ttk.Spinbox(parent, from_=1, to=3, textvariable=vars_["max_viewers"], width=8))]
        for r, (key, widget) in enumerate(rows):
            ttk.Label(parent, text=self.tr(key)).grid(row=r, column=0, sticky="w", **pad)
            widget.grid(row=r, column=1, sticky="w", **pad)
        ttk.Label(parent, text=self.tr("note"), wraplength=380, justify="left", foreground="gray")\
            .grid(row=5, column=0, columnspan=2, sticky="w", **pad)

        def save():
            try:
                values = {k: int(v.get()) for k, v in vars_.items()}
                if not (1 <= values["copy"] <= 10 and values["width"] >= 160 and 1 <= values["fps"] <= 20
                        and 30 <= values["quality"] <= 90 and 1 <= values["max_viewers"] <= 3):
                    raise ValueError
            except ValueError:
                from tkinter import messagebox
                messagebox.showerror(self.tr("title"), self.tr("invalid"), parent=parent)
                return
            for k, v in values.items():
                self.api.set_setting(k, v)
            self._load()
            parent.destroy()

        ttk.Button(parent, text=self.tr("save"), command=save).grid(row=6, column=0, columnspan=2, pady=10)
