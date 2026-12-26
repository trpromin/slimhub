"""Вход в аккаунт Google для YouTube: окно WebKit со страницей входа Google, телефон — клавиатура.

Вход по коду устройства YouTube для yt-dlp закрыл в конце 2024 года, поэтому вход — обычный, в браузере: окно
slimhub.voice.ytbrowser открывает страницу входа Google, человек вводит почту и пароль пультом, экранной клавиатурой
или с телефона (QR-код рядом со страницей), подтверждает вход на телефоне, если Google попросит. Когда в хранилище
WebKit появляется сессия YouTube, окно сохраняет её cookies (только youtube.com и google.com) в
~/.config/slimhub/youtube-cookies.txt (права 600) и закрывается; yt-dlp берёт их сам (youtube.run).

Профиль окна входа (~/.local/share/slimhub/youtube-login) остаётся: повторный вход, когда cookies устареют, обычно
не требует пароля. «Выйти» удаляет и cookies, и профиль. Лучше отдельный аккаунт: за автоматические запросы YouTube
может ограничить аккаунт.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

from slimhub import config
from slimhub.cinema.providers import youtube

log = logging.getLogger(__name__)

KEEP = ("youtube.com", "google.com")
AUTH = ("SAPISID", "__Secure-3PAPISID")         # без них YouTube не считает запрос вошедшим
ORIGIN = "https://www.youtube.com"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class CookieError(Exception):
    """code: logged_out — вход в YouTube не выполнен."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def account_file():
    return config.config_dir() / "youtube-account.json"


def profile_dir():
    """Профиль окна входа (WebKit): cookies Google остаются для повторного входа без пароля."""
    return config.data_dir() / "youtube-login"


def result_file():
    """Итог окна входа для лаунчера: {state: ok | cancel | error, name, code}."""
    return config.state_dir() / "youtube-login.json"


# ---------- cookies ----------
def keep_domain(domain: str) -> bool:
    d = domain.lstrip(".").lower()
    return any(d == k or d.endswith("." + k) for k in KEEP)


def netscape(rows: list[tuple]) -> str:
    """Строки (domain, include_subdomains, path, secure, expires, name, value) → файл cookies для yt-dlp.
    Остаются только youtube.com и google.com."""
    rows = [tuple(str(x) for x in r) for r in rows if len(r) == 7 and keep_domain(str(r[0]))]
    rows = [r for r in rows if not any(c in x for x in r for c in "\t\n\r")]
    return "# Netscape HTTP Cookie File\n# Slimhub: вход в YouTube (окно входа)\n" + "".join("\t".join(r) + "\n" for r in rows)


def signed_in(rows: list[tuple]) -> bool:
    """Есть ли среди cookies сессия YouTube."""
    return any(str(r[5]) in AUTH and str(r[0]).lstrip(".").lower().endswith("youtube.com") for r in rows)


def _jar(text: str) -> dict[str, str]:
    """Cookies youtube.com из файла Netscape: имя → значение."""
    jar = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 7 and not line.startswith("#") and parts[0].lstrip(".").lower().endswith("youtube.com"):
            jar[parts[5]] = parts[6]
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
    shutil.rmtree(profile_dir(), ignore_errors=True)
    log.info("YouTube: выход из аккаунта")


def write_result(state: str, name: str = "", code: str = "") -> None:
    p = result_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"state": state, "name": name, "code": code, "ts": time.time()}, ensure_ascii=False), encoding="utf-8")


# ---------- окно входа (отдельный процесс) ----------
class Login:
    def __init__(self):
        self.proc: subprocess.Popen | None = None

    def start(self) -> dict:
        self.stop()
        try:
            result_file().unlink()
        except FileNotFoundError:
            pass
        try:
            self.proc = subprocess.Popen([sys.executable, "-P", "-m", "slimhub.voice.ytbrowser"], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            log.warning("YouTube: окно входа не запустилось: %s", e)
            return {"ok": False, "code": "spawn"}
        log.info("YouTube: окно входа открыто")
        return {"ok": True}

    def poll(self) -> dict:
        p = self.proc
        if p is not None and p.poll() is None:
            return {"ok": True, "state": "wait"}
        self.proc = None
        try:
            r = json.loads(result_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            r = {"state": "cancel" if p is not None else "none"}
        return {"ok": True, "state": r.get("state") or "cancel", "name": r.get("name") or "", "code": r.get("code") or ""}

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()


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
