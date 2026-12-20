"""Учётная запись и запросы «Фотографий» без GTK (тестируется отдельно, tests/test_photos.py).

Вход без пароля на ТВ: на экране QR-код со ссылкой на страницу входа, которую ТВ сам отдаёт по локальной сети
(порт 8420). Человек открывает её на телефоне, вводит почту и пароль Immich — пароль уходит прямиком на сервер Immich,
ТВ получает только токен сеанса (~/.config/slimhub/photos.json, права 600). Пароль нигде не сохраняется и в журнал не пишется.
Команды cmd_* вызываются из окна (app.py) в пуле потоков и возвращают {ok: true, …} или {ok: false, code}.
События для интерфейса уходят через on_event(type, data): pair — ход входа, auth — сеанс истёк.
"""
from __future__ import annotations

import html
import json
import logging
import os
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from slimhub import i18n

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


PAIR_PORT = 8420
PAIR_TTL = 15 * 60       # ссылка живёт столько, дальше нужен новый QR
PAIR_TRIES = 8           # неудачных попыток ввода пароля на одну ссылку


def local_ip() -> str:
    """Адрес ТВ в локальной сети (по маршруту наружу; пакеты при этом не отправляются)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class PairServer:
    """Одноразовая страница входа для телефона. Запускается, пока на ТВ открыт экран «Войдите с телефона»."""

    def __init__(self, on_login, port: int | None = None, lang: str | None = None):
        self.on_login = on_login          # (email, password) -> None | кидает ImmichError
        self.port = PAIR_PORT if port is None else port
        self.lang = lang
        self.token = secrets.token_urlsafe(9)
        self.expires = time.monotonic() + PAIR_TTL
        self.tries = 0
        self.done = False
        self.httpd: ThreadingHTTPServer | None = None

    def tr(self, key: str, **kw) -> str:
        return i18n.tr(self.lang or i18n.get_language(), "photos.pair." + key, **kw)

    def alive(self) -> bool:
        return not self.done and time.monotonic() < self.expires and self.tries < PAIR_TRIES

    def start(self) -> int:
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):          # без записи адресов и тел запросов в журнал
                pass

            def _send(self, code: int, body: str):
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(data)

            def _ok_path(self) -> bool:
                u = urlparse(self.path)
                return u.path == "/pair" and parse_qs(u.query).get("t", [""])[0] == owner.token

            def do_GET(self):
                if not self._ok_path():
                    return self._send(404, owner.page(msg=owner.tr("bad_link"), form=False))
                if not owner.alive():
                    return self._send(410, owner.page(msg=owner.tr("expired"), form=False))
                self._send(200, owner.page())

            def do_POST(self):
                if not self._ok_path():
                    return self._send(404, owner.page(msg=owner.tr("bad_link"), form=False))
                if not owner.alive():
                    return self._send(410, owner.page(msg=owner.tr("expired"), form=False))
                try:
                    n = min(int(self.headers.get("Content-Length") or 0), 4096)
                    form = parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
                    email = (form.get("email") or [""])[0].strip()
                    password = (form.get("password") or [""])[0]
                except (ValueError, OSError):
                    return self._send(400, owner.page(msg=owner.tr("bad_form")))
                if not email or not password:
                    return self._send(400, owner.page(msg=owner.tr("bad_form"), email=email))
                try:
                    owner.on_login(email, password)
                except im.ImmichError as e:
                    owner.tries += 1
                    key = "wrong" if e.code == "login" else "no_server"
                    return self._send(200, owner.page(msg=owner.tr(key), email=email, err=True))
                owner.done = True
                self._send(200, owner.page(msg=owner.tr("done"), form=False, ok=True))

        self.httpd = ThreadingHTTPServer(("0.0.0.0", self.port), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="photos-pair").start()
        return self.httpd.server_address[1]

    def stop(self):
        if self.httpd:
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()
            try:
                self.httpd.server_close()
            except OSError:
                pass
            self.httpd = None

    def page(self, msg: str = "", form: bool = True, email: str = "", err: bool = False, ok: bool = False) -> str:
        e = html.escape
        colour = "#FCA5A5" if err else ("#86EFAC" if ok else "#C9D4DF")
        body = f'<p class="m" style="color:{colour}">{e(msg)}</p>' if msg else ""
        if form:
            body += (f'<form method="post"><label>{e(self.tr("email"))}<input name="email" type="email" value="{e(email)}" '
                     f'autocomplete="username" autocapitalize="none" required></label>'
                     f'<label>{e(self.tr("password"))}<input name="password" type="password" autocomplete="current-password" required></label>'
                     f'<button>{e(self.tr("submit"))}</button></form><p class="n">{e(self.tr("note"))}</p>')
        return ('<!doctype html><html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>Slimhub</title><style>body{margin:0;background:#0B0F14;color:#E6EDF3;font:16px system-ui,sans-serif;display:flex;'
                'justify-content:center;padding:32px 20px}main{width:100%%;max-width:380px}h1{font-size:24px;margin:0 0 6px}'
                '.s{color:#8B98A7;margin:0 0 22px}form{display:flex;flex-direction:column;gap:16px}label{display:flex;flex-direction:column;'
                'gap:6px;color:#C9D4DF;font-size:14px}input{font:inherit;padding:13px 14px;border-radius:12px;border:1px solid #2A3644;'
                'background:#06080C;color:#E6EDF3}button{font:inherit;font-weight:600;padding:14px;border:0;border-radius:12px;background:#C91D28;'
                'color:#fff}.m{margin:0 0 16px}.n{color:#8B98A7;font-size:13px;margin-top:18px}</style></head><body><main>'
                '<h1>%s</h1><p class="s">%s</p>%s</main></body></html>') % (
            self.lang or i18n.get_language(), e(self.tr("title")), e(self.tr("sub")), body)


class Library:
    def __init__(self, path: Path, docker: str | None = None, runtipi: dict | None = None):
        self.path = Path(path)
        self.docker, self.runtipi = docker, runtipi
        self.on_event = lambda kind, data: None
        self.account = self.load()
        self.client: im.Client | None = None
        if self.account.get("token") and self.account.get("server"):
            self.client = im.Client(self.account["server"], self.account["token"])
        self.pair: PairServer | None = None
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

        def on_login(email, password):
            c = im.Client(server)
            r = c.login(email, password)
            self.account.update({"server": server, "token": r["token"], "userName": r["userName"] or email})
            self.save()
            self.client = c
            self._cache.clear()
            self.on_event("pair", {"state": "ok", "account": self.account_public()})

        p = PairServer(on_login)
        try:
            port = p.start()
        except OSError:
            return {"ok": False, "code": "port_busy"}
        self.pair = p
        threading.Thread(target=self._watch, args=(p,), daemon=True, name="photos-pair-watch").start()
        return {"ok": True, "url": f"http://{local_ip()}:{port}/pair?t={p.token}", "server": server}

    def _watch(self, p: PairServer):
        while p.alive():
            time.sleep(1)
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

    def _merge(self) -> list[dict]:
        """«Все фото»: свои снимки и снимки видимых альбомов (в том числе расшаренных), без повторов, новые первыми.
        Снимок, который есть только в скрытых альбомах, не показывается, даже если он свой."""
        hidden = self.hidden_ids()
        per_album = self._cache["album"]
        visible = {p["id"] for aid, items in per_album.items() if aid not in hidden for p in items}
        hidden_only = {p["id"] for aid, items in per_album.items() if aid in hidden for p in items} - visible
        merged = {p["id"]: p for p in self._cache["own"] if p["id"] not in hidden_only}
        for aid, items in per_album.items():
            if aid not in hidden:
                for p in items:
                    merged.setdefault(p["id"], p)
        return sorted(merged.values(), key=lambda p: p["t"], reverse=True)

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

    def cmd_album(self, a) -> dict:
        c = self._need()
        aid = a.get("id")
        if not isinstance(aid, str) or not aid:
            return {"ok": False, "code": "bad_args"}
        cache = self._cache.setdefault("album", {})
        if aid not in cache or a.get("refresh"):
            cache[aid] = c.album(aid)
        return {"ok": True, "photos": cache[aid]}
