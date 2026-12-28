"""slimhub-backup: занятость сервера, расписание, сеть и продолжение после обрыва."""
from __future__ import annotations

import configparser
import datetime as dt
import ipaddress
import socket
import time
import urllib.request
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
    import cloudstore as cloud

from . import core, targets, content, services, copying


# ---------------------------------------------------------------- занятость и расписание

def default_iface() -> str | None:
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                return f[0]
    except OSError:
        pass
    return None


def net_bytes(iface: str) -> int:
    try:
        for line in Path("/proc/net/dev").read_text().splitlines():
            name, _, rest = line.partition(":")
            if name.strip() == iface:
                f = rest.split()
                return int(f[0]) + int(f[8])
    except (OSError, ValueError, IndexError):
        pass
    return 0


ASOUND = Path("/proc/asound")


def playing(runner: core.Runner) -> bool:
    """Идёт ли что-то на телевизоре: играет звуковой выход (любой плеер, в том числе браузер) или запущен mpv."""
    for f in ASOUND.glob("card*/pcm*p/sub*/status"):
        try:
            if "state: RUNNING" in f.read_text():
                return True
        except OSError:
            continue
    return runner.run(["pgrep", "-x", "mpv"], check=False, timeout=10).returncode == 0


def busy(runner: core.Runner, seconds: float = 3.0) -> str | None:
    """«playback» — идёт фильм; «download» — сеть сильно занята. Иначе None."""
    if playing(runner):
        return "playback"
    iface = default_iface()
    if iface:
        a = net_bytes(iface)
        time.sleep(seconds)
        if (net_bytes(iface) - a) / max(seconds, 0.1) > core.BUSY_BYTES_PER_SEC:
            return "download"
    return None


def boot_time() -> float:
    try:
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                return float(line.split()[1])
    except (OSError, ValueError):
        pass
    return 0.0


def _fits(freq: str, day: dt.datetime, sch: dict) -> bool:
    return freq == "daily" or (freq == "weekly" and day.weekday() == sch["wday"]) or (freq == "monthly" and day.day == sch["mday"])


def _slot(freq: str, now: dt.datetime, sch: dict, step: int) -> dt.datetime:
    hour, minute = map(int, sch["time"].split(":"))
    day = now.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    if step < 0 and day > now or step > 0 and day <= now:
        day += dt.timedelta(days=step)
    while not _fits(freq, day, sch):
        day += dt.timedelta(days=step)
    return day


def last_slot(freq: str, now: dt.datetime, sch: dict) -> dt.datetime:
    """Последний срок копии, который уже наступил."""
    return _slot(freq, now, sch, -1)


def next_slot(cfg: dict, now: dt.datetime | None = None) -> float | None:
    """Ближайший будущий срок по всем назначениям."""
    now = now or dt.datetime.now()
    used = {f for d in cfg["dests"] for f in d.get("freq", {}).values() if f in core.PERIOD_DAYS}
    return min((_slot(f, now, cfg["schedule"], 1).timestamp() for f in used), default=None)


