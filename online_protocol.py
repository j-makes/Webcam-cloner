# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Thomas
"""
Online streaming between two Webcam-Cloner apps (host <-> viewer) over a relay server.

Pairing (like a TV or Bluetooth pairing):
  * The host starts the online stream and gets a session ID.
  * The viewer enters the ID. Its app shows a 6-digit code.
  * The host enters that code. Both apps use it as the password of a SPAKE2 key agreement
    (a password-authenticated key exchange), then prove to each other that they got the same key.
  * Video is sent as JPEG frames encrypted with NaCl SecretBox using that key.

The relay server only forwards bytes. It cannot read the video, and the code is never sent over
the network. One request = one code = one attempt, so guessing the code does not work.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time

import cv2
import nacl.secret
import numpy as np
from spake2 import SPAKE2_A, SPAKE2_B
from websockets.sync.client import connect

DEFAULT_SERVER = "ws://127.0.0.1:8765"  # change to your server, e.g. wss://relay.example.org
ID_LENGTH = 16
PAIRING_TIMEOUT = 120.0
ID_A, ID_B = b"webcamcloner-viewer", b"webcamcloner-host"


class OnlineError(Exception):
    """Carries the key of the status message that explains the problem."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key


class OnlineTarget:
    def __init__(self, session_id, server):
        self.id = session_id
        self.server = server


def normalize_id(text):
    return re.sub(r"[^a-z2-7]", "", (text or "").lower())


def format_id(sid):
    return "-".join(sid[i:i + 4] for i in range(0, len(sid), 4))


def new_code():
    return f"{secrets.randbelow(10 ** 6):06d}"


def b64(data):
    return base64.b64encode(data).decode("ascii")


def unb64(text):
    return base64.b64decode(text.encode("ascii"))


