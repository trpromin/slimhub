"""Сетевые папки для лаунчера: клиент помощника slimhub-shares (slimhub/sharesctl.py).

Состояние без паролей, ход первой настройки и список папок на дисках лаунчер читает сам. Всё, что меняет
настройки, делает помощник через sudo: параметры и пароль передаются ему через stdin. Здесь коды ошибок
превращаются в тексты на языке интерфейса.
"""
from __future__ import annotations

import fcntl
import json
import os
import select
import shutil
import subprocess
import threading

from slimhub import i18n, phonepage, sharesctl

DEFAULT_HELPER = "/usr/local/sbin/slimhub-shares"
TIMEOUT = 27.0          # интерфейс ждёт ответа 30 секунд
ACTIONS = ("share-save", "share-del", "user-save", "user-del", "opts", "power", "mkdir")


def _helper(cfg: dict) -> str:
    return (cfg or {}).get("helper") or DEFAULT_HELPER


def installed(cfg: dict) -> bool:
    h = _helper(cfg)
    return os.path.isfile(h) and os.access(h, os.X_OK) and sharesctl.samba_installed()


def message(err: dict | None) -> str:
    """Ошибка помощника {error: код, ...параметры} → текст на языке интерфейса."""
    if not err:
        return ""
    code = err.get("error") or "unknown"
    p = {"command": "", "rc": "", "output": "", "strerror": "", "path": "", "name": "", "min": sharesctl.PASS_MIN}
    p.update({k: v for k, v in err.items() if k not in ("ok", "error")})
    key = "shares.err." + str(code)
    text = i18n.t(key, **p)
    return i18n.t("shares.err.unknown", code=code) if text == key else text


def _fail(code: str, **detail) -> dict:
    return {"ok": False, "error": message({"error": code, **detail}), "code": code}


def _sudo(cfg: dict, action: str, data: dict | None = None) -> dict:
    try:
        r = subprocess.run(["sudo", "-n", _helper(cfg), action], input=json.dumps(data or {}), capture_output=True,
                           text=True, timeout=TIMEOUT)
        res = json.loads(r.stdout.splitlines()[0])
    except (OSError, subprocess.SubprocessError):
        return _fail("spawn")
    except (ValueError, IndexError):
        return _fail("sudo")
    if res.get("ok"):
        return res
    return {"ok": False, "error": message(res), "code": res.get("error")}


