"""Воспроизведение в mpv с отчётами в Jellyfin.

mpv получает поток напрямую (/Videos/{id}/stream?static=true): файл играет как есть, без перекодирования,
с аппаратным декодированием. Токен — заголовком Authorization (--http-header-fields), не в адресе, и только серверу Jellyfin:
адрес удалённого файла (.strm) задаёт тот, кто его подложил, и токен по нему уходить не должен.
Элементы управления рисует скрипт mpv/slimhub-osc.lua. Состояние mpv читается через JSON IPC
(--input-ipc-server); в Jellyfin уходят начало, прогресс раз в 10 с и при паузе, остановка с позицией —
так «Продолжить» работает и в других клиентах Jellyfin.

Другие источники (модули) запускают mpv через Player.play_url: обычный адрес или файл, свои заголовки HTTP
и, по желанию, report(what, seconds, paused) — так источник сам сохраняет позицию.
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
from urllib.parse import urlsplit

from slimhub.music import remote as music_remote

from . import themes
from .jellyfin import TICKS, Client, JellyfinError

log = logging.getLogger(__name__)

LUA = Path(__file__).resolve().parent / "mpv" / "slimhub-osc.lua"
PROGRESS_EVERY = 10.0


def track_ids(streams: list[dict]) -> tuple[dict, dict]:
    """Индекс потока Jellyfin → номер дорожки mpv (aid/sid) для встроенных дорожек.
    mpv нумерует дорожки каждого типа с 1 в порядке контейнера."""
    aids, sids = {}, {}
    emb = sorted((s for s in streams if not s.get("IsExternal")), key=lambda s: s.get("Index", 0))
    for s in emb:
        if s.get("Type") == "Audio":
            aids[s.get("Index")] = len(aids) + 1
        elif s.get("Type") == "Subtitle":
            sids[s.get("Index")] = len(sids) + 1
    return aids, sids


def own_url(server: str, url: str) -> bool:
    """Адрес ведёт на сам сервер Jellyfin (та же схема, имя и порт): только ему можно отдать токен."""
    def origin(u):
        p = urlsplit(u)
        return p.scheme, (p.hostname or "").lower(), p.port or {"http": 80, "https": 443}.get(p.scheme)
    try:
        return origin(url) == origin(server)
    except ValueError:              # порт не число
        return False


def external_subs(client: Client, item_id: str, src: dict) -> list[dict]:
    """Внешние субтитры (отдельные файлы рядом с видео): адрес, название, язык, индекс Jellyfin."""
    out = []
    for s in src.get("MediaStreams") or []:
        if s.get("Type") != "Subtitle" or not s.get("IsExternal"):
            continue
        url = s.get("DeliveryUrl")
        if url:
            url = client.server + (url if url.startswith("/") else "/" + url)
        else:
            ext = (s.get("Codec") or "srt").lower().replace("subrip", "srt")
            url = client.url(f"/Videos/{item_id}/{src.get('Id')}/Subtitles/{s.get('Index')}/0/Stream.{ext}")
        out.append({"url": url, "title": s.get("DisplayTitle") or s.get("Title") or "", "lang": s.get("Language") or "",
                    "index": s.get("Index")})
    return out


def build_argv(mpv: str, url: str, sock: str, start_sec: float, title: str, meta: str, badge: str, lang: str,
               auth: str = "", alang: str = "", slang: str = "", headers: dict | None = None,
               theme: str | None = None, keys: dict | None = None, audio: str | None = None,
               pause: bool = True) -> list[str]:
    th = themes.get(theme)
    argv = [mpv, url,
            "--fs", "--force-window=immediate", "--keep-open=no", "--idle=no", "--no-terminal",
            "--osc=no", "--osd-bar=no", "--pause=" + ("yes" if pause else "no"), "--input-default-bindings=yes",
            "--save-position-on-quit=no", "--resume-playback=no",
            "--hwdec=auto-safe", "--cache=yes", "--demuxer-max-bytes=256MiB", "--demuxer-readahead-secs=30",
            "--title=" + (title or "Slimhub"), "--force-media-title=" + (title or ""),
            "--input-ipc-server=" + sock,
            "--script=" + str(LUA),
            "--script-opts-append=slimhub_osc-meta=" + meta,
            "--script-opts-append=slimhub_osc-badge=" + badge,
            "--script-opts-append=slimhub_osc-lang=" + lang,
            "--script-opts-append=slimhub_osc-accent=" + th["acc"],
            "--script-opts-append=slimhub_osc-accent_light=" + th["text"],
            "--script-opts-append=slimhub_osc-ink=" + th["ink"]]
    # Кнопки пуск/пауза и перемотка из Настройки → Пульт и ввод (имена клавиш mpv через пробел)
    for act, names in (keys or {}).items():
        if names:
            argv.append(f"--script-opts-append=slimhub_osc-key_{act}=" + " ".join(names))
    hdr = dict(headers or {})
    if auth:
        hdr["Authorization"] = auth
    for k, v in hdr.items():      # -append: значение с запятыми не делится
        argv.append(f"--http-header-fields-append={k}: {v}")
    if audio:                       # звук отдельным потоком (YouTube)
        argv.append("--audio-files-append=" + audio)
    if start_sec > 1:
        argv.append(f"--start={start_sec:.1f}")
    if alang:
        argv.append("--alang=" + alang)
    if slang:
        argv.append("--slang=" + slang)
    return argv


NOISE = ("vdpau", "vaapi", "hwdec", "libva", "wayland", "x11", "alsa", "pipewire", "pw.", "vo/", "ao/", "[ffmpeg/video]")


def mpv_error(text: str) -> str:
    """Понятная строка из вывода mpv: последняя ошибка загрузки, без предупреждений о видеокарте и звуке."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    useful = [ln for ln in lines if not any(n in ln.lower() for n in NOISE)]
    for ln in reversed(useful):
        low = ln.lower()
        if "error" in low or "failed" in low or "http" in low or "403" in low or "401" in low:
            return ln[:200]
    return ""


