"""Мастер RAID для лаунчера: клиент помощника slimhub-raid (slimhub/raidctl.py).

Состояние (диски, массивы, ход операции) лаунчер читает сам, без прав root: lsblk, /sys и файл job.json.
Всё, что меняет диски, выполняет только помощник /usr/local/sbin/slimhub-raid через sudo, и он заново проверяет
каждый диск (см. raidctl.py). Здесь коды ошибок помощника превращаются в тексты на языке интерфейса.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import threading

from slimhub import i18n, raidctl

DEFAULT_HELPER = "/usr/local/sbin/slimhub-raid"
START_TIMEOUT = 25.0     # помощник отвечает сразу после проверок; ждать дольше нет смысла


def _helper(cfg: dict) -> str:
    return (cfg or {}).get("helper") or DEFAULT_HELPER


def installed(cfg: dict) -> bool:
    h = _helper(cfg)
    return os.path.isfile(h) and os.access(h, os.X_OK)


def _tr(key: str, fallback: str, **params) -> str:
    """Перевод ключа; нет в каталоге — запасной текст (i18n.t в таком случае возвращает сам ключ)."""
    text = i18n.t(key, **params)
    return fallback if text == key else text


def message(err: dict | None) -> str:
    """Ошибка помощника {error: код, ...параметры} → текст на языке интерфейса."""
    if not err:
        return ""
    code = err.get("error") or "unknown"
    p = {"disk": "", "array": "", "mount": "", "command": "", "rc": "", "output": "", "strerror": "",
         "need": "", "size": "", "level": "", "count": "", "reason": "", "problems": ""}
    p.update({k: v for k, v in err.items() if k not in ("ok", "error")})
    if p["reason"]:
        p["reason"] = _tr("raid.reason." + str(p["reason"]), str(p["reason"]))
    if isinstance(p["problems"], list):
        p["problems"] = ", ".join(_tr("raid.smart." + str(x), str(x)) for x in p["problems"])
    for k in ("need", "size"):
        if isinstance(p[k], int):
            p[k] = _gb(p[k])
    text = i18n.t("raid.err." + code, **p)
    return i18n.t("raid.err.unknown", code=code) if text == "raid.err." + code else text


def _gb(n: int) -> str:
    return f"{n / 1e9:.0f} " + i18n.t("unit.gb")


def info(cfg: dict) -> dict:
    """Диски, массивы и ход операции для окна «Диски и RAID»."""
    st = raidctl.scan()
    st["installed"] = installed(cfg)
    st["mount"] = (cfg or {}).get("mount") or raidctl.DEFAULT_MOUNT
    for d in st["disks"]:
        d["reason_text"] = _tr("raid.reason." + d["reason"], d["reason"]) if d["reason"] else ""
    st["job"] = job()
    return st


def hint(cfg: dict) -> dict:
    """Короткая сводка для строки состояния: деградация, есть ли новый диск для замены, идёт ли перестройка."""
    st = raidctl.scan()
    j = raidctl.read_job()
    return {
        "arrays": len(st["arrays"]),
        "degraded": any(a["degraded"] for a in st["arrays"]),
        "replace": len(st["replace"]),
        "free": len(st["free"]),
        "rebuilding": next((a["progress"] if a["progress"] is not None else 0 for a in st["arrays"] if a["recovering"]), None),
        "busy": bool(j and j.get("state") == "running"),
        "installed": installed(cfg),
    }


def plan(disks: list[str]) -> dict:
    """Какие уровни доступны для выбранных дисков, какой будет объём и сколько дисков можно потерять."""
    st = raidctl.scan()
    by = {d["name"]: d for d in st["disks"]}
    chosen = [by[n] for n in disks if n in by and by[n]["eligible"]]
    sizes = [d["size"] for d in chosen]
    out = []
    for level in raidctl.LEVELS:
        bad = raidctl.level_check(level, len(chosen)) if len(chosen) == len(disks) else "disk_unavailable"
        out.append({"level": level, "ok": bad is None, "reason": bad,
                    "capacity": raidctl.capacity(level, sizes) if bad is None else 0,
                    "tolerance": raidctl.fault_tolerance(level, len(chosen)) if bad is None else 0,
                    "min": raidctl.MIN_DISKS[level]})
    uneven = bool(sizes) and (max(sizes) - min(sizes)) / max(sizes) > 0.05
    return {"ok": True, "levels": out, "uneven": uneven, "has_data": [d["name"] for d in chosen if d["has_data"]],
            "wasted": sum(sizes) - min(sizes) * len(sizes) if sizes else 0}


def job() -> dict | None:
    j = raidctl.read_job()
    if j and j.get("error"):
        j = {**j, "message": message(j["error"])}
    return j


def _start(cfg: dict, args: list[str]) -> dict:
    if not installed(cfg):
        return {"ok": False, "error": i18n.t("raid.err.not_installed")}
    try:
        p = subprocess.Popen(["sudo", "-n", _helper(cfg), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    except OSError as e:
        return {"ok": False, "error": i18n.t("raid.err.spawn", strerror=e.strerror)}
    line = ""
    ready, _, _ = select.select([p.stdout], [], [], START_TIMEOUT)
    if ready:
        line = p.stdout.readline()
    threading.Thread(target=p.wait, daemon=True).start()     # собрать завершённый процесс, не блокируя лаунчер
    try:
        res = json.loads(line)
    except ValueError:
        return {"ok": False, "error": i18n.t("raid.err.sudo")}
    finally:
        try:
            p.stdout.close()
        except OSError:
            pass
    if res.get("ok"):
        return {"ok": True}
    return {"ok": False, "error": message(res), "code": res.get("error")}


def create(cfg: dict, level: str, disks: list[str], mount: str | None = None) -> dict:
    return _start(cfg, ["create", "--level", str(level), "--disks", ",".join(disks),
                        "--mount", mount or (cfg or {}).get("mount") or raidctl.DEFAULT_MOUNT, "--owner-uid", str(os.getuid())])


def add(cfg: dict, array: str, disk: str, ignore_smart: bool = False) -> dict:
    args = ["add", "--array", str(array), "--disk", str(disk)]
    if ignore_smart:
        args.append("--ignore-smart")
    return _start(cfg, args)
