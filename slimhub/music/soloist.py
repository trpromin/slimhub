"""Звук Spotify: официальный клиент без окна Spotify Soloist (https://developer.spotify.com/documentation/soloist).

Soloist скачивается с сервера Spotify в ~/.local/share/slimhub/soloist, когда человек подключает сервис: в пакет Slimhub он не
входит, раздавать его нельзя. Сборка работает 90 дней, поэтому раз в REFRESH дней в фоне берётся новая, а истёкшая (код
выхода 10) заменяется сразу.

Soloist — класс с тем же набором команд и событий, что у MusicPlayer (player.py): очередь (service.py) не знает, кто играет.
Отличия: адрес — URI песни; запуск и связь идут в своём потоке, load() не ждёт; события ещё remote {playing} — пуск или
пауза нажаты в приложении Spotify. Управление — WebSocket на 127.0.0.1, порт выбирает система.

Песни запускаются по одной, очередь ведёт Slimhub. Конец песни Soloist отдельно не сообщает: он виден по тому, что у самого
конца воспроизведение остановилось или началась чужая песня (автоподбор Spotify). Чужая песня посреди нашей значит, что
человек выбрал её на телефоне, — тогда Slimhub отпускает плеер и не мешает.
"""
from __future__ import annotations

import io
import json
import logging
import os
import platform
import re
import shutil
import signal
import subprocess
import tarfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.request import Request, urlopen

from .player import CLIENT
from .providers import ProviderError
from .wsclient import WebSocket, WsClosed

log = logging.getLogger(__name__)

URL = "https://soloist-builds.spotifycdn.com/soloist_release_{arch}.tar.gz"
ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "arm64", "arm64": "arm64", "armv7l": "arm32"}
MAX_TAR = 200 * 2 ** 20
REFRESH = 30 * 86400.0     # с: сборка старше — взять новую (Spotify отключает сборки через 90 дней)
EXPIRED = 10               # код выхода Soloist: срок сборки вышел
DEVICE = "Slimhub"         # имя в списке устройств приложения Spotify
START_WAIT = 20.0          # с: запуск до первого ответа
LOGIN_WAIT = 12.0          # с: восстановление сохранённого входа
PLAY_WAIT = 20.0           # с: от команды «играть» до звука
LINGER = 120.0             # с без дела: процесс закрывается
NEAR = 2.5                 # с до конца: остановка здесь — песня доиграла
OWN = 1.5                  # с после своей команды: смена «играет / пауза» — её следствие
TICK = 0.25


# ---------- программа ----------
class Installer:
    """Скачать и обновить Soloist. folder — ~/.local/share/slimhub/soloist."""

    def __init__(self, folder: Path, url: str | None = None):
        self.folder, self.url = Path(folder), url
        self.lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.folder / "soloist"

    def ready(self) -> bool:
        return os.access(self.path, os.X_OK)

    def stale(self) -> bool:
        try:
            return time.time() - self.path.stat().st_mtime > REFRESH
        except OSError:
            return True

    def ensure(self) -> Path:
        with self.lock:
            if not self.ready():
                self._download()
        return self.path

    def update(self):
        with self.lock:
            self._download()

    def update_if_stale(self):
        """В фоне: новая сборка ложится рядом и подменяет файл; работающий процесс доигрывает на прежней."""
        if self.ready() and self.stale():
            threading.Thread(target=self._quiet, daemon=True, name="soloist-update").start()

    def _quiet(self):
        try:
            self.update()
            log.info("Soloist обновлён")
        except ProviderError as e:
            log.warning("Soloist не обновлён: %s", e)

    def _download(self):
        arch = ARCH.get(platform.machine().lower())
        if arch is None:
            raise ProviderError("no_module", "Soloist: неизвестный процессор " + platform.machine())
        try:
            with urlopen(Request(self.url or URL.format(arch=arch), headers={"User-Agent": "Slimhub"}), timeout=30) as r:
                data = r.read(MAX_TAR + 1)
        except OSError as e:
            raise ProviderError("network", f"Soloist: {e}") from e
        if len(data) > MAX_TAR:
            raise ProviderError("server", "Soloist: архив слишком велик")
        tmp = self.folder / "soloist.new"
        try:
            # из архива берётся один файл по имени: пути внутри архива никуда не ведут
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                m = next((x for x in tar if x.isfile() and x.name.rsplit("/", 1)[-1] == "soloist"), None)
                if m is None or m.size > MAX_TAR:
                    raise ProviderError("server", "Soloist: в архиве нет программы")
                body = tar.extractfile(m).read()
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(body)
            tmp.chmod(0o755)
            os.replace(tmp, self.path)
        except (tarfile.TarError, EOFError) as e:
            raise ProviderError("server", f"Soloist: {e}") from e
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise ProviderError("internal", f"Soloist: {e}") from e


