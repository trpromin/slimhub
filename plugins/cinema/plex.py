"""Модуль источника «Plex» для Фильмотеки Slimhub.

Установка:
    mkdir -p ~/.config/slimhub/providers
    cp plex.py ~/.config/slimhub/providers/
После перезапуска Фильмотеки в «Добавить источник» появится тип «Plex».

Вход — код на plex.tv/link (или QR-код), пароль Slimhub не видит. Адреса сервера берутся из учётной записи Plex;
поле «Адрес сервера» нужно, только если серверов несколько или сервер не находится сам. Видео играет mpv напрямую
(Direct Play, без перекодирования); позиция и «просмотрено» уходят в Plex, «Продолжить» работает и в других
клиентах. Только стандартная библиотека.

В cinema.json (права 600) хранятся: accountToken (plex.tv), token и base (выбранный сервер), machineId, clientId.
Токены передаются только заголовком X-Plex-Token: в адресах картинок и потоков их нет.
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

from slimhub.cinema.providers import Provider, ProviderError

log = logging.getLogger(__name__)

PLEX_TV = "https://plex.tv"
CLIENTS = "https://clients.plex.tv"
LINK_PAGE = "https://plex.tv/link"
LIBRARY = "com.plexapp.plugins.library"

POLL = 2.0              # с между проверками кода
PAGE = 500              # элементов за один запрос списка
MAX_ITEMS = 20000
TIMEOUT = 20
PROBE_TIMEOUT = 4
REDISCOVER_EVERY = 60   # с: как часто искать сервер заново после потери связи
TICKS = 10_000_000      # позиция в элементе — в «тиках», как у Jellyfin

KEY_RE = re.compile(r"\d{1,19}")
IMAGE_RE = re.compile(r"/library/(?:metadata|collections)/\d{1,19}/(?:thumb|art|composite)(?:/\d{1,19})?")
PERSON_RE = re.compile(r"/person/([0-9a-fA-F]{8,40})\.(jpg|png)")
PERSON_URL = re.compile(r"https://metadata-static\.plex\.tv/[0-9a-f]/people/([0-9a-fA-F]{8,40})\.(jpg|png)")


def _tr(ru: str, en: str, de: str) -> dict:
    return {"ru": ru, "en": en, "de": de}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Заголовок с токеном не должен уходить на чужой адрес по перенаправлению."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def request(url: str, headers: dict, method: str = "GET", timeout: float = TIMEOUT) -> tuple[bytes, str]:
    """(тело, Content-Type). Ошибки — ProviderError: network, auth, not_found, server."""
    req = urllib.request.Request(url, headers=headers, method=method)
    if method == "POST":
        req.data = b""
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        e.close()
        code = "auth" if e.code == 401 else "not_found" if e.code == 404 else "server"
        raise ProviderError(code, status=e.code) from None
    except (urllib.error.URLError, http.client.HTTPException, ssl.SSLError, OSError, ValueError) as e:
        raise ProviderError("network", str(getattr(e, "reason", e))[:200]) from None


def request_json(url: str, headers: dict, method: str = "GET", timeout: float = TIMEOUT):
    data, _ = request(url, dict(headers, Accept="application/json"), method, timeout)
    if not data.strip():
        return {}
    try:
        return json.loads(data)
    except ValueError:
        raise ProviderError("server", "bad response") from None


# ---------- приведение ответов Plex к виду для интерфейса ----------

def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _img(path) -> str | None:
    return path if isinstance(path, str) and IMAGE_RE.fullmatch(path) else None


def _tags(meta: dict, key: str) -> list[str]:
    return [t["tag"] for t in meta.get(key) or [] if t.get("tag")]


def _people(meta: dict, limit: int) -> list[dict]:
    out = []
    for key, kind, top in (("Role", "Actor", limit), ("Director", "Director", 3), ("Writer", "Writer", 3),
                           ("Producer", "Producer", 3)):
        for p in (meta.get(key) or [])[:top]:
            m = PERSON_URL.fullmatch(str(p.get("thumb") or ""))
            out.append({"id": str(p.get("id") or p.get("tag") or ""), "name": p.get("tag") or "",
                        "role": p.get("role") or "", "type": kind,
                        "img": f"/person/{m.group(1)}.{m.group(2)}" if m else None})
    return out


def _badge(meta: dict) -> str:
    media = (meta.get("Media") or [{}])[0]
    res = str(media.get("videoResolution") or "").lower()
    out = "4K" if res == "4k" else "HD" if res in ("1080", "720") else ""
    for part in media.get("Part") or []:
        for s in part.get("Stream") or []:
            if s.get("streamType") == 1:
                if s.get("DOVIPresent"):
                    return (out + " Dolby Vision").strip()
                if s.get("colorTrc") in ("smpte2084", "arib-std-b67"):
                    return (out + " HDR").strip()
    return out


TYPES = {"movie": "Movie", "show": "Series", "season": "Season", "episode": "Episode", "collection": "BoxSet"}


def item(meta: dict) -> dict:
    """Metadata Plex → элемент Фильмотеки."""
    kind = TYPES.get(meta.get("type"), "Movie")
    duration = _int(meta.get("duration"))
    leaf, seen = _int(meta.get("leafCount")), _int(meta.get("viewedLeafCount"))
    offset = _int(meta.get("viewOffset"))
    if kind in ("Series", "Season"):
        played, offset = bool(leaf) and seen >= leaf, 0
    else:
        played = _int(meta.get("viewCount")) > 0 and not offset     # пересматривают — снова «Продолжить»
    genres = _tags(meta, "Genre")
    rating = meta.get("audienceRating", meta.get("rating"))
    out = {
        "id": str(meta.get("ratingKey") or ""),
        "type": kind,
        "name": meta.get("title") or "",
        "sort": meta.get("titleSort") or meta.get("title") or "",
        "year": meta.get("year"),
        "genres": genres[:3],
        "genresAll": genres,
        "minutes": round(duration / 60000),
        "age": str(meta.get("contentRating") or "").split("/")[-1],
        "rating": round(float(rating), 1) if isinstance(rating, (int, float)) else None,
        "overview": meta.get("summary") or "",
        "tagline": meta.get("tagline") or "",
        "people": _people(meta, 14),
        "played": played,
        "progress": max(1, min(99, round(offset * 100 / duration))) if offset and duration else 0,
        "positionTicks": offset * (TICKS // 1000),
        "unplayed": max(0, leaf - seen) if kind in ("Series", "Season") else None,
        "children": _int(meta.get("childCount")) or None,
        "added": str(meta.get("addedAt") or ""),
        "poster": _img(meta.get("thumb")),
        "backdrop": _img(meta.get("art")),
        "badge": _badge(meta),
        "seriesId": None, "seriesName": None, "seasonId": None, "season": None, "episode": None,
    }
    if kind == "Episode":
        out.update(seriesId=str(meta.get("grandparentRatingKey") or ""), seriesName=meta.get("grandparentTitle") or "",
                   seasonId=str(meta.get("parentRatingKey") or ""), season=meta.get("parentIndex"),
                   episode=meta.get("index"))
        # у серии thumb — кадр; постер сериала — запасной
        out["poster"] = out["poster"] or _img(meta.get("grandparentThumb"))
    if kind == "Season":
        out["season"] = meta.get("index")
    if kind == "BoxSet":
        out["poster"] = out["poster"] or _img(meta.get("composite"))
    return out


def media_info(meta: dict) -> dict | None:
    """Данные файла для «О файле»."""
    media = (meta.get("Media") or [None])[0]
    if not media or not media.get("Part"):
        return None
    part = media["Part"][0]
    streams = part.get("Stream") or []
    res = str(media.get("videoResolution") or "")
    res = {"4k": "2160p", "sd": "SD"}.get(res.lower(), res + "p" if res.isdigit() else res)
    hdr = _badge(meta).replace("4K", "").replace("HD ", "").strip()
    hdr = "" if hdr == "HD" else hdr
    ch = {1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}
    audios = [s for s in streams if s.get("streamType") == 2]
    subs = [s for s in streams if s.get("streamType") == 3]

    def lang(s):
        return str(s.get("languageCode") or s.get("language") or s.get("codec") or "?").upper()

    channels = [ch.get(a.get("channels"), str(a.get("channels"))) for a in audios[:3] if a.get("channels")]
    return {
        "video": " · ".join(x for x in (res, str(media.get("videoCodec") or "").upper(), hdr) if x),
        "audio": " · ".join(dict.fromkeys(f"{lang(a)} {ch.get(a.get('channels'), '')}".strip() for a in audios[:3]))
                 + (f" +{len(audios) - 3}" if len(audios) > 3 else ""),
        "subs": ", ".join(dict.fromkeys(lang(s) for s in subs[:6])) + (f" +{len(subs) - 6}" if len(subs) > 6 else ""),
        "channels": " · ".join(dict.fromkeys(channels)),
        "container": str(media.get("container") or "").upper(),
        "size": sum(_int(p.get("size")) for p in media["Part"]),
        "bitrate": _int(media.get("bitrate")) * 1000,
        "file": re.split(r"[\\/]", part.get("file") or "")[-1],
    }


class Account:
    """plex.tv: код входа и список серверов."""

    def __init__(self, headers: dict):
        self.headers = headers

    def pin(self) -> dict:
        return request_json(PLEX_TV + "/api/v2/pins", self.headers, "POST")

    def check_pin(self, pin_id) -> dict:
        return request_json(f"{PLEX_TV}/api/v2/pins/{int(pin_id)}", self.headers)

    def user(self, token: str) -> dict:
        return request_json(PLEX_TV + "/api/v2/user", dict(self.headers, **{"X-Plex-Token": token}))

    def servers(self, token: str) -> list[dict]:
        res = request_json(CLIENTS + "/api/v2/resources?includeHttps=1&includeRelay=1&includeIPv6=1",
                           dict(self.headers, **{"X-Plex-Token": token}))
        out = [r for r in res if isinstance(res, list) and isinstance(r, dict)
               and "server" in str(r.get("provides") or "").split(",") and r.get("accessToken")]
        return sorted(out, key=lambda r: (not r.get("owned"), not r.get("presence"), str(r.get("name") or "")))


def connection_urls(server: dict) -> list[str]:
    """Адреса сервера по порядку: домашняя сеть, интернет, ретранслятор Plex. Без шифрования — только домашняя сеть."""
    found = []
    for c in server.get("connections") or []:
        rank = 2 if c.get("relay") else 0 if c.get("local") else 1
        uri = str(c.get("uri") or "")
        if uri.startswith("https://"):
            found.append((rank, 0, uri))
        elif uri.startswith("http://") and c.get("local"):
            found.append((rank, 1, uri))
        # защита роутера от DNS rebinding не даёт разрешить *.plex.direct — пробуем адрес напрямую
        if c.get("local") and not c.get("relay") and c.get("address") and c.get("port"):
            host = str(c["address"])
            host = f"[{host}]" if ":" in host else host
            found.append((rank, 2, f"http://{host}:{_int(c['port'])}"))
    return list(dict.fromkeys(u.rstrip("/") for _, _, u in sorted(found, key=lambda x: (x[0], x[1]))))


class PlexSource(Provider):
    TYPE = "plex"
    TITLE = "Plex"
    DESCRIPTION = _tr("Медиатека на сервере Plex Media Server: фильмы, сериалы и коллекции.",
                      "A library on a Plex Media Server: movies, TV shows and collections.",
                      "Mediathek auf einem Plex Media Server: Filme, Serien und Sammlungen.")
    REQUIRES = _tr("Требуется: учётная запись Plex и доступ в интернет для входа. Вход — код на plex.tv/link.",
                   "Requires: a Plex account and internet access to sign in. Sign-in uses a code at plex.tv/link.",
                   "Erforderlich: ein Plex-Konto und Internet für die Anmeldung. Anmeldung per Code auf plex.tv/link.")
    LOGIN = "link"
    ICON = "server"
    FIELDS = [{"key": "url", "kind": "url", "required": False, "placeholder": "http://192.168.1.20:32400",
               "label": _tr("Адрес сервера (необязательно)", "Server address (optional)", "Serveradresse (optional)")}]
    CAPS = {"collections": True, "seasons": True, "fileInfo": True, "progress": True, "logout": True, "search": True}

    def __init__(self, conf, ctx=None):
        super().__init__(conf, ctx)
        self.lock = threading.RLock()
        self._stop: threading.Event | None = None
        self._looked = 0.0
        self._sections: list[dict] | None = None
        if not self.conf.get("clientId"):
            self.conf["clientId"] = "slimhub-" + uuid.uuid4().hex
            self.save()

    # ---------- заголовки и запросы ----------
    def headers(self) -> dict:
        return {"X-Plex-Client-Identifier": self.conf["clientId"], "X-Plex-Product": "Slimhub",
                "X-Plex-Version": self.ctx.version, "X-Plex-Platform": "Linux", "X-Plex-Device": "TV",
                "X-Plex-Device-Name": "Slimhub TV", "X-Plex-Provides": "player", "User-Agent": "Slimhub"}

    def account(self) -> Account:
        return Account(self.headers())

    def _session(self) -> tuple[str, str]:
        base, token = self.conf.get("base"), self.conf.get("token")
        if not (base and token):
            raise ProviderError("auth", "not signed in")
        return base, token

    def api(self, path: str, params: dict | None = None, start: int | None = None, size: int | None = None,
            method: str = "GET", timeout: float = TIMEOUT) -> dict:
        """MediaContainer ответа. Нет связи — ищем сервер заново (сменился адрес) и повторяем один раз."""
        for attempt in (0, 1):
            base, token = self._session()
            headers = dict(self.headers(), **{"X-Plex-Token": token})
            if start is not None:
                headers.update({"X-Plex-Container-Start": str(start), "X-Plex-Container-Size": str(size)})
            url = base + path + ("?" + urlencode(params) if params else "")
            try:
                res = request_json(url, headers, method, timeout)
                return (res.get("MediaContainer") or {}) if isinstance(res, dict) else {}
            except ProviderError as e:
                if e.code != "network" or attempt or not self._rediscover(base):
                    raise
        return {}

    def listing(self, path: str, params: dict | None = None) -> list[dict]:
        out: list[dict] = []
        while len(out) < MAX_ITEMS:
            box = self.api(path, params, start=len(out), size=PAGE)
            page = box.get("Metadata") or []
            out += page
            total = _int(box.get("totalSize"), len(out))
            if not page or len(out) >= total:
                break
        return out

    def meta(self, key, params: dict | None = None) -> dict:
        found = self.api(f"/library/metadata/{self._key(key)}", params).get("Metadata") or []
        if not found:
            raise ProviderError("not_found")
        return found[0]

    @staticmethod
    def _key(value) -> str:
        if not isinstance(value, str) or not KEY_RE.fullmatch(value):
            raise ProviderError("bad_args")
        return value

    # ---------- выбор сервера ----------
    def _probe(self, url: str) -> str | None:
        """machineIdentifier сервера по адресу (без токена) или None."""
        try:
            res = request_json(url + "/identity", self.headers(), timeout=PROBE_TIMEOUT)
            return (res.get("MediaContainer") or {}).get("machineIdentifier")
        except (ProviderError, AttributeError):
            return None

    def connect(self, account_token: str) -> dict:
        """Найти сервер учётной записи: {base, token, machineId, serverName}. Токен сервера уходит только туда,
        где по /identity отвечает именно этот сервер."""
        servers = self.account().servers(account_token)
        if not servers:
            raise ProviderError("no_server", self.tr(
                "В этой учётной записи Plex нет серверов.", "This Plex account has no servers.",
                "Dieses Plex-Konto hat keine Server."))
        by_id = {s.get("clientIdentifier"): s for s in servers}
        manual = str(self.conf.get("url") or "").rstrip("/")
        if manual:
            found = self._probe(manual)
            if found is None:
                raise ProviderError("network")
            if found not in by_id:
                raise ProviderError("wrong_server", self.tr(
                    "Сервер по этому адресу не принадлежит учётной записи.",
                    "The server at this address does not belong to the account.",
                    "Der Server unter dieser Adresse gehört nicht zum Konto."))
            return self._chosen(by_id[found], manual)
        # сервер, выбранный раньше, — первым
        known = self.conf.get("machineId")
        for s in sorted(servers, key=lambda s: s.get("clientIdentifier") != known):
            urls = connection_urls(s)
            if not urls:
                continue
            with ThreadPoolExecutor(max_workers=6) as ex:
                for url, found in zip(urls, ex.map(self._probe, urls)):
                    if found == s.get("clientIdentifier"):
                        return self._chosen(s, url)
        raise ProviderError("network")

    @staticmethod
    def _chosen(server: dict, base: str) -> dict:
        return {"base": base, "token": server["accessToken"], "machineId": server.get("clientIdentifier"),
                "serverName": server.get("name") or "Plex"}

    def _rediscover(self, failed: str) -> bool:
        with self.lock:
            if self.conf.get("base") != failed:
                return True                       # другой поток уже нашёл новый адрес
            account = self.conf.get("accountToken")
            if not account or time.monotonic() - self._looked < REDISCOVER_EVERY:
                return False
            self._looked = time.monotonic()
            try:
                found = self.connect(account)
            except ProviderError as e:
                log.info("Plex: сервер не найден заново: %s", e)
                return False
            if not self.conf.get("accountToken"):
                return False                      # пока искали, вышли из профиля
            changed = found["base"] != failed
            self.conf.update(found)
            self.save()
            return changed

    # ---------- описание ----------
    def tr(self, ru: str, en: str, de: str) -> str:
        return {"en": en, "de": de}.get(self.ctx.lang, ru)

    def account_public(self) -> dict:
        return {"loggedIn": bool(self.conf.get("token") and self.conf.get("base")),
                "server": self.conf.get("base") or "", "serverName": self.conf.get("serverName") or "",
                "userName": self.conf.get("userName") or ""}

    def address(self) -> str:
        return self.conf.get("url") or self.conf.get("base") or ""

    def image_key(self) -> str:
        return "plex:" + str(self.conf.get("machineId") or self.conf.get("id") or "")

    def test(self) -> dict:
        manual = str(self.conf.get("url") or "").rstrip("/")
        if not self.account_public()["loggedIn"]:
            if manual:
                if self._probe(manual) is None:
                    raise ProviderError("network")
            else:
                request(PLEX_TV + "/api/v2/ping", self.headers(), timeout=PROBE_TIMEOUT)
            return {"state": "login", "detail": "Plex"}
        try:
            self.api("/library/sections", timeout=PROBE_TIMEOUT * 2)
        except ProviderError as e:
            if e.code == "auth":
                return {"state": "auth", "detail": self.conf.get("serverName") or ""}
            raise
        return {"state": "online", "detail": self.conf.get("serverName") or ""}

    # ---------- вход по коду ----------
    def cmd_qcStart(self, a) -> dict:
        """Код для plex.tv/link. Ответ приходит событием qc, когда код подтверждён."""
        self.cancel_login()
        pin = self.account().pin()
        code, pin_id = str(pin.get("code") or ""), pin.get("id")
        if not code or not isinstance(pin_id, int):
            raise ProviderError("server", "no code")
        stop = threading.Event()
        with self.lock:
            self._stop = stop
        threading.Thread(target=self._poll, args=(pin_id, _int(pin.get("expiresIn"), 900), stop),
                         daemon=True, name="plex-pin").start()
        return {"ok": True, "code": code, "server": self.conf.get("url") or "", "serverName": "",
                "phoneUrl": f"{LINK_PAGE}/?pin={code}", "screen": {
                    "cap": "Plex",
                    "steps": [self.tr("Наведите камеру телефона на QR-код.", "Point your phone camera at the QR code.",
                                      "Richten Sie die Handykamera auf den QR-Code."),
                              self.tr("Войдите в Plex, если он попросит.", "Sign in to Plex if it asks.",
                                      "Melden Sie sich bei Plex an, falls es danach fragt."),
                              self.tr("Введите код с экрана, если он не подставился.",
                                      "Enter the code from the screen if it is not filled in.",
                                      "Geben Sie den Code vom Bildschirm ein, falls er nicht eingetragen ist.")],
                    "note": self.tr("Или откройте plex.tv/link на телефоне или компьютере. Ваш сервер Slimhub не видит ваш пароль.",
                                    "Or open plex.tv/link on a phone or computer. Your Slimhub server never sees your password.",
                                    "Oder öffnen Sie plex.tv/link auf Handy oder Computer. Ihr Slimhub-Server sieht Ihr Passwort nie.")}}

    def _poll(self, pin_id: int, expires: int, stop: threading.Event):
        deadline = time.monotonic() + expires
        token = None
        while not token:
            if stop.wait(POLL):
                return
            if time.monotonic() > deadline:
                self.on_event("qc", {"state": "expired"})
                return
            try:
                token = self.account().check_pin(pin_id).get("authToken")
            except ProviderError as e:
                if e.code == "not_found":
                    self.on_event("qc", {"state": "expired"})
                    return
            except Exception:  # noqa: BLE001 — странный ответ: пробуем дальше
                log.exception("Plex: проверка кода")
        try:
            found = self.connect(token)
            try:
                user = self.account().user(token)
            except ProviderError:
                user = {}
        except ProviderError as e:
            if not stop.is_set():
                self.on_event("qc", {"state": "error", "code": e.code, "error": str(e)})
            return
        except Exception as e:  # noqa: BLE001 — странный ответ не должен оставить экран в ожидании навсегда
            log.exception("Plex: вход")
            if not stop.is_set():
                self.on_event("qc", {"state": "error", "code": "internal", "error": str(e)[:200]})
            return
        with self.lock:
            if stop.is_set():
                return
            self.conf.update(found, accountToken=token, userName=user.get("title") or user.get("username") or "")
            self._sections = None
            if self.conf.get("nameAuto"):
                self.conf["name"] = found["serverName"]
            self.save()
        self.on_event("qc", dict(self.account_public(), state="ok"))

    def cancel_login(self):
        with self.lock:
            if self._stop:
                self._stop.set()
                self._stop = None

    def cmd_qcCancel(self, a) -> dict:
        self.cancel_login()
        return {"ok": True}

    def _forget(self):
        with self.lock:
            for k in ("accountToken", "token", "base", "userName", "serverName", "machineId"):
                self.conf.pop(k, None)
            self._sections = None
            self.save()

    def cmd_logout(self, a) -> dict:
        self.cancel_login()
        self._forget()
        return {"ok": True, "account": self.account_public()}

    def session_expired(self):
        if not self.account_public()["loggedIn"]:
            return
        self._forget()
        self.on_event("auth", {"expired": True, "account": self.account_public()})

    def close(self):
        self.cancel_login()

    # ---------- каталог ----------
    def sections(self, fresh: bool = False) -> list[dict]:
        if fresh or self._sections is None:
            found = self.api("/library/sections").get("Directory") or []
            self._sections = [s for s in found if s.get("type") in ("movie", "show")
                              and KEY_RE.fullmatch(str(s.get("key") or ""))]
        return self._sections

    def collections(self) -> list[dict]:
        out = []
        for s in self.sections():
            out += self.listing(f"/library/sections/{s['key']}/collections")
        return out

    def _views(self, fresh: bool = True) -> list[dict]:
        sections = self.sections(fresh)
        views = [{"id": str(s["key"]), "name": s.get("title") or "",
                  "kind": "movies" if s["type"] == "movie" else "tvshows"} for s in sections]
        for s in sections:
            box = self.api(f"/library/sections/{s['key']}/collections", start=0, size=1)
            if _int(box.get("totalSize"), _int(box.get("size"))):
                views.append({"id": "collections", "kind": "boxsets",
                              "name": self.tr("Коллекции", "Collections", "Sammlungen")})
                break
        return views

    def cmd_views(self, a) -> dict:
        return {"ok": True, "views": self._views(), "account": self.account_public()}

    def cmd_pulse(self, a) -> dict:
        """Отпечатки медиатек: число элементов и хэш дат изменения и просмотра."""
        views = self._views()
        fp = {}
        for v in views:
            if v["id"] == "collections":
                items = self.collections()
            else:
                # у сериалов следим и за сериями (type=4)
                params = {"type": 4} if v["kind"] == "tvshows" else None
                items = self.listing(f"/library/sections/{v['id']}/all", params)
            stamps = sorted(f"{x.get('ratingKey')}|{x.get('updatedAt')}|{x.get('thumb')}|{x.get('art')}" for x in items)
            fp[v["id"]] = f"{len(items)}:{uuid.uuid5(uuid.NAMESPACE_OID, chr(10).join(stamps)).hex}"
        return {"ok": True, "fp": fp, "views": [v["id"] for v in views]}

    def cmd_items(self, a) -> dict:
        kind, parent = a.get("kind"), a.get("parent")
        if kind in ("movies", "tvshows"):
            found = self.listing(f"/library/sections/{self._key(parent)}/all", {"type": 1 if kind == "movies" else 2})
        elif kind == "boxsets":
            found = self.collections()
        elif kind == "collection":
            found = self.listing(f"/library/collections/{self._key(parent)}/children")
        else:
            raise ProviderError("bad_args")
        items = [item(m) for m in found if m.get("type") in TYPES]
        if kind != "collection":
            items.sort(key=lambda x: (x["name"].casefold().replace("ё", "е"), x["year"] or 0))
        return {"ok": True, "items": items}

    def cmd_detail(self, a) -> dict:
        m = self.meta(a.get("id"))
        out = item(m)
        out["people"] = _people(m, 40)
        out["studios"] = [m["studio"]] if m.get("studio") else []
        out["media"] = media_info(m)
        return {"ok": True, "item": out}

    def cmd_search(self, a) -> dict:
        kind = a.get("kind")
        params = {"query": a["query"], "limit": 100}
        # сперва по всем медиатекам того же рода: фильм могли положить в соседнюю
        want = {"movies": ("movie",), "tvshows": ("show",), "boxsets": ("collection",)}.get(kind, ("movie", "show"))
        out, seen = [], set()
        for hub in self.api("/hubs/search", params).get("Hub") or []:
            if hub.get("type") not in want:
                continue
            for m in (hub.get("Metadata") or []) + (hub.get("Directory") or []):
                key = str(m.get("ratingKey") or "")
                if m.get("type") in want and key and key not in seen:
                    seen.add(key)
                    out.append(item(m))
        return {"ok": True, "items": out}

    def _leaves(self, series: str) -> list[dict]:
        eps = [item(m) for m in self.listing(f"/library/metadata/{series}/allLeaves") if m.get("type") == "episode"]
        # по порядку сезонов и серий; спецвыпуски (сезон 0) — в конце
        return sorted(eps, key=lambda e: (e["season"] == 0, e["season"] or 0, e["episode"] or 0))

    def cmd_seasons(self, a) -> dict:
        series = self._key(a.get("seriesId"))
        seasons = [item(m) for m in self.listing(f"/library/metadata/{series}/children") if m.get("type") == "season"]
        seasons.sort(key=lambda s: (s["season"] == 0, s["season"] or 0))
        return {"ok": True, "seasons": seasons, "nextUp": self._next_up(self._leaves(series))}

    @staticmethod
    def _next_up(eps: list[dict]) -> dict | None:
        """Начатая серия; иначе первая непросмотренная после последней просмотренной, иначе первая непросмотренная."""
        regular = [e for e in eps if e["season"] != 0] or eps
        started = next((e for e in regular if e["positionTicks"]), None)
        if started:
            return started
        last = max((i for i, e in enumerate(regular) if e["played"]), default=-1)
        return next((e for e in regular[last + 1:] if not e["played"]),
                    next((e for e in regular if not e["played"]), None))

    def cmd_nextUp(self, a) -> dict:
        return {"ok": True, "item": self._next_up(self._leaves(self._key(a.get("seriesId"))))}

    def cmd_episodes(self, a) -> dict:
        eps = self._leaves(self._key(a.get("seriesId")))
        season = a.get("seasonId")
        if isinstance(season, str):
            eps = [e for e in eps if e["seasonId"] == season]
        return {"ok": True, "episodes": eps}

    # ---------- картинки ----------
    def image(self, path: str, params: dict):
        base, token = self._session()
        person = PERSON_RE.fullmatch(path)
        if person:          # фото актёров лежат на открытом сервере Plex: без токена
            name, ext = person.groups()
            url = f"https://metadata-static.plex.tv/{name[0].lower()}/people/{name}.{ext}"
            data, ctype = request(url, {"User-Agent": "Slimhub"})
        elif IMAGE_RE.fullmatch(path):
            query = {k: _int(v) for k, v in params.items() if k in ("maxWidth", "maxHeight")}
            width = min(query.get("maxWidth") or 4000, 4000)
            height = min(query.get("maxHeight") or 4000, 4000)
            url = base + "/photo/:/transcode?" + urlencode(
                {"url": path, "width": width, "height": height, "minSize": 0, "upscale": 0})
            data, ctype = request(url, dict(self.headers(), **{"X-Plex-Token": token}))
        else:
            return None
        ctype = ctype.split(";")[0].strip()
        return (data, ctype) if data and ctype.startswith("image/") else None

    # ---------- воспроизведение ----------
    def _subtitles(self, part: dict) -> list[dict]:
        """Внешние субтитры (отдельные файлы). mpv получает заголовок с токеном на все адреса — только свой сервер."""
        base = self.conf.get("base") or ""
        out = []
        for s in part.get("Stream") or []:
            key = str(s.get("key") or "")
            if s.get("streamType") == 3 and key.startswith("/library/streams/"):
                out.append({"url": base + key, "title": s.get("displayTitle") or "",
                            "lang": s.get("languageCode") or "", "index": None})
        return out

    def play(self, player, item_id: str, from_start: bool) -> dict:
        m = self.meta(item_id, {"checkFiles": 1})
        it = item(m)
        media = next((x for x in m.get("Media") or [] if x.get("Part")), None)
        if media is None:
            raise ProviderError("no_source")
        parts = [p for p in media["Part"] if str(p.get("key") or "").startswith("/library/parts/")]
        if not parts:
            raise ProviderError("no_source")
        if len(parts) > 1:
            raise ProviderError("multipart", self.tr(
                "Фильм разбит на несколько файлов — такие пока не воспроизводятся.",
                "This title is split into several files, which is not supported yet.",
                "Dieser Titel besteht aus mehreren Dateien; das wird noch nicht unterstützt."))
        if parts[0].get("exists") in (False, 0):
            raise ProviderError("no_source")
        base, token = self._session()
        duration = _int(m.get("duration")) or None
        if it["type"] == "Episode":
            meta = [f"S{it['season']} E{it['episode']}", it["seriesName"]]
        else:
            meta = [str(it["year"] or ""), ", ".join(it["genres"]), it["age"]]
        start = 0 if from_start else it["positionTicks"] / TICKS
        return player.play_url(
            {"id": it["id"], "name": it["name"], "meta": " · ".join(x for x in meta if x), "badge": it["badge"]},
            base + parts[0]["key"], start_sec=start, headers={"X-Plex-Token": token},
            report=self._reporter(it["id"], duration), duration=duration / 1000 if duration else None,
            subs=self._subtitles(parts[0]))

    def _reporter(self, key: str, duration_ms: int | None):
        session = uuid.uuid4().hex

        def report(what, seconds, paused, extra):
            duration = duration_ms or int((extra.get("duration") or 0) * 1000)
            state = "stopped" if what == "stopped" else "paused" if paused else "playing"
            position = int(seconds * 1000)
            if what == "stopped" and extra.get("ended"):
                position = duration or position
            base, token = self._session()
            headers = dict(self.headers(), **{"X-Plex-Token": token, "X-Plex-Session-Identifier": session})
            query = {"ratingKey": key, "key": f"/library/metadata/{key}", "identifier": LIBRARY,
                     "state": state, "time": position, "duration": duration}
            request(base + "/:/timeline?" + urlencode(query), headers, timeout=8)
            # досмотрено до конца — отметить, даже если сервер не сделал этого по позиции
            if what == "stopped" and extra.get("ended"):
                request(base + "/:/scrobble?" + urlencode({"key": key, "identifier": LIBRARY}), headers, timeout=8)

        return report


PROVIDER = PlexSource
