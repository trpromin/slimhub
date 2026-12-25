"""Мастер RAID для лаунчера: клиент помощника slimhub-raid (slimhub/raidctl.py).

Состояние (диски, массивы, ход операции) лаунчер читает сам, без прав root: lsblk, /sys и файл job.json.
Всё, что меняет диски, выполняет только помощник /usr/local/sbin/slimhub-raid через sudo, и он заново проверяет
каждый диск (см. raidctl.py). Здесь коды ошибок помощника превращаются в тексты на языке интерфейса.
"""
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import threading
import time

from slimhub import i18n, raidctl, storages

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


_smart_cache: dict[str, tuple[float, list[str]]] = {}     # «имя:серийный номер» → (время проверки, признаки износа)
SMART_TTL = 3600.0        # диск проверяется помощником (sudo) не чаще раза в час


def smart_status(cfg: dict, disks: list[dict]) -> dict:
    """{диск: [признаки износа]} для свободных дисков. Берётся из кеша; непроверенные проверяет помощник (`smart`, только чтение)."""
    now = time.monotonic()
    key = lambda d: f"{d['name']}:{d['serial']}"
    need = [d["name"] for d in disks if d["eligible"] and now - _smart_cache.get(key(d), (-1e9, []))[0] > SMART_TTL]
    if need and installed(cfg):
        got: dict = {}
        try:
            r = subprocess.run(["sudo", "-n", _helper(cfg), "smart", "--disks", ",".join(need)], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=45)
            got = json.loads(r.stdout.splitlines()[0]).get("smart") or {} if r.returncode == 0 and r.stdout else {}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            got = {}
        for d in disks:
            if d["name"] in need:
                # не получилось (нет sudo, нет smartctl): повторить через пару минут, а не через час
                stamp = now if d["name"] in got else now - SMART_TTL + 120
                _smart_cache[key(d)] = (stamp, list(got.get(d["name"]) or []))
    return {d["name"]: _smart_cache.get(key(d), (0, []))[1] for d in disks if d["eligible"]}


def _scan(cfg: dict) -> dict:
    """Состояние дисков с учётом SMART: диски с признаками износа не предлагаются для замены."""
    st = raidctl.scan()
    sm = smart_status(cfg, st["disks"])
    return raidctl.scan(smart=sm) if any(sm.values()) else st


def info(cfg: dict) -> dict:
    """Диски, массивы и ход операции для окна «Диски и RAID»."""
    st = _scan(cfg)
    st["installed"] = installed(cfg)
    st["mount"] = (cfg or {}).get("mount") or raidctl.DEFAULT_MOUNT
    for d in st["disks"]:
        d["reason_text"] = _tr("raid.reason." + d["reason"], d["reason"]) if d["reason"] else ""
        d["smart_text"] = ", ".join(_tr("raid.smart." + x, x) for x in d["smart"])
    for x in st["extras"]:
        x.update(_space(x))
    try:
        st["next_extra"] = raidctl.free_extra()          # как будет называться следующий дополнительный массив
    except (raidctl.RaidError, OSError):
        st["next_extra"] = "raid2"
    st["job"] = job()
    st["jellyfin"] = storages.LINKS.view()
    return st


BOOT_GRACE = 150.0        # столько после загрузки неподключённый массив — ещё не авария


def _space(x: dict) -> dict:
    try:
        u = shutil.disk_usage(x["mount"]) if x["online"] else None
    except OSError:
        u = None
    return {"used": u.total - u.free, "total": u.total} if u else {"used": None, "total": None}


def uptime() -> float:
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 1e9


def hint(cfg: dict) -> dict:
    """Короткая сводка для строки состояния: деградация, есть ли новый диск для замены, идёт ли перестройка."""
    st = _scan(cfg)
    j = raidctl.read_job()
    busy = bool(j and j.get("state") == "running")
    # Сразу после загрузки диски ещё ищутся (slimhub-raid-boot ждёт 30 с), а во время операции массив не подключён намеренно
    sure = not busy and uptime() > BOOT_GRACE
    return {
        "extras": [{**{k: x[k] for k in ("name", "mount", "link", "linked")}, "offline": sure and (not x["online"] or (x["link"] and not x["linked"])),
                    **_space(x)} for x in st["extras"]],
        "stopped": sure and any(a["offline"] for a in st["arrays"]),
        "offline": sure and st["media_offline"],
        "arrays": len(st["arrays"]),
        "degraded": any(a["degraded"] for a in st["arrays"]),
        "replace": len(st["replace"]),
        "free": len(st["free"]),
        "rebuilding": next((a["progress"] if a["progress"] is not None else 0 for a in st["arrays"] if a["recovering"]), None),
        "busy": busy,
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
    if j and (j.get("result") or {}).get("link_error"):
        j = {**j, "result": {**j["result"], "link_message": message(j["result"]["link_error"])}}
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


def create(cfg: dict, level: str, disks: list[str], mount: str | None = None, extra: bool = False, in_media: bool = False) -> dict:
    """extra — ещё один массив: папку /srv/raidN выбирает помощник; in_media — показать его в медиатеке."""
    if extra:
        return _start(cfg, ["create", "--level", str(level), "--disks", ",".join(disks), "--owner-uid", str(os.getuid()), "--extra",
                            *(["--in-media"] if in_media else [])])
    return _start(cfg, ["create", "--level", str(level), "--disks", ",".join(disks),
                        "--mount", mount or (cfg or {}).get("mount") or raidctl.DEFAULT_MOUNT, "--owner-uid", str(os.getuid())])


def add(cfg: dict, array: str, disk: str, ignore_smart: bool = False) -> dict:
    args = ["add", "--array", str(array), "--disk", str(disk)]
    if ignore_smart:
        args.append("--ignore-smart")
    return _start(cfg, args)


def media(cfg: dict, name: str, show: bool) -> dict:
    """Показать дополнительный массив в медиатеке или убрать его оттуда."""
    return _start(cfg, ["media", "--name", str(name), "--show" if show else "--hide"])


def start(cfg: dict) -> dict:
    """Запустить остановленный массив и подключить медиатеку."""
    return _start(cfg, ["start"])