class Session:
    """Одно воспроизведение: процесс mpv, поток чтения IPC и отчёты источнику (report)."""

    def __init__(self, item: dict, argv: list[str], sock: str, on_end, report=None, duration: float | None = None,
                 subs: list[dict] | None = None, aids: dict | None = None, sids: dict | None = None,
                 default_audio=None, default_sub=None):
        self.item, self.argv, self.sock, self.on_end = item, argv, sock, on_end
        self.reporter = report          # report(what, seconds, paused, extra) или None
        self.pos = 0.0
        self.duration = duration
        self.paused = False
        self.reason = None
        self.started = False
        self.loaded = False
        self.proc: subprocess.Popen | None = None
        self.subs = subs or []
        self.aids, self.sids = aids or {}, sids or {}
        self.default_audio, self.default_sub = default_audio, default_sub

    # ---- отчёты ----
    def report(self, what: str, extra: dict | None = None):
        if self.reporter is None:
            return
        try:
            self.reporter(what, self.pos, self.paused, extra or {})
        except Exception as e:  # noqa: BLE001 — отчёт не должен ронять плеер
            log.warning("Отчёт %s не ушёл: %s", what, e)

    # ---- mpv ----
    def start(self):
        try:
            os.unlink(self.sock)
        except FileNotFoundError:
            pass
        music_remote.send("yield")      # музыка в фоне не играет поверх фильма
        self.proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, close_fds=True)
        threading.Thread(target=self.run, daemon=True, name="cinema-mpv").start()

    def connect(self) -> socket.socket | None:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and self.proc.poll() is None:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.sock)
                return s
            except OSError:
                s.close()
                time.sleep(0.2)
        return None

    def send(self, s: socket.socket, *cmd):
        try:
            s.sendall(json.dumps({"command": list(cmd)}).encode() + b"\n")
        except OSError:
            pass

    def on_loaded(self, s):
        if self.loaded:
            return
        self.loaded = True
        # Дорожки по умолчанию из настроек пользователя Jellyfin (язык звука и субтитров, режим субтитров).
        if self.default_audio in self.aids:
            self.send(s, "set_property", "aid", self.aids[self.default_audio])
        if self.default_sub is not None and self.default_sub < 0:
            self.send(s, "set_property", "sid", "no")
        elif self.default_sub in self.sids:
            self.send(s, "set_property", "sid", self.sids[self.default_sub])
        for sub in self.subs:
            flag = "select" if sub["index"] == self.default_sub else "auto"
            self.send(s, "sub-add", sub["url"], flag, sub["title"], sub["lang"])
        # mpv стартует на паузе, чтобы дорожки были выбраны до первого кадра
        self.send(s, "set_property", "pause", False)
        if not self.started:
            self.started = True
            self.report("start")

    def run(self):
        s = self.connect()
        last = 0.0
        if s is not None:
            for i, prop in enumerate(("time-pos", "pause", "duration"), 1):
                self.send(s, "observe_property", i, prop)
            # файл мог загрузиться раньше, чем подключились к IPC (событие file-loaded уже прошло)
            try:
                s.sendall(json.dumps({"command": ["get_property", "duration"], "request_id": 7}).encode() + b"\n")
            except OSError:
                pass
            buf = b""
            s.settimeout(1.0)
            while True:
                try:
                    chunk = s.recv(65536)
                except socket.timeout:
                    chunk = None
                except OSError:
                    break
                if chunk == b"":
                    break
                if chunk:
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            continue
                        e = ev.get("event")
                        if ev.get("request_id") == 7 and ev.get("error") == "success" and ev.get("data") is not None:
                            self.on_loaded(s)
                        elif e == "file-loaded":
                            self.on_loaded(s)
                        elif e == "property-change":
                            name, data = ev.get("name"), ev.get("data")
                            if name == "time-pos" and isinstance(data, (int, float)):
                                self.pos = float(data)
                            elif name == "duration" and isinstance(data, (int, float)):
                                self.duration = float(data)
                            elif name == "pause" and isinstance(data, bool) and data != self.paused:
                                self.paused = data
                                if self.started:
                                    self.report("progress", {"EventName": "Pause" if data else "Unpause"})
                                    last = time.monotonic()
                        elif e == "end-file":
                            self.reason = ev.get("reason")
                if self.started and time.monotonic() - last >= PROGRESS_EVERY:
                    last = time.monotonic()
                    self.report("progress", {"EventName": "TimeUpdate"})
            s.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        err = b""
        try:
            err = self.proc.stderr.read()[-2000:] if self.proc.stderr else b""
        except OSError:
            pass
        ended = self.reason == "eof"
        if ended and self.duration:
            self.pos = self.duration
        if self.started:
            self.report("stopped", {"ended": ended, "duration": self.duration})
        try:
            os.unlink(self.sock)
        except OSError:
            pass
        failed = not self.started
        if failed:
            log.error("mpv не воспроизвёл %s (код %s): %s", self.item.get("name"), self.proc.returncode,
                      err.decode("utf-8", "replace").strip()[-500:])
        self.on_end({"id": self.item["id"], "positionTicks": int(self.pos * TICKS), "ended": ended, "failed": failed,
                     "error": mpv_error(err.decode("utf-8", "replace")) if failed else ""})


