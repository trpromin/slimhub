"""«Хранилища» для лаунчера и Фильмотеки: клиент помощника slimhub-storage (slimhub/storagectl.py) и Jellyfin.

Всё, что требует прав root (вход в облако, подключение, копирование), делает помощник через sudo; сводку без секретов
(/run/slimhub-storage/public.json) и ход операций лаунчер и Фильмотека читают сами. Медиатеку в Jellyfin создаёт
лаунчер от имени входа Фильмотеки (cinema.json): для этого вход должен быть под администратором Jellyfin.
Здесь же страница для телефона (вход в облако по QR-коду): ей пользуются «Хранилища» и «Резервные копии».
Только стандартная библиотека, без GTK.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from slimhub import config, i18n, phonepage

log = logging.getLogger(__name__)

DEFAULT_HELPER = "/usr/local/sbin/slimhub-storage"
RUN = Path(os.environ.get("SLIMHUB_STORAGE_RUN") or "/run/slimhub-storage")
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд; долгие операции помощник запускает отдельно
ACTIONS = ("scan", "check", "cloud-keys", "cloud-start", "cloud-poll", "cloud-form", "disk-add", "rename", "remove", "browse",
           "cache", "lib-add", "lib-set", "lib-remove", "lib-retry", "ensure", "copy", "copy-cancel", "conflicts", "resolve")
CONTAINER_ROOT = "/media/storage"
DEFAULT_DEST = {"movies": "/media/data/movies", "tvshows": "/media/data/tv"}

# Поля для ввода с телефона или с телевизора: имя → свойства; подписи — phone.f.<имя>, подсказки — phone.h.<…>.
OPT = {"optional": True, "hint": "optional"}
FIELDS = {
    "keys": {"google": {"client_id": {}, "client_secret": {"secret": True}}, "onedrive": {"client_id": {}},
             "yandex": {"client_id": {}, "client_secret": {"secret": True}}},
    "form": {
        "webdav": {"url": {"type": "url", "placeholder": "https://", "hint": "url"}, "user": {}, "pass": {"secret": True, "hint": "pass"}},
        "sftp": {"host": {}, "port": {**OPT, "placeholder": "22"}, "user": {}, "pass": {"secret": True}},
        "s3": {"endpoint": {"placeholder": "s3.example.com"}, "region": OPT, "bucket": {"hint": "bucket"}, "key_id": {}, "key_secret": {"secret": True}},
        "b2": {"bucket": {"hint": "bucket"}, "key_id": {}, "key_secret": {"secret": True}},
        "mega": {"user": {"type": "email"}, "pass": {"secret": True}},
        "other": {"config": {"multiline": True, "hint": "config"}}},
    "key": {None: {"key": {}}},
}
STEPS = 4                  # пунктов в инструкции на странице телефона: phone.s.<облако>.<номер>
STEP_LINKS = {
    "google.1": "https://console.cloud.google.com/apis/library/drive.googleapis.com",
    "google.2": "https://console.cloud.google.com/auth/overview", "google.4": "https://console.cloud.google.com/auth/clients",
    "onedrive.2": "https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade",
    "yandex.1": "https://oauth.yandex.ru/client/new",
}


# ---------------------------------------------------------------- помощник

def _helper(cfg: dict) -> str:
    return (cfg or {}).get("helper") or DEFAULT_HELPER


def installed(cfg: dict | None = None) -> bool:
    h = _helper(cfg or {})
    return os.path.isfile(h) and os.access(h, os.X_OK)


def message(err: dict | None) -> str:
    """Ошибка помощника {error: код, ...} → текст. Коды облаков общие с копиями (backup.err.*)."""
    if not err:
        return ""
    code = err.get("error") or err.get("code") or "unknown"
    p = {"command": "", "rc": "", "output": "", "strerror": "", "need": "", "free": "", "field": ""}
    p.update({k: v for k, v in err.items() if k not in ("ok", "error", "code", "ts")})
    if p.get("field"):
        p["field"] = i18n.t("phone.f." + str(p["field"]))
    for k in ("need", "free"):
        if isinstance(p[k], int):
            p[k] = f"{p[k] / 1e9:.1f} " + i18n.t("unit.gb")
    for key in ("storage.err." + code, "backup.err." + code):
        text = i18n.t(key, **p)
        if text != key:
            return text
    return i18n.t("storage.err.unknown", code=code)


def sudo(cfg: dict, action: str, data: dict | None = None, timeout: float = TIMEOUT) -> dict:
    if action not in ACTIONS:
        return {"ok": False, "error": i18n.t("error.bad_args"), "code": "bad_args"}
    if not installed(cfg):
        return {"ok": False, "error": i18n.t("storage.err.not_installed"), "code": "not_installed"}
    try:
        r = subprocess.run(["sudo", "-n", _helper(cfg), action], input=json.dumps(data or {}), capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": i18n.t("backup.err.command_timeout", command="slimhub-storage"), "code": "command_timeout"}
    except OSError as e:
        return {"ok": False, "error": i18n.t("storage.err.spawn", strerror=e.strerror), "code": "spawn"}
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": i18n.t("storage.err.sudo"), "code": "sudo"}
    if not res.get("ok"):
        return {"ok": False, "error": message(res), "code": res.get("error"), "detail": res}
    return res


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def public() -> dict:
    return read_json(RUN / "public.json") or {"libs": [], "storages": 0}


def job(name: str = "job") -> dict | None:
    j = read_json(RUN / f"{name}.json")
    if j and j.get("error"):
        j = {**j, "message": message(j["error"])}
    return j


def hint() -> dict:
    """Для строки «Хранилища» в настройках: сколько подключено и есть ли недоступные медиатеки."""
    p = public()
    libs = p.get("libs") or []
    return {"count": int(p.get("storages") or 0), "libs": len(libs), "conflicts": int(p.get("conflicts") or 0),
            "waiting": ADDING.waiting(), "added": ADDING.last,
            "problems": sum(1 for x in libs if x.get("state") in ("offline", "login", "error"))}


_ensuring = threading.Lock()


def ensure_async(cfg: dict | None = None) -> None:
    """Подключить отключившиеся медиатеки, не задерживая вызывающего (Фильмотека открывает список)."""
    if not installed(cfg) or not public().get("libs"):
        return

    def run():
        if _ensuring.acquire(blocking=False):
            try:
                sudo(cfg or {}, "ensure", {}, timeout=60)
            finally:
                _ensuring.release()
    threading.Thread(target=run, daemon=True, name="storage-ensure").start()


# ---------------------------------------------------------------- ввод с телефона

class Phone:
    """Страница для телефона: вход в облако (ключи приложения, адрес и пароль) или ключ восстановления копии.
    Введённое сразу проверяет помощник: ошибку видно на телефоне, а телевизор получает готовый результат."""

    def __init__(self):
        self.page: phonepage.PhonePage | None = None
        self.result: dict | None = None
        self.lock = threading.Lock()

    def start(self, cfg: dict, what: str, kind: str | None, name: str, cid: str | None, check_key=None) -> dict:
        t = lambda k, **kw: i18n.t("phone." + k, **kw)  # noqa: E731
        fields = field_list(what, kind)
        if fields is None:
            return {"ok": False, "error": i18n.t("error.bad_args")}

        def submit(values: dict):
            if what == "key":
                self.result = {"key": check_key(values["key"])}
                return
            r = submit_fields(cfg, what, kind, values, cid)
            if not r.get("ok"):
                raise phonepage.PageError(r["error"])
            self.result = r
            if what != "keys":
                return
            # Ключи приняты: код входа сразу на этой же странице, без второго QR-кода. Не получилось —
            # телевизор запросит код сам и покажет его со своим QR-кодом.
            c = sudo(cfg, "cloud-start", {"kind": kind, **({"id": cid} if cid else {})})
            if not c.get("ok"):
                return
            self.result = {**r, "login": {k: c[k] for k in ("id", "code", "url")}}
            return {"title": t("code.title", name=name), "hint": t("code.hint"), "open": t("code.open", name=name),
                    "done": t("code.done"), "code": c["code"], "url": c["url"]}

        steps = []
        for n in range(1, STEPS + 1) if what == "keys" else ():
            sid = f"{kind}.{n}"
            steps.append((t("s." + sid), STEP_LINKS[sid]) if sid in STEP_LINKS else t("s." + sid))
        title = {"keys": "keys", "form": "form", "key": "rkey"}[what]
        with self.lock:
            self.stop()
            self.result = None
            page = phonepage.PhonePage(t(title + ".title", name=name), t(title + ".sub"), fields, submit, submit=t("send"),
                                       done=t("done"), note=t("rkey.note" if what == "key" else "stored"), steps=steps,
                                       ttl=60 * 60 if steps else phonepage.TTL)      # создать приложение — дело не пяти минут
            try:
                url = page.start()
            except OSError:
                return {"ok": False, "error": i18n.t("backup.err.phone_port")}
            self.page = page
            return {"ok": True, "url": url, "address": page.address}

    def poll(self) -> dict:
        p = self.page
        if p and p.done:
            res = self.result or {}
            self.stop()
            return {"ok": True, "state": "ok", "result": res}
        if not p or not p.alive():
            self.stop()
            return {"ok": True, "state": "expired"}
        return {"ok": True, "state": "wait"}

    def stop(self) -> None:
        p, self.page = self.page, None
        if p:
            p.stop()


PHONE = Phone()


def field_list(what: str, kind: str | None) -> list[dict] | None:
    spec = (FIELDS.get(what) or {}).get(kind if what != "key" else None)
    if spec is None:
        return None
    return [{**p, "name": n, "label": i18n.t("phone.f." + n), "hint": i18n.t("phone.h." + p["hint"]) if p.get("hint") else ""}
            for n, p in spec.items()]


def submit_fields(cfg: dict, what: str, kind: str, values: dict, cid: str | None) -> dict:
    # ответа ждёт телефон, а не экран: медленному облаку можно дать больше времени
    if what == "keys":
        return sudo(cfg, "cloud-keys", {"kind": kind, **values}, timeout=90)
    return sudo(cfg, "cloud-form", {"kind": kind, "fields": values, **({"id": cid} if cid else {})}, timeout=90)


def phone(cfg: dict, action: str, d: dict, check_key=None) -> dict:
    what, kind = d.get("what"), d.get("kind")
    if action == "phone-poll":
        return PHONE.poll()
    if action == "phone-stop":
        PHONE.stop()
        return {"ok": True}
    if action == "fields":                       # те же поля для ввода с телевизора
        f = field_list(what, kind)
        return {"ok": True, "fields": f} if f is not None else {"ok": False, "error": i18n.t("error.bad_args")}
    if what == "key" and check_key is None:
        return {"ok": False, "error": i18n.t("error.bad_args")}
    return PHONE.start(cfg, what, kind, str(d.get("name") or ""), d.get("id"), check_key)


# ---------------------------------------------------------------- Jellyfin этого сервера

def _local_host(host: str) -> bool:
    host = (host or "").lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.startswith("127."):
        return True
    try:
        return host in (phonepage.local_ip(), socket.gethostname().lower(), socket.getfqdn().lower())
    except OSError:
        return False


def jf_account() -> dict | None:
    """Вход Фильмотеки в Jellyfin этого сервера (источник Jellyfin с локальным адресом и токеном)."""
    data = read_json(config.config_dir() / "cinema.json") or {}
    srcs = data.get("sources") if isinstance(data.get("sources"), list) else ([data] if data.get("token") else [])
    for s in srcs:
        if isinstance(s, dict) and s.get("type", "jellyfin") == "jellyfin" and s.get("token") and s.get("server") \
                and _local_host(urlparse(s["server"] if "://" in s["server"] else "http://" + s["server"]).hostname or ""):
            return s
    return None


def jf_client(account: dict | None = None):
    from slimhub.cinema import jellyfin as jf
    from slimhub import __version__
    a = account or jf_account()
    if not a:
        return None
    return jf.Client(a["server"], a.get("deviceId") or jf.new_device_id(), a["token"], a.get("userId"), version=__version__)


def _jf_error(e) -> dict:
    code = getattr(e, "code", "")
    if code == "auth":
        return {"ok": False, "code": "jf_none", "error": i18n.t("storage.err.jf_none")}
    if code == "forbidden":
        return {"ok": False, "code": "jf_admin", "error": i18n.t("storage.err.jf_admin")}
    if code in ("network", "timeout"):
        return {"ok": False, "code": "jf_offline", "error": i18n.t("storage.err.jf_offline")}
    return {"ok": False, "code": "jf_failed", "error": i18n.t("storage.err.jf_failed", output=str(e)[:200])}


def jf_check() -> dict:
    """Можно ли добавлять медиатеки: есть вход Фильмотеки в Jellyfin этого сервера и он под администратором."""
    c = jf_client()
    if c is None:
        return {"ok": True, "state": "none", "error": i18n.t("storage.err.jf_none")}
    try:
        me = c.me() or {}
    except Exception as e:  # noqa: BLE001 — ответ для окна, а не падение
        r = _jf_error(e)
        return {"ok": True, "state": "offline" if r["code"] == "jf_offline" else "none", "error": r["error"], "server": c.server}
    admin = bool((me.get("Policy") or {}).get("IsAdministrator"))
    return {"ok": True, "state": "ok" if admin else "admin", "user": me.get("Name") or "", "server": c.server,
            **({} if admin else {"error": i18n.t("storage.err.jf_admin")})}


def lib_options(previews: bool, path: str | None = None) -> dict:
    """Настройки медиатеки из хранилища: папка только для чтения, превью и картинки глав — по переключателю
    (они читают весь файл: у облака это трафик и лимиты запросов)."""
    o = {"EnableRealtimeMonitor": False, "SaveLocalMetadata": False, "SaveSubtitlesWithMedia": False,
         "SaveLyricsWithMedia": False, "SaveTrickplayWithMedia": False, "EnableEmbeddedTitles": False,
         "EnableChapterImageExtraction": previews, "ExtractChapterImagesDuringLibraryScan": previews,
         "EnableTrickplayImageExtraction": previews, "ExtractTrickplayImagesDuringLibraryScan": previews,
         "EnablePhotos": False}
    if path:
        o["PathInfos"] = [{"Path": path}]
    return o


def jf_folders(c) -> list[dict]:
    return c.get("/Library/VirtualFolders") or []


def jf_add(cfg: dict, lib_id: str, tries: int = 30) -> dict:
    """Медиатека в Jellyfin для подключённой медиатеки хранилища (после задачи lib-add) и запуск сканирования."""
    lib = next((x for x in public().get("libs") or [] if x["id"] == lib_id), None)
    if not lib:
        return {"ok": False, "code": "lib_missing", "error": message({"error": "lib_missing"})}
    c = jf_client()
    if c is None:
        return {"ok": False, "code": "jf_none", "error": i18n.t("storage.err.jf_none")}
    prev = bool(lib.get("previews"))
    path = f"{CONTAINER_ROOT}/{lib_id}"
    try:
        found = next((f for f in jf_folders(c) if path in (f.get("Locations") or [])), None)
        if not found:
            # Jellyfin начинает с первого запроса после перезапуска: даём ему подняться
            for i in range(tries):
                try:
                    c.post("/Library/VirtualFolders", {"LibraryOptions": lib_options(prev, path)},
                           params={"name": lib["name"], "collectionType": lib["kind"], "paths": path, "refreshLibrary": "true"},
                           timeout=60)
                    break
                except Exception as e:  # noqa: BLE001
                    if getattr(e, "code", "") != "network" or i == tries - 1:
                        raise
                    time.sleep(3)
            found = next((f for f in jf_folders(c) if path in (f.get("Locations") or [])), None)
        if not found:
            return {"ok": False, "code": "jf_failed", "error": i18n.t("storage.err.jf_failed", output="VirtualFolders")}
    except Exception as e:  # noqa: BLE001
        return _jf_error(e)
    if sudo(cfg, "lib-set", {"id": lib_id, "jf": found.get("ItemId")}).get("code") == "lib_missing":
        jf_remove(None, lib_id)                              # тем временем добавление отменили
        return {"ok": False, "code": "lib_missing", "error": message({"error": "lib_missing"})}
    return {"ok": True, "jf": found.get("ItemId"), "started": time.time()}


class Adding:
    """Добавление медиатеки до конца — без участия окна: помощник подключает хранилище и показывает его Jellyfin (job.json),
    затем здесь создаётся медиатека в Jellyfin. Окно только показывает ход; его можно закрыть.

    Не вышло у Jellyfin (не перезапустился, нет входа) — медиатека остаётся в настройках, попытки повторяются раз в две
    минуты. Так же связываются с Jellyfin медиатеки из резервной копии и те, чьё добавление прервал перезапуск лаунчера."""
    RETRY = 120.0
    STUCK = 25 * 60.0                                        # помощник молчит столько — его задача оборвалась

    def __init__(self):
        self.lock = threading.Lock()
        self.items: dict[str, dict] = {}                     # медиатека → {phase: job | jf | done | error, error, code, kept, ts}
        self.last: dict | None = None                        # последняя добавленная — для уведомления, если окно закрыто
        self.next = 0.0

    def view(self) -> dict:
        with self.lock:
            return {k: dict(v) for k, v in self.items.items()}

    def put(self, lid: str, **kw) -> None:
        with self.lock:
            self.items[lid] = {"ts": time.time(), **kw}

    def forget(self, lid: str) -> None:
        with self.lock:
            self.items.pop(lid, None)

    def busy(self, lid: str) -> bool:
        with self.lock:
            return (self.items.get(lid) or {}).get("phase") in ("job", "jf")

    def start(self, cfg: dict, lid: str, fresh: bool) -> None:
        """fresh — медиатека только что создана: если хранилище не подключилось, она не остаётся в настройках."""
        self.put(lid, phase="job")
        threading.Thread(target=self.finish, args=(cfg, lid, fresh), daemon=True, name="storage-add").start()

    def finish(self, cfg: dict, lid: str, fresh: bool, every: float = 1.0) -> None:
        try:
            while True:
                j = job("job") or {}
                if j.get("lib") != lid or j.get("state") == "done":
                    break
                if j.get("state") == "running":
                    if time.time() - j.get("beat", j.get("started", 0)) < self.STUCK:
                        time.sleep(every)
                        continue
                    j = {"error": {"error": "mount_failed"}, "message": message({"error": "mount_failed"})}
                if j.get("state") == "cancelled":
                    return self.forget(lid)
                code = (j.get("error") or {}).get("error")
                kept = not fresh or code == "jellyfin_restart"
                if not kept:
                    sudo(cfg, "lib-remove", {"id": lid})
                return self.put(lid, phase="error", code=code, error=j.get("message") or "", kept=kept)
            self.put(lid, phase="jf")
            self.connect(cfg, lid)
        except Exception:  # noqa: BLE001 — ход не должен остаться «идёт»
            log.exception("добавление медиатеки %s", lid)
            self.put(lid, phase="error", code="internal", error=message({"error": "internal"}), kept=True)

    def connect(self, cfg: dict, lid: str, tries: int = 30) -> None:
        r = jf_add(cfg, lid, tries)
        if r.get("ok"):
            lib = next((x for x in public().get("libs") or [] if x["id"] == lid), {})
            self.last = {"id": lid, "name": lib.get("name") or ""}
            return self.put(lid, phase="done", jf=r["jf"])
        if r.get("code") == "lib_missing":
            return self.forget(lid)
        # Jellyfin отвечает, но папки хранилища не видит: ему нужен перезапуск
        text = message({"error": "jellyfin_wait"}) if r.get("code") == "jf_failed" else r.get("error")
        self.put(lid, phase="error", code=r.get("code"), error=text or "", kept=True)

    def tick(self, cfg: dict, submit) -> None:
        """Раз в RETRY секунд — медиатеки, которые подключены, но ещё не созданы в Jellyfin."""
        if time.monotonic() < self.next:
            return
        self.next = time.monotonic() + self.RETRY
        j = job("job") or {}
        running = j.get("lib") if j.get("state") == "running" and time.time() - j.get("beat", j.get("started", 0)) < self.STUCK else None
        for lib in public().get("libs") or []:
            if lib.get("jf") or lib.get("state") != "ok" or self.busy(lib["id"]) or time.time() - (lib.get("ts") or 0) < 30:
                continue
            if lib["id"] == running:                         # лаунчер перезапустился посреди добавления
                self.start(cfg, lib["id"], False)
            else:
                submit(self.connect, cfg, lib["id"], 1)

    def waiting(self) -> list[dict]:
        """Подключены, но в Jellyfin не появились: для «Требует внимания»."""
        items = self.view()
        return [{"id": x["id"], "name": x["name"], "error": items[x["id"]].get("error") or ""} for x in public().get("libs") or []
                if not x.get("jf") and x.get("state") == "ok" and (items.get(x["id"]) or {}).get("phase") == "error"]


ADDING = Adding()


class Links:
    """Второй массив показан в медиатеке (raidctl.link): его папки movies, tv и music добавляются к основным медиатекам Jellyfin
    того же типа, и фильмы с обоих массивов видны одним списком. Убрали из медиатеки — папки убираются и из Jellyfin."""
    SUBS = {"movies": "movies", "tvshows": "tv", "music": "music"}
    ROOT = "/media/data"                                     # медиатека Runtipi в контейнере Jellyfin

    def __init__(self):
        self.state: dict | None = None                       # {name, state: run | ok | error, error} — для окна «Диски и RAID»

    def view(self) -> dict | None:
        return dict(self.state) if self.state else None

    def start(self, name: str | None, show: bool) -> None:
        self.state = {"name": name or "", "state": "run"}
        threading.Thread(target=self.follow, args=(name, show), daemon=True, name="raid-link").start()

    def follow(self, name: str | None, show: bool, every: float = 2.0, limit: float = 3 * 3600.0) -> None:
        """Ждёт помощника RAID, затем Jellyfin: тот перезапускается вместе с Docker."""
        from slimhub import raidctl
        end = time.monotonic() + limit
        while (j := raidctl.read_job() or {}).get("state") == "running" and time.monotonic() < end:
            time.sleep(every)
        res = j.get("result") or {}
        name = name or res.get("extra")
        if j.get("state") != "done" or not name or not res.get("linked"):
            self.state = None                                # в медиатеке массив не появился: причину показывает окно RAID
            return
        self.apply(name, show, 60)

    def apply(self, name: str, show: bool, tries: int = 1) -> None:
        paths = [f"{self.ROOT}/{name}/{x}" for x in self.SUBS.values()]
        try:
            c = jf_client()
            if c is None:
                raise LookupError(i18n.t("storage.err.jf_none"))
            for i in range(tries):
                try:
                    folders = jf_folders(c)
                    break
                except Exception as e:  # noqa: BLE001
                    if getattr(e, "code", "") not in ("network", "timeout") or i == tries - 1:
                        raise LookupError(_jf_error(e)["error"])
                    time.sleep(3)
            done = 0
            for f in folders:
                here, sub = [str(p) for p in f.get("Locations") or []], self.SUBS.get(f.get("CollectionType") or "")
                if not show:
                    for p in (p for p in here if p in paths):
                        c.call("DELETE", "/Library/VirtualFolders/Paths", {"name": f["Name"], "path": p, "refreshLibrary": "false"})
                elif sub and any(p.startswith(self.ROOT + "/") for p in here):          # основная медиатека, а не из хранилища
                    p = f"{self.ROOT}/{name}/{sub}"
                    if p not in here:
                        c.post("/Library/VirtualFolders/Paths", {"Name": f["Name"], "PathInfo": {"Path": p}}, params={"refreshLibrary": "true"}, timeout=60)
                    done += 1
            if show and not done:
                raise LookupError(i18n.t("storage.err.jf_no_library"))
            self.state = {"name": name, "state": "ok"}
        except LookupError as e:
            self.state = {"name": name, "state": "error", "error": str(e)}
        except Exception as e:  # noqa: BLE001
            self.state = {"name": name, "state": "error", "error": _jf_error(e)["error"]}


LINKS = Links()


def jf_scan(lib_id: str, since: float = 0) -> dict:
    """Ход сканирования: идёт ли обновление медиатек и сколько уже найдено в этой."""
    lib = next((x for x in public().get("libs") or [] if x["id"] == lib_id), None)
    c = jf_client()
    if not lib or c is None or not lib.get("jf"):
        return {"ok": False, "code": "lib_missing", "error": message({"error": "lib_missing"})}
    try:
        tasks = c.get("/ScheduledTasks", {"isHidden": "false"}) or []
        t = next((x for x in tasks if x.get("Key") == "RefreshLibrary"), {}) or {}
        running = t.get("State") in ("Running", "Cancelling")
        folder = next((f for f in jf_folders(c) if f.get("ItemId") == lib["jf"]), {}) or {}
        progress = t.get("CurrentProgressPercentage") if running else None
        if folder.get("RefreshStatus") == "Active" and folder.get("RefreshProgress") is not None:
            running, progress = True, folder.get("RefreshProgress")
        kind = "Movie" if lib["kind"] == "movies" else "Series"
        res = c._user_get("/Items", "/Users/{uid}/Items", {"ParentId": lib["jf"], "Recursive": "true",
                                                          "IncludeItemTypes": kind, "Limit": 0}) or {}
        count = int(res.get("TotalRecordCount") or 0)
    except Exception as e:  # noqa: BLE001
        return _jf_error(e)
    return {"ok": True, "running": bool(running), "progress": progress, "count": count}


def jf_remove(jf_id: str | None, lib_id: str | None) -> dict:
    """Убрать медиатеку хранилища из Jellyfin. Ищется по идентификатору или по своей папке /media/storage/<id>, но не по
    названию: так же может называться основная медиатека сервера."""
    path = f"{CONTAINER_ROOT}/{lib_id}" if lib_id else None
    c = jf_client()
    if c is None:
        return {"ok": False, "code": "jf_none", "error": i18n.t("storage.err.jf_none")}
    try:
        f = next((x for x in jf_folders(c) if (jf_id and x.get("ItemId") == jf_id) or (path and path in (x.get("Locations") or []))), None)
        if f:
            c.call("DELETE", "/Library/VirtualFolders", {"name": f["Name"], "refreshLibrary": "false"})
    except Exception as e:  # noqa: BLE001
        return _jf_error(e)
    return {"ok": True}


def jf_previews(jf_id: str, on: bool) -> dict:
    c = jf_client()
    if c is None:
        return {"ok": False, "code": "jf_none", "error": i18n.t("storage.err.jf_none")}
    try:
        f = next((x for x in jf_folders(c) if x.get("ItemId") == jf_id), None)
        if f:
            opts = dict(f.get("LibraryOptions") or {})
            for k, v in lib_options(on).items():
                if k.startswith(("Enable", "Extract")) and ("Chapter" in k or "Trickplay" in k):
                    opts[k] = v
            c.post("/Library/VirtualFolders/LibraryOptions", {"Id": jf_id, "LibraryOptions": opts})
    except Exception as e:  # noqa: BLE001
        return _jf_error(e)
    return {"ok": True}


# ---------------------------------------------------------------- копирование в основную медиатеку (Фильмотека)

def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", (s or "").casefold().replace("ё", "е")).strip()


def same_title(a: dict, b: dict) -> bool:
    """Один и тот же фильм или сериал: общий идентификатор TMDB, IMDb или TVDB; иначе название и год."""
    pa, pb = a.get("ProviderIds") or {}, b.get("ProviderIds") or {}
    for k in ("Tmdb", "Imdb", "Tvdb"):
        if pa.get(k) and pb.get(k):
            return str(pa[k]) == str(pb[k])
    return _norm(a.get("Name")) == _norm(b.get("Name")) and (a.get("ProductionYear") or 0) == (b.get("ProductionYear") or 0) \
        and bool(_norm(a.get("Name")))


def copy_info(c, item_id: str) -> dict:
    """Можно ли скопировать элемент в основную медиатеку: {storage: false} — элемент не из хранилища;
    dup — такой уже есть на сервере; job — идущее копирование."""
    it = c._user_get("/Items/" + item_id, "/Users/{uid}/Items/" + item_id, {"Fields": "Path,ProviderIds,ProductionYear"}) or {}
    path, kind = str(it.get("Path") or ""), it.get("Type")
    lib = next((x for x in public().get("libs") or [] if path.startswith(f"{CONTAINER_ROOT}/{x['id']}/")), None)
    if not lib or kind not in ("Movie", "Series"):
        return {"ok": True, "storage": False}
    rel = path[len(f"{CONTAINER_ROOT}/{lib['id']}/"):]
    ctype = "movies" if kind == "Movie" else "tvshows"
    try:
        folders = jf_folders(c)
    except Exception as e:  # noqa: BLE001
        if getattr(e, "code", "") == "forbidden":     # не администратор: медиатек сервера он не видит, пункта в меню нет
            return {"ok": True, "storage": False}
        raise
    mains = [f for f in folders if f.get("CollectionType") == ctype
             and not any(str(p).startswith(CONTAINER_ROOT + "/") for p in f.get("Locations") or [])]
    main = mains[0] if mains else None
    dup = None
    for f in mains:
        for x in c.items({"ParentId": f["ItemId"], "Recursive": "true", "IncludeItemTypes": kind,
                          "Fields": "ProviderIds,ProductionYear", "EnableUserData": "false", "EnableImages": "false"}):
            if same_title(it, x):
                dup = {"name": x.get("Name") or "", "library": f.get("Name") or ""}
                break
        if dup:
            break
    j = job("copy")
    return {"ok": True, "storage": True, "lib": lib["id"], "libName": lib["name"], "state": lib.get("state"),
            "rel": rel, "kind": "movie" if kind == "Movie" else "series", "title": it.get("Name") or "",
            "dest": ((main or {}).get("Locations") or [DEFAULT_DEST[ctype]])[0], "target": (main or {}).get("ItemId") or "",
            "targetName": (main or {}).get("Name") or "", "dup": dup,
            "job": j if j and j.get("state") == "running" else None}


def copy_start(cfg: dict, c, item_id: str) -> dict:
    info = copy_info(c, item_id)
    if not info.get("storage"):
        return {"ok": False, "code": "bad_args", "error": i18n.t("error.bad_args")}
    if info.get("dup"):
        return {"ok": False, "code": "dup", "dup": info["dup"]}
    return sudo(cfg, "copy", {"lib": info["lib"], "rel": info["rel"], "kind": info["kind"], "dest": info["dest"],
                              "title": info["title"], "item": item_id, "target": info["target"]})


def _scan_after_copy(every: float = 3.0, limit: float = 24 * 3600) -> None:
    """Решение о совпадающих файлах выполнено: Jellyfin сразу сканирует медиатеку, даже если окно уже закрыли."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        time.sleep(every)
        j = job("copy") or {}
        if j.get("state") == "running":
            continue
        c = jf_client()
        if j.get("kind") == "resolve" and j.get("files") and re.fullmatch(r"[0-9a-fA-F-]{16,64}", str(j.get("target") or "")) and c:
            try:
                c.post(f"/Items/{j['target']}/Refresh", params={"Recursive": "true", "MetadataRefreshMode": "Default", "ImageRefreshMode": "Default"})
            except Exception as e:  # noqa: BLE001 — найдёт при обычном сканировании
                log.info("сканирование после копирования: %s", e)
        return


