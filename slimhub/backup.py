"""Резервное копирование для лаунчера: клиент помощника slimhub-backup (slimhub/backupctl.py).

Ход операции и сводку без секретов лаунчер читает сам из /run/slimhub-backup. Всё остальное делает помощник
через sudo: параметры и ключ передаются ему через stdin. Здесь коды ошибок превращаются в тексты.
"""
from __future__ import annotations

import json
import os
import subprocess

from slimhub import backupctl, i18n

DEFAULT_HELPER = "/usr/local/sbin/slimhub-backup"
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд; долгие операции помощник запускает отдельно
ACTIONS = ("scan", "keygen", "setup", "edit", "remove", "settings", "key", "hide-key", "open", "run", "restore",
           "vpn-retry")


def _helper(cfg: dict) -> str:
    return (cfg or {}).get("helper") or DEFAULT_HELPER


def installed(cfg: dict) -> bool:
    h = _helper(cfg)
    return os.path.isfile(h) and os.access(h, os.X_OK)


def message(err: dict | None) -> str:
    """Ошибка помощника {error: код, ...параметры} → текст на языке интерфейса."""
    if not err:
        return ""
    code = err.get("error") or err.get("code") or "unknown"
    p = {"command": "", "rc": "", "output": "", "strerror": "", "need": "", "free": "", "item": ""}
    p.update({k: v for k, v in err.items() if k not in ("ok", "error", "code", "ts")})
    for k in ("need", "free"):
        if isinstance(p[k], int):
            p[k] = f"{p[k] / 1e9:.1f} " + i18n.t("unit.gb")
    key = "backup.err." + code
    text = i18n.t(key, **p)
    return i18n.t("backup.err.unknown", code=code) if text == key else text


def job() -> dict | None:
    j = backupctl.read_json(backupctl.RUN / "job.json")
    if j and j.get("error"):
        j = {**j, "message": message(j["error"])}
    return j


def hint() -> dict:
    """Для строки состояния: настроено ли копирование, заблокирован ли интернет, есть ли ошибки."""
    pub = backupctl.read_json(backupctl.RUN / "public.json") or {}
    j = backupctl.read_json(backupctl.RUN / "job.json") or {}
    return {"configured": bool(pub.get("configured")), "blocked": bool(pub.get("blocked")),
            "failed": any(d.get("error") for d in pub.get("dests") or []), "deferred": pub.get("deferred"),
            "busy": j.get("kind") if j.get("state") == "running" else None}


def call(cfg: dict, action: str, data: dict | None = None) -> dict:
    if action == "job":
        return {"ok": True, "job": job()}
    if action not in ACTIONS:
        return {"ok": False, "error": i18n.t("error.bad_args")}
    if not installed(cfg):
        return {"ok": False, "error": i18n.t("backup.err.not_installed"), "code": "not_installed"}
    req = dict(data or {})
    if action in ("setup", "settings"):
        req["language"] = i18n.get_language()
    try:
        r = subprocess.run(["sudo", "-n", _helper(cfg), action], input=json.dumps(req), capture_output=True,
                           text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": i18n.t("backup.err.command_timeout", command="slimhub-backup")}
    except OSError as e:
        return {"ok": False, "error": i18n.t("backup.err.spawn", strerror=e.strerror)}
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": i18n.t("backup.err.sudo")}
    if not res.get("ok"):
        return {"ok": False, "error": message(res), "code": res.get("error")}
    if action == "scan":
        for d in res.get("dests") or []:
            err = d.get("error")
            d["error_text"] = message({"error": err}) if err else ""
        for d in ((res.get("status") or {}).get("dests") or {}).values():
            if d.get("error"):
                d["message"] = message(d["error"])
        res["job"] = job()
    return res
