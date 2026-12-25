"""Источник «Jellyfin» для «Фильмотеки»: учётная запись, Quick Connect, медиатеки, воспроизведение. Без GTK.

JellyfinSource — встроенный тип источника (см. providers/__init__.py). Запись conf источника хранит адрес
сервера, токен, имя пользователя и идентификатор устройства; сохраняет её список источников (sources.py).
Library — тот же источник с собственным файлом (прежний формат cinema.json; тесты tests/test_cinema.py).

Команды cmd_* вызываются из окна (app.py) в пуле потоков и возвращают {ok: true, …} или бросают JellyfinError.
События для интерфейса уходят через on_event(type, data): qc — ход входа Quick Connect, auth — сеанс истёк.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from slimhub import phonepage, storages

from . import jellyfin as jf
from .providers import Context, Provider, next_episode

log = logging.getLogger(__name__)

# Где искать сервер, если адрес ещё не сохранён: Jellyfin из Runtipi (порт берётся из Docker), затем обычные порты.
FALLBACK_SERVERS = ["http://localhost:8096", "http://localhost:8091"]
QC_POLL = 2.5          # с между проверками кода Quick Connect
QC_TIMEOUT = 15 * 60   # код действует, пока сервер его не забудет; дольше не ждём


# Размеры картинок, как их просит интерфейс (cinema/web/app.js → posterUrl, backUrl): по ним же ключи кэша.
POSTER_SIZE = "maxHeight=600&quality=85"
BACKDROP_SIZE = "maxWidth=1920&quality=80"


def image_path(path: str, size: str) -> str:
    """Путь картинки с размером — так его присылает страница (slimhub-cinema://img<path>&<size>)."""
    return path + ("&" if "?" in path else "?") + size


def cached_image(client: jf.Client, cache, path: str, load: bool = True):
    """Картинка Jellyfin из дискового кэша или с сервера (с записью в кэш): (data, ctype) или None.
    load=False — только убедиться, что она в кэше (прогрев): True/None. Ошибку сервера бросает JellyfinError."""
    k = cache.key(client.server, path)
    if not load:
        if cache.has(k):
            return True
    else:
        res = cache.get(k)
        if res is not None:
            return res
    p, _, q = path.partition("?")
    params = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
    data, ctype = client.image(p, params)
    if not (data and ctype.startswith("image/")):
        return None
    cache.put(k, data, ctype)
    return (data, ctype) if load else True


def _title_key(name: str) -> tuple:
    """Ключ сортировки по названию: без регистра, ё=е, числа по значению, значимые символы раньше пунктуации."""
    s = (name or "").casefold().replace("ё", "е").lstrip(" \"'«»“”„([{.-–—!?:#")
    parts = re.split(r"(\d+)", s)
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in parts if p)


