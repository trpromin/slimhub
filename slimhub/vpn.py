"""AdGuard VPN для лаунчера: клиент службы slimhub-vpn (http://127.0.0.1:7381/api/vpn).

Лаунчер сам adguardvpn-cli не запускает. Состояние и подключение даёт служба slimhub-vpn
(slimhub/vpnd.py, ставится install-vpn.sh), которая работает от отдельного пользователя.

Состояния: not_installed, not_logged_in, connected, disconnected, error.
"""
from __future__ import annotations

import json
import re
import os
import urllib.error
import urllib.request

from slimhub import i18n

STATES = ("not_installed", "not_logged_in", "connected", "disconnected", "error")
UNIT = "/etc/systemd/system/slimhub-vpn.service"


def unknown_state() -> dict:
    return _state("error", i18n.t("vpn.state_unknown"))


def _state(name: str, error: str | None = None) -> dict:
    return {"state": name, "installed": name != "not_installed",
            "logged_in": name in ("connected", "disconnected"), "connected": name == "connected",
            "location": None, "error": error}


STATE_UNKNOWN = unknown_state()


def _request(cfg: dict, method: str, body: dict | None, timeout: float, path: str = "/api/vpn") -> tuple[int, dict]:
    url = (cfg.get("api") or "http://127.0.0.1:7381").rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    # Прокси из окружения к 127.0.0.1 не применяем.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except ValueError:
            return e.code, {"ok": False, "error": i18n.t("vpn.service_status", code=e.code)}


def status(cfg: dict) -> dict:
    """Состояние VPN для события stats. Без службы — not_installed или error."""
    try:
        code, st = _request(cfg, "GET", None, timeout=12)
    except (OSError, ValueError):
        if not os.path.exists(UNIT):
            return _state("not_installed")
        return _state("error", i18n.t("vpn.service_no_response_hint"))
    if code != 200 or st.get("state") not in STATES:
        return _state("error", st.get("error") or i18n.t("vpn.service_status", code=code))
    return {k: st.get(k) for k in ("state", "installed", "logged_in", "connected", "location", "error", "tunnel")}


def locations(cfg: dict) -> dict:
    """Доступные места AdGuard VPN с пингом (adguardvpn-cli list-locations через службу)."""
    try:
        code, res = _request(cfg, "GET", None, timeout=20, path="/api/vpn/locations")
    except (OSError, ValueError):
        return {"ok": False, "error": i18n.t("vpn.service_no_response"), "locations": []}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"),
            "locations": res.get("locations") or [], "premium_hidden": res.get("premium_hidden") or 0}


def switch(cfg: dict, on: bool, location: str | None = None) -> dict:
    body = {"action": "connect" if on else "disconnect"}
    if on and location:
        body["location"] = location
    try:
        code, res = _request(cfg, "POST", body, timeout=20)
    except (OSError, ValueError):
        return {"ok": False, "error": i18n.t("vpn.service_no_response")}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"), "vpn": res.get("vpn")}


def login(cfg: dict, action: str = "status") -> dict:
    """Вход по коду устройства через службу: start, cancel или status (опрос).
    Ответ: {ok, state: idle|starting|waiting|success|failed|expired|cancelled, url, code, expires_at, error}."""
    if action not in ("start", "cancel", "status"):
        return {"ok": False, "state": "failed", "error": "action"}
    try:
        if action == "status":
            code, res = _request(cfg, "GET", None, timeout=8, path="/api/vpn/login")
        else:
            code, res = _request(cfg, "POST", {"action": action}, timeout=40, path="/api/vpn/login")
    except (OSError, ValueError):
        return {"ok": False, "state": "failed", "url": None, "code": None, "expires_at": None,
                "error": i18n.t("vpn.service_no_response")}
    if "state" not in res:      # служба ответила ошибкой без состояния (старая версия, 403, 404)
        return {"ok": False, "state": "failed", "url": None, "code": None, "expires_at": None,
                "error": res.get("error") or i18n.t("vpn.service_status", code=code)}
    return {k: res.get(k) for k in ("ok", "state", "url", "code", "expires_at", "error")}


# ---------- исключения сайтов (Настройки → Подключения → AdGuard VPN → «Сайты без VPN») ----------
# Как EXCL_RE в vpnd.py и SITE_RE / IP_RE в обёртке slimhub-vpn-cli: домен (можно «*.» в начале) или IP-адрес
SITE_RE = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$|^([0-9]{1,3}\.){3}[0-9]{1,3}$|^[0-9a-f:]{2,39}$")

def site(text: str) -> str | None:
    """Что ввёл человек → домен для списка: адрес страницы, «www.» и регистр не мешают. None — не сайт."""
    t = (text or "").strip().lower()
    t = re.sub(r"^[a-z][a-z0-9+.-]*://", "", t).split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    t = t.rsplit("@", 1)[-1]
    if t.count(":") == 1:                       # порт у домена
        t = t.split(":", 1)[0]
    t = t.rstrip(".")
    if t.startswith("www."):                    # AdGuard и так берёт домен вместе с www
        t = t[4:]
    return t if len(t) <= 253 and SITE_RE.match(t) else None


def exclusions(cfg: dict) -> dict:
    try:
        code, res = _request(cfg, "GET", None, timeout=15, path="/api/vpn/exclusions")
    except (OSError, ValueError):
        return {"ok": False, "error": i18n.t("vpn.service_no_response"), "mode": None, "items": []}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"), "mode": res.get("mode"), "items": res.get("items") or []}


def change_exclusions(cfg: dict, action: str, items: list[str] | None = None, mode: str | None = None) -> dict:
    body = {"action": action, "mode": mode} if action == "mode" else {"action": action, "items": items or []}
    try:
        code, res = _request(cfg, "POST", body, timeout=45, path="/api/vpn/exclusions")
    except (OSError, ValueError):
        return {"ok": False, "error": i18n.t("vpn.service_no_response"), "mode": None, "items": []}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"), "mode": res.get("mode"), "items": res.get("items") or []}