# ---------------------------------------------------------------- команды окна «Хранилища»

def call(cfg: dict, action: str, data: dict | None = None) -> dict:
    d = dict(data or {})
    if action == "job":
        return {"ok": True, "job": job("job"), "copy": job("copy"), "add": ADDING.view()}
    if action in ("phone-start", "phone-poll", "phone-stop", "fields"):
        return phone(cfg, action, d)
    if action == "jf-check":
        return jf_check()
    if action in ("lib-add", "lib-retry"):
        r = sudo(cfg, action, d)
        if r.get("ok"):
            ADDING.start(cfg, r["id"], fresh=action == "lib-add")
        return r
    if action == "jf-scan":
        return jf_scan(str(d.get("id") or ""), float(d.get("since") or 0))
    if action == "lib-remove":                               # и отмена добавления: помощник и ADDING заметят, что медиатеки нет
        r = sudo(cfg, "lib-remove", d)
        if r.get("ok") or r.get("code") == "lib_missing":
            ADDING.forget(str(d.get("id") or ""))
        if r.get("ok"):
            r["jfRemoved"] = jf_remove(r.get("jf"), str(d.get("id") or "")).get("ok")
        return r
    if action == "remove":
        r = sudo(cfg, "remove", d)
        for x in r.get("removed") or [] if r.get("ok") else []:
            jf_remove(x.get("jf"), x.get("id"))
        return r
    if action == "resolve":
        r = sudo(cfg, "resolve", d)
        if r.get("ok") and r.get("started"):
            threading.Thread(target=_scan_after_copy, daemon=True, name="storage-resolve").start()
        return r
    if action == "lib-previews":
        r = sudo(cfg, "lib-set", {"id": d.get("id"), "previews": bool(d.get("on"))})
        if r.get("ok") and (r.get("lib") or {}).get("jf"):
            jf_previews(r["lib"]["jf"], bool(d.get("on")))
        return r
    r = sudo(cfg, action, d, timeout=60 if action in ("browse", "check") else TIMEOUT)
    if action == "scan" and r.get("ok"):
        r["add"] = ADDING.view()
        for k in ("job", "copy"):
            if r.get(k) and r[k].get("error"):
                r[k]["message"] = message(r[k]["error"])
        for lib in r.get("libs") or []:
            if lib.get("code"):
                lib["message"] = message({"error": lib["code"]})
    return r
