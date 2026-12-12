# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Thomas
"""
Webcam-Cloner relay server

A small WebSocket server that does two things:
  1. It lets a host register a session and hands out a random session ID.
  2. It relays messages between the host and the viewers of that session.

It never sees the video: pairing and encryption happen end to end between the two apps
(code-based key agreement with SPAKE2, then NaCl SecretBox). The server only forwards bytes.
It stores nothing on disk and does not log message contents.

Run:    python relay_server.py --host 0.0.0.0 --port 8765
Deploy: put it behind a reverse proxy with TLS (see ONLINE.md) and use --trust-proxy.
"""
import argparse
import asyncio
import json
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from http import HTTPStatus

from websockets.asyncio.server import serve

MAX_TEXT = 8192            # largest control message in bytes
MAX_BINARY = 1_000_000     # largest video message in bytes
HELLO_TIMEOUT = 10         # seconds to send the first message
JOINS_PER_MINUTE = 20      # per IP address
HOSTS_PER_IP = 5           # concurrent sessions per IP address
QUEUE_SIZE = 4             # frames waiting per viewer; older frames are dropped for slow viewers
ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"

log = logging.getLogger("relay")
sessions = {}
joins = defaultdict(deque)
hosts_per_ip = defaultdict(int)


class Peer:
    """A connection with a small outgoing queue, so one slow viewer cannot block the host."""

    def __init__(self, ws):
        self.ws = ws
        self.queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.task = asyncio.create_task(self._pump())

    async def _pump(self):
        try:
            while True:
                item = await self.queue.get()
                try:
                    await self.ws.send(item)
                finally:
                    self.queue.task_done()
        except Exception:
            pass

    def put(self, data):
        if isinstance(data, bytes) and self.queue.full():
            try:
                self.queue.get_nowait()  # drop the oldest frame
                self.queue.task_done()
            except asyncio.QueueEmpty:
                pass
        try:
            self.queue.put_nowait(data)
        except asyncio.QueueFull:
            pass

    async def close(self, code=1000, reason=""):
        try:  # let queued messages (e.g. "denied") go out before closing
            await asyncio.wait_for(self.queue.join(), 2)
        except Exception:
            pass
        self.task.cancel()
        try:
            await self.ws.close(code, reason)
        except Exception:
            pass


class Session:
    def __init__(self, sid, host_ws, max_viewers):
        self.id = sid
        self.host = host_ws
        self.max_viewers = max_viewers
        self.viewers = {}  # viewer id (16 hex characters) -> Peer


def client_ip(ws, trust_proxy):
    if trust_proxy:
        forwarded = ws.request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return ws.remote_address[0] if ws.remote_address else "?"


def parse(text):
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


async def run_host(ws, ip, max_viewers):
    if hosts_per_ip[ip] >= HOSTS_PER_IP:
        await ws.send(json.dumps({"t": "error", "e": "toomany"}))
        return
    hosts_per_ip[ip] += 1
    sid = "".join(secrets.choice(ID_ALPHABET) for _ in range(16))
    sess = Session(sid, ws, max_viewers)
    sessions[sid] = sess
    log.info("session opened (%d active)", len(sessions))
    try:
        await ws.send(json.dumps({"t": "hosted", "id": sid, "max_viewers": max_viewers}))
        async for msg in ws:
            if isinstance(msg, bytes):
                if len(msg) > 8:
                    peer = sess.viewers.get(msg[:8].hex())
                    if peer:
                        peer.put(msg[8:])
                continue
            if len(msg) > MAX_TEXT:
                break
            data = parse(msg)
            peer = sess.viewers.get(str(data.get("vid", "")))
            if peer is None:
                continue
            if data.get("t") == "to":
                peer.put(json.dumps({"t": "from_host", "d": data.get("d")}))
            elif data.get("t") == "kick":
                await peer.close(4000, "kicked")
    finally:
        sessions.pop(sid, None)
        hosts_per_ip[ip] -= 1
        for peer in list(sess.viewers.values()):
            await peer.close(1001, "host left")
        log.info("session closed (%d active)", len(sessions))


async def run_viewer(ws, first, ip):
    now = time.time()
    recent = joins[ip]
    while recent and now - recent[0] > 60:
        recent.popleft()
    if len(recent) >= JOINS_PER_MINUTE:
        await ws.send(json.dumps({"t": "error", "e": "ratelimit"}))
        return
    recent.append(now)

    sid = re.sub(r"[^a-z2-7]", "", str(first.get("id", "")).lower())
    sess = sessions.get(sid)
    if sess is None:
        await ws.send(json.dumps({"t": "error", "e": "nosession"}))
        return
    if len(sess.viewers) >= sess.max_viewers:
        await ws.send(json.dumps({"t": "error", "e": "full"}))
        return
    vid = secrets.token_bytes(8).hex()
    peer = Peer(ws)
    sess.viewers[vid] = peer
    try:
        await ws.send(json.dumps({"t": "joined"}))
        await sess.host.send(json.dumps({"t": "viewer", "vid": vid}))
        async for msg in ws:
            if isinstance(msg, bytes) or len(msg) > MAX_TEXT:
                break
            data = parse(msg)
            if data.get("t") == "to_host":
                await sess.host.send(json.dumps({"t": "from", "vid": vid, "d": data.get("d")}))
    finally:
        sess.viewers.pop(vid, None)
        peer.task.cancel()
        try:
            await sess.host.send(json.dumps({"t": "gone", "vid": vid}))
        except Exception:
            pass


def make_handler(args):
    async def handler(ws):
        ip = client_ip(ws, args.trust_proxy)
        try:
            first = parse(await asyncio.wait_for(ws.recv(), HELLO_TIMEOUT))
            if first.get("t") == "host":
                await run_host(ws, ip, args.max_viewers)
            elif first.get("t") == "join":
                await run_viewer(ws, first, ip)
        except Exception as e:  # closed connections, timeouts, bad input
            log.debug("connection ended: %s", type(e).__name__)
    return handler


def health(connection, request):
    if request.path == "/health":
        return connection.respond(HTTPStatus.OK, "Webcam-Cloner relay: ok\n")
    return None


async def main(args):
    async with serve(make_handler(args), args.host, args.port, max_size=MAX_BINARY + 16,
                     ping_interval=20, ping_timeout=20, process_request=health):
        log.info("relay listening on %s:%d", args.host, args.port)
        await asyncio.Future()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Webcam-Cloner relay server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--max-viewers", type=int, default=3, help="viewers per session")
    p.add_argument("--trust-proxy", action="store_true",
                   help="use X-Forwarded-For for rate limits (only behind your own reverse proxy)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(a))
    except KeyboardInterrupt:
        pass
