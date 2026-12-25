"""USB-диски и окно «Файлы»: клиент помощника slimhub-files (slimhub/filesctl.py).

Диски, папки и ход копирования лаунчер читает сам. Подключение диска, копирование и любые изменения делает
помощник через sudo. Видео и музыку показывает тот же плеер mpv, что и в Фильмотеке.
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import select
import subprocess
import threading
import time
from pathlib import Path

from slimhub import config, filesctl, i18n, keymap
from slimhub.cinema import themes
from slimhub.cinema.player import Player

log = logging.getLogger(__name__)

DEFAULT_HELPER = "/usr/local/sbin/slimhub-files"
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд
JOBS = ("copy", "move", "delete")
PENDING = filesctl.pending()        # совпадающие файлы, о которых пользователь ещё не решил
PLAYER_KEYS = ("play", "rewind", "forward", "back", "menu")
POS_KEEP = 200          # для скольких файлов помнится место, где остановились


def _helper(cfg: dict) -> str:
    return (cfg or {}).get("helper") or DEFAULT_HELPER


def installed(cfg: dict) -> bool:
    h = _helper(cfg)
    return os.path.isfile(h) and os.access(h, os.X_OK)


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f}".replace(".", i18n.decimal_separator())


def message(err: dict | None) -> str:
    """Ошибка помощника {error: код, ...параметры} → текст на языке интерфейса."""
    if not err:
        return ""
    code = str(err.get("error") or "unknown")
    p = {"strerror": "", "name": "", "path": "", "output": "", "need": 0, "free": 0, **{k: v for k, v in err.items() if k not in ("ok", "error")}}
    for k in ("need", "free"):
        p[k] = _gb(p[k]) if isinstance(p[k], (int, float)) else ""
    key = "files.err." + code
    text = i18n.t(key, **p)
    return i18n.t("files.err.unknown", code=code) if text == key else text


def _fail(code: str, **detail) -> dict:
    return {"ok": False, "error": message({"error": code, **detail}), "code": code}


def _sudo(cfg: dict, action: str, data: dict) -> dict:
    """Помощник отвечает одной строкой; копирование после ответа продолжается само."""
    if not installed(cfg):
        return _fail("not_installed")
    try:
        p = subprocess.Popen(["sudo", "-n", _helper(cfg), action], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        p.stdin.write(json.dumps(data))
        p.stdin.close()
    except OSError:
        return _fail("sudo")
    ready, _, _ = select.select([p.stdout], [], [], TIMEOUT)
    line = p.stdout.readline() if ready else ""
    threading.Thread(target=p.wait, daemon=True).start()     # собрать завершённый процесс, не блокируя лаунчер
    p.stdout.close()
    try:
        res = json.loads(line)
    except ValueError:
        return _fail("sudo")
    return res if res.get("ok") else {"ok": False, "error": message(res), "code": res.get("error")}


# ---------- ход операции ----------

def _locked() -> bool:
    try:
        with open(filesctl.RUN_DIR / "job.lock", "r") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def job() -> dict | None:
    j = filesctl.read_job()
    if j and j.get("state") == "running" and not _locked():
        j = filesctl.read_job() or j            # могла завершиться между чтением и проверкой замка
        if j.get("state") == "running":
            j = {**j, "state": "error", "error": {"error": "interrupted"}}
    if j and j.get("error"):
        j = {**j, "message": message(j["error"])}
    return j


def busy() -> bool:
    return (job() or {}).get("state") == "running"


# ---------- наблюдение за дисками ----------

class Watch:
    """Список USB-дисков для интерфейса. Новый диск сначала проверяет помощник (probe): диски с резервной копией
    Slimhub не показываются. tick() вызывает сборщик данных лаунчера раз в несколько секунд."""

    def __init__(self):
        self.lock = threading.Lock()
        self.disks: dict[str, dict] = {}        # id → сведения; state: probe | ok | hidden | failed
        self.wanted: set[str] = set()           # открыты в окне «Файлы»
        self.closing = 0.0

    def tick(self, cfg: dict, submit) -> None:
        if not installed(cfg):
            return
        cands = {c["id"]: c for c in filesctl.candidates(filesctl.lsblk())} if filesctl.usb_present() else {}
        with self.lock:
            for did in [d for d in self.disks if d not in cands]:
                del self.disks[did]
                self.wanted.discard(did)
            fresh = [c for did, c in cands.items() if did not in self.disks and not c["busy"]]
            for c in fresh:
                self.disks[c["id"]] = {**c, "state": "probe"}
            left = [d for d in filesctl.mounted_ids() if d not in self.wanted]
            now = time.monotonic()
            close = left if left and now - self.closing > 15 and not PLAY.busy() and not busy() \
                and not any(d["state"] == "probe" for d in self.disks.values()) else []
            if close:
                self.closing = now
        for c in fresh:
            submit(self.probe, cfg, c["id"])
        for did in close:                       # окно закрыли во время просмотра или копирования, диск выдернули
            submit(self.close, cfg, did)

    def probe(self, cfg: dict, did: str) -> None:
        r = _sudo(cfg, "probe", {"id": did})
        with self.lock:
            d = self.disks.get(did)
            if not d:
                return
            if r.get("ok"):
                d.update(state="hidden" if r.get("backup") else "ok", used=r.get("used"), total=r.get("total"))
            elif r.get("code") in ("disk_busy", "busy", "disk_gone"):
                del self.disks[did]             # занят или уже вынут: проверим при следующем обходе
            else:
                d.update(state="failed", error=r.get("error"))

    def close(self, cfg: dict, did: str) -> None:
        with self.lock:
            if did in self.wanted:
                return
        _sudo(cfg, "close", {"id": did})

    def hint(self) -> dict:
        with self.lock:
            ds = [dict(d) for d in self.disks.values()]
        keep = ("id", "name", "size", "used", "total", "storage")
        return {"disks": [{k: d.get(k) for k in keep} for d in ds if d["state"] == "ok"],
                "failed": [{"id": d["id"], "name": d["name"], "error": d["error"]} for d in ds if d["state"] == "failed"],
                "job": job(), "conflicts": PENDING.count()}


# ---------- плеер ----------

class Play:
    def __init__(self):
        self.player: Player | None = None
        self.push = lambda kind, data: None

    def busy(self) -> bool:
        return bool(self.player and self.player.busy())

    def stop(self) -> None:
        if self.player:
            self.player.stop()

    @staticmethod
    def _file() -> Path:
        return config.state_dir() / "files-pos.json"

    def positions(self) -> dict:
        try:
            d = json.loads(self._file().read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def remember(self, key: str, pos: float, duration, ended: bool) -> None:
        d = self.positions()
        d.pop(key, None)
        if not ended and pos > 30 and not (duration and pos > duration * 0.95):
            d[key] = round(pos)
        d = dict(list(d.items())[-POS_KEEP:])
        try:
            self._file().parent.mkdir(parents=True, exist_ok=True)
            tmp = self._file().with_suffix(".tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.replace(tmp, self._file())
        except OSError as e:
            log.warning("Место просмотра не сохранено: %s", e)

    def play(self, place, path) -> dict:
        target = filesctl.resolve(place, path)
        kind = filesctl.kind_of(target.name)
        if kind not in ("video", "music") or not target.is_file():
            return _fail("path_missing", path=target.name)
        if self.player is None:
            self.player = Player(lambda _k, data: self.push("filePlayed", data))
        st = config.load_settings() or {}
        self.player.lang = i18n.get_language()
        self.player.theme = st.get("theme") if st.get("theme") in themes.THEMES else themes.DEFAULT
        self.player.keys = keymap.mpv_keys(st, PLAYER_KEYS)
        key = json.dumps([place, *path])
        video = kind == "video"

        def report(what, pos, _paused, extra):
            if video and what == "stopped":
                self.remember(key, pos, extra.get("duration"), bool(extra.get("ended")))

        r = self.player.play_url({"id": target.name, "name": target.stem, "meta": "", "badge": ""}, str(target),
                                 start_sec=self.positions().get(key, 0) if video else 0, report=report)
        if r.get("code") == "busy":             # повторное OK, пока плеер открывается
            return {"ok": True}
        return r if r.get("ok") else _fail(r.get("code") or "unknown")


WATCH = Watch()
PLAY = Play()


# ---------- картинки ----------

def image(place: str, path: list, px: int) -> tuple[bytes, str]:
    """Снимок, уменьшенный до px по большей стороне и повёрнутый по EXIF. Формат без загрузчика — файл как есть."""
    target = filesctl.resolve(place, path)
    if filesctl.kind_of(target.name) != "photo" or not target.is_file():
        raise FileNotFoundError(target.name)
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    try:
        _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(str(target))
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(target), min(px, w or px), min(px, h or px), True)
        pb = pb.apply_embedded_orientation() or pb
        alpha = pb.get_has_alpha()
        ok, data = pb.save_to_bufferv("png" if alpha else "jpeg", [] if alpha else ["quality"], [] if alpha else ["85"])
        if ok:
            return bytes(data), "image/png" if alpha else "image/jpeg"
    except GLib.Error as e:
        log.debug("картинка %s: %s", target.name, e)
    if target.stat().st_size > 40 * 1024 * 1024:
        raise ValueError("too big")
    ext = target.suffix.lower().lstrip(".")
    return target.read_bytes(), "image/" + {"jpg": "jpeg", "jpe": "jpeg"}.get(ext, ext)


def _photo_size(target: Path) -> list[int] | None:
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(str(target))
        return [w, h] if w and h else None
    except Exception:  # noqa: BLE001 — размеры снимка необязательны
        return None


# ---------- команды окна ----------

def call(cfg: dict, action: str, data: dict | None = None) -> dict:
    data = data or {}
    try:
        return _call(cfg, action, data)
    except filesctl.FileError as e:
        return {"ok": False, "error": message(e.as_dict()), "code": e.code}
    except PermissionError:
        return _fail("no_access")
    except FileNotFoundError as e:
        return _fail("path_missing", path=os.path.basename(str(e.filename or "")))
    except OSError as e:
        return _fail("os_error", strerror=e.strerror or str(e))


def _resolve(cfg: dict, data: dict) -> dict:
    """Решение о совпадающих файлах. Окно «Файлы» может быть закрыто, поэтому USB-диск подключается здесь; отключит его
    наблюдение за дисками, когда копирование закончится."""
    try:
        todo = filesctl.conflicts.picked(PENDING, data.get("picks"))
    except ValueError:
        return _fail("bad_args")
    for b, rows in todo:
        place = b["from"]["place"]
        if filesctl.is_usb(place) and any(c != "keep" for _, c in rows):
            if not any(d["id"] == place for d in filesctl.candidates(filesctl.lsblk())):
                return _fail("disk_needed", name=b.get("name") or "USB")
            r = _sudo(cfg, "open", {"id": place})
            if not r.get("ok"):
                return r
    return _sudo(cfg, "resolve", data)


def _call(cfg: dict, action: str, data: dict) -> dict:
    place, path = data.get("place"), data.get("path")
    if action == "open":
        did = str(data.get("id") or "")
        with WATCH.lock:
            WATCH.wanted.add(did)
        r = _sudo(cfg, "open", {"id": did})
        if not r.get("ok"):
            with WATCH.lock:
                WATCH.wanted.discard(did)
        return r
    if action == "close":                       # окно «Файлы» закрыто
        PLAY.stop()
        with WATCH.lock:
            WATCH.wanted.clear()
            WATCH.closing = 0.0
        return {"ok": True}
    if action == "eject":
        PLAY.stop()
        did = str(data.get("id") or "")
        r = _sudo(cfg, "eject", {"id": did})
        if r.get("ok"):
            with WATCH.lock:
                WATCH.wanted.discard(did)
                if did in WATCH.disks:          # не пропал из системы — больше не предлагать, пока не вынут
                    WATCH.disks[did]["state"] = "hidden"
        return r
    if action == "list":
        r = filesctl.listdir(place, path)
        free, total = filesctl.space(filesctl.resolve(place, path))
        return {**r, "free": free, "total": total}
    if action == "info":
        if data.get("photo"):
            return {"ok": True, "photo": _photo_size(filesctl.resolve(place, path))}
        return filesctl.folder_info(place, path)
    if action == "targets":                     # куда можно копировать и перемещать: «Загрузки», их папки, папки медиатеки
        out = [{"place": "downloads", "path": []}]
        out += [{"place": pl, "path": []} for pl in filesctl.extra_places()]
        for pl in (*filesctl.PLACES, *filesctl.extra_places()):
            try:
                rows = filesctl.listdir(pl, [])["items"]
            except (OSError, filesctl.FileError):
                continue
            out += [{"place": pl, "path": [i["name"]]} for i in rows
                    if i["dir"] and not filesctl.read_only(pl, filesctl.resolve(pl, [i["name"]]))]
        return {"ok": True, "targets": out}
    if action == "job":
        return {"ok": True, "job": job()}
    if action == "play":
        return PLAY.play(place, filesctl.check_parts(path))
    if action == "conflicts":
        return {"ok": True, "batches": PENDING.batches()}
    if action == "resolve":
        return _resolve(cfg, data)
    if action in JOBS or action in ("rename", "cancel"):
        return _sudo(cfg, action, data)
    return _fail("bad_args")
