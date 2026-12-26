"""Учётная запись и запросы «Фотографий» без GTK (тестируется отдельно, tests/test_photos.py).

Вход без пароля на ТВ: на экране QR-код со ссылкой на страницу входа, которую ТВ сам отдаёт по локальной сети
(slimhub/phonepage.py, порт 8420). Человек открывает её на телефоне, вводит почту и пароль Immich; страница шифрует их
одноразовым ключом из QR-кода. ТВ входит с ними на сервер Immich и сохраняет только токен сеанса (~/.config/slimhub/photos.json, права 600). Пароль нигде не сохраняется и в журнал не пишется.
Команды cmd_* вызываются из окна (app.py) в пуле потоков и возвращают {ok: true, …} или {ok: false, code}.
События для интерфейса уходят через on_event(type, data): pair — ход входа, auth — сеанс истёк.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from slimhub import i18n, phonepage

from . import immich as im

log = logging.getLogger(__name__)

# Где искать сервер, если адрес ещё не сохранён: Immich из Runtipi (порт берётся из Docker), затем обычные порты.
FALLBACK_SERVERS = ["http://localhost:2283", "http://localhost:3001"]
# Размер снимка из адреса страницы (slimhub-photos://img/<id>?s=thumb|preview) → размер Immich.
SIZES = {"thumb": "thumbnail", "preview": "preview"}


def cached_thumb(client: im.Client, cache, asset_id: str, size: str = "thumb", load: bool = True):
    """Снимок Immich из дискового кэша или с сервера (с записью в кэш): (data, ctype) или None.
    load=False — только убедиться, что он в кэше (прогрев): True/None. Ошибку сервера бросает ImmichError."""
    k = cache.key(client.server, asset_id + "?" + size)
    if not load:
        if cache.has(k):
            return True
    else:
        res = cache.get(k)
        if res is not None:
            return res
    data, ctype = client.thumbnail(asset_id, SIZES[size])
    if not (data and (ctype or "").startswith("image/")):
        return None
    cache.put(k, data, ctype)
    return (data, ctype) if load else True


PAIR_PORT: int | None = None       # None — порты страницы для телефона по умолчанию (phonepage.PORT); тесты берут свободный


class Library:
    def __init__(self, path: Path, docker: str | None = None, runtipi: dict | None = None):
        self.path = Path(path)
        self.docker, self.runtipi = docker, runtipi
        self.on_event = lambda kind, data: None
        self.account = self.load()
        self.client: im.Client | None = None
        if self.account.get("token") and self.account.get("server"):
            self.client = im.Client(self.account["server"], self.account["token"])
        self.pair: phonepage.PhonePage | None = None
        self._cache: dict = {}
        self._lock = threading.Lock()

    # ---------- хранение ----------
    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.account, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def account_public(self) -> dict:
        a = self.account
        return {"loggedIn": bool(self.client), "server": a.get("server") or "", "userName": a.get("userName") or ""}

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
                    if app.get("id") == "immich" and app.get("url"):
                        out.append(app["url"])
            except Exception as e:  # noqa: BLE001 — нет Docker: остаются обычные адреса
                log.debug("Runtipi: %s", e)
        out += FALLBACK_SERVERS
        return list(dict.fromkeys(im.normalize_server(u) for u in out))

    def find_server(self) -> str:
        for url in self.candidates():
            try:
                im.Client(url).ping()
                return url
            except im.ImmichError:
                continue
        return ""

    # ---------- вход по QR ----------
    def cmd_pairStart(self, a) -> dict:
        self.cancel_pair()
        server = a.get("server") or self.account.get("server") or self.find_server()
        if not server:
            return {"ok": False, "code": "no_server"}
        try:
            server = im.normalize_server(server)
            im.Client(server).ping()
        except im.ImmichError as e:
            return {"ok": False, "code": e.code if e.code != "not_found" else "no_server"}

        def on_login(v):
            c = im.Client(server)
            try:
                r = c.login(v["email"], v["password"])
            except im.ImmichError as e:
                raise phonepage.PageError(i18n.t("photos.pair.wrong" if e.code == "login" else "photos.pair.no_server"))
            self.account.update({"server": server, "token": r["token"], "userName": r["userName"] or v["email"]})
            self.save()
            self.client = c
            self._cache.clear()
            self.on_event("pair", {"state": "ok", "account": self.account_public()})

        t = lambda k: i18n.t("photos.pair." + k)  # noqa: E731
        p = phonepage.PhonePage(
            t("title"), t("sub"),
            [{"name": "email", "label": t("email"), "type": "email", "autocomplete": "username"},
             {"name": "password", "label": t("password"), "secret": True, "autocomplete": "current-password"}],
            on_login, submit=t("submit"), done=t("done"), note=t("note"), port=PAIR_PORT)
        try:
            url = p.start()
        except OSError:
            return {"ok": False, "code": "port_busy"}
        self.pair = p
        threading.Thread(target=self._watch, args=(p,), daemon=True, name="photos-pair-watch").start()
        return {"ok": True, "url": url, "address": p.address, "server": server}

    def _watch(self, p: phonepage.PhonePage):
        p.wait()
        p.stop()
        if not p.done and self.pair is p:
            self.on_event("pair", {"state": "expired"})

    def cancel_pair(self):
        p, self.pair = self.pair, None
        if p:
            p.done = True
            p.stop()

    def cmd_pairCancel(self, a) -> dict:
        self.cancel_pair()
        return {"ok": True}

    def cmd_logout(self, a) -> dict:
        c = self.client
        if c:
            c.logout()
        self.client = None
        self._cache.clear()
        self.account.pop("token", None)
        self.account.pop("userName", None)
        self.account.pop("hiddenAlbums", None)      # у другого пользователя другие альбомы
        self.account.pop("hiddenPhotos", None)
        self.account.pop("photoComments", None)
        self.save()
        return {"ok": True, "account": self.account_public()}

    def session_expired(self):
        self.client = None
        self._cache.clear()
        self.account.pop("token", None)
        self.save()
        self.on_event("auth", {"account": self.account_public()})

    def _need(self) -> im.Client:
        if self.client is None:
            raise im.ImmichError("auth", "not logged in")
        return self.client

    # ---------- библиотека ----------
    def hidden_ids(self) -> set:
        return {i for i in self.account.get("hiddenAlbums") or [] if isinstance(i, str)}

    def hidden_photo_ids(self) -> set:
        return {i for i in self.account.get("hiddenPhotos") or [] if isinstance(i, str)}

    def _merge(self) -> list[dict]:
        """«Все фото»: свои снимки и снимки видимых альбомов (в том числе расшаренных), без повторов, новые первыми.
        Снимок, который есть только в скрытых альбомах, не показывается, даже если он свой.
        Отдельно скрытые снимки (hiddenPhotos) не показываются совсем."""
        hidden = self.hidden_ids()
        hp = self.hidden_photo_ids()
        per_album = self._cache["album"]
        visible = {p["id"] for aid, items in per_album.items() if aid not in hidden for p in items}
        hidden_only = {p["id"] for aid, items in per_album.items() if aid in hidden for p in items} - visible
        merged = {p["id"]: p for p in self._cache["own"] if p["id"] not in hidden_only}
        for aid, items in per_album.items():
            if aid not in hidden:
                for p in items:
                    merged.setdefault(p["id"], p)
        return sorted((p for p in merged.values() if p["id"] not in hp), key=lambda p: p["t"], reverse=True)

    def _library(self) -> dict:
        hidden = self.hidden_ids()
        albums = [dict(al, hidden=al["id"] in hidden) for al in self._cache["albums"]]
        return {"ok": True, "photos": self._cache["photos"], "albums": albums, "account": self.account_public()}

    def cmd_library(self, a) -> dict:
        """Все снимки и альбомы. «Все фото» — свои снимки и снимки всех альбомов, в том числе расшаренных,
        без повторов, новые первыми; скрытые альбомы в них не входят. refresh=true — перечитать с сервера."""
        c = self._need()
        with self._lock:
            if a.get("refresh") or "photos" not in self._cache:
                albums = c.albums()
                per_album = {}
                with ThreadPoolExecutor(max_workers=4) as ex:
                    for al, items in zip(albums, ex.map(lambda al: c.album(al["id"]), albums)):
                        per_album[al["id"]] = items
                self._cache["own"] = c.photos()
                self._cache["album"] = per_album
                # на карточке альбома — число фото (Immich считает и видео); альбомы только с видео не показываем
                for al in albums:
                    al["c"] = len(per_album.get(al["id"]) or [])
                self._cache["albums"] = [al for al in albums if al["c"]]
                self._cache["photos"] = self._merge()
            return self._library()

    def cmd_setHidden(self, a) -> dict:
        """Скрыть альбом из «Все фото» (hidden=true) или вернуть. В списке альбомов он остаётся, помеченный скрытым."""
        aid, want = a.get("id"), bool(a.get("hidden"))
        if not isinstance(aid, str) or not aid:
            return {"ok": False, "code": "bad_args"}
        with self._lock:
            ids = self.hidden_ids()
            ids.add(aid) if want else ids.discard(aid)
            self.account["hiddenAlbums"] = sorted(ids)
            self.save()
            if "album" in self._cache:
                self._cache["photos"] = self._merge()
                return self._library()
        return {"ok": True}

    DELETE_REQUEST = "Запрос на удаление: фото скрыто в Slimhub, прошу удалить его."

    def cmd_setPhotoHidden(self, a) -> dict:
        """Скрыть снимок из «Все фото» (hidden=true) или вернуть. В своём альбоме он остаётся с пометкой «Скрыт».
        При скрытии снимок получает комментарий с запросом на удаление (commented: true | false | null — снимка нет ни в одном альбоме),
        при возврате (откат) этот комментарий удаляется."""
        pid, want = a.get("id"), bool(a.get("hidden"))
        if not isinstance(pid, str) or not pid:
            return {"ok": False, "code": "bad_args"}
        c = self._need()
        commented = removed = None
        with self._lock:
            ids = self.hidden_photo_ids()
            was = pid in ids
            ids.add(pid) if want else ids.discard(pid)
            self.account["hiddenPhotos"] = sorted(ids)
            self.save()
            if want and not was:
                aid = a.get("albumId") if isinstance(a.get("albumId"), str) else None
                per_album = self._cache.get("album") or {}
                if not aid or not any(p["id"] == pid for p in per_album.get(aid) or []):
                    aid = next((k for k, items in per_album.items() if any(p["id"] == pid for p in items)), None)
                if aid:
                    try:
                        act = c.comment(aid, pid, self.DELETE_REQUEST)
                        if act:
                            self.account.setdefault("photoComments", {})[pid] = act
                            self.save()
                        commented = True
                    except im.ImmichError as e:
                        log.warning("комментарий к снимку не добавлен: %s", e)
                        commented = False
            elif not want and was:
                act = (self.account.get("photoComments") or {}).pop(pid, None)
                self.save()
                if act:
                    try:
                        c.delete_activity(act)
                        removed = True
                    except im.ImmichError as e:
                        log.warning("комментарий к снимку не удалён: %s", e)
            if "album" in self._cache:
                self._cache["photos"] = self._merge()
        return {"ok": True, "commented": commented, "removed": removed, "photos": self._cache.get("photos")}

    def cmd_filter(self, a) -> dict:
        """Снимки по голосовой команде лаунчера: {person, album, year} (любые вместе). Скрытые снимки помечены, как в альбоме.
        Основа — альбом или «Все фото» (свои снимки и снимки альбомов, в том числе расшаренных): поиск Immich видит только
        свои снимки, а у учётной записи ТВ их часто нет совсем. Год — по дате снимка, человек — поиском Immich по лицам."""
        c = self._need()
        person, album, year = a.get("person"), a.get("album"), a.get("year")
        if not any((person, album, year)) or (person and not isinstance(person, str)) or (album and not isinstance(album, str)) \
                or (year and not (isinstance(year, int) and 1900 <= year <= 2100)):
            return {"ok": False, "code": "bad_args"}
        hp = self.hidden_photo_ids()
        if album:
            cache = self._cache.setdefault("album", {})
            if album not in cache:
                cache[album] = c.album(album)
            photos = [dict(p, hidden=True) if p["id"] in hp else p for p in cache[album]]
        else:
            if "photos" not in self._cache:
                self.cmd_library({})
            photos = list(self._cache["photos"])
        if year:
            photos = [p for p in photos if str(p.get("t") or "")[:4] == str(year)]
        if person:
            with_person = {p["id"] for p in c.photos(person_ids=[person])}
            photos = [p for p in photos if p["id"] in with_person]
        return {"ok": True, "photos": photos}

    def cmd_album(self, a) -> dict:
        c = self._need()
        aid = a.get("id")
        if not isinstance(aid, str) or not aid:
            return {"ok": False, "code": "bad_args"}
        cache = self._cache.setdefault("album", {})
        if aid not in cache or a.get("refresh"):
            cache[aid] = c.album(aid)
        hp = self.hidden_photo_ids()
        return {"ok": True, "photos": [dict(p, hidden=True) if p["id"] in hp else p for p in cache[aid]]}