def save_key(binary: Path, data_dir: Path, key: str):
    """Ключ Soloist сохраняет сам в своей папке; ключ идёт через stdin, в списке процессов его не видно."""
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    data_dir.chmod(0o700)
    try:
        r = subprocess.run([str(binary), "setup-api-key", "--data-dir", str(data_dir)], input=key + "\n", text=True,
                           capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ProviderError("no_module", f"Soloist: {type(e).__name__}") from e
    if r.returncode == EXPIRED:
        raise ProviderError("expired_build")
    if r.returncode != 0:
        raise ProviderError("bad_key", "Soloist не принял ключ")


def kill_leftover(data_dir: Path):
    """Прежний Soloist с этой же папкой (вход заново, сбой): двух сразу он не допускает."""
    try:
        pid = int((data_dir / "soloist.pid").read_text().split()[0])
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError, IndexError):
        return
    if str(data_dir).encode() not in args:          # номер достался другой программе
        return
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            if not Path(f"/proc/{pid}").exists() or Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


# Обёртка: «Музыка» закрылась или упала — её конец трубы закрывается, и Soloist завершается. Звук без хозяина не остаётся.
GUARD = 'exec 3<&0; (read -r _ <&3 || kill $$) >/dev/null 2>&1 & exec "$@" 3<&- </dev/null'


