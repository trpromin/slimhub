"""Резервное копирование для лаунчера: клиент помощника slimhub-backup (slimhub/backupctl.py).

Ход операции и сводку без секретов лаунчер читает сам из /run/slimhub-backup. Всё остальное делает помощник
через sudo: параметры и ключ передаются ему через stdin. Здесь коды ошибок превращаются в тексты.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading

from slimhub import backupctl, i18n, phonepage

DEFAULT_HELPER = "/usr/local/sbin/slimhub-backup"
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд; долгие операции помощник запускает отдельно
ACTIONS = ("scan", "keygen", "setup", "edit", "remove", "settings", "key", "hide-key", "open", "run", "restore",
           "vpn-retry", "cloud-keys", "cloud-start", "cloud-poll", "cloud-form", "limit")

# Поля для ввода с телефона или с телевизора: имя → свойства; подписи — phone.f.<имя>, подсказки — phone.h.<…>.
OPT = {"optional": True, "hint": "optional"}
FIELDS = {
    "keys": {"google": {"client_id": {}, "client_secret": {"secret": True}}, "onedrive": {"client_id": {}},
             "yandex": {"client_id": {}, "client_secret": {"secret": True}}},
    "form": {
        "webdav": {"url": {"type": "url", "placeholder": "https://", "hint": "url"}, "user": {}, "pass": {"secret": True, "hint": "pass"},
                   "folder": {**OPT, "placeholder": "slimhub-backup"}},
        "sftp": {"host": {}, "port": {**OPT, "placeholder": "22"}, "user": {}, "pass": {"secret": True},
                 "folder": {**OPT, "placeholder": "slimhub-backup"}},
        "s3": {"endpoint": {"placeholder": "s3.example.com"}, "region": OPT, "bucket": {"hint": "bucket"}, "key_id": {}, "key_secret": {"secret": True}},
        "b2": {"bucket": {"hint": "bucket"}, "key_id": {}, "key_secret": {"secret": True}},
        "mega": {"user": {"type": "email"}, "pass": {"secret": True}},
        "other": {"config": {"multiline": True, "hint": "config"}, "folder": {"optional": True, "hint": "folder_other"}}},
    "key": {None: {"key": {}}},
}
STEPS = 4                  # пунктов в инструкции на странице телефона: phone.s.<облако>.<номер>
STEP_LINKS = {
    "google.1": "https://console.cloud.google.com/apis/library/drive.googleapis.com",
    "google.2": "https://console.cloud.google.com/auth/overview", "google.4": "https://console.cloud.google.com/auth/clients",
    "onedrive.2": "https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade",
    "yandex.1": "https://oauth.yandex.ru/client/new",
}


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
    """Для строки состояния: настроено ли копирование, заблокирован ли интернет, есть ли ошибки."""
    pub = backupctl.read_json(backupctl.RUN / "public.json") or {}
    j = backupctl.read_json(backupctl.RUN / "job.json") or {}
    return {"configured": bool(pub.get("configured")), "blocked": bool(pub.get("blocked")),
            "failed": any(d.get("error") for d in pub.get("dests") or []), "deferred": pub.get("deferred"), "missed": pub.get("missed"),
            "notify": pub.get("notify") or "none", "busy": j.get("kind") if j.get("state") == "running" else None}


# ---------- ввод с телефона ----------
class Phone:
    """Страница для телефона, открытая окном «Резервные копии». Введённое сразу проверяет помощник: ошибку видно
    на телефоне, а телевизор получает уже готовый результат."""

    def __init__(self):
        self.page: phonepage.PhonePage | None = None
        self.result: dict | None = None
        self.lock = threading.Lock()

    def start(self, cfg: dict, what: str, kind: str | None, name: str, cid: str | None) -> dict:
        t = lambda k, **kw: i18n.t("phone." + k, **kw)  # noqa: E731
        fields = field_list(what, kind)
        if fields is None:
            return {"ok": False, "error": i18n.t("error.bad_args")}

        def submit(values: dict):
            if what == "key":
                if len(backupctl.normalize_key(values["key"]).split("-")) != 6:
                    raise phonepage.PageError(i18n.t("backup.err.key_words"))
                self.result = {"key": backupctl.normalize_key(values["key"])}
                return
            r = submit_fields(cfg, what, kind, values, cid)
            if not r.get("ok"):
                raise phonepage.PageError(r["error"])
            self.result = r
            if what != "keys":
                return
            # Ключи приняты: код входа сразу на этой же странице, без второго QR-кода. Не получилось —
            # телевизор запросит код сам и покажет его со своим QR-кодом.
            c = call(cfg, "cloud-start", {"kind": kind, **({"id": cid} if cid else {})})
            if not c.get("ok"):
                return
            self.result = {**r, "login": {k: c[k] for k in ("id", "code", "url")}}
            return {"title": t("code.title", name=name), "hint": t("code.hint"), "open": t("code.open", name=name),
                    "done": t("code.done"), "code": c["code"], "url": c["url"]}

        steps = []
        for n in range(1, STEPS + 1) if what == "keys" else ():
            sid = f"{kind}.{n}"
            steps.append((t("s." + sid), STEP_LINKS[sid]) if sid in STEP_LINKS else t("s." + sid))
        title = {"keys": "keys", "form": "form", "key": "rkey"}[what]
        with self.lock:
            self.stop()
            self.result = None
            page = phonepage.PhonePage(t(title + ".title", name=name), t(title + ".sub"), fields, submit, submit=t("send"),
                                       done=t("done"), note=t("rkey.note" if what == "key" else "stored"), steps=steps,
                                       ttl=60 * 60 if steps else phonepage.TTL)      # создать приложение — дело не пяти минут
            try:
                url = page.start()
            except OSError:
                return {"ok": False, "error": i18n.t("backup.err.phone_port")}
            self.page = page
            return {"ok": True, "url": url, "address": page.address}

    def poll(self) -> dict:
        p = self.page
        if p and p.done:
            res = self.result or {}
            self.stop()
            return {"ok": True, "state": "ok", "result": res}
        if not p or not p.alive():
            self.stop()
            return {"ok": True, "state": "expired"}
        return {"ok": True, "state": "wait"}

    def stop(self) -> None:
        p, self.page = self.page, None
        if p:
            p.stop()


PHONE = Phone()


def field_list(what: str, kind: str | None) -> list[dict] | None:
    spec = (FIELDS.get(what) or {}).get(kind if what != "key" else None)
    if spec is None:
        return None
    return [{**p, "name": n, "label": i18n.t("phone.f." + n), "hint": i18n.t("phone.h." + p["hint"]) if p.get("hint") else ""}
            for n, p in spec.items()]


def submit_fields(cfg: dict, what: str, kind: str, values: dict, cid: str | None) -> dict:
    # ответа ждёт телефон, а не экран: медленному облаку можно дать больше времени
    if what == "keys":
        return call(cfg, "cloud-keys", {"kind": kind, **values}, timeout=90)
    return call(cfg, "cloud-form", {"kind": kind, "fields": values, **({"id": cid} if cid else {})}, timeout=90)


def _phone(cfg: dict, action: str, d: dict) -> dict:
    what, kind = d.get("what"), d.get("kind")
    if action == "phone-poll":
        return PHONE.poll()
    if action == "phone-stop":
        PHONE.stop()
        return {"ok": True}
    if action == "fields":                       # те же поля для ввода с телевизора
        f = field_list(what, kind)
        return {"ok": True, "fields": f} if f is not None else {"ok": False, "error": i18n.t("error.bad_args")}
    return PHONE.start(cfg, what, kind, str(d.get("name") or ""), d.get("id"))


def call(cfg: dict, action: str, data: dict | None = None, timeout: float = TIMEOUT) -> dict:
    if action == "job":
        return {"ok": True, "job": job()}
    if action in ("phone-start", "phone-poll", "phone-stop", "fields"):
        return _phone(cfg, action, data or {})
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
        res["job"] = job()
    return res
