"""AdGuard VPN для лаунчера: клиент службы slimhub-vpn (http://127.0.0.1:7381/api/vpn).

Лаунчер сам adguardvpn-cli не запускает. Состояние и подключение даёт служба slimhub-vpn
(slimhub/vpnd.py, ставится install-vpn.sh), которая работает от отдельного пользователя.

Состояния: not_installed, not_logged_in, connected, disconnected, error.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

STATES = ("not_installed", "not_logged_in", "connected", "disconnected", "error")
UNIT = "/etc/systemd/system/slimhub-vpn.service"
STATE_UNKNOWN = {"state": "error", "installed": True, "logged_in": None, "connected": False,
                 "location": None, "error": "состояние ещё не получено"}


def _state(name: str, error: str | None = None) -> dict:
    return {"state": name, "installed": name != "not_installed",
            "logged_in": name in ("connected", "disconnected"), "connected": name == "connected",
            "location": None, "error": error}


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
            return e.code, {"ok": False, "error": f"служба ответила {e.code}"}


def status(cfg: dict) -> dict:
    """Состояние VPN для события stats. Без службы — not_installed или error."""
    try:
        code, st = _request(cfg, "GET", None, timeout=12)
    except (OSError, ValueError):
        if not os.path.exists(UNIT):
            return _state("not_installed")
        return _state("error", "служба slimhub-vpn не отвечает (systemctl status slimhub-vpn)")
    if code != 200 or st.get("state") not in STATES:
        return _state("error", st.get("error") or f"служба ответила {code}")
    return {k: st.get(k) for k in ("state", "installed", "logged_in", "connected", "location", "error")}


def locations(cfg: dict) -> dict:
    """Доступные места AdGuard VPN с пингом (adguardvpn-cli list-locations через службу)."""
    try:
        code, res = _request(cfg, "GET", None, timeout=20, path="/api/vpn/locations")
    except (OSError, ValueError):
        return {"ok": False, "error": "служба slimhub-vpn не отвечает", "locations": []}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"),
            "locations": res.get("locations") or [], "premium_hidden": res.get("premium_hidden") or 0}


def switch(cfg: dict, on: bool, location: str | None = None) -> dict:
    body = {"action": "connect" if on else "disconnect"}
    if on and location:
        body["location"] = location
    try:
        code, res = _request(cfg, "POST", body, timeout=20)
    except (OSError, ValueError):
        return {"ok": False, "error": "служба slimhub-vpn не отвечает"}
    return {"ok": bool(res.get("ok")) and code == 200, "error": res.get("error"), "vpn": res.get("vpn")}
