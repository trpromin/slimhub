"""Вход в аккаунт Google для YouTube: cookies браузера, присланные с телефона или компьютера.

Вход по коду устройства YouTube для yt-dlp закрыл в конце 2024 года, поэтому другого пути нет: человек входит в YouTube
в браузере на компьютере, выгружает cookies (расширение «Get cookies.txt LOCALLY» и подобные, формат Netscape или JSON)
и загружает файл на страницу, которую открывает QR-код на ТВ (slimhub/phonepage.py — данные шифруются на странице).

Сохраняются только cookies youtube.com и google.com, в ~/.config/slimhub/youtube-cookies.txt (права 600); yt-dlp
берёт их сам (youtube.run) и обновляет по ходу. Имя аккаунта — из меню аккаунта YouTube (youtubei account_menu).
Лучше отдельный аккаунт: за автоматические запросы YouTube может ограничить аккаунт.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request

from slimhub import config, i18n, phonepage
from slimhub.cinema.providers import youtube

log = logging.getLogger(__name__)

KEEP = ("youtube.com", "google.com")
AUTH = ("SAPISID", "__Secure-3PAPISID")         # без них YouTube не считает запрос вошедшим
MAX_LINES = 2000
ORIGIN = "https://www.youtube.com"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class CookieError(Exception):
    """code: format — не cookies; no_youtube — нет cookies YouTube; logged_out — вход в YouTube не выполнен."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def account_file():
    return config.config_dir() / "youtube-account.json"


# ---------- разбор ----------
def _keep(domain: str) -> bool:
    d = domain.lstrip(".").lower()
    return any(d == k or d.endswith("." + k) for k in KEEP)


def _from_json(data) -> list[tuple]:
    if isinstance(data, dict):
        data = data.get("cookies") or []
    out = []
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict) or not c.get("name") or not c.get("domain"):
            continue
        dom = str(c["domain"])
        host_only = c.get("hostOnly") is True
        exp = c.get("expirationDate") or c.get("expires") or 0
        try:
            exp = int(float(exp))
        except (TypeError, ValueError):
            exp = 0
        out.append((dom if host_only or dom.startswith(".") else "." + dom, "FALSE" if host_only else "TRUE",
                    str(c.get("path") or "/"), "TRUE" if c.get("secure") else "FALSE", str(max(exp, 0)),
                    str(c["name"]), str(c.get("value") or "")))
    return out


def _from_netscape(text: str) -> list[tuple]:
    out = []
    for line in text.splitlines()[:MAX_LINES]:
        line = line.strip("\r\n")
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        out.append(tuple(parts))
    return out


def parse(text: str) -> str:
    """Текст cookies (Netscape или JSON) → файл Netscape только с YouTube и Google. CookieError — не подходит."""
    text = (text or "").strip().lstrip("﻿")
    rows: list[tuple] = []
    if text[:1] in "[{":
        try:
            rows = _from_json(json.loads(text))
        except ValueError:
            rows = []
    if not rows:
        rows = _from_netscape(text)
    if not rows:
        raise CookieError("format")
    rows = [r for r in rows if _keep(r[0]) and "\n" not in "".join(r)]
    names = {r[5] for r in rows if r[0].lstrip(".").lower().endswith("youtube.com")}
    if not names:
        raise CookieError("no_youtube")
    if not names & set(AUTH):
        raise CookieError("logged_out")
    return "# Netscape HTTP Cookie File\n# Slimhub: YouTube и Google, загружено с телефона\n" + "".join("\t".join(r) + "\n" for r in rows)


def _jar(text: str) -> dict[str, str]:
    """Cookies youtube.com: имя → значение (для запроса меню аккаунта)."""
    jar = {}
    for r in _from_netscape(text):
        if r[0].lstrip(".").lower().endswith("youtube.com"):
            jar[r[5]] = r[6]
    return jar