class Soloist:
    def __init__(self, on_event: Callable[[str, dict], None], data_dir: Path, installer: Installer, name: str = DEVICE):
        self.on_event = on_event
        self.data_dir, self.installer, self.name = Path(data_dir), installer, name
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None
        self.ws: WebSocket | None = None
        self.halt = threading.Event()        # свой у каждого запуска: закрытие старого не мешает новому
        self.linger: threading.Timer | None = None
        self.logged_in = False
        self.up_at = 0.0                     # когда установлена связь
        self.failure = ""                    # почему процесс закрылся сам (код ошибки)
        # что играет у Soloist
        self.status = ""
        self.item = ""
        self.dur = 0.0
        self.anchor = (0.0, 0.0, 1.0)        # место (с), когда (с Unix), скорость
        # что просили играть
        self.target: dict | None = None      # {uri, start, sent, before, ok, item}
        self.paused = False
        self.own_at = 0.0
        self.near_at = 0.0

    # ---------- команды (как у MusicPlayer) ----------
    def running(self) -> bool:
        return self.target is not None and self.thread is not None and self.thread.is_alive()

    def start(self):
        """Запустить Soloist и ждать (вход: человек выбирает Slimhub в приложении Spotify)."""
        with self.lock:
            self._linger_off()
            if self.thread is None or not self.thread.is_alive() or self.halt.is_set():
                self.halt, self.failure, self.logged_in = threading.Event(), "", False
                self.thread = threading.Thread(target=self._run, args=(self.halt, self.thread), daemon=True, name="music-soloist")
                self.thread.start()

    def load(self, url: str, headers: dict | None = None, start: float = 0) -> bool:
        with self.lock:
            self.target = {"uri": url, "start": start, "sent": 0.0, "before": "", "ok": False, "item": ""}
            self.paused, self.near_at = False, 0.0
            self.start()
            if self.ws is not None and self.logged_in:
                self._play()
        return True

    def pause(self, on: bool):
        with self.lock:
            self.paused = bool(on)
            if self.target and self.target["ok"]:
                self._cmd("pause" if on else "play")

    def stop(self):
        """Замолчать и ждать следующую песню."""
        with self.lock:
            had, self.target = self.target, None
            if had and had["sent"]:
                self._cmd("pause")

    def seek(self, sec: float):
        with self.lock:
            if self.target and self.target["ok"]:
                self.near_at = 0.0
                self.anchor = (max(0.0, float(sec)), time.time(), self.anchor[2])
                self._cmd("seek", position_ms=int(max(0.0, float(sec)) * 1000))

    def quit(self):
        """Музыка кончилась: Soloist замолкает и ещё LINGER секунд ждёт — следующая песня начнётся сразу."""
        with self.lock:
            self.stop()
            self._linger_off()
            if self.thread is not None and self.thread.is_alive():
                self.linger = threading.Timer(LINGER, self.close)
                self.linger.daemon = True
                self.linger.start()

    def close(self):
        with self.lock:
            self.halt.set()
            self.target = None
            self._linger_off()
            proc, ws, th = self.proc, self.ws, self.thread
        if ws is not None:
            ws.close()
        if proc is not None:
            self._end(proc)
        if th is not None and th is not threading.current_thread():
            th.join(timeout=5)

    def pid(self) -> int | None:
        p = self.proc
        return p.pid if p is not None and p.poll() is None else None

    def _linger_off(self):
        if self.linger:
            self.linger.cancel()
            self.linger = None

    def _cmd(self, command: str, **kw):
        self.own_at = time.monotonic()
        ws = self.ws
        if ws is None:
            return
        try:
            ws.send(json.dumps({"type": "command", "command": command, **kw}))
        except WsClosed as e:
            log.debug("soloist: %s", e)          # поток чтения увидит то же и всё закроет

    def _play(self):
        t = self.target
        t["sent"], t["before"], self.status = time.monotonic(), self.item, ""
        self._cmd("play", uri=t["uri"])

    # ---------- процесс ----------
    @staticmethod
    def _end(proc: subprocess.Popen):
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        finally:
            if proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.write(b"\n")       # сторож обёртки уходит, ничего не завершая
                    proc.stdin.close()
                except (OSError, ValueError):     # трубу уже закрыл другой поток
                    pass

    def _spawn(self, binary: Path) -> subprocess.Popen:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        kill_leftover(self.data_dir)
        for f in ("ws.addr", "ws.port"):
            (self.data_dir / f).unlink(missing_ok=True)
        cache = self.data_dir.parent / (self.data_dir.name + "-cache")
        argv = [str(binary), "--device-name", self.name, "--data-dir", str(self.data_dir), "--cache-dir", str(cache),
                "--cache-size", "500", "--initial-volume", "100", "--ws", "127.0.0.1:0"]
        # имя звукового потока: по нему и по номеру процесса others.py отличает свой звук от чужого
        env = dict(os.environ, PIPEWIRE_PROPS='{ application.name = "%s" }' % CLIENT, PULSE_PROP="application.name=" + CLIENT)
        p = subprocess.Popen(["/bin/sh", "-c", GUARD, "sh", *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, env=env)
        threading.Thread(target=self._drain, args=(p,), daemon=True, name="soloist-log").start()
        return p

    @staticmethod
    def _drain(p: subprocess.Popen):
        for line in p.stdout:
            log.debug("soloist: %s", line.decode("utf-8", "replace").rstrip()[:300])
        p.stdout.close()

    def _run(self, halt: threading.Event, before: threading.Thread | None):
        if before is not None:
            before.join(timeout=10)               # прежний запуск ещё закрывается
        code, tried = None, False
        while not halt.is_set():
            try:
                binary = self.installer.ensure()
                if code == EXPIRED:
                    self.installer.update()
                else:
                    self.installer.update_if_stale()
                with self.lock:
                    if halt.is_set():
                        break
                    proc = self.proc = self._spawn(binary)
            except ProviderError as e:
                log.warning("%s", e)
                return self._gone(e.code)
            except OSError as e:
                log.error("Soloist не запустился: %s", e)
                return self._gone("no_module")
            try:
                self._session(proc, halt)
            except WsClosed as e:
                log.debug("soloist: %s", e)
            except Exception:  # noqa: BLE001 — ошибка разбора не должна оставить процесс без присмотра
                log.exception("soloist")
            with self.lock:
                ws, self.ws, self.logged_in = self.ws, None, False
            if ws is not None:
                ws.close()
            if not halt.is_set():
                try:                              # связь рвётся чуть раньше, чем процесс успевает выйти
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            code = proc.poll()
            self._end(proc)
            self.proc = None
            if code == EXPIRED and not tried and not halt.is_set():
                log.info("срок сборки Soloist вышел, беру новую")
                tried = True
                with self.lock:
                    if self.target:
                        self.target.update(sent=0.0, ok=False)
                continue
            if not halt.is_set():
                log.warning("Soloist закрылся сам (код %s)", code)
                self._gone("expired_build" if code == EXPIRED else "soloist")
            return

    def _gone(self, code: str):
        with self.lock:
            self.failure = code
            t, self.target, self.thread = self.target, None, None
        if t:
            self.on_event("end", {"reason": "error", "code": code}) if not t["ok"] else self.on_event("quit", {})

    def _session(self, proc: subprocess.Popen, halt: threading.Event):
        end = time.monotonic() + START_WAIT
        port = 0
        while not port:
            if proc.poll() is not None or halt.is_set() or time.monotonic() > end:
                return
            try:
                port = int((self.data_dir / "ws.port").read_text())
            except (OSError, ValueError):
                time.sleep(0.05)
        ws = WebSocket("127.0.0.1", port)
        with self.lock:
            if halt.is_set():
                ws.close()
                return
            self.ws, self.up_at, self.status, self.item = ws, time.monotonic(), "", ""
        while not halt.is_set():
            msg = ws.recv(TICK)
            events: list[tuple[str, dict]] = []
            with self.lock:
                self._tick(events)
                if msg is not None:
                    try:
                        ev = json.loads(msg)
                    except ValueError:
                        continue
                    if isinstance(ev, dict):
                        self._handle(ev, events)
            for e in events:                      # вне замка: очередь в ответ сразу зовёт команды плеера
                self.on_event(*e)

    # ---------- события ----------
    def pos(self) -> float:
        at, when, speed = self.anchor
        p = at + (max(0.0, time.time() - when) * speed if self.status == "playing" else 0.0)
        return min(p, self.dur) if self.dur else p

    def _tick(self, out: list):
        t, now = self.target, time.monotonic()
        if not t:
            return
        if t["ok"]:
            if self.status == "playing":
                p = self.pos()
                if self.dur and p >= self.dur - NEAR:
                    self.near_at = now
                out.append(("pos", {"pos": p}))
        elif not self.logged_in:
            if now - self.up_at > LOGIN_WAIT:     # входа нет: его делают в приложении Spotify
                self._fail("pair", out)
        elif t["sent"] and now - t["sent"] > PLAY_WAIT:
            self._fail("play", out)

    def _fail(self, code: str, out: list):
        self.target = None
        out.append(("end", {"reason": "error", "code": code}))

    def _handle(self, ev: dict, out: list):
        kind = ev.get("type")
        if kind == "auth_state":
            was, self.logged_in = self.logged_in, ev.get("logged_in") is True
            if self.logged_in and not was and self.target and not self.target["sent"]:
                self._play()
            elif was and not self.logged_in and self.target:
                self._fail("pair", out)
        elif kind == "error":
            log.warning("soloist: %s", str(ev.get("message"))[:200])
            if self.target and self.target["sent"] and not self.target["ok"]:
                self._fail("play", out)
        elif kind == "device_changed":
            if ev.get("is_active") is False and self.target and self.target["ok"]:
                log.info("Spotify: играть продолжили на другом устройстве")
                self._release(out)
        elif kind in ("playback_state", "track_changed", "playback_changed", "position_sync"):
            if isinstance(ev.get("item"), dict):
                self.item = str(ev["item"].get("uri") or "")
                d = ((ev["item"].get("decorations") or {}).get("playback") or {}).get("duration_ms")
                self.dur = d / 1000 if isinstance(d, (int, float)) and d > 0 else 0.0
            p = ev.get("position")
            if isinstance(p, dict) and isinstance(p.get("position_ms"), (int, float)):
                ts, sp = p.get("timestamp_ms"), p.get("speed")
                self.anchor = (p["position_ms"] / 1000, ts / 1000 if isinstance(ts, (int, float)) and ts > 0 else time.time(),
                               sp if isinstance(sp, (int, float)) and sp > 0 else 1.0)
            old = self.status
            if isinstance(ev.get("status"), str):
                self._freeze(ev["status"], isinstance(p, dict))
            self._eval(old, out)

    def _freeze(self, status: str, fresh: bool):
        """Смена состояния без нового места: время остановилось или пошло с того, что показано сейчас."""
        if status != self.status and not fresh:
            self.anchor = (self.pos(), time.time(), self.anchor[2])
        self.status = status

    def _ended(self) -> bool:
        return bool(self.near_at) and time.monotonic() - self.near_at < NEAR + 1.5

    def _release(self, out: list):
        self.target = None
        out.append(("quit", {}))

    def _eval(self, old: str, out: list):
        t = self.target
        if not t or not t["sent"]:
            return
        if not t["ok"]:
            # Spotify может подставить ту же запись с другим номером (другая страна), поэтому наша — первая новая
            if self.status == "playing" and self.item and (self.item == t["uri"] or self.item != t["before"]):
                t["ok"], t["item"] = True, self.item
                out.append(("loaded", {}))
                if self.dur:
                    out.append(("dur", {"dur": self.dur}))
                if t["start"] > 1:
                    self.seek(t["start"])
                if self.paused:
                    self._cmd("pause")
            return
        if self.item != t["item"]:
            if self._ended():
                self._cmd("pause")                # автоподбор Spotify: что дальше, решает очередь Slimhub
                self.target = None
                out.append(("end", {"reason": "eof"}))
            else:
                log.info("Spotify: песню сменили в другом приложении")
                self._release(out)
            return
        if self.status == old or self.status not in ("playing", "paused", "idle"):
            return
        if self.status != "playing" and not self.paused and self._ended():
            self.target = None
            out.append(("end", {"reason": "eof"}))
        elif time.monotonic() - self.own_at < OWN:
            return
        elif self.status == "idle":
            self._release(out)
        elif (self.status == "paused") != self.paused:
            self.paused = self.status == "paused"
            out.append(("remote", {"playing": not self.paused}))


def version(binary: Path) -> str:
    try:
        r = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r"soloist\s+([\d.]+)", r.stdout)
    return m.group(1) if m else ""


def forget(data_dir: Path):
    """Выход из профиля: ключ, вход и кэш этого человека удаляются."""
    kill_leftover(data_dir)
    shutil.rmtree(data_dir, ignore_errors=True)
    shutil.rmtree(data_dir.parent / (data_dir.name + "-cache"), ignore_errors=True)