class JellyfinSource(Provider):
    TYPE = "jellyfin"
    TITLE = "Jellyfin"
    DESCRIPTION = {"ru": "Медиатека на сервере Jellyfin: фильмы, сериалы и подборки.",
                   "en": "A library on a Jellyfin server: movies, TV shows and collections.",
                   "de": "Mediathek auf einem Jellyfin-Server: Filme, Serien und Sammlungen."}
    REQUIRES = {"ru": "Требуется: адрес сервера и учётная запись Jellyfin. Вход выполняется через Quick Connect.",
                "en": "Requires: server address and a Jellyfin account. Sign-in uses Quick Connect.",
                "de": "Erforderlich: Serveradresse und ein Jellyfin-Konto. Die Anmeldung erfolgt über Quick Connect."}
    LOGIN = "quick_connect"
    ICON = "server"
    FIELDS = [{"key": "server", "label": {"ru": "Адрес сервера", "en": "Server address", "de": "Serveradresse"},
               "placeholder": "http://192.168.1.20:8096", "kind": "url", "required": False}]
    CAPS = {"collections": True, "seasons": True, "fileInfo": True, "progress": True, "logout": True}

    def __init__(self, conf: dict, ctx: Context | None = None):
        super().__init__(conf, ctx)
        self.account = self.conf          # прежнее имя: учётная запись — это и есть запись источника
        self.version = self.ctx.version
        self.docker, self.runtipi = self.ctx.docker, self.ctx.runtipi
        if not self.account.get("deviceId"):
            self.account["deviceId"] = jf.new_device_id()
            self.save()
        self.client: jf.Client | None = None
        if self.account.get("token") and self.account.get("server"):
            self.client = self.make_client(self.account["server"], self.account["token"], self.account.get("userId"))
        self._login: dict | None = None
        self._me: dict | None = None

    def make_client(self, server: str, token: str | None = None, user_id: str | None = None) -> jf.Client:
        return jf.Client(server, self.account["deviceId"], token, user_id, version=self.version)

    def account_public(self) -> dict:
        a = self.account
        return {"loggedIn": bool(self.client), "server": a.get("server") or "", "serverName": a.get("serverName") or "",
                "userName": a.get("userName") or ""}

    def address(self) -> str:
        return self.account.get("server") or ""

    def image_key(self) -> str:
        return self.client.server if self.client else (self.account.get("server") or "")

    def image(self, path: str, params: dict):
        if self.client is None or not path.startswith("/Items/"):
            return None
        data, ctype = self.client.image(path, params)
        return (data, ctype) if data and ctype.startswith("image/") else None

    def test(self) -> dict:
        """Сервер отвечает; если вход выполнен — токен ещё действует."""
        server = self.account.get("server")
        if not server:
            raise jf.JellyfinError("bad_url", "no server")
        info = self.make_client(server).public_info()
        detail = " · ".join(x for x in (info.get("ServerName") or "", "Jellyfin " + (info.get("Version") or "")) if x.strip())
        if self.client is None:
            return {"state": "login", "detail": detail}
        try:
            self.client.views()
        except jf.JellyfinError as e:
            if e.code == "auth":
                return {"state": "auth", "detail": detail}
            raise
        return {"state": "online", "detail": detail}

    def play(self, player, item_id: str, from_start: bool) -> dict:
        item = self.play_item(item_id, from_start)
        return player.play(self._need(), item, item.pop("startTicks"), self.track_prefs())

    def close(self):
        self.cancel_login()

    # ---------- поиск сервера ----------
    def candidates(self) -> list[str]:
        out = []
        if self.account.get("server"):
            out.append(self.account["server"])
        if self.docker:
            try:
                from slimhub import docker
                res = docker.containers(self.docker, dict(self.runtipi or {}, tiles=True))
                for app in res.get("runtipi") or []:
                    if app.get("id") == "jellyfin" and app.get("url"):
                        out.append(app["url"])
            except Exception as e:  # noqa: BLE001 — нет Docker: остаются обычные адреса
                log.debug("Runtipi: %s", e)
        out += FALLBACK_SERVERS
        return list(dict.fromkeys(jf.normalize_server(u) for u in out))

    def cmd_discover(self, a) -> dict:
        found = []

        def probe(url):
            try:
                info = self.make_client(url).public_info()
                return {"url": url, "name": info.get("ServerName") or "Jellyfin", "version": info.get("Version") or ""}
            except jf.JellyfinError:
                return None

        cands = self.candidates()
        with ThreadPoolExecutor(max_workers=4) as ex:
            for r in ex.map(probe, cands):
                if r and not any(f["name"] == r["name"] and f["version"] == r["version"] for f in found):
                    found.append(r)
        return {"ok": True, "servers": found, "default": (found[0]["url"] if found else (cands[0] if cands else ""))}

    # ---------- вход Quick Connect ----------
    def cmd_qcStart(self, a) -> dict:
        self.cancel_login()
        try:
            server = jf.normalize_server(a.get("server") or "")
        except jf.JellyfinError:
            return {"ok": False, "code": "bad_url"}
        c = self.make_client(server)
        info = c.public_info()
        if not c.quick_connect_enabled():
            return {"ok": False, "code": "qc_disabled", "serverName": info.get("ServerName") or ""}
        r = c.quick_connect_initiate()
        stop = threading.Event()
        self._login = {"client": c, "secret": r["secret"], "stop": stop, "info": info}
        threading.Thread(target=self._poll, args=(self._login,), daemon=True, name="cinema-qc").start()
        # Адрес для QR-кода: страница Quick Connect этого сервера, код уже подставлен (Jellyfin 10.9 и новее).
        old = [int(x) for x in re.findall(r"\d+", str(info.get("Version") or "10.9"))[:2]] < [10, 9]
        phone = f"{phonepage.lan_url(server)}/web/{'#!' if old else '#'}/quickconnect?code={r['code']}"
        return {"ok": True, "code": r["code"], "server": server, "serverName": info.get("ServerName") or "Jellyfin", "phoneUrl": phone}

    def _poll(self, login: dict):
        c, secret, stop = login["client"], login["secret"], login["stop"]
        deadline = time.monotonic() + QC_TIMEOUT
        while not stop.wait(QC_POLL):
            if time.monotonic() > deadline:
                self.on_event("qc", {"state": "expired"})
                return
            try:
                ok = c.quick_connect_state(secret)
            except jf.JellyfinError as e:
                if e.code in ("not_found", "auth"):
                    self.on_event("qc", {"state": "expired"})
                    return
                continue          # сеть моргнула — пробуем дальше
            if not ok:
                continue
            try:
                res = c.quick_connect_login(secret)
            except jf.JellyfinError as e:
                self.on_event("qc", {"state": "error", "code": e.code})
                return
            if stop.is_set():
                return
            self.account.update({"server": c.server, "token": res["token"], "userId": res["userId"],
                                 "userName": res["userName"], "serverName": login["info"].get("ServerName") or ""})
            if self.account.get("nameAuto") and self.account.get("serverName"):
                self.account["name"] = self.account["serverName"]     # название по умолчанию — имя сервера
            self.save()
            self.client = c
            self._me = None
            self.on_event("qc", dict(self.account_public(), state="ok"))
            return

    def cancel_login(self):
        if self._login:
            self._login["stop"].set()
            self._login = None

    def cmd_qcCancel(self, a) -> dict:
        self.cancel_login()
        return {"ok": True}

    def cmd_logout(self, a) -> dict:
        if self.client:
            self.client.logout()
        self.client = None
        self._me = None
        for k in ("token", "userId", "userName"):
            self.account.pop(k, None)
        self.save()
        return {"ok": True, "account": self.account_public()}

    def session_expired(self):
        """Сервер отверг токен (вышли на сервере, токен удалён): обратно ко входу."""
        if self.client is None:
            return
        self.client = None
        self.account.pop("token", None)
        self.save()
        self.on_event("auth", {"expired": True, "account": self.account_public()})

    def _need(self) -> jf.Client:
        if self.client is None:
            raise jf.JellyfinError("auth", "not logged in")
        return self.client

    # ---------- медиатеки ----------
    def cmd_views(self, a) -> dict:
        c = self._need()
        views = [v for v in (jf.view_summary(x) for x in c.views()) if v]
        self._mark_storage(views)
        return {"ok": True, "views": views, "account": self.account_public()}

    # ---------- медиатеки из «Хранилищ» (облака и диски, slimhub/storages.py) ----------
    def _mark_storage(self, views: list[dict]) -> None:
        """Медиатеки из хранилищ: состояние для точки на кнопке; отключившиеся подключаются заново в фоне."""
        if not storages.installed():
            return
        libs = {x.get("jf"): x for x in storages.public().get("libs") or [] if x.get("jf")}
        if not libs:
            return
        for v in views:
            lib = libs.get(v["id"])
            if lib:
                v["storage"] = {"lib": lib["id"], "state": lib.get("state"), "name": lib.get("storageName") or ""}
        storages.ensure_async()

    def cmd_storageState(self, a) -> dict:
        libs = storages.public().get("libs") or []
        return {"ok": True, "libs": {x["jf"]: {"state": x.get("state"), "name": x.get("storageName") or ""} for x in libs if x.get("jf")},
                "copy": storages.job("copy")}

    def cmd_storageItem(self, a) -> dict:
        """Можно ли скопировать фильм или сериал из хранилища в основную медиатеку сервера (и нет ли его там уже)."""
        if not isinstance(a.get("id"), str) or not storages.installed():
            return {"ok": True, "storage": False}
        return storages.copy_info(self._need(), a["id"])

    def cmd_storageCopy(self, a) -> dict:
        if not isinstance(a.get("id"), str):
            return {"ok": False, "code": "bad_args"}
        return storages.copy_start({}, self._need(), a["id"])

    def cmd_storageCancel(self, a) -> dict:
        return storages.sudo({}, "copy-cancel", {})

    def cmd_storageRefresh(self, a) -> dict:
        """Скопировано в основную медиатеку: Jellyfin сканирует её сразу, а не по расписанию."""
        target = a.get("target")
        if isinstance(target, str) and re.fullmatch(r"[0-9a-fA-F-]{16,64}", target):
            self._need().post(f"/Items/{target}/Refresh", params={"Recursive": "true", "MetadataRefreshMode": "Default",
                                                                  "ImageRefreshMode": "Default"})
        return {"ok": True}

    def cmd_pulse(self, a) -> dict:
        """Пинг сервера и «отпечатки» медиатек для проверки обновлений: по одному лёгкому запросу на медиатеку —
        общее число элементов и последний изменённый (дата добавления и дата изменения). Изменилось число или этот
        элемент — в медиатеке что-то добавили, удалили или поправили (метаданные, постер). Ошибка network/server означает, что связи с сервером нет."""
        c = self._need()
        views = [v for v in (jf.view_summary(x) for x in c.views()) if v]
        types = {"movies": "Movie", "tvshows": "Series,Season,Episode", "boxsets": "BoxSet"}   # у сериалов следим и за сериями
        fp = {}
        for v in views:
            # DateLastSaved — не поле сортировки Jellyfin (сервер его игнорировал, и «последним» оказывался первый по
            # алфавиту), поэтому берём все элементы и хэшируем id + даты изменения + теги картинок: смена постера
            # или заставки меняет тег, правка метаданных — DateLastSaved.
            items = c.items({"ParentId": v["id"], "IncludeItemTypes": types[v["kind"]], "Recursive": "true",
                             "Fields": "DateLastSaved", "EnableImageTypes": "Primary,Backdrop,Thumb", "ImageTypeLimit": 1,
                             "EnableUserData": "false"}, page=1000)
            h = hashlib.sha1()
            for x in sorted(items, key=lambda x: x.get("Id") or ""):
                tags = x.get("ImageTags") or {}
                h.update(f"{x.get('Id')}|{x.get('DateLastSaved')}|{sorted(tags.items())}|{x.get('BackdropImageTags')}\n".encode())
            fp[v["id"]] = f"{len(items)}:{h.hexdigest()}"
        return {"ok": True, "fp": fp, "views": [v["id"] for v in views]}

    def cmd_items(self, a) -> dict:
        c = self._need()
        base = {"SortBy": "SortName,ProductionYear", "SortOrder": "Ascending", "Fields": jf.LIST_FIELDS,
                "EnableImageTypes": "Primary,Backdrop,Thumb", "ImageTypeLimit": 1}
        kind, parent = a.get("kind"), a.get("parent")
        if not isinstance(parent, str) or not parent:
            return {"ok": False, "code": "bad_args"}
        if kind == "movies":
            q = dict(base, ParentId=parent, IncludeItemTypes="Movie", Recursive="true")
        elif kind == "tvshows":
            q = dict(base, ParentId=parent, IncludeItemTypes="Series", Recursive="true")
        elif kind == "boxsets":
            q = dict(base, ParentId=parent, IncludeItemTypes="BoxSet", Recursive="true")
        elif kind == "collection":          # фильмы и сериалы внутри коллекции
            q = dict(base, ParentId=parent, SortBy="ProductionYear,SortName")
        else:
            return {"ok": False, "code": "bad_args"}
        items = [jf.item_summary(x) for x in c.items(q)]
        if kind == "collection":
            items = [x for x in items if x["type"] in ("Movie", "Series", "Video")]
        else:   # по отображаемому названию, а не по SortName Jellyfin (он расходится с названием)
            items.sort(key=lambda x: (_title_key(x["name"]), x.get("year") or 0))
        return {"ok": True, "items": items}

    def cmd_detail(self, a) -> dict:
        c = self._need()
        if not isinstance(a.get("id"), str):
            return {"ok": False, "code": "bad_args"}
        return {"ok": True, "item": jf.item_detail(c.item(a["id"]))}

    def cmd_seasons(self, a) -> dict:
        c = self._need()
        sid = a.get("seriesId")
        if not isinstance(sid, str):
            return {"ok": False, "code": "bad_args"}
        seasons = [jf.item_summary(x) for x in c.seasons(sid)]
        nxt = None
        try:
            n = c.next_up(sid)
            nxt = jf.item_summary(n) if n else None
        except jf.JellyfinError as e:
            if e.code == "auth":
                raise
        return {"ok": True, "seasons": seasons, "nextUp": nxt}

    def cmd_episodes(self, a) -> dict:
        c = self._need()
        sid, season = a.get("seriesId"), a.get("seasonId")
        if not isinstance(sid, str):
            return {"ok": False, "code": "bad_args"}
        return {"ok": True, "episodes": [jf.item_summary(x) for x in c.episodes(sid, season if isinstance(season, str) else None)]}

    def cmd_nextUp(self, a) -> dict:
        c = self._need()
        sid = a.get("seriesId")
        if not isinstance(sid, str):
            return {"ok": False, "code": "bad_args"}
        n = c.next_up(sid)
        return {"ok": True, "item": jf.item_summary(n) if n else None}

    def cmd_nextEpisode(self, a) -> dict:
        """Серия после указанной — по порядку серий, а не NextUp: при повторном просмотре NextUp указывает на другую."""
        c = self._need()
        if not isinstance(a.get("id"), str) or not isinstance(a.get("seriesId"), str):
            return {"ok": False, "code": "bad_args"}
        return {"ok": True, "item": next_episode([jf.item_summary(x) for x in c.all_episodes(a["seriesId"])], a["id"])}

    # ---------- для плеера ----------
    def play_item(self, item_id: str, from_start: bool) -> dict:
        d = jf.item_detail(self._need().item(item_id))
        parts = []
        if d["type"] == "Episode":
            se = " ".join(x for x in ((f"S{d['season']}" if d.get("season") is not None else ""),
                                      (f"E{d['episode']}" if d.get("episode") is not None else "")) if x)
            parts = [x for x in (se, d.get("seriesName") or "", str(d["year"]) if d.get("year") else "") if x]
        else:
            parts = [x for x in (str(d["year"]) if d.get("year") else "", ", ".join(d.get("genres") or []), d.get("age") or "") if x]
        return {"id": d["id"], "name": d["name"], "meta": " · ".join(parts), "badge": d.get("badge") or "",
                "startTicks": 0 if from_start else int(d.get("positionTicks") or 0)}

    def track_prefs(self) -> dict:
        """Языки звука и субтитров из настроек пользователя Jellyfin — запасной выбор для mpv."""
        try:
            if self._me is None:
                self._me = self._need().me() or {}
            conf = self._me.get("Configuration") or {}
        except jf.JellyfinError:
            conf = {}
        al, sl = conf.get("AudioLanguagePreference") or "", conf.get("SubtitleLanguagePreference") or ""
        return {"alang": al, "slang": sl}


class Library(JellyfinSource):
    """Источник Jellyfin со своим файлом (прежний формат cinema.json: одна учётная запись)."""

    def __init__(self, path: Path, version: str, docker: str | None = None, runtipi: dict | None = None):
        self.path = Path(path)
        super().__init__(self.load(), Context(version=version, save=self.write, docker=docker, runtipi=runtipi))

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def write(self):
        write_private(self.path, self.account)


def write_private(path: Path, data: dict):
    """JSON с правами 600 (в файле токены), атомарно."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
