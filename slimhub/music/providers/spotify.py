"""Spotify: каталог — официальный Web API, звук — официальный плеер Soloist (slimhub/music/soloist.py).

Нужны Spotify Premium и свои ключи каждого пользователя (так требует Spotify): Client ID приложения из
developer.spotify.com/dashboard и ключ Soloist. Вход — три шага с телефона:
  keys    страница Slimhub (phonepage.py): Client ID и ключ Soloist;
  access  страница Spotify: разрешить доступ (Authorization Code с PKCE). Адрес возврата — 127.0.0.1, как разрешает Spotify:
          на телефоне он не открывается, поэтому человек копирует его из адресной строки и вставляет на странице Slimhub;
  pair    в приложении Spotify выбрать устройство «Slimhub» — так в Soloist появляется вход.
Пароль Slimhub не видит. В music.json — Client ID, токены и uid; ключ и вход Soloist лежат в его папке
~/.local/share/slimhub/soloist/<uid>. Разрешение действует 180 дней, дальше повторяется только шаг access.

Правила Spotify (developer.spotify.com/policy), которые здесь учтены: нет управления голосом (caps voice), у песен и
обложек подписано «Spotify», песни не накладываются одна на другую и не смешиваются с другими сервисами.
С февраля 2026 Web API отдаёт песни только своих плейлистов, поиск — по 10 записей, популярных песен исполнителя нет.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import logging
import re
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from slimhub import config, phonepage

from .. import soloist
from . import MusicProvider, ProviderError, Stream

log = logging.getLogger(__name__)

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
DASH = "https://developer.spotify.com/dashboard"
REDIRECT = "http://127.0.0.1:8425/callback"
SCOPES = ("user-library-read user-library-modify playlist-read-private playlist-read-collaborative "
          "user-follow-read user-top-read user-read-recently-played")
IMG_HOSTS = (".scdn.co", ".spotifycdn.com")
LIST_MAX = 1000
PAGE = 50
SEARCH_PAGE = 10           # больше Spotify не отдаёт
CONTAINS_MAX = 40          # ссылок в одном запросе «в избранном ли»
MARK_MAX = 400             # отметок на один список
CARDS = 24
LOGIN_TTL = 60 * 60        # завести приложение — дело не пяти минут
WAIT_MAX = 5               # с: дольше Spotify просит подождать — говорим об этом, а не ждём

L = {
    "likes": {"ru": "Любимые треки", "en": "Liked Songs", "de": "Lieblingssongs"},
    "likes_sub": {"ru": "избранное Spotify", "en": "Spotify favourites", "de": "Spotify-Favoriten"},
    "recent": {"ru": "Недавно играло", "en": "Recently played", "de": "Zuletzt gehört"},
    "top": {"ru": "Ваши исполнители", "en": "Your artists", "de": "Ihre Künstler"},
    "playlists": {"ru": "Плейлисты", "en": "Playlists", "de": "Playlists"},
    "albums": {"ru": "Альбомы", "en": "Albums", "de": "Alben"},
    "artists": {"ru": "Исполнители", "en": "Artists", "de": "Künstler"},
    "album": {"ru": "альбом", "en": "album", "de": "Album"},
    "playlist": {"ru": "плейлист", "en": "playlist", "de": "Playlist"},
    "artist": {"ru": "исполнитель", "en": "artist", "de": "Künstler"},
    # вход: экран телевизора
    "prep.head": {"ru": "Готовлю Spotify", "en": "Preparing Spotify", "de": "Spotify wird vorbereitet"},
    "prep.status": {"ru": "Скачиваю плеер Spotify Soloist", "en": "Downloading the Spotify Soloist player",
                    "de": "Der Player Spotify Soloist wird geladen"},
    "keys.head": {"ru": "Шаг 1 из 3: ключи", "en": "Step 1 of 3: keys", "de": "Schritt 1 von 3: Schlüssel"},
    "keys.1": {"ru": "Наведите камеру телефона на QR-код.", "en": "Point your phone camera at the QR code.",
               "de": "Richten Sie die Handykamera auf den QR-Code."},
    "keys.2": {"ru": "Создайте ключи на сайте Spotify: страница подскажет как.", "en": "Create the keys on the Spotify site: the page explains how.",
               "de": "Erstellen Sie die Schlüssel auf der Spotify-Website: Die Seite erklärt, wie."},
    "keys.3": {"ru": "Вставьте их на странице и отправьте.", "en": "Paste them into the page and send.",
               "de": "Fügen Sie sie auf der Seite ein und senden Sie sie ab."},
    "keys.note": {"ru": "Нужен Spotify Premium. Ключи у каждого пользователя свои и остаются на этом сервере.",
                  "en": "Spotify Premium is required. Every user has their own keys; they stay on this server.",
                  "de": "Spotify Premium ist erforderlich. Jeder Benutzer hat eigene Schlüssel; sie bleiben auf diesem Server."},
    "access.head": {"ru": "Шаг 2 из 3: доступ", "en": "Step 2 of 3: access", "de": "Schritt 2 von 3: Zugriff"},
    "access.1": {"ru": "Продолжите на телефоне или наведите камеру на QR-код.", "en": "Continue on your phone or scan the QR code.",
                 "de": "Fahren Sie am Handy fort oder scannen Sie den QR-Code."},
    "access.2": {"ru": "Разрешите доступ на странице Spotify.", "en": "Allow access on the Spotify page.",
                 "de": "Erlauben Sie den Zugriff auf der Spotify-Seite."},
    "access.3": {"ru": "Скопируйте адрес страницы, которая не открылась, и вставьте его на странице Slimhub.",
                 "en": "Copy the address of the page that failed to open and paste it into the Slimhub page.",
                 "de": "Kopieren Sie die Adresse der Seite, die sich nicht öffnet, und fügen Sie sie auf der Slimhub-Seite ein."},
    "access.note": {"ru": "Пароль вводится только у Spotify. Разрешение действует 180 дней.",
                    "en": "The password is entered only at Spotify. The permission lasts 180 days.",
                    "de": "Das Passwort wird nur bei Spotify eingegeben. Die Erlaubnis gilt 180 Tage."},
    "pair.head": {"ru": "Шаг 3 из 3: устройство", "en": "Step 3 of 3: device", "de": "Schritt 3 von 3: Gerät"},
    "pair.1": {"ru": "Откройте приложение Spotify на телефоне в той же сети.", "en": "Open the Spotify app on a phone in the same network.",
               "de": "Öffnen Sie die Spotify-App auf einem Handy im selben Netzwerk."},
    "pair.2": {"ru": "Включите любую песню и откройте список устройств.", "en": "Play any song and open the device list.",
               "de": "Spielen Sie einen Titel ab und öffnen Sie die Geräteliste."},
    "pair.3": {"ru": "Выберите «Slimhub».", "en": "Choose “Slimhub”.", "de": "Wählen Sie „Slimhub“."},
    "pair.note": {"ru": "Устройства нет в списке: телефон должен быть в домашней сети, без VPN.",
                  "en": "Device not listed? The phone must be in the home network, without a VPN.",
                  "de": "Gerät fehlt in der Liste? Das Handy muss im Heimnetz sein, ohne VPN."},
    "pair.status": {"ru": "Жду выбора в приложении Spotify", "en": "Waiting for the choice in the Spotify app",
                    "de": "Warte auf die Auswahl in der Spotify-App"},
    "wait": {"ru": "Жду данных с телефона", "en": "Waiting for the phone", "de": "Warte auf das Handy"},
    # вход: страница телефона
    "p.keys.title": {"ru": "Spotify: ключи", "en": "Spotify: keys", "de": "Spotify: Schlüssel"},
    "p.keys.sub": {"ru": "Делается один раз, нужен Spotify Premium.", "en": "Done once, Spotify Premium is required.",
                   "de": "Nur einmal nötig, Spotify Premium erforderlich."},
    "p.keys.1": {"ru": "Войдите и создайте приложение (Create app), название любое:", "en": "Sign in and create an app (Create app), any name:",
                 "de": "Melden Sie sich an und erstellen Sie eine App (Create app), Name beliebig:"},
    "p.keys.2": {"ru": "В поле Redirect URIs добавьте: " + REDIRECT, "en": "In Redirect URIs add: " + REDIRECT,
                 "de": "Tragen Sie unter Redirect URIs ein: " + REDIRECT},
    "p.keys.3": {"ru": "Отметьте Web API, сохраните и скопируйте Client ID.", "en": "Tick Web API, save and copy the Client ID.",
                 "de": "Wählen Sie Web API, speichern Sie und kopieren Sie die Client ID."},
    "p.keys.4": {"ru": "Создайте ключ Soloist и скопируйте его:", "en": "Create a Soloist key and copy it:",
                 "de": "Erstellen Sie einen Soloist-Schlüssel und kopieren Sie ihn:"},
    "p.key": {"ru": "Ключ Soloist", "en": "Soloist API key", "de": "Soloist-Schlüssel"},
    "p.send": {"ru": "Отправить", "en": "Send", "de": "Senden"},
    "p.next": {"ru": "Дальше: доступ", "en": "Next: access", "de": "Weiter: Zugriff"},
    "p.keys.done": {"ru": "Ключи приняты.", "en": "Keys accepted.", "de": "Schlüssel übernommen."},
    "p.keys.hint": {"ru": "Осталось разрешить доступ к вашей медиатеке.", "en": "Now allow access to your library.",
                    "de": "Erlauben Sie nun den Zugriff auf Ihre Bibliothek."},
    "p.access.title": {"ru": "Spotify: доступ", "en": "Spotify: access", "de": "Spotify: Zugriff"},
    "p.access.sub": {"ru": "Оставьте эту страницу открытой.", "en": "Keep this page open.", "de": "Lassen Sie diese Seite geöffnet."},
    "p.access.1": {"ru": "Разрешите доступ:", "en": "Allow access:", "de": "Erlauben Sie den Zugriff:"},
    "p.access.link": {"ru": "страница Spotify", "en": "Spotify page", "de": "Spotify-Seite"},
    "p.access.2": {"ru": "Откроется адрес 127.0.0.1, и браузер сообщит об ошибке. Так и должно быть: скопируйте весь адрес.",
                   "en": "The address 127.0.0.1 opens and the browser reports an error. That is expected: copy the whole address.",
                   "de": "Es öffnet sich die Adresse 127.0.0.1 und der Browser meldet einen Fehler. Das ist richtig so: Kopieren Sie die ganze Adresse."},
    "p.access.3": {"ru": "Вернитесь сюда и вставьте его.", "en": "Come back here and paste it.", "de": "Kehren Sie hierher zurück und fügen Sie sie ein."},
    "p.addr": {"ru": "Скопированный адрес", "en": "Copied address", "de": "Kopierte Adresse"},
    "p.access.done": {"ru": "Готово. Последний шаг — на экране телевизора.", "en": "Done. The last step is on the TV screen.",
                      "de": "Fertig. Der letzte Schritt steht auf dem Fernseher."},
    "p.note": {"ru": "Данные остаются на вашем сервере Slimhub.", "en": "The data stays on your Slimhub server.",
               "de": "Die Daten bleiben auf Ihrem Slimhub-Server."},
    "e.client": {"ru": "Client ID — это 32 символа: цифры и буквы от a до f.", "en": "A Client ID has 32 characters: digits and letters a to f.",
                 "de": "Eine Client ID hat 32 Zeichen: Ziffern und Buchstaben von a bis f."},
    "e.key": {"ru": "Soloist не принял ключ. Скопируйте его ещё раз.", "en": "Soloist rejected the key. Copy it again.",
              "de": "Soloist hat den Schlüssel abgelehnt. Kopieren Sie ihn erneut."},
    "e.addr": {"ru": "Это не тот адрес. Он начинается с http://127.0.0.1:8425/callback?code=", "en": "Wrong address. It starts with http://127.0.0.1:8425/callback?code=",
               "de": "Falsche Adresse. Sie beginnt mit http://127.0.0.1:8425/callback?code="},
    "e.old": {"ru": "Адрес от прошлой попытки. Откройте страницу Spotify ещё раз.", "en": "This address is from an earlier attempt. Open the Spotify page again.",
              "de": "Die Adresse stammt von einem früheren Versuch. Öffnen Sie die Spotify-Seite erneut."},
    "e.denied": {"ru": "Доступ не разрешён. Откройте страницу Spotify ещё раз и нажмите «Согласен».", "en": "Access was not allowed. Open the Spotify page again and agree.",
                 "de": "Der Zugriff wurde nicht erlaubt. Öffnen Sie die Spotify-Seite erneut und stimmen Sie zu."},
    "e.user": {"ru": "Spotify не пускает этого пользователя: добавьте его в приложении (User Management) и проверьте Premium у владельца.",
               "en": "Spotify does not admit this user: add them in the app (User Management) and check the owner's Premium.",
               "de": "Spotify lässt diesen Benutzer nicht zu: Fügen Sie ihn in der App hinzu (User Management) und prüfen Sie Premium beim Besitzer."},
    "e.other": {"ru": "Это другой пользователь Spotify. Для него добавьте в «Музыке» новый профиль.", "en": "This is a different Spotify user. Add a new profile for them in Music.",
                "de": "Das ist ein anderer Spotify-Benutzer. Legen Sie für ihn in „Musik“ ein neues Profil an."},
    "e.net": {"ru": "Spotify не отвечает. Попробуйте ещё раз.", "en": "Spotify does not respond. Try again.",
              "de": "Spotify antwortet nicht. Versuchen Sie es erneut."},
    "e.code": {"ru": "Spotify не принял адрес: откройте страницу ещё раз. Проверьте и Redirect URI в приложении.",
               "en": "Spotify rejected the address: open the page again. Also check the Redirect URI in the app.",
               "de": "Spotify hat die Adresse abgelehnt: Öffnen Sie die Seite erneut. Prüfen Sie auch die Redirect URI in der App."},
}


class Http:
    """Запросы с постоянным соединением: своё у каждого потока и сервера (новое — это секунды на медленном DNS)."""

    def __init__(self):
        self.local = threading.local()

    def request(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None, timeout: float = 20):
        """(код, заголовки, данные). Обрыв старого соединения — одна попытка на новом."""
        u = urlsplit(url)
        pool = self.local.__dict__.setdefault("pool", {})
        key = (u.scheme, u.netloc)
        path = u.path + ("?" + u.query if u.query else "")
        head = {"User-Agent": "Slimhub", "Content-Length": str(len(body or b"")), **(headers or {})}
        if method == "GET":
            head.pop("Content-Length")
        while True:
            conn, fresh = pool.pop(key, None), False
            if conn is None:
                conn, fresh = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=timeout), True
            try:
                conn.request(method, path, body, head)
                r = conn.getresponse()
                data = r.read(16 * 2 ** 20)
            except (OSError, http.client.HTTPException) as e:
                conn.close()
                if fresh or isinstance(e, socket.timeout):
                    raise ProviderError("network", type(e).__name__) from e
                continue
            if r.will_close or not r.isclosed():
                conn.close()
            else:
                pool[key] = conn
            return r.status, r.headers, data


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _cover(images) -> str:
    """Две ссылки через пробел: для карточек (от 200 точек) и для большой обложки."""
    im = [x for x in images or [] if isinstance(x, dict) and x.get("url")]
    if not im:
        return ""
    im.sort(key=lambda x: x.get("width") or 640)
    small = next((x for x in im if (x.get("width") or 640) >= 200), im[-1])["url"]
    big = next((x for x in im if (x.get("width") or 640) >= 400), im[-1])["url"]
    return small if small == big else small + " " + big


def _names(items) -> str:
    return ", ".join(a["name"] for a in items or [] if isinstance(a, dict) and a.get("name"))


class Spotify(MusicProvider):
    TYPE = "spotify"
    TITLE = "Spotify"
    ABOUT = {"ru": "Нужны Premium и свои ключи", "en": "Premium and own keys required", "de": "Premium und eigene Schlüssel nötig"}
    LOGIN = "steps"
    CAPS = {"home": True, "library": True, "search": True, "like": True, "credit": True, "voice": False}
    ACCOUNTS, API = ACCOUNTS, API          # тесты подставляют поддельный сервер
    PAIR_NAME = soloist.DEVICE

    def __init__(self, conf, ctx=None):
        super().__init__(conf, ctx)
        self.http = Http()
        self._lock = threading.RLock()
        self._marks: dict[str, bool] = {}
        self._step = ""
        self._page: phonepage.PhonePage | None = None
        self._pages: list[phonepage.PhonePage] = []      # все открытые: прежняя ещё отвечает телефону
        self._url = ""
        self._api_key = ""
        self._new: dict = {}               # данные входа до его конца: прерванный вход ничего не меняет
        self._pair: soloist.Soloist | None = None
        self.installer = self.make_installer()

    @staticmethod
    def make_installer() -> soloist.Installer:
        return soloist.Installer(config.data_dir() / "soloist")

    def _t(self, key: str) -> str:
        return L[key].get(self.ctx.lang) or L[key]["en"]

    def _dir(self, uid: str | None = None):
        """Папка Soloist этого человека: одна и та же при повторном входе."""
        uid = uid or self.conf.get("uid") or ""
        return self.installer.folder / hashlib.sha256(uid.encode()).hexdigest()[:16]

    # ---------- токены ----------
    def _token_request(self, form: dict) -> dict:
        st, _, data = self.http.request("POST", self.ACCOUNTS + "/api/token", urlencode(form).encode(),
                                        {"Content-Type": "application/x-www-form-urlencoded"})
        try:
            d = json.loads(data)
        except ValueError:
            d = {}
        if st == 200 and isinstance(d, dict) and d.get("access_token"):
            return d
        err = str(d.get("error") or "") if isinstance(d, dict) else ""
        if err == "invalid_grant":
            raise ProviderError("auth", err)
        raise ProviderError("limit" if st == 429 else "server", f"token {st} {err}")

    @staticmethod
    def _tokens(d: dict, old: str = "") -> dict:
        return {"token": d["access_token"], "refresh": d.get("refresh_token") or old, "exp": time.time() + float(d.get("expires_in") or 3600) - 60}

    def _token(self, force: str = "") -> str:
        """Действующий ключ. force — отвергнутый ключ: взять новый, если его ещё не взял другой поток."""
        with self._lock:
            c = self.conf
            if not c.get("refresh"):
                raise ProviderError("auth", "not logged in")
            if c.get("token") and c["token"] != force and time.time() < float(c.get("exp") or 0):
                return c["token"]
            try:
                d = self._token_request({"grant_type": "refresh_token", "refresh_token": c["refresh"], "client_id": c["client_id"]})
            except ProviderError as e:
                saved = self.ctx.reload(c.get("id") or "") if e.code == "auth" else None
                if not saved or not saved.get("refresh") or saved["refresh"] == c["refresh"]:
                    raise
                c.update({k: saved[k] for k in ("token", "refresh", "exp") if k in saved})      # обновил slimhub-music --check
                return self._token(force)
            c.update(self._tokens(d, c["refresh"]))
            self.save()
            return c["token"]

    def _api(self, method: str, path: str, token: str | None = None, **params):
        """Запрос к Web API от имени пользователя; path — от /v1 или готовый адрес следующей страницы."""
        if not path.startswith("/"):
            if not path.startswith(self.API + "/"):
                raise ProviderError("bad_url")
            url = path
        else:
            url = self.API + path + ("?" + urlencode(params) if params else "")
        tok, again, waited = token or self._token(), False, False
        while True:
            st, head, data = self.http.request(method, url, None, {"Authorization": "Bearer " + tok})
            if st == 401 and token is None and not again:
                tok, again = self._token(force=tok), True
                continue
            if st == 429:
                wait = head.get("Retry-After") or ""
                if not waited and wait.isdigit() and int(wait) <= WAIT_MAX and b"QUOTA_EXCEEDED" not in data:
                    time.sleep(int(wait) + 0.1)
                    waited = True
                    continue
                raise ProviderError("limit", "429")
            break
        if 200 <= st < 300:
            try:
                return json.loads(data) if data.strip() else None
            except ValueError as e:
                raise ProviderError("server", "bad json") from e
        code = {401: "auth", 403: "forbidden", 404: "not_found"}.get(st, "server")
        raise ProviderError(code, f"{method} {urlsplit(url).path} {st}")

    def _all(self, path: str, limit: int = LIST_MAX, **params) -> list[dict]:
        """Все страницы списка, но не больше limit записей."""
        r, out = self._api("GET", path, limit=PAGE, **params), []
        while isinstance(r, dict):
            out += [x for x in r.get("items") or [] if isinstance(x, dict)]
            if not r.get("next") or len(out) >= limit:
                break
            r = self._api("GET", r["next"])
        return out[:limit]

    # ---------- вход ----------
    def logged_in(self) -> bool:
        return bool(self.conf.get("refresh") and self.conf.get("uid")) and self._dir().is_dir()

    def login_start(self) -> dict:
        self.login_cancel()
        self._new, self._api_key, self._step = {"client_id": self.conf.get("client_id") or ""}, "", "prep"
        return {"expires": LOGIN_TTL, "interval": 1}

    def login_info(self) -> dict | None:
        s = self._step
        if not s:
            return None
        out = {"step": s, "head": self._t(s + ".head"), "steps": [], "note": "", "url": "", "address": "",
               "status": self._t({"prep": "prep.status", "pair": "pair.status"}.get(s, "wait"))}
        if s != "prep":
            out["steps"], out["note"] = [self._t(f"{s}.{i}") for i in (1, 2, 3)], self._t(s + ".note")
        if self._page is not None:
            out["url"], out["address"] = self._url, self._page.address
        return out

    def login_poll(self) -> str | None:
        s = self._step
        if s == "prep":
            self.installer.ensure()
            # входили раньше и ключи на месте — остаётся доступ
            if self._new["client_id"] and self.conf.get("uid") and self._dir().is_dir():
                self._open_access()
            else:
                self._open_keys()
        elif s in ("keys", "access"):
            if self._page is None or not self._page.alive():
                raise ProviderError("expired", s)
        elif s == "pair":
            return self._poll_pair()
        else:
            raise ProviderError("bad_args", "login is not started")
        return None

    def _show(self, page: phonepage.PhonePage, step: str):
        try:
            url = page.start()
        except OSError as e:
            raise ProviderError("phone_port", str(e)) from e
        self._pages.append(page)
        self._page, self._url, self._step = page, url, step

    def _open_keys(self):
        t = self._t
        fields = [{"name": "client", "label": "Client ID", "value": self._new["client_id"]},
                  {"name": "key", "label": t("p.key"), "secret": True}]
        steps = [(t("p.keys.1"), DASH), t("p.keys.2"), t("p.keys.3"), (t("p.keys.4"), DASH + "/soloist")]
        self._show(phonepage.PhonePage(t("p.keys.title"), t("p.keys.sub"), fields, self._got_keys, submit=t("p.send"),
                                       done=t("p.keys.done"), note=t("p.note"), steps=steps, lang=self.ctx.lang, ttl=LOGIN_TTL), "keys")

    def _got_keys(self, v: dict) -> dict:
        cid, key = v["client"].strip().lower(), v["key"].strip()
        if not re.fullmatch(r"[0-9a-f]{32}", cid):
            raise phonepage.PageError(self._t("e.client"))
        if not re.fullmatch(r"[\x21-\x7e]{8,4096}", key):
            raise phonepage.PageError(self._t("e.key"))
        self._new["client_id"], self._api_key = cid, key
        try:
            self._open_access()
        except ProviderError as e:
            raise phonepage.PageError(self._t("e.net")) from e
        return {"title": self._t("p.next"), "hint": self._t("p.keys.hint"), "open": self._t("p.next"), "done": self._t("p.keys.done"),
                "code": "", "url": self._url}

    def _open_access(self):
        t = self._t
        verifier, state = b64(secrets.token_bytes(48)), b64(secrets.token_bytes(12))
        url = self.ACCOUNTS + "/authorize?" + urlencode({
            "client_id": self._new["client_id"], "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES, "state": state,
            "code_challenge_method": "S256", "code_challenge": b64(hashlib.sha256(verifier.encode()).digest())})
        steps = [(t("p.access.1"), url, t("p.access.link")), t("p.access.2"), t("p.access.3")]
        self._show(phonepage.PhonePage(t("p.access.title"), t("p.access.sub"), [{"name": "addr", "label": t("p.addr"), "multiline": True}],
                                       lambda v: self._got_access(v["addr"], verifier, state), submit=t("p.send"), done=t("p.access.done"),
                                       note=t("p.note"), steps=steps, lang=self.ctx.lang, ttl=LOGIN_TTL), "access")

    def _got_access(self, addr: str, verifier: str, state: str):
        fail = lambda k: phonepage.PageError(self._t(k))  # noqa: E731
        q = parse_qs(urlsplit("".join(addr.split())).query)
        if q.get("error"):
            raise fail("e.denied")
        if not q.get("code") or not q.get("state"):
            raise fail("e.addr")
        if not secrets.compare_digest(q["state"][0].encode(), state.encode()):
            raise fail("e.old")
        try:
            d = self._token_request({"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": REDIRECT,
                                     "client_id": self._new["client_id"], "code_verifier": verifier})
            me = self._api("GET", "/me", token=d["access_token"])
            if not isinstance(me, dict) or not me.get("id"):
                raise ProviderError("server", "no id")
            uid = str(me["id"])
            if self._api_key:
                self._save_key(uid)
            elif not self._dir(uid).is_dir():      # вошёл другой человек: ключа Soloist у него ещё нет
                raise fail("e.other")
        except ProviderError as e:
            log.warning("вход: %s %s", e.code, e)
            raise fail({"network": "e.net", "limit": "e.net", "forbidden": "e.user", "bad_key": "e.key"}.get(e.code, "e.code")) from e
        self._new.update(self._tokens(d), uid=uid, user=str(me.get("display_name") or uid))
        self._page = None
        self._step = "pair"

    def _save_key(self, uid: str):
        d = self._dir(uid)
        soloist.kill_leftover(d)
        try:
            soloist.save_key(self.installer.ensure(), d, self._api_key)
        except ProviderError as e:
            if e.code != "expired_build":
                raise
            self.installer.update()
            soloist.save_key(self.installer.path, d, self._api_key)

    def _poll_pair(self) -> str | None:
        if self._pair is None:
            self._pair = soloist.Soloist(lambda k, d: None, self._dir(self._new["uid"]), self.installer)
            self._pair.start()
            return None
        if self._pair.failure:
            raise ProviderError(self._pair.failure)
        if not self._pair.logged_in:
            return None
        new, name = self._new, self._new.pop("user")
        with self._lock:
            self.conf.update(new)
            self._marks = {}
        self.login_cancel()
        return name

    def login_cancel(self):
        pages, self._pages, self._page = self._pages, [], None
        for p in pages:
            p.stop()
        pair, self._pair, self._step = self._pair, None, ""
        if pair is not None:
            pair.close()

    def logout(self):
        """Сеанс кончился: Client ID и папка Soloist остаются — повторится только шаг access."""
        with self._lock:
            self._marks = {}
            for k in ("token", "refresh", "exp"):
                self.conf.pop(k, None)

    def forget(self):
        self.login_cancel()
        self.logout()
        if self.conf.get("uid"):
            soloist.forget(self._dir())

    def close(self):
        self.login_cancel()

    # ---------- приведение к общему виду ----------
    def _track(self, t, album: dict | None = None) -> dict | None:
        if not isinstance(t, dict) or t.get("type", "track") != "track" or not t.get("id") or t.get("is_local") or t.get("is_playable") is False:
            return None
        al = album or t.get("album") or {}
        return {"id": t["id"], "title": t.get("name") or "", "artist": _names(t.get("artists")), "album": al.get("name") or "",
                "albumId": al.get("id") or "", "dur": round((t.get("duration_ms") or 0) / 1000), "cover": _cover(al.get("images"))}

    def _tracks(self, items, album: dict | None = None) -> list[dict]:
        return [x for x in (self._track(t, album) for t in items or []) if x]

    def _album(self, a) -> dict | None:
        if not isinstance(a, dict) or not a.get("id"):
            return None
        sub = " · ".join(x for x in (_names(a.get("artists")), str(a.get("release_date") or "")[:4]) if x)
        return {"kind": "album", "id": a["id"], "title": a.get("name") or "", "sub": sub or self._t("album"), "cover": _cover(a.get("images"))}

    def _artist(self, a) -> dict | None:
        if not isinstance(a, dict) or not a.get("id"):
            return None
        return {"kind": "artist", "id": a["id"], "title": a.get("name") or "", "sub": self._t("artist"), "cover": _cover(a.get("images"))}

    def _playlist(self, p) -> dict | None:
        """Песни чужих плейлистов Web API не отдаёт, поэтому показываются свои и общие."""
        if not isinstance(p, dict) or not p.get("id"):
            return None
        if (p.get("owner") or {}).get("id") != self.conf.get("uid") and not p.get("collaborative"):
            return None
        return {"kind": "playlist", "id": p["id"], "title": p.get("name") or "", "sub": self._t("playlist"), "cover": _cover(p.get("images"))}

    def _likes_card(self) -> dict:
        return {"kind": "likes", "id": "likes", "title": self._t("likes"), "sub": self._t("likes_sub"), "cover": ""}

    @staticmethod
    def _section(title: str, items, limit: int | None = CARDS) -> dict:
        seen, out = set(), []
        for x in items:
            if x and (x["kind"], x["id"]) not in seen:
                seen.add((x["kind"], x["id"]))
                out.append(x)
        return {"title": title, "items": out[:limit]}

    # ---------- каталог ----------
    def home(self) -> list[dict]:
        """Любимые треки есть всегда; остальное — что ответило. Не ответило ничего — ошибка."""
        out, err = [self._section("", [self._likes_card()])], None
        for part in (self._my_playlists, self._recent, self._top):
            try:
                out.append(part())
            except ProviderError as e:
                if e.code in ("auth", "network", "limit"):
                    raise
                log.warning("Главный экран, %s: %s", part.__name__, e)
                err = e
        if len(out) == 1 and err is not None:
            raise err
        return [s for s in out if s["items"]]

    def _my_playlists(self) -> dict:
        return self._section(self._t("playlists"), [self._playlist(p) for p in self._all("/me/playlists", 200)])

    def _recent(self) -> dict:
        r = self._api("GET", "/me/player/recently-played", limit=PAGE) or {}
        return self._section(self._t("recent"), [self._album((x.get("track") or {}).get("album")) for x in r.get("items") or []])

    def _top(self) -> dict:
        r = self._api("GET", "/me/top/artists", limit=CARDS) or {}
        return self._section(self._t("top"), [self._artist(a) for a in r.get("items") or []])

    def library(self) -> list[dict]:
        playlists = [self._likes_card()] + [self._playlist(p) for p in self._all("/me/playlists")]
        albums = [self._album(x.get("album")) for x in self._all("/me/albums")]
        artists, r = [], self._api("GET", "/me/following", type="artist", limit=PAGE)
        while isinstance(r, dict) and isinstance(r.get("artists"), dict):
            artists += [self._artist(a) for a in r["artists"].get("items") or []]
            if not r["artists"].get("next") or len(artists) >= LIST_MAX:
                break
            r = self._api("GET", r["artists"]["next"])
        secs = [self._section(self._t("playlists"), playlists, None), self._section(self._t("albums"), albums, None),
                self._section(self._t("artists"), artists, None)]
        return [s for s in secs if s["items"]]

    def search(self, query: str) -> dict:
        r = self._api("GET", "/search", q=query, type="track,artist,album", limit=SEARCH_PAGE) or {}
        items = lambda k: (r.get(k) or {}).get("items") or []  # noqa: E731
        tracks = self._tracks(items("tracks"))
        if (r.get("tracks") or {}).get("next"):                # вторая десятка песен
            try:
                more = self._api("GET", "/search", q=query, type="track", limit=SEARCH_PAGE, offset=SEARCH_PAGE) or {}
                tracks += self._tracks((more.get("tracks") or {}).get("items"))
            except ProviderError as e:
                log.debug("поиск, вторая страница: %s", e)
        secs = [self._section(self._t("artists"), [self._artist(a) for a in items("artists")][:6]),
                self._section(self._t("albums"), [self._album(a) for a in items("albums")])]
        return {"sections": [s for s in secs if s["items"]], "tracks": tracks}

    def open(self, kind: str, item_id: str) -> dict:
        iid = quote(item_id, safe="")
        if kind == "likes":
            tracks = self._tracks(x.get("track") for x in self._all("/me/tracks"))
            with self._lock:
                self._marks.update({t["id"]: True for t in tracks})
            return {"title": self._t("likes"), "sub": "Spotify", "cover": "", "tracks": tracks}
        if kind == "album":
            a = self._api("GET", "/albums/" + iid) or {}
            page = a.get("tracks") or {}
            items = list(page.get("items") or [])
            while page.get("next") and len(items) < LIST_MAX:
                page = self._api("GET", page["next"]) or {}
                items += page.get("items") or []
            return {"title": a.get("name") or "", "sub": (self._album(a) or {}).get("sub") or "", "cover": _cover(a.get("images")),
                    "tracks": self._tracks(items, a)}
        if kind == "playlist":
            p = self._api("GET", "/playlists/" + iid) or {}
            items = self._all(f"/playlists/{iid}/items")
            return {"title": p.get("name") or "", "sub": (p.get("owner") or {}).get("display_name") or "", "cover": _cover(p.get("images")),
                    "tracks": self._tracks(x.get("item") or x.get("track") for x in items)}
        if kind == "artist":
            a = self._api("GET", "/artists/" + iid) or {}
            r, albums = self._api("GET", f"/artists/{iid}/albums", include_groups="album,single"), []
            while isinstance(r, dict):
                albums += [self._album(x) for x in r.get("items") or []]
                if not r.get("next") or len(albums) >= 100:
                    break
                r = self._api("GET", r["next"])
            return {"title": a.get("name") or "", "sub": self._t("artist"), "cover": _cover(a.get("images")),
                    "sections": [self._section(a.get("name") or self._t("albums"), albums, 100)]}
        raise ProviderError("not_supported", kind)

    def image(self, cover: str, size: int):
        urls = cover.split(" ")
        url = urls[-1] if size > 200 else urls[0]
        u = urlsplit(url)
        if u.scheme != "https" or u.port or not (u.hostname or "").endswith(IMG_HOSTS):
            raise ProviderError("bad_url", u.hostname or "")
        st, head, data = self.http.request("GET", url)
        ctype = (head.get("Content-Type") or "").split(";")[0]
        return (data, ctype) if st == 200 and ctype.startswith("image/") else None

    # ---------- избранное ----------
    def liked_of(self, ids: list[str]) -> set[str]:
        with self._lock:
            ask = [i for i in dict.fromkeys(ids) if i not in self._marks][:MARK_MAX]
        for n in range(0, len(ask), CONTAINS_MAX):
            part = ask[n:n + CONTAINS_MAX]
            r = self._api("GET", "/me/library/contains", uris=",".join("spotify:track:" + i for i in part))
            if isinstance(r, list) and len(r) == len(part):
                with self._lock:
                    self._marks.update(zip(part, (x is True for x in r)))
        with self._lock:
            return {i for i in ids if self._marks.get(i)}

    def like(self, track_id: str, on: bool):
        self._api("PUT" if on else "DELETE", "/me/library", uris="spotify:track:" + track_id)
        with self._lock:
            self._marks[track_id] = on

    # ---------- воспроизведение ----------
    def player(self, on_event):
        return soloist.Soloist(on_event, self._dir(), self.installer)

    def stream(self, track_id: str) -> Stream:
        if not re.fullmatch(r"[0-9A-Za-z]{1,64}", track_id):
            raise ProviderError("bad_args", "track id")
        return Stream("spotify:track:" + track_id)