def _start_setup(cfg: dict, data: dict) -> dict:
    """Первая настройка идёт дольше, чем ждёт интерфейс: помощник отвечает после проверок и продолжает сам."""
    try:
        p = subprocess.Popen(["sudo", "-n", _helper(cfg), "setup"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        p.stdin.write(json.dumps(data))
        p.stdin.close()
    except OSError:
        return _fail("spawn")
    ready, _, _ = select.select([p.stdout], [], [], TIMEOUT)
    line = p.stdout.readline() if ready else ""
    threading.Thread(target=p.wait, daemon=True).start()     # собрать завершённый процесс, не блокируя лаунчер
    p.stdout.close()
    try:
        res = json.loads(line)
    except ValueError:
        return _fail("sudo")
    return {"ok": True} if res.get("ok") else {"ok": False, "error": message(res), "code": res.get("error")}


def _locked() -> bool:
    """Занят ли замок помощника, то есть идёт ли операция на самом деле."""
    try:
        with open(sharesctl.RUN_DIR / "lock", "r") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def job() -> dict | None:
    j = sharesctl.read_job()
    if j and j.get("state") == "running" and not _locked():
        j = sharesctl.read_job() or j          # мог завершиться между чтением и проверкой замка
        if j.get("state") == "running":
            j = {**j, "state": "error", "error": {"error": "interrupted"}}
    if j and j.get("error"):
        j = {**j, "message": message(j["error"])}
    return j


def hint() -> dict:
    """Для строки «Сетевые папки» в настройках."""
    st = sharesctl.load_state()
    return {"on": bool(st["on"]), "configured": bool(st["configured"]), "count": len(st["shares"])}


def _on_system_disk() -> bool:
    p = sharesctl.MEDIA
    while not p.exists():
        p = p.parent
    try:
        return os.stat(p).st_dev == os.stat("/").st_dev
    except OSError:
        return True


def _free() -> int:
    p = sharesctl.MEDIA
    while not p.exists():
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 0


def scan(cfg: dict) -> dict:
    st = sharesctl.load_state()
    ready = installed(cfg)
    extra = _sudo(cfg, "status") if ready and (st["on"] or not st["configured"]) else {}
    presets = [{"id": i, "path": str(sharesctl.MEDIA / rel), "ro": ro} for i, rel, ro in sharesctl.PRESETS
               if not ro or (sharesctl.MEDIA / rel).is_dir()]          # фото Immich — только если они есть
    return {"ok": True, "installed": ready, "on": st["on"], "configured": st["configured"],
            "name": sharesctl.SERVER_NAME, "ip": phonepage.local_ip(), "root": str(sharesctl.MEDIA),
            "systemDisk": _on_system_disk(), "free": _free(), "presets": presets,
            "shares": [{**s, "ro": sharesctl.read_only_path(sharesctl.Path(s["path"]))} for s in st["shares"]],
            "users": [u["name"] for u in st["users"]], "opts": st["opts"],
            "clients": extra.get("clients") or [], "foreign": bool(extra.get("foreign")),
            "job": job()}


def ls(path: str) -> dict:
    try:
        res = sharesctl.listdir(path)
    except sharesctl.ShareError as e:
        return {"ok": False, "error": message(e.as_dict()), "code": e.code}
    for d in res["dirs"]:
        if d.get("kind") == "media":
            d["name"] = i18n.t("shares.media")
    return res


# ---------- ввод имени и пароля с телефона ----------
class Phone:
    def __init__(self):
        self.page: phonepage.PhonePage | None = None
        self.result: dict | None = None
        self.lock = threading.Lock()

    def start(self, user: str | None) -> dict:
        """user — кому задаётся новый пароль; None — новые имя и пароль."""
        fields = [] if user else [{"name": "user", "label": i18n.t("phone.f.user"), "hint": i18n.t("phone.h.shares_user")}]
        fields.append({"name": "pass", "label": i18n.t("phone.f.pass"), "secret": True,
                       "hint": i18n.t("phone.h.shares_pass", min=sharesctl.PASS_MIN)})

        def submit(values: dict):
            try:
                name = user or sharesctl.check_user_name(str(values.get("user") or "").strip().lower())
                password = sharesctl.check_password(values.get("pass"))
            except sharesctl.ShareError as e:
                raise phonepage.PageError(message(e.as_dict()))
            self.result = {"user": name, "pass": password}

        with self.lock:
            self.stop()
            self.result = None
            page = phonepage.PhonePage(i18n.t("phone.shares.title"), i18n.t("phone.shares.sub"), fields, submit,
                                       submit=i18n.t("phone.send"), done=i18n.t("phone.done"),
                                       note=i18n.t("phone.shares.note"))
            try:
                url = page.start()
            except OSError:
                return _fail("phone_port")
            self.page = page
            return {"ok": True, "url": url, "address": page.address}

    def poll(self) -> dict:
        p = self.page
        if p and p.done:
            res = self.result or {}
            self.stop()
            self.result = None
            return {"ok": True, "state": "ok", **res}
        if not p or not p.alive():
            self.stop()
            return {"ok": True, "state": "expired"}
        return {"ok": True, "state": "wait"}

    def stop(self) -> None:
        p, self.page = self.page, None
        if p:
            p.stop()


PHONE = Phone()


def call(cfg: dict, action: str, data: dict | None = None) -> dict:
    data = data or {}
    if action == "scan":
        return scan(cfg)
    if action == "job":
        return {"ok": True, "job": job()}
    if action == "ls":
        return ls(str(data.get("path") or ""))
    if action == "phone-start":
        user = data.get("user")
        if user is not None and not (isinstance(user, str) and sharesctl.USER_RE.match(user)):
            return _fail("bad_args")
        return PHONE.start(user)
    if action == "phone-poll":
        return PHONE.poll()
    if action == "phone-stop":
        PHONE.stop()
        return {"ok": True}
    if action not in ACTIONS and action != "setup":
        return _fail("bad_args")
    if not installed(cfg):
        return _fail("not_installed")
    return _start_setup(cfg, data) if action == "setup" else _sudo(cfg, action, data)
