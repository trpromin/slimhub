"""Резервное копирование для лаунчера: клиент помощника slimhub-backup (slimhub/backupctl.py).

Ход операции и сводку без секретов лаунчер читает сам из /run/slimhub-backup. Всё остальное делает помощник
через sudo: параметры и ключ передаются ему через stdin. Здесь коды ошибок превращаются в тексты.
"""
from __future__ import annotations

import json
import os
import subprocess

from slimhub import backupctl, i18n, phonepage, storages

DEFAULT_HELPER = "/usr/local/sbin/slimhub-backup"
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд; долгие операции помощник запускает отдельно
ACTIONS = ("scan", "keygen", "setup", "edit", "remove", "settings", "key", "hide-key", "open", "run", "restore",
           "vpn-retry", "limit")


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
    if p.get("field"):
        p["field"] = i18n.t("phone.f." + str(p["field"]))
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
    """Для строки состояния: настроено ли копирование, заблокирован ли интернет, есть ли ошибки и что прервано.

    Пока помощник ждёт сеть или диск и повторяет попытки, о копии не сообщается: он продолжит сам."""
    pub = backupctl.read_json(backupctl.RUN / "public.json") or {}
    j = backupctl.read_json(backupctl.RUN / "job.json") or {}
    problems = [{**{k: d.get(k) for k in ("id", "kind", "name", "state", "done", "total", "stops")},
                 "code": (d.get("error") or {}).get("code"), "text": message(d.get("error"))}
                for d in pub.get("dests") or [] if d.get("state") in ("user", "stuck", "absent", "paused")]
    rest = pub.get("restore") or None
    restore = {**rest, "code": (rest.get("error") or {}).get("code"), "text": message(rest.get("error"))} \
        if rest and rest.get("state") in ("manual", "user", "stuck") else None
    return {"configured": bool(pub.get("configured")), "blocked": bool(pub.get("blocked")),
            # без "state" — сводка помощника прежней версии
            "failed": any(d.get("state") in ("user", "stuck") or "state" not in d and d.get("error") for d in pub.get("dests") or []),
            "problems": problems, "restore": restore, "deferred": pub.get("deferred"), "missed": pub.get("missed"),
            "restoreBroken": not rest and j.get("kind") == "restore" and (j.get("error") or {}).get("error") == "interrupted",
            "notify": pub.get("notify") or "none", "busy": j.get("kind") if j.get("state") == "running" else None,
            "running": j.get("state") == "running" or bool(j.get("bgActive"))}


# ---------- ввод с телефона и вход в облако ----------
# Вход в облако — общий с «Хранилищами» (slimhub/storages.py, помощник slimhub-storage): облако, подключённое здесь,
# сразу видно в «Хранилищах», и наоборот. Отсюда — только ключ восстановления копии.
CLOUD = ("cloud-keys", "cloud-start", "cloud-poll", "cloud-form")


def check_key(text: str) -> str:
    key = backupctl.normalize_key(text)
    if len(key.split("-")) != 6:
        raise phonepage.PageError(i18n.t("backup.err.key_words"))
    return key


def call(cfg: dict, action: str, data: dict | None = None, timeout: float = TIMEOUT) -> dict:
    if action == "job":
        return {"ok": True, "job": job()}
    if action in ("phone-start", "phone-poll", "phone-stop", "fields"):
        return storages.phone({}, action, data or {}, check_key)
    if action in CLOUD:
        return storages.sudo({}, action, data or {})
    if action not in ACTIONS:
        return {"ok": False, "error": i18n.t("error.bad_args")}
    if not installed(cfg):
        return {"ok": False, "error": i18n.t("backup.err.not_installed"), "code": "not_installed"}
    req = dict(data or {})
    if action in ("setup", "settings"):
        req["language"] = i18n.get_language()
    try:
        r = subprocess.run(["sudo", "-n", _helper(cfg), action], input=json.dumps(req), capture_output=True,
                           text=True, timeout=timeout)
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
        if res.get("restore"):
            res["restore"]["message"] = message(res["restore"].get("error"))
        res["job"] = job()
    return res