def hkdf(key, info):
    prk = hmac.new(b"\x00" * 32, key, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def derive_keys(shared):
    return hkdf(shared, b"webcamcloner confirm v1"), hkdf(shared, b"webcamcloner video v1")


def mac(confirm_key, role, msg_a, msg_b):
    return hmac.new(confirm_key, role + msg_a + msg_b, hashlib.sha256).digest()


# ------------------------------------------------------------------- viewer
def _recv_json(ws, stop, deadline):
    """Waits for the next control message; raises OnlineError on stop, timeout or closed connection."""
    while True:
        if stop is not None and stop.is_set():
            raise OnlineError("status_stopped")
        if time.time() > deadline:
            raise OnlineError("status_online_timeout")
        try:
            msg = ws.recv(timeout=0.5)
        except TimeoutError:
            continue
        except Exception as e:
            code = getattr(getattr(e, "rcvd", None), "code", None)
            raise OnlineError("status_online_denied" if code == 4000 else "status_online_failed")
        if isinstance(msg, bytes):
            continue
        try:
            data = json.loads(msg)
        except ValueError:
            continue
        if data.get("t") == "error":
            e = data.get("e")
            raise OnlineError({"nosession": "status_online_nohost", "full": "status_online_full"}
                              .get(e, "status_online_failed"))
        return data


class OnlineViewer:
    """Behaves like cv2.VideoCapture: read() returns (ok, frame)."""

    def __init__(self, ws, box):
        self.ws = ws
        self.box = box
        self.closed = False
        self._frame = None
        self._count = 0
        self._seen = 0
        self._cond = threading.Condition()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for msg in self.ws:
                if not isinstance(msg, bytes):
                    continue
                try:
                    jpg = self.box.decrypt(msg)
                    frame = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                except Exception:
                    continue
                if frame is not None:
                    with self._cond:
                        self._frame = frame
                        self._count += 1
                        self._cond.notify_all()
        except Exception:
            pass
        finally:
            self.closed = True
            with self._cond:
                self._cond.notify_all()

    def read(self):
        with self._cond:
            if self._count == self._seen and not self.closed:
                self._cond.wait(0.2)
            if self._count != self._seen:
                self._seen = self._count
                return True, self._frame
        return False, None

    def isOpened(self):
        return not self.closed

    def release(self):
        self.closed = True
        try:
            self.ws.close()
        except Exception:
            pass


def open_online(target, stop=None, status_cb=None, timeout=PAIRING_TIMEOUT):
    """Joins a session and pairs with the host. Blocks until the first picture arrives.
    Returns (viewer, ("online",), first_frame). Raises OnlineError."""
    say = status_cb or (lambda key, **kw: None)
    say("status_online_connecting")
    try:
        ws = connect(target.server, open_timeout=10, max_size=2 ** 21, ping_interval=20, ping_timeout=20)
    except Exception:
        logging.exception("Online: could not connect to %s", target.server)
        raise OnlineError("status_online_server")
    try:
        deadline = time.time() + timeout
        ws.send(json.dumps({"t": "join", "id": target.id}))
        if _recv_json(ws, stop, time.time() + 10).get("t") != "joined":
            raise OnlineError("status_online_failed")

        code = new_code()
        spake = SPAKE2_A(code.encode(), idA=ID_A, idB=ID_B)
        msg_a = spake.start()
        ws.send(json.dumps({"t": "to_host", "d": {"k": "pake_a", "m": b64(msg_a)}}))
        say("status_online_code", code=f"{code[:3]} {code[3:]}")

        while True:
            d = _recv_json(ws, stop, deadline).get("d") or {}
            if d.get("k") == "denied":
                raise OnlineError("status_online_denied")
            if d.get("k") == "pake_b":
                break
        msg_b = unb64(d["m"])
        shared = spake.finish(msg_b)
        confirm_key, video_key = derive_keys(shared)
        ws.send(json.dumps({"t": "to_host", "d": {"k": "confirm", "m": b64(mac(confirm_key, b"viewer", msg_a, msg_b))}}))

        while True:
            d = _recv_json(ws, stop, deadline).get("d") or {}
            if d.get("k") == "denied":
                raise OnlineError("status_online_denied")
            if d.get("k") == "confirm_host":
                if not hmac.compare_digest(unb64(d["m"]), mac(confirm_key, b"host", msg_a, msg_b)):
                    raise OnlineError("status_online_denied")
                break

        say("status_opening")
        viewer = OnlineViewer(ws, nacl.secret.SecretBox(video_key))
        end = time.time() + 30
        while time.time() < end:
            if stop is not None and stop.is_set():
                raise OnlineError("status_stopped")
            ok, frame = viewer.read()
            if ok:
                return viewer, ("online",), frame
            if viewer.closed:
                raise OnlineError("status_online_failed")
        raise OnlineError("status_online_timeout")
    except OnlineError:
        try:
            ws.close()
        except Exception:
            pass
        raise
    except Exception:
        logging.exception("Online: pairing failed")
        try:
            ws.close()
        except Exception:
            pass
        raise OnlineError("status_online_failed")


# --------------------------------------------------------------------- host
class HostSession:
    """Registers a session on the relay server, pairs with viewers and sends them frames.

    ask_code(vid, done)  is called when a viewer wants to join; the app must ask the host for the
                         code and call done(code) (or done(None) to deny). May be called from any thread.
    on_event(kind, **kw) kinds: "registered" (id), "lost", "viewers" (count)
    """

    def __init__(self, server, ask_code, on_event, max_viewers=2):
        self.server = server
        self.ask_code = ask_code
        self.on_event = on_event
        self.max_viewers = max_viewers
        self.id = None
        self.viewers = {}  # vid -> state dict
        self.failures = []
        self.blocked_until = 0.0
        self._ws = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    # ---- lifecycle
    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=3)

    def approved_count(self):
        return sum(1 for v in self.viewers.values() if v.get("box"))

    def send_frame(self, jpeg):
        """Sends one JPEG picture to every paired viewer (encrypted separately for each)."""
        ws = self._ws
        if ws is None:
            return
        for vid, v in list(self.viewers.items()):
            box = v.get("box")
            if box is None:
                continue
            try:
                with self._lock:
                    ws.send(bytes.fromhex(vid) + bytes(box.encrypt(jpeg)))
            except Exception:
                return

    # ---- internals
    def _send(self, obj):
        ws = self._ws
        if ws is None:
            return
        try:
            with self._lock:
                ws.send(json.dumps(obj))
        except Exception:
            pass

    def _to(self, vid, d):
        self._send({"t": "to", "vid": vid, "d": d})

    def _deny(self, vid, failed=False):
        self._to(vid, {"k": "denied"})
        self._send({"t": "kick", "vid": vid})
        self.viewers.pop(vid, None)
        if failed:
            now = time.time()
            self.failures = [t for t in self.failures if now - t < 300] + [now]
            if len(self.failures) >= 3:
                self.blocked_until = now + 60
        self.on_event("viewers", count=self.approved_count())

    def _run(self):
        delay = 2.0
        while not self._stop.is_set():
            try:
                ws = connect(self.server, open_timeout=10, max_size=2 ** 21, ping_interval=20, ping_timeout=20)
                self._ws = ws
                ws.send(json.dumps({"t": "host"}))
                hello = json.loads(ws.recv(timeout=10))
                if hello.get("t") != "hosted":
                    raise RuntimeError("server refused: %s" % hello.get("e"))
                self.id = hello["id"]
                self.max_viewers = min(self.max_viewers, int(hello.get("max_viewers", self.max_viewers)))
                self.on_event("registered", id=self.id)
                delay = 2.0
                self._loop(ws)
            except Exception:
                if not self._stop.is_set():
                    logging.warning("Online host: connection problem", exc_info=True)
            finally:
                self._ws = None
                self.viewers.clear()
            if self._stop.is_set():
                break
            self.on_event("lost")
            self._stop.wait(delay)
            delay = min(delay * 2, 30.0)

    def _loop(self, ws):
        while not self._stop.is_set():
            try:
                msg = ws.recv(timeout=1.0)
            except TimeoutError:
                self._expire()
                continue
            if isinstance(msg, bytes):
                continue
            data = json.loads(msg)
            t, vid = data.get("t"), data.get("vid")
            if t == "viewer":
                self._viewer_joined(vid)
            elif t == "from" and vid in self.viewers:
                self._viewer_message(vid, data.get("d") or {})
            elif t == "gone":
                if self.viewers.pop(vid, None) is not None:
                    self.on_event("viewers", count=self.approved_count())
            self._expire()

    def _expire(self):
        now = time.time()
        for vid, v in list(self.viewers.items()):
            if not v.get("box") and now - v["since"] > PAIRING_TIMEOUT:
                self._deny(vid)

    def _viewer_joined(self, vid):
        if (time.time() < self.blocked_until or len(self.viewers) >= self.max_viewers):
            self._to(vid, {"k": "denied"})
            self._send({"t": "kick", "vid": vid})
            return
        self.viewers[vid] = {"since": time.time(), "ma": None, "code": None, "box": None, "phase": "wait"}
        self.ask_code(vid, lambda code, vid=vid: self.code_entered(vid, code))

    def _viewer_message(self, vid, d):
        v = self.viewers[vid]
        try:
            if d.get("k") == "pake_a" and v["ma"] is None:
                v["ma"] = unb64(d["m"])
                self._try_pair(vid)
            elif d.get("k") == "confirm" and v["phase"] == "confirm":
                if hmac.compare_digest(unb64(d["m"]), mac(v["ck"], b"viewer", v["ma"], v["mb"])):
                    v["box"] = nacl.secret.SecretBox(v["vk"])
                    v["phase"] = "done"
                    self._to(vid, {"k": "confirm_host", "m": b64(mac(v["ck"], b"host", v["ma"], v["mb"]))})
                    self.on_event("viewers", count=self.approved_count())
                else:
                    self._deny(vid, failed=True)  # wrong code
        except Exception:
            logging.warning("Online host: pairing message failed", exc_info=True)
            self._deny(vid, failed=True)

    def code_entered(self, vid, code):
        """Called by the app when the host typed the code (or None to deny)."""
        v = self.viewers.get(vid)
        if v is None:
            return
        digits = re.sub(r"\D", "", code or "")
        if len(digits) != 6:
            self._deny(vid)
            return
        v["code"] = digits
        try:
            self._try_pair(vid)
        except Exception:
            logging.warning("Online host: pairing failed", exc_info=True)
            self._deny(vid, failed=True)

    def _try_pair(self, vid):
        v = self.viewers[vid]
        if v["phase"] != "wait" or v["ma"] is None or v["code"] is None:
            return
        spake = SPAKE2_B(v["code"].encode(), idA=ID_A, idB=ID_B)
        v["mb"] = spake.start()
        shared = spake.finish(v["ma"])
        v["ck"], v["vk"] = derive_keys(shared)
        v["phase"] = "confirm"
        self._to(vid, {"k": "pake_b", "m": b64(v["mb"])})
