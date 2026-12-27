"""Звук «Музыки»: mpv без окна, команды и события через JSON IPC.

mpv запускается к первому треку и закрывается, когда музыка кончилась или долго стоит на паузе: пока он работает,
резервное копирование и install.sh считают, что телевизор занят (pgrep -x mpv). Связь — пара сокетов, а не файл сокета:
«Музыка» закрылась или упала — сокет закрывается вместе с ней, и mpv завершается сам, звук без хозяина не остаётся.
Адрес трека уходит командой loadfile, а не аргументом: в списке процессов его не видно.

События (в потоке чтения): on_event(kind, data) — pos {pos}, dur {dur}, pause {paused}, loaded {}, end {reason: eof | error},
quit {}. Без GTK. Тесты — tests/test_music.py (с настоящим mpv, если он установлен).
"""
from __future__ import annotations

import json
import logging
import shutil
import socket
import subprocess
import threading
from typing import Callable

log = logging.getLogger(__name__)

CLIENT = "slimhub-music"      # имя в PipeWire: по нему свой звук отличается от чужого (others.py)
# seekable=0: ffmpeg не прыгает в конец файла за тегами MP3 и обратно — это два лишних соединения (DNS, TLS) до
# первого звука: замерено 10,5 с против 3,6 с. Перемотка внутри песни остаётся: песня целиком помещается в кэш mpv.
ARGS = ["--no-config", "--idle=yes", "--no-video", "--audio-display=no", "--no-terminal", "--ytdl=no", "--load-scripts=no",
        "--input-default-bindings=no", "--input-media-keys=no", "--cache=yes", "--demuxer-max-bytes=64MiB",
        "--stream-lavf-o=seekable=0", "--network-timeout=20", "--keep-open=no", "--audio-client-name=" + CLIENT,
        "--title=Slimhub"]


class MusicPlayer:
    def __init__(self, on_event: Callable[[str, dict], None], mpv: str | None = None, extra: list[str] | None = None):
        self.on_event = on_event
        self.mpv = mpv or shutil.which("mpv")
        self.extra = extra or []
        self.proc: subprocess.Popen | None = None
        self.sock: socket.socket | None = None
        self.lock = threading.RLock()
        self.entry = 0          # playlist_entry_id нынешнего трека: события прежнего файла отбрасываются
        self.want = 0           # request_id последней команды loadfile

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _ensure(self) -> bool:
        if self.running() and self.sock is not None:
            return True
        if not self.mpv:
            return False
        ours, theirs = socket.socketpair()
        try:
            self.proc = subprocess.Popen([self.mpv, *ARGS, f"--input-ipc-client=fd://{theirs.fileno()}", *self.extra],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         pass_fds=[theirs.fileno()])
        except OSError as e:
            log.error("mpv не запустился: %s", e)
            ours.close()
            return False
        finally:
            theirs.close()
        self.sock, self.entry = ours, 0
        threading.Thread(target=self._read, args=(ours, self.proc), daemon=True, name="music-mpv").start()
        for i, prop in enumerate(("time-pos", "duration", "pause"), 1):
            self._send("observe_property", i, prop)
        return True

    def _send(self, *cmd, rid: int = 0):
        s = self.sock
        if s is None:
            return
        try:
            s.sendall(json.dumps({"command": list(cmd), "request_id": rid}).encode() + b"\n")
        except OSError as e:
            log.debug("mpv: %s", e)

    # ---------- команды ----------
    def load(self, url: str, headers: dict | None = None, start: float = 0) -> bool:
        """Играть адрес вместо нынешнего. False — mpv не установлен или не запустился."""
        with self.lock:
            if not self._ensure():
                return False
            self.entry = -1             # пока mpv не назвал номер нового файла, чужие события не слушаем
            self.want += 1
            self._send("change-list", "http-header-fields", "clr", "")
            for k, v in (headers or {}).items():
                self._send("change-list", "http-header-fields", "append", f"{k}: {v}")
            self._send("set_property", "start", f"{start:.1f}" if start > 1 else "none")
            self._send("set_property", "pause", False)
            self._send("loadfile", url, "replace", rid=1000 + self.want)
            return True

    def pause(self, on: bool):
        with self.lock:
            self._send("set_property", "pause", bool(on))

    def stop(self):
        """Замолчать, mpv остаётся ждать следующий адрес."""
        with self.lock:
            self.entry = -1
            self._send("stop")

    def seek(self, sec: float):
        with self.lock:
            self._send("seek", max(0.0, float(sec)), "absolute")

    def quit(self):
        """Закрыть mpv (музыка кончилась, долгая пауза, выход). Событие quit при этом не приходит."""
        with self.lock:
            s, p, self.sock, self.proc = self.sock, self.proc, None, None
            if s is not None:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                s.close()
        if p is not None:
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

    # ---------- события ----------
    def _read(self, s: socket.socket, proc: subprocess.Popen):
        buf = b""
        while True:
            try:
                chunk = s.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    self._handle(json.loads(line), s)
                except ValueError:
                    continue
                except Exception:  # noqa: BLE001 — ошибка обработчика не должна оборвать чтение
                    log.exception("событие mpv")
        with self.lock:
            mine = self.sock is s
            if mine:
                self.sock = self.proc = None
        s.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if mine:
            log.warning("mpv закрылся сам (код %s)", proc.returncode)
            self.on_event("quit", {})

    def _handle(self, ev: dict, s: socket.socket):
        with self.lock:
            if self.sock is not s:
                return
            if ev.get("request_id") == 1000 + self.want:
                self.entry = (ev.get("data") or {}).get("playlist_entry_id") or 0
                if ev.get("error") == "success":
                    return
                out = ("end", {"reason": "error"})
            elif self.entry == -1:
                return                                   # ещё события прежнего файла
            else:
                out = self._event(ev)
        if out:
            self.on_event(*out)

    def _event(self, ev: dict):
        e, data = ev.get("event"), ev.get("data")
        if e == "property-change":
            num = isinstance(data, (int, float)) and not isinstance(data, bool)
            if ev.get("name") == "time-pos" and num:
                return "pos", {"pos": float(data)}
            if ev.get("name") == "duration" and num:
                return "dur", {"dur": float(data)}
            if ev.get("name") == "pause" and isinstance(data, bool):
                return "pause", {"paused": data}
        elif e == "file-loaded":
            return "loaded", {}
        elif e == "end-file" and ev.get("playlist_entry_id") == self.entry and ev.get("reason") in ("eof", "error"):
            return "end", {"reason": ev["reason"]}
        return None
