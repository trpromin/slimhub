#!/usr/bin/env python3
"""Поддельный Spotify Soloist для tests/test_music_spotify.py: те же команды запуска и тот же WebSocket, звука нет.

Ключ «good-key…» принимается, другой — нет. Вход есть, если в папке данных лежит файл session; файл remote — действие
«с телефона»: pair | pause | play | other | away | die. Песня длится DUR секунд; файл autoplay — после неё начинается чужая.
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path

DUR = 1.2
argv = sys.argv[1:]
opt = lambda k: argv[argv.index(k) + 1]  # noqa: E731
if "--version" in argv:
    print("soloist 9.9.9 build 1 (20270101) (gfake) (linux/x86_64)")
    sys.exit(0)
data = Path(opt("--data-dir"))
if argv[0] == "setup-api-key":
    key = sys.stdin.readline().strip()
    if not key.startswith("good-key"):
        sys.exit(1)
    (data / "key").write_text(key)
    sys.exit(0)
if (data / "expired").exists() and b"".join((b"#fre", b"sh")) not in Path(__file__).read_bytes():
    sys.exit(10)
if not (data / "key").exists():
    sys.exit(1)

lock = threading.RLock()
st = {"status": "idle", "uri": "", "at": 0.0, "when": time.time(), "active": False, "logged": (data / "session").exists()}
conns = []


def send(c, d):
    b = json.dumps(d).encode()
    c.sendall(b"\x81" + (bytes([len(b)]) if len(b) < 126 else b"\x7e" + struct.pack("!H", len(b))) + b)


def out(d):
    with (data / "log").open("a") as f:
        f.write("> " + json.dumps(d) + "\n")
    for c in list(conns):
        try:
            send(c, d)
        except OSError:
            conns.remove(c)


def pos():
    return st["at"] + (time.time() - st["when"] if st["status"] == "playing" else 0)


def position():
    return {"position_ms": int(pos() * 1000), "timestamp_ms": int(time.time() * 1000), "speed": 1.0}


def item():
    return {"uri": st["uri"], "entity_type": "track", "decorations": {"playback": {"duration_ms": int(DUR * 1000)}}}


def state():
    return {"type": "playback_state", "status": st["status"], "item": item() if st["uri"] else None, "position": position()}


def status(s):
    st["at"], st["when"] = pos(), time.time()
    st["status"] = s
    out({"type": "playback_changed", "status": s})


def song(uri):
    st.update(uri=uri, at=0.0, when=time.time(), status="playing", active=True)
    out({"type": "track_changed", "item": item()})
    out(state())


def command(c, d):
    with (data / "log").open("a") as f:
        f.write("< " + json.dumps(d) + "\n")
    cmd = d.get("command")
    if not st["logged"]:
        return send(c, {"type": "error", "message": "command requires authentication"})
    if cmd == "play" and d.get("uri"):
        if "broken" in d["uri"]:
            return send(c, {"type": "error", "message": "cannot play"})
        song(d["uri"].replace("linked", "relinked"))       # Spotify подставил другую запись
    elif cmd == "play":
        status("playing")
    elif cmd == "pause" and st["status"] == "playing":
        status("paused")
    elif cmd == "seek":
        st["at"], st["when"] = d["position_ms"] / 1000, time.time()
        out({"type": "position_sync", "position": position()})
    send(c, {"type": "command_result", "command": cmd})


def serve(c):
    req = b""
    while b"\r\n\r\n" not in req:
        req += c.recv(4096)
    key = next(x.split(b":", 1)[1].strip() for x in req.split(b"\r\n") if x.lower().startswith(b"sec-websocket-key"))
    acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
    c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
    with lock:
        conns.append(c)
        send(c, {"type": "auth_state", "logged_in": st["logged"], "is_active": False, "device_name": "Slimhub"})
        c.sendall(b"\x89\x02hi")                           # ping
    f = c.makefile("rb")
    while True:
        h = f.read(2)
        if len(h) < 2:
            return
        n = h[1] & 127
        n = struct.unpack("!H", f.read(2))[0] if n == 126 else n
        m = f.read(4)
        b = bytes(x ^ m[i & 3] for i, x in enumerate(f.read(n)))
        if h[0] & 15 == 1:
            with lock:
                command(c, json.loads(b))


def phone():
    while True:
        time.sleep(0.03)
        with lock:
            if st["status"] == "playing" and pos() >= DUR:
                if (data / "autoplay").exists():
                    song("spotify:track:autoplay")
                else:
                    st.update(at=0.0, when=time.time(), status="paused")
                    out({"type": "position_sync", "position": position()})
                    out({"type": "playback_changed", "status": "paused"})
            try:
                act = (data / "remote").read_text()
                (data / "remote").unlink()
            except OSError:
                continue
            if act == "pair":
                (data / "session").write_text("x")
                st["logged"] = True
                out({"type": "auth_state", "logged_in": True, "is_active": True, "device_name": "Slimhub"})
            elif act in ("pause", "play"):
                status({"pause": "paused", "play": "playing"}[act])
            elif act == "other":
                song("spotify:track:phone")
            elif act == "away":
                out({"type": "device_changed", "is_active": False, "device_name": "Slimhub"})
            elif act == "die":
                os._exit(3)


s = socket.create_server(("127.0.0.1", 0))
(data / "soloist.pid").write_text(str(os.getpid()))
(data / "ws.port").write_text(str(s.getsockname()[1]))
threading.Thread(target=phone, daemon=True).start()
while True:
    threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
