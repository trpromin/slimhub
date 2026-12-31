"""Проверка потоков «ТВ»: сервер пробует открыть каждый поток включённых списков. Не открывшийся убирается из канала,
канал без единого живого потока скрывается. Убранные проверяются снова и возвращаются, если ожили.

    slimhub-tv --check          по расписанию (slimhub-tv-check.timer): только если пришло время
    slimhub-tv --check --now    кнопка «Проверить сейчас»

Итог — ~/.config/slimhub/tv-check.json (права 600: в адресах бывают личные ключи), ход — в $XDG_RUNTIME_DIR.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from slimhub.backuplib import core, planning

from .catalog import safe_url

log = logging.getLogger("slimhub.tv.check")

HOUR = 4                    # «раз в сутки» и «раз в неделю» (по понедельникам) — в 04:00
BEFORE_BACKUP = 2 * 3600
WINDOW = dt.timedelta(hours=2)   # сколько после назначенного времени проверка ещё может начаться
TIMEOUT = 10.0
WORKERS = 8
PER_HOST = 2                # не больше стольких запросов к одному серверу: у платных списков бывает предел соединений
NET_HOSTS = (("1.1.1.1", 443), ("github.com", 443))
PORTS = {"rtmp": 1935, "rtmps": 443, "rtsp": 554}


def _runtime(name: str) -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / name


def progress_path() -> Path:
    return _runtime("slimhub-tv-check.json")


def lock_path() -> Path:
    return _runtime("slimhub-tv-check.lock")


def read_json(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write_json(path: Path, data: dict):
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError as e:
        log.warning("%s не записан: %s", path.name, e)


# ---------- открывается ли поток ----------
def _get(url: str, headers: dict, limit: int) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:     # noqa: S310 — схема проверена safe_url
        final = r.geturl()
        if not safe_url(final, ("http", "https")):
            raise ValueError("переадресация не туда")
        return final, r.read(limit)


def probe(url: str, referrer: str = "", agent: str = "") -> bool:
    """HLS: плейлист → вариант → начало последнего куска. Прочее по HTTP: пришли байты, а не веб-страница.
    rtmp и rtsp: сервер принимает соединение."""
    parts = urlsplit(url)
    host, scheme = parts.hostname or "", parts.scheme.lower()
    if host == "localhost" or host.startswith("127.") or host == "::1":
        return True             # к самому себе по чужому списку не ходим, и убирать такой поток не за что
    try:
        if scheme in PORTS:
            with socket.create_connection((host, parts.port or PORTS[scheme]), timeout=TIMEOUT):
                return True
        headers = {"User-Agent": agent or "Slimhub"}
        if referrer:
            headers["Referer"] = referrer
        for _depth in range(3):
            url = safe_url(url, ("http", "https"))
            if not url:
                return False
            url, data = _get(url, headers, 256 * 1024)
            head = data.lstrip(b"\xef\xbb\xbf \r\n\t")
            if not head.startswith(b"#EXTM3U"):
                return bool(data) and not head[:15].lower().startswith((b"<!doctype", b"<html"))
            lines = head.decode("utf-8", "replace").splitlines()
            uris = [x.strip() for x in lines if x.strip() and not x.startswith("#")]
            if not uris:
                return False
            if any(x.startswith("#EXT-X-STREAM-INF") for x in lines):
                url = urljoin(url, uris[0])
                continue
            segment = safe_url(urljoin(url, uris[-1]), ("http", "https"))
            return bool(segment) and bool(_get(segment, headers, 1024)[1])
        return False
    except Exception:  # noqa: BLE001 — чужие серверы отвечают чем угодно
        return False


def online() -> bool:
    for host in NET_HOSTS:
        try:
            with socket.create_connection(host, timeout=5):
                return True
        except OSError:
            continue
    return False


# ---------- проверка ----------
def targets(lib) -> list[tuple[str, str, list[dict]]]:
    """(страна, канал, потоки) только по включённым спискам."""
    lib.scan()
    out = []
    for cc in sorted(lib.catalog.available()):
        out += [(cc, c["id"], c["streams"]) for c in lib.catalog.channels(cc)]
    return out


def run(lib, path: Path, probe=probe, online=online, progress=lambda i, n: None, now=time.time) -> dict:
    """Проверить все потоки и записать итог. Без сети ничего не убирает: {"error": "net" | "empty"}."""
    old = read_json(path)
    was_dead = set(old.get("dead") or [])

    def fail(code: str) -> dict:
        res = {**old, "tried": now(), "error": code}
        write_json(path, res)
        return res

    if not online():
        return fail("net")
    chans = targets(lib)
    streams = {s["url"]: (s["url"], s["ref"], s["ua"]) for _cc, _id, ss in chans for s in ss}
    if not streams:
        return fail("empty")
    hosts: dict[str, threading.Semaphore] = {}
    guard = threading.Lock()

    def one(item) -> tuple[str, bool]:
        url = item[0]
        with guard:
            sem = hosts.setdefault(urlsplit(url).netloc, threading.Semaphore(PER_HOST))
        with sem:
            return url, probe(*item) or probe(*item)       # вторая попытка: разовый сбой канал не убирает

    failed, total = set(), len(streams)
    progress(0, total)
    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="tv-check") as pool:
        for i, job in enumerate(as_completed([pool.submit(one, x) for x in streams.values()]), 1):
            url, ok = job.result()
            if not ok:
                failed.add(url)
            progress(i, total)
    # Не отвечает почти всё или пропал интернет — это сеть, а не потоки: прежний итог остаётся
    if failed and (not online() or total >= 10 and len(failed) > total * 0.8):
        return fail("net")
    dead = (was_dead - set(streams)) | failed          # выключенные списки не трогаем
    hidden = returned = 0
    for _cc, _cid, ss in chans:
        urls = {s["url"] for s in ss}
        if urls <= failed:
            hidden += 1
        elif urls and urls <= was_dead:
            returned += 1
    t = now()
    res = {"dead": sorted(dead), "at": t, "tried": t, "error": "", "removed": len(failed), "hidden": hidden,
           "returned": returned}
    write_json(path, res)
    return res


# ---------- расписание ----------
def backup_config() -> dict | None:
    """Расписание резервных копий из открытой сводки помощника; None — копии не настроены."""
    pub = core.read_json(core.RUN / "public.json") or {}
    if not pub.get("configured"):
        return None
    cfg = {"dests": pub.get("dests") or [], "schedule": {**core.DEFAULT_SCHEDULE, **(pub.get("schedule") or {})}}
    return cfg if planning.next_slot(cfg) else None


def due(every: str, last: float, now: dt.datetime, backup: dict | None = None) -> bool:
    """Пора ли проверять. last — когда проверяли в прошлый раз (0 — ни разу). Пропущенный срок не догоняется:
    после раскатки или перезагрузки сервера проверка сама не начинается, а ждёт следующего назначенного времени."""
    if every == "backup" and backup:
        after = max(last + BEFORE_BACKUP, now.timestamp())      # только ещё не начавшиеся копии
        slot = planning.next_slot(backup, dt.datetime.fromtimestamp(after))
        return slot is not None and now.timestamp() >= slot - BEFORE_BACKUP
    step = 6 if every == "6h" else 24
    slot = now.replace(hour=HOUR, minute=0, second=0, microsecond=0)
    if slot > now:
        slot -= dt.timedelta(days=1)
    slot += dt.timedelta(hours=(now - slot) // dt.timedelta(hours=step) * step)
    if every == "week" and slot.weekday():
        return False
    return last < slot.timestamp() and now - slot < WINDOW


# ---------- запуск отдельным процессом ----------
def _lock():
    """Открытый и захваченный замок или None: проверка уже идёт."""
    f = open(lock_path(), "a+")     # noqa: SIM115 — держим до конца проверки
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def running() -> dict | None:
    """Ход идущей проверки {i, total, pid} или None."""
    f = _lock()
    if f is not None:
        f.close()
        return None
    p = read_json(progress_path())
    return {"i": p.get("i", 0), "total": p.get("total", 0), "pid": p.get("pid", 0)}


def start():
    subprocess.Popen([sys.executable, "-P", "-m", "slimhub.tv", "--check", "--now"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def stop():
    """Остановить идущую проверку; итог не меняется."""
    p = running()
    if p and p["pid"] > 1:
        try:
            os.kill(p["pid"], 15)
        except OSError:
            pass


def main(argv=None) -> int:
    from .service import Library
    p = argparse.ArgumentParser(prog="slimhub-tv --check")
    p.add_argument("--now", action="store_true", help="проверить сразу, без расписания")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    lib = Library()
    cfg = lib.store.data["check"]
    if not args.now:
        if not cfg["auto"]:
            return 0
        res = read_json(lib.check_path)
        # после неудачи без сети — следующая попытка не раньше чем через час
        if res.get("error") and time.time() - res.get("tried", 0) < 3600:
            return 0
        if not due(cfg["every"], res.get("at", 0), dt.datetime.now(), backup_config()):
            return 0
        # пока идёт эфир или фильм, по расписанию не проверяем: следующий тик таймера
        if planning.playing(core.Runner()):
            return 0
    lock = _lock()
    for _ in range(10):             # running() приложения берёт замок на миг: не принять это за идущую проверку
        if lock is not None:
            break
        time.sleep(0.05)
        lock = _lock()
    if lock is None:
        return 0

    def progress(i, total):
        write_json(progress_path(), {"i": i, "total": total, "pid": os.getpid()})

    try:
        progress(0, 0)
        res = run(lib, lib.check_path, progress=progress)
        log.info("проверка потоков: убрано %s, скрыто каналов %s, ошибка %r", res.get("removed"), res.get("hidden"), res.get("error"))
    finally:
        try:
            progress_path().unlink()
        except OSError:
            pass
        lock.close()
    return 0