def plan(cfg: dict, st: dict, now: dt.datetime, present: set[str] | None = None) -> tuple[list[tuple[str, str]], dict[tuple[str, str], float]]:
    """(что копировать сейчас, что пропущено: пара → срок).

    Копия идёт, если к сроку сервер был включён, даже когда её отложил фильм. Если он был выключен, сам он копию не
    догоняет: программы не должны остановиться посреди дня. Лаунчер показывает предупреждение, следующая — в свой срок.

    Начатое и не законченное (going: сбой питания, перезагрузка, пропал интернет или диск) срока не ждёт: программы
    для этого не останавливаются. Настройки и программы в облако досылаются из копии на диске (present — какие диски
    сейчас подключены). Если ради повтора программы пришлось бы остановить, он идёт только во время расписания."""
    due, missed = [], {}
    boot, t, sch = boot_time(), now.timestamp(), cfg["schedule"]
    today = last_slot("daily", now, sch).timestamp()
    present = {d["id"] for d in cfg["dests"]} if present is None else present
    for d in cfg["dests"]:
        s = st["dests"].get(d["id"], {})
        for g in core.GROUPS:
            freq = d.get("freq", {}).get(g, "off")
            if freq not in core.PERIOD_DAYS or (g == "raids" and not content.group_items(g, d["id"])):
                continue
            if g in (s.get("going") or []) and (s.get("error") or {}).get("code") not in core.NEED_USER:
                first = not (s.get("last") or {}).get(g) and not s.get("error")        # самая первая копия срока не ждёт
                if first or night(now, sch) or not needs_stop(cfg, st, (d["id"], g), present):
                    due.append((d["id"], g))
                continue
            at = last_slot(freq, now, sch).timestamp()
            # empty — папок этой группы нет; sent — в облако дослана копия, сделанная раньше
            last = max((s.get(k) or {}).get(g) or 0 for k in ("last", "empty", "sent"))
            if last and (last >= at or at <= st.get("since", 0)):
                continue                                 # сделана, или срок относится к прежнему расписанию
            if s.get("error"):
                if boot <= today + core.LATE_START and t < today + core.RETRY_WINDOW:
                    due.append((d["id"], g))
            elif not last or (s.get("resume") and "going" not in s) or boot <= at + core.LATE_START:
                due.append((d["id"], g))                 # самая первая копия срока не ждёт
            else:
                missed[(d["id"], g)] = at
    return due, missed


def missed_at(cfg: dict, st: dict, now: dt.datetime | None = None) -> float | None:
    return max(plan(cfg, st, now or dt.datetime.now())[1].values(), default=None)


def all_pairs(cfg: dict) -> list[tuple[str, str]]:
    return [(d["id"], g) for d in cfg["dests"] for g in core.GROUPS
            if d.get("freq", {}).get(g, "off") != "off" and (g != "raids" or content.group_items(g, d["id"]))]


# ---------------------------------------------------------------- сеть и продолжение

def lan_cloud(did: str) -> bool:
    """Хранилище в домашней сети (свой WebDAV, SFTP): для него интернет не нужен."""
    try:
        conf = cloud.read_sections(targets.cloud_file(did, "conf").read_text(encoding="utf-8")).get("cloud") or {}
        raw = conf.get("url") or conf.get("endpoint") or conf.get("host") or ""
        host = urllib.parse.urlsplit(raw if "://" in raw else "//" + raw).hostname
        if not host:
            return False
        ip = ipaddress.ip_address(socket.getaddrinfo(host, None)[0][4][0].split("%")[0])
    except (OSError, ValueError, core.BackupError, configparser.Error):
        return False
    return ip.is_loopback or (ip.is_private and default_iface() is not None)


def online(did: str) -> bool:
    """Есть ли сеть до облака. Нет — это не «облако не отвечает»: ждём сеть, не считая попыток."""
    if lan_cloud(did):
        return True
    for host in core.NET_HOSTS:
        try:
            with socket.create_connection(host, timeout=3):
                return True
        except OSError:
            continue
    return False


def dest_state(d: dict) -> str | None:
    """None — всё в порядке, «wait» — ждём сеть или диск, «retry» — пробуем снова, «stuck» — не отвечает после TRIES
    попыток, «user» — без пользователя не исправить."""
    code = (d.get("error") or {}).get("code")
    if not code:
        return None
    if code in core.WAIT_CODES:
        return "wait"
    if code in core.NEED_USER:
        return "user"
    return "stuck" if d.get("tries", 0) >= core.TRIES else "retry"


def note_failure(d: dict, e: core.BackupError, started: float) -> None:
    """Неудача назначения (или восстановления) d. started — когда началась попытка: от него считается пауза."""
    now = time.time()
    if e.code in core.WAIT_CODES:
        d.pop("tries", None)                     # считаем только попытки при работающей сети и подключённом диске
    elif e.code not in core.NEED_USER:
        d["tries"] = d.get("tries", 0) + 1
    d["tried"] = started
    d.setdefault("since", now)
    d["error"] = {**e.detail, "code": e.code, "ts": now}