class JellyfinReport:
    """Отчёты о просмотре в Jellyfin: начало, прогресс, остановка с позицией."""

    def __init__(self, client: Client, item_id: str, src: dict, play_session: str | None):
        self.client, self.item_id, self.src, self.play_session = client, item_id, src, play_session

    def body(self, pos: float, paused: bool, extra: dict | None = None) -> dict:
        b = {"ItemId": self.item_id, "MediaSourceId": self.src.get("Id"), "PlaySessionId": self.play_session,
             "PositionTicks": int(pos * TICKS), "IsPaused": paused, "CanSeek": True,
             "PlayMethod": "DirectPlay", "RepeatMode": "RepeatNone"}
        b.update(extra or {})
        return b

    def __call__(self, what: str, pos: float, paused: bool, extra: dict):
        extra = {k: v for k, v in (extra or {}).items() if k[:1].isupper()}    # только поля Jellyfin
        try:
            self.client.report(what, self.body(pos, paused, extra))
        except JellyfinError as e:
            log.warning("Отчёт %s в Jellyfin не ушёл: %s", what, e)


class Player:
    def __init__(self, on_event, lang: str = "ru", mpv: str | None = None, theme: str | None = None,
                 keys: dict | None = None):
        self.on_event = on_event
        self.theme = theme
        self.keys = keys or {}      # действие → имена клавиш mpv (keymap.mpv_keys), со следующего запуска mpv
        self.lang = lang
        self.mpv = mpv or shutil.which("mpv")
        self.session: Session | None = None
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return bool(self.session and self.session.proc and self.session.proc.poll() is None)

    def sock_path(self) -> str:
        rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        return os.path.join(rt, f"slimhub-cinema-mpv-{os.getpid()}.sock")

    def play_url(self, item: dict, url: str, start_sec: float = 0, headers: dict | None = None, report=None,
                 duration: float | None = None, subs: list[dict] | None = None, audio: str | None = None) -> dict:
        """Воспроизведение для любого источника: адрес (http/https) или путь к файлу. audio — отдельный поток звука.
        item: {id, name, meta, badge}; report(what, seconds, paused, extra): what — start | progress | stopped."""
        if not self.mpv:
            return {"ok": False, "code": "no_mpv"}
        if not url:
            return {"ok": False, "code": "no_source"}
        with self.lock:
            if self.busy():
                return {"ok": False, "code": "busy"}
            sock = self.sock_path()
            # На паузе стартуем, только если до первого кадра надо выбрать дорожки (субтитры). Иначе (YouTube, файлы)
            # видео идёт само, как загрузится: пока грузится поток, значок паузы на экране сбивал с толку.
            argv = build_argv(self.mpv, url, sock, start_sec, item.get("name") or "", item.get("meta") or "",
                              item.get("badge") or "", self.lang, headers=headers,
                              theme=self.theme, keys=self.keys, audio=audio, pause=bool(subs))
            self.session = Session(item, argv, sock, self._ended, report=report, duration=duration, subs=subs)
            self.session.start()
            return {"ok": True}

    def play(self, client: Client, item: dict, start_ticks: int = 0, prefs: dict | None = None) -> dict:
        """Воспроизведение из Jellyfin: PlaybackInfo, поток Direct Play, дорожки и отчёты в Jellyfin."""
        if not self.mpv:
            return {"ok": False, "code": "no_mpv"}
        with self.lock:
            if self.busy():
                return {"ok": False, "code": "busy"}
            info = client.playback_info(item["id"], start_ticks)
            if info.get("ErrorCode"):
                return {"ok": False, "code": "playback", "error": str(info.get("ErrorCode"))}
            sources = info.get("MediaSources") or []
            if not sources:
                return {"ok": False, "code": "no_source"}
            src = sources[0]
            path = src.get("Path") or ""
            if src.get("IsRemote") and path.startswith(("http://", "https://")):
                url = path
            else:
                url = client.stream_url(item["id"], src, info.get("PlaySessionId"))
            sock = self.sock_path()
            prefs = prefs or {}
            argv = build_argv(self.mpv, url, sock, start_ticks / TICKS, item.get("name") or "", item.get("meta") or "",
                              item.get("badge") or "", self.lang, client.auth_header() if own_url(client.server, url) else "",
                              prefs.get("alang", ""), prefs.get("slang", ""), theme=self.theme, keys=self.keys)
            aids, sids = track_ids(src.get("MediaStreams") or [])
            self.session = Session(item, argv, sock, self._ended,
                                   report=JellyfinReport(client, item["id"], src, info.get("PlaySessionId")),
                                   duration=(src.get("RunTimeTicks") or 0) / TICKS or None,
                                   subs=external_subs(client, item["id"], src), aids=aids, sids=sids,
                                   default_audio=src.get("DefaultAudioStreamIndex"),
                                   default_sub=src.get("DefaultSubtitleStreamIndex"))
            self.session.start()
            return {"ok": True}

    def _ended(self, data: dict):
        self.on_event("playback", data)

    def stop(self):
        s = self.session
        if s and s.proc and s.proc.poll() is None:
            s.proc.terminate()
