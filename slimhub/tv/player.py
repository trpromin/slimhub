"""Один процесс mpv на всё время просмотра: каналы переключаются через его IPC (loadfile), окно не мигает.

События наружу — on_event(имя, аргумент): playing · dead (поток не открылся или оборвался) · closed · кнопки пульта из
slimhub-tv.lua (next, prev, digit, menu, back, info, reload).
Сокет называется slimhub-cinema-mpv-tv-<pid>.sock: по этому имени плеер ставят на паузу slimhub-autopause (ушли на
другой экран) и голосовой поиск (пока слушает).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from slimhub import keymap

log = logging.getLogger(__name__)

LUA = Path(__file__).parent / "mpv" / "slimhub-tv.lua"
OPEN_TIMEOUT = 20.0      # с: не показал ни кадра — поток не отвечает
EVENTS = ("next", "prev", "digit", "menu", "back", "info", "reload")


def socket_path() -> str:
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", f"slimhub-cinema-mpv-tv-{os.getpid()}.sock")


def build_argv(mpv: str, sock: str, settings: dict | None = None) -> list[str]:
    argv = [mpv, "--idle=yes", "--fs", "--force-window=immediate", "--keep-open=no", "--no-terminal", "--osc=no",
            "--osd-bar=no", "--input-default-bindings=no", "--ytdl=no", "--load-unsafe-playlists=no",
            "--hwdec=auto-safe", "--cache=yes", "--demuxer-max-bytes=128MiB", "--network-timeout=15",
            "--save-position-on-quit=no", "--resume-playback=no", "--title=Slimhub TV",
            "--input-ipc-server=" + sock, "--script=" + str(LUA)]
    keys = keymap.mpv_keys(settings, ("back", "menu", "play", "rewind", "forward"))
    for act, found in keys.items():
        if found:
            argv.append(f"--script-opts-append=slimhub_tv-key_{act}=" + " ".join(found))
    return argv


class MpvPlayer:
    def __init__(self, on_event, settings=lambda: None, mpv: str | None = None, extra: list | None = None,
                 sock: str | None = None, timeout: float = OPEN_TIMEOUT, before=None):
        self.on_event, self.settings, self.before = on_event, settings, before
        self.mpv, self.extra, self.timeout = mpv, list(extra or []), timeout
        self.path = sock or socket_path()
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.conn: socket.socket | None = None
        self.queue: list[list] = []      # команды до соединения с IPC
        self.awaiting = False            # loadfile отправлен, новый файл ещё не начался: чужие события не наши
        self.entry = None
        self.timer: threading.Timer | None = None

    def available(self) -> bool:
        return bool(self.mpv or shutil.which("mpv"))

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    # ---------- команды ----------
    def play(self, url: str, referrer: str = "", agent: str = "", title: str = ""):
        with self.lock:
            if not self.running():
                self._spawn()
            self.awaiting = True
            self._arm()
            self._send("set_property", "referrer", referrer)
            self._send("set_property", "user-agent", agent or "Slimhub")
            self._send("set_property", "force-media-title", title)
            self._send("set_property", "pause", False)
            self._send("loadfile", url, "replace")

    def banner(self, title: str, sub: str, hints: list[tuple[str, str]]):
        with self.lock:
            if self.running():
                self._send("script-message", "slimhub-tv-banner", title, sub, *[x for pair in hints for x in pair])

    def resume(self):
        with self.lock:
            if self.running():
                self._send("set_property", "pause", False)

    def stop(self):
        with self.lock:
            self._disarm()
            proc, self.proc = self.proc, None
            conn, self.conn = self.conn, None
            self.queue = []
        if proc is None:
            return
        try:
            if conn:
                conn.sendall(b'{"command":["quit"]}\n')
            else:
                proc.terminate()
        except OSError:
            proc.terminate()

        def reap():
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()

        threading.Thread(target=reap, daemon=True).start()

    # ---------- процесс и IPC ----------
    def _spawn(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass
        if self.before:
            self.before()
        argv = build_argv(self.mpv or "mpv", self.path, self.settings()) + self.extra
        self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, close_fds=True)
        self.conn, self.queue = None, []
        threading.Thread(target=self._run, args=(self.proc,), daemon=True, name="tv-mpv").start()

    def _send(self, *cmd):
        if self.conn is None:
            self.queue.append(list(cmd))
            return
        try:
            self.conn.sendall(json.dumps({"command": list(cmd)}).encode() + b"\n")
        except OSError:
            pass

    def _arm(self):
        self._disarm()
        proc = self.proc

        def late():
            with self.lock:
                if proc is not self.proc or self.timer is not t:
                    return
                self.timer = None
            self.on_event("dead", "")

        t = self.timer = threading.Timer(self.timeout, late)
        t.daemon = True
        t.start()

    def _disarm(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def _connect(self, proc):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and proc.poll() is None:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect(self.path)
                return s
            except OSError:
                s.close()
                time.sleep(0.05)
        return None

    def _run(self, proc):
        s = self._connect(proc)
        if s is not None:
            with self.lock:
                if proc is not self.proc:
                    s.close()
                    return
                self.conn = s
                queued, self.queue = self.queue, []
                for cmd in queued:
                    self._send(*cmd)
            buf = b""
            try:
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for line in lines:
                        try:
                            self._event(proc, json.loads(line))
                        except ValueError:
                            continue
                        except Exception:  # noqa: BLE001 — ошибка в обработке не должна оборвать чтение
                            log.exception("событие плеера")
            except OSError:
                pass
            s.close()
        proc.wait()
        with self.lock:
            if proc is not self.proc:      # закрыли сами (stop) — сообщать нечего
                return
            self.proc, self.conn = None, None
            self._disarm()
        self.on_event("closed", "")

    def _event(self, proc, msg: dict):
        ev = msg.get("event")
        out = None
        with self.lock:
            if proc is not self.proc:
                return
            if ev == "start-file":
                self.awaiting, self.entry = False, msg.get("playlist_entry_id")
            elif ev == "playback-restart" and not self.awaiting:
                self._disarm()
                out = ("playing", "")
            elif (ev == "end-file" and not self.awaiting and msg.get("reason") in ("error", "eof")
                  and msg.get("playlist_entry_id") == self.entry):
                self._disarm()
                out = ("dead", "")
            elif ev == "client-message":
                args = msg.get("args") or []
                if len(args) >= 2 and args[0] == "slimhub-tv" and args[1] in EVENTS:
                    out = (args[1], str(args[2]) if len(args) > 2 else "")
        if out:
            self.on_event(*out)