def clear_failure(d: dict) -> None:
    for k in ("error", "tries", "tried", "since", "told"):
        d.pop(k, None)


def tell(cfg: dict, d: dict, name: str, runner: core.Runner) -> None:
    """ntfy о назначении, когда без пользователя уже не обойтись; об одном и том же — не чаще раза в сутки."""
    state, now = dest_state(d), time.time()
    absent = state == "wait" and d["error"]["code"] == "dest_missing" and now - d.get("since", now) >= core.ABSENT_AFTER
    if state not in ("user", "stuck") and not absent:
        return
    code, told = d["error"]["code"], d.get("told") or {}
    if isinstance(told, dict) and told.get("code") == code and now - told.get("ts", 0) < 86400:
        return
    d["told"] = {"code": code, "ts": now}
    event = "nospace" if code == "no_space" else "error"
    words = "stuck" if state == "stuck" else event
    services.notify(cfg, event, services.text(cfg, words, name), runner)


def may_retry(d: dict, stops: bool = False) -> bool:
    """Прошла ли пауза после неудачи. После перезагрузки сервера пробуем сразу."""
    err = d.get("error")
    if not err:
        return True
    tried = d.get("tried") or err.get("ts", 0)
    if tried < boot_time() and not stops:
        return True
    if stops:
        gap = core.STOP_GAP
    else:
        gap = 0 if err.get("code") in core.WAIT_CODES else core.SLOW_GAP if d.get("tries", 0) >= core.TRIES else core.RETRY_GAP
    return time.time() - tried >= gap


def night(now: dt.datetime, sch: dict) -> bool:
    """Время расписания, когда программы можно остановить ради повтора."""
    today = last_slot("daily", now, sch).timestamp()
    return boot_time() <= today + core.LATE_START and today <= now.timestamp() < today + core.RETRY_WINDOW


def local_source(cfg: dict, st: dict, present: set[str]) -> tuple[str | None, float]:
    """Самая новая копия программ на диске или в своём хранилище, любой давности."""
    ids = [d["id"] for d in cfg["dests"] if not targets.is_cloud(d["id"]) and d["id"] in present] + [core.STAGE]
    ts = {did: ((st["dests"].get(did) or {}).get("last") or {}).get("sys") or 0 for did in ids}
    best = max(ts, key=lambda k: ts[k])
    return (best, ts[best]) if ts[best] else (None, 0)


def owed_source(cfg: dict, st: dict, did: str, present: set[str]) -> str | None:
    """Откуда дослать начатую отправку программ в облако: копия на диске новее той, что в облаке. Её отправка
    ничего не останавливает, даже если самой копии уже несколько дней."""
    d = st["dests"].get(did) or {}
    if "sys" not in (d.get("going") or []):
        return None
    source, ts = local_source(cfg, st, present)
    return source if ts > ((d.get("last") or {}).get("sys") or 0) else None


def needs_stop(cfg: dict, st: dict, pair: tuple[str, str], present: set[str]) -> bool:
    """Придётся ли ради этой пары останавливать программы."""
    did, g = pair
    if g != "sys":
        return False
    return not targets.is_cloud(did) or not (copying.fresh_source(cfg, st, present) or owed_source(cfg, st, did, present))


def pending_pairs(cfg: dict, st: dict) -> list[tuple[str, str]]:
    """Начатое и не законченное: это делает кнопка «Продолжить»."""
    out = []
    for did, g in all_pairs(cfg):
        d = st["dests"].get(did) or {}
        if g in (d.get("going") or []) or (d.get("error") and not d.get("going")):
            out.append((did, g))
    return out


def saved_amount(d: dict, groups: list[str]) -> tuple[int, int]:
    """(сколько уже в копии, из скольких) по незаконченным группам."""
    rows = [(d.get("progress") or {}).get(g) for g in groups]
    rows = [r for r in rows if r and r.get("total")]
    return sum(min(r["done"], r["total"]) for r in rows), sum(r["total"] for r in rows)