# ---------- проверка входа ----------
def _find(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            r = _find(v, key)
            if r is not None:
                return r
    return None


def _text(v) -> str:
    if isinstance(v, dict):
        return str(v.get("simpleText") or "".join(str(r.get("text") or "") for r in v.get("runs") or [] if isinstance(r, dict)))
    return ""


def account_name(cookies: str, timeout: float = 15) -> str:
    """Имя аккаунта из меню YouTube. CookieError("logged_out") — cookies не дают входа; OSError — нет связи."""
    jar = _jar(cookies)
    sapisid = jar.get("SAPISID") or jar.get("__Secure-3PAPISID")
    if not sapisid:
        raise CookieError("logged_out")
    ts = str(int(time.time()))
    digest = hashlib.sha1(f"{ts} {sapisid} {ORIGIN}".encode()).hexdigest()
    body = json.dumps({"context": {"client": {"clientName": "WEB", "clientVersion": "2.20251201.01.00", "hl": "en"}}}).encode()
    req = urllib.request.Request(ORIGIN + "/youtubei/v1/account/account_menu?prettyPrint=false", data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": UA, "Origin": ORIGIN, "X-Origin": ORIGIN, "X-Goog-AuthUser": "0",
        "Authorization": f"SAPISIDHASH {ts}_{digest}", "Cookie": "; ".join(f"{k}={v}" for k, v in jar.items())})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise CookieError("logged_out") from None
        raise OSError(f"HTTP {e.code}") from None
    except ValueError:
        raise OSError("bad answer") from None
    head = _find(data, "activeAccountHeaderRenderer")
    if not isinstance(head, dict):
        raise CookieError("logged_out")
    return (_text(head.get("accountName")) or _text(head.get("channelHandle")) or "").strip()[:80]


# ---------- хранение ----------
def save(cookies: str, name: str) -> None:
    path = youtube.cookies_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(cookies)
    os.replace(tmp, path)
    account_file().write_text(json.dumps({"name": name, "ts": int(time.time())}, ensure_ascii=False), encoding="utf-8")


def status() -> dict:
    """{signedIn, name}: вошёл ли YouTube в аккаунт (есть файл cookies) и под каким именем."""
    if not youtube.cookies_path().exists():
        return {"signedIn": False, "name": ""}
    try:
        name = json.loads(account_file().read_text(encoding="utf-8")).get("name") or ""
    except (OSError, ValueError):
        name = ""
    return {"signedIn": True, "name": str(name)}


def logout() -> None:
    for p in (youtube.cookies_path(), account_file()):
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    log.info("YouTube: выход из аккаунта")


# ---------- страница для телефона ----------
class Login:
    def __init__(self):
        self.page: phonepage.PhonePage | None = None
        self.name: str | None = None
        self.lock = threading.Lock()

    def start(self) -> dict:
        t = i18n.t

        def submit(values: dict):
            try:
                cookies = parse(values.get("cookies") or "")
                try:
                    name = account_name(cookies)
                except OSError as e:          # YouTube не ответил: cookies сохраняем, имя узнаем позже
                    log.info("YouTube: меню аккаунта недоступно (%s)", e)
                    name = ""
            except CookieError as e:
                raise phonepage.PageError(t("phone.yt.err." + e.code))
            save(cookies, name)
            self.name = name
            log.info("YouTube: вход в аккаунт выполнен")

        fields = [{"name": "cookies", "label": t("phone.f.cookies"), "hint": t("phone.h.cookies"), "multiline": True,
                   "file": True, "secret": True}]
        steps = [t("phone.yt.step1"), (t("phone.yt.step2"), "https://chromewebstore.google.com/detail/cclelndahbckbenkjhflpdbgdldlbecc"),
                 t("phone.yt.step3")]
        with self.lock:
            self.stop()
            self.name = None
            page = phonepage.PhonePage(t("phone.yt.title"), t("phone.yt.sub"), fields, submit, submit=t("phone.send"),
                                       done=t("phone.yt.done"), note=t("phone.yt.note"), steps=steps, ttl=60 * 60)
            try:
                url = page.start()
            except OSError:
                return {"ok": False, "code": "phone_port"}
            self.page = page
            return {"ok": True, "url": url, "address": page.address}

    def poll(self) -> dict:
        p = self.page
        if p and p.done:
            self.stop()
            return {"ok": True, "state": "ok", "name": self.name or ""}
        if not p or not p.alive():
            self.stop()
            return {"ok": True, "state": "expired"}
        return {"ok": True, "state": "wait"}

    def stop(self) -> None:
        p, self.page = self.page, None
        if p:
            p.stop()


LOGIN = Login()


def call(action: str) -> dict:
    if action == "account":
        return dict(status(), ok=True)
    if action == "loginStart":
        return LOGIN.start()
    if action == "loginPoll":
        return LOGIN.poll()
    if action == "loginStop":
        LOGIN.stop()
        return {"ok": True}
    if action == "logout":
        LOGIN.stop()
        logout()
        return {"ok": True}
    return {"ok": False, "code": "bad_args"}
