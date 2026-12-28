#!/usr/bin/env python3
"""slimhub-backup — резервные копии настроек, программ и медиатеки (restic) и восстановление из них.

Устанавливается в /usr/local/lib/slimhub-backup/ (root:root) и запускается как /usr/local/sbin/slimhub-backup:
лаунчер — через sudo, расписание — таймером systemd (slimhub-backup.timer, команда tick).

    slimhub-backup scan                 назначения, данные и их размеры, настройки
    slimhub-backup keygen               новый ключ восстановления (до команды setup)
    slimhub-backup setup|edit|remove|settings          настройки (JSON на stdin)
    slimhub-backup key|hide-key         показать ключ / больше не показывать
    slimhub-backup run|restore          долгие операции: идут в фоне, ход — в /run/slimhub-backup/job.json
    slimhub-backup open                 даты копий на диске (JSON на stdin, ключ — для новой установки)
    slimhub-backup vpn-retry            подключить VPN и снять блокировку интернета
    slimhub-backup tick                 расписание, отложенные копии, восстановление после сбоя

Вход в облака — в «Хранилищах» (помощник slimhub-storage, storagectl.py): копии пользуются готовым входом
через общий модуль cloudstore.py, который лежит рядом.

Помощник не доверяет вызывающему: назначения берутся только из своего списка дисков, пути данных заданы здесь,
ключ и параметры передаются через stdin (их не видно в списке процессов). Ошибки — коды BackupError.code,
тексты на языке пользователя подбирает лаунчер. Только стандартная библиотека Python, restic, rclone, nft и docker.
"""
from __future__ import annotations

import argparse
import base64
import configparser
import datetime as dt
import errno
import fcntl
import ipaddress
import json
import os
import pwd
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                # помощник: python3 -I, файл лежит рядом (каталог root)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cloudstore as cloud

BackupError = cloud.StoreError
Runner = cloud.Runner


def _env_path(name: str, default: str) -> Path:
    return Path(os.environ.get(name) or default)


# Пути можно переопределить переменными окружения — так работают тесты; sudo окружение сбрасывает.
ETC = _env_path("SLIMHUB_BACKUP_ETC", "/etc/slimhub-backup")
STATE = _env_path("SLIMHUB_BACKUP_STATE", "/var/lib/slimhub-backup")
RUN = _env_path("SLIMHUB_BACKUP_RUN", "/run/slimhub-backup")
TIPI = _env_path("SLIMHUB_BACKUP_TIPI", "/opt/runtipi")
SLIMHUB_CONFIG = _env_path("SLIMHUB_BACKUP_SLIMHUB_CONFIG", "/etc/slimhub/config.json")
VPN_API = os.environ.get("SLIMHUB_BACKUP_VPN_API") or "http://127.0.0.1:7381/api/vpn"
VPN_UNIT_CGROUP = "system.slice/slimhub-vpn.service"
HELPER = "/usr/local/sbin/slimhub-backup"

REPO_DIR = "slimhub-backup"
RESTIC_HOST = "slimhub"                     # одно имя на всех установках: копии подходят и после переустановки
NFT_TABLE = "slimhub_backup"
GROUPS = ("sys", "photo", "film", "music", "rest", "raids")       # raids — дополнительные массивы /srv/raidN (мастер RAID)
FREQ = ("daily", "weekly", "monthly", "off")
PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}
KEEP_CHOICES = {"daily": (0, 3, 5, 7, 9, 16, 30), "weekly": (0, 1, 2, 4, 8, 16), "monthly": (0, 1, 2, 3, 6)}
DEFAULT_KEEP = {"daily": 7, "weekly": 4, "monthly": 2, "test": True}
EVENTS = ("error", "nospace", "vpn", "missed", "stale", "success")
DEFAULT_EVENTS = {"error": True, "nospace": True, "vpn": True, "missed": True, "stale": True, "success": False}
MEDIA_GROUPS = {"photo": ("data/images",), "film": ("data/movies", "data/shows", "data/tv"), "music": ("data/music",)}
EXTRA_DIR = Path("/srv")
EXTRA_RE = re.compile(r"^raid\d{1,2}$")
RAID_ITEM = re.compile(r"^raid:(raid\d{1,2})$")
RESTORE_DIR = ".slimhub-restore"             # фото и файлы сначала восстанавливаются сюда (в медиатеке, вне data/)
CACHE_DIR = ".slimhub-storage-cache"          # кэш облаков «Хранилищ», если он на диске медиатеки: в копию не идёт
FILESYSTEMS = ("ext2", "ext3", "ext4", "xfs", "btrfs", "ntfs", "exfat", "vfat", "f2fs")
BUSY_BYTES_PER_SEC = 1024 * 1024            # сеть занята сильнее — идёт просмотр с другого устройства или загрузка
DEFAULT_SCHEDULE = {"time": "03:00", "wday": 6, "mday": 1}   # wday: 0 — понедельник; mday: 1…28, чтобы был в каждом месяце
LATE_START = 30 * 60                         # сервер включился не позже чем через столько после срока — копия идёт
RETRY_WINDOW = 4 * 3600                      # после ошибки повторяем только в эти часы после срока: каждый повтор останавливает программы
STAGE = "stage"                              # своё хранилище на системном диске: из него программы уходят в облако
CLOUD_LIMITS = (0, 1024, 2048, 4096)         # прежний формат (КиБ/с, только отправка): переводится в NET_LIMITS
NET_LIMITS = (0, 1, 2, 5, 10, 20, 50)        # МБ/с отдельно для отправки в облако и загрузки из него, 0 — без ограничения
# Прикидка скорости до первых замеров: дальше остаток времени окно считает по настоящей скорости
SPEED_DISK = 100 * 10 ** 6
SPEED_CLOUD = 10 * 10 ** 6
STEP_EST = {"check": 30, "block": 5, "stop": 60, "copy": 120, "start": 90, "vpn": 20, "download": 60, "replace": 30,
            "upload": 300, "keep": 120}
CLOUD_HOURS = 20                             # дольше одна отправка не идёт: ночная копия программ не должна ждать неделю
FRESH_HOURS = 20                             # копия на диске не старше — в облако уходит она, программы не останавливаются
DNS_APPS = re.compile(r"adguard|pi-?hole", re.I)
# Большие группы копируются частями (Restic.in_parts): после обрыва пропадает не больше одной части
PART_FIRST, PART_MIN, PART_MAX = 256 << 20, 64 << 20, 16 << 30
RESTORE_BATCH = 200                          # столько файлов называет одна команда, продолжающая восстановление
PART_SECONDS = 300                           # столько примерно идёт одна часть: объём подстраивается под скорость
CHECK_DAYS, RECHECK_DAYS = 30, 7             # проверка целостности; повреждённую копию перепроверяем чаще
CHECK_CLOUD = 512 << 20                      # столько данных читает из облака одна проверка (не меньше 1/256 копии)
START_TRIES = 12                             # столько проверок расписания подряд запускаем программу, которая не запускается (час)
# Начатое копирование, отправка и восстановление продолжаются сами. Что мешает, решает, как быть:
# WAIT_CODES — нет сети или диска: ждём молча и продолжаем, как только они вернутся, попытки не считаются;
# NEED_USER — повтор не поможет: пользователю говорим сразу, такая копия ждёт своего срока или кнопки «Продолжить»;
# остальное — сеть и диск на месте, но облако (диск) не отвечает: TRIES попыток через 5 минут, после этого
# уведомление, а попытки идут дальше реже.
WAIT_CODES = ("no_network", "dest_missing", "media_offline", "dest_viewed", "cloud_blocked", "interrupted")
NEED_USER = ("no_space", "no_space_stage", "cloud_login", "cloud_hostkey", "wrong_key", "repo_other_key", "repo_unsafe",
             "read_error", "repo_damaged", "dest_storage")
TRIES = 3
RETRY_GAP = 5 * 60 - 30                       # расписание проверяется раз в 5 минут, с точностью до 30 секунд
SLOW_GAP = 30 * 60 - 30                       # после TRIES неудач
STOP_GAP = 3600 - 30                          # повтор, ради которого останавливаются программы
ABSENT_AFTER = 24 * 3600                      # диска копии нет дольше — напоминаем
RESTORE_SYS_AUTO = 24 * 3600                  # настройки и программы сами заменяются не позже чем через столько после запуска
NET_HOSTS = (("1.1.1.1", 443), ("9.9.9.9", 443), ("8.8.8.8", 443))
APP_RE = re.compile(r"^app:(?:[A-Za-z0-9][A-Za-z0-9._-]{0,63}/)?[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
NTFY_RE = re.compile(r"^https://[A-Za-z0-9.-]+(:\d+)?/[A-Za-z0-9_-]{8,64}$")


# ---------------------------------------------------------------- файлы

def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def ensure_run() -> Path:
    """Каталог в /run: лаунчер читает оттуда ход операции и сводку, поэтому он открыт на чтение при любом umask."""
    RUN.mkdir(parents=True, exist_ok=True)
    os.chmod(RUN, 0o755)
    return RUN


def _flush(f) -> None:
    f.flush()
    os.fsync(f.fileno())


def _flush_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path: Path, data, mode: int = 0o600) -> None:
    """Настройки и состояние сразу попадают на диск: по ним после сбоя питания запускаются программы, откатывается
    восстановление и продолжается отправка. /run — память, там ждать нечего."""
    if path.parent == RUN:
        ensure_run()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        if path.parent != RUN:
            _flush(f)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if path.parent != RUN:
        _flush_dir(path.parent)


def write_secret(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")          # mkstemp создаёт файл с правами 0600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text + "\n")
        _flush(f)
    os.replace(tmp, path)
    _flush_dir(path.parent)


def load_config() -> dict | None:
    cfg = read_json(ETC / "config.json")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("dests"), list):
        return None
    cfg["keep"] = {**DEFAULT_KEEP, **(cfg.get("keep") or {})}
    for k, choices in KEEP_CHOICES.items():         # значения прежних версий — к ближайшему из нынешних
        if cfg["keep"][k] not in choices:
            cfg["keep"][k] = min(choices, key=lambda c: (abs(c - int(cfg["keep"][k] or 0)), c))
    cfg["notify"] = {"url": None, **(cfg.get("notify") or {})}
    cfg["notify"]["events"] = {**DEFAULT_EVENTS, **(cfg["notify"].get("events") or {})}
    cfg["limit"] = load_limit(cfg.get("limit"))
    cfg["schedule"] = {**DEFAULT_SCHEDULE, **(cfg.get("schedule") or {})}
    return cfg


def norm_limit(value) -> dict:
    """{"up": МБ/с, "down": МБ/с}. Прежний формат — одно число КиБ/с на отправку."""
    if isinstance(value, dict):
        return {k: value.get(k) if value.get(k) in NET_LIMITS else 0 for k in ("up", "down")}
    if value in CLOUD_LIMITS and value:
        return {"up": min(NET_LIMITS[1:], key=lambda c: abs(c - value / 1024)), "down": 0}
    return {"up": 0, "down": 0}


def load_limit(old=None) -> dict:
    """Ограничение скорости облаков. Лежит отдельно от настроек: оно нужно и восстановлению на новой установке."""
    saved = read_json(ETC / "limit.json")
    return norm_limit(saved if isinstance(saved, dict) else old)


def save_limit(limit: dict) -> None:
    write_json(ETC / "limit.json", norm_limit(limit))


def bwlimit(limit: dict | None) -> str:
    """Для rclone: «отправка:загрузка», off — без ограничения."""
    lim = norm_limit(limit)
    return ":".join(f"{lim[k]}M" if lim[k] else "off" for k in ("up", "down"))


def rc_start() -> dict:
    """Пульт rclone (rc) на время одной долгой команды: только 127.0.0.1, случайный порт, пароль.
    Пароль не попадает в командную строку (её видят все пользователи): rclone берёт его из окружения."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    pw = secrets.token_urlsafe(18)
    write_json(RUN / "rc.json", {"port": port, "user": "slimhub", "pass": pw})
    return {"RCLONE_RC": "true", "RCLONE_RC_ADDR": f"127.0.0.1:{port}", "RCLONE_RC_USER": "slimhub", "RCLONE_RC_PASS": pw}


def rc_stop() -> None:
    (RUN / "rc.json").unlink(missing_ok=True)


def rc_bwlimit(limit: dict) -> bool:
    """Новое ограничение для идущей отправки или загрузки. False — сейчас нечего ограничивать."""
    rc = read_json(RUN / "rc.json")
    if not isinstance(rc, dict) or not rc.get("port"):
        return False
    auth = base64.b64encode(f"{rc['user']}:{rc['pass']}".encode()).decode()
    req = urllib.request.Request(f"http://127.0.0.1:{int(rc['port'])}/core/bwlimit", method="POST",
                                 data=json.dumps({"rate": bwlimit(limit)}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Basic " + auth})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
            return r.status == 200
    except OSError:
        return False


def save_config(cfg: dict) -> None:
    write_json(ETC / "config.json", cfg)
    publish(cfg)


def load_status() -> dict:
    st = read_json(STATE / "status.json") or {}
    st.setdefault("dests", {})
    return st


def save_status(st: dict) -> None:
    write_json(STATE / "status.json", st)
    publish(load_config(), st)


def publish(cfg: dict | None, st: dict | None = None, now: dt.datetime | None = None) -> None:
    """Сводка без секретов — лаунчер читает её без sudo (строка состояния, главный экран копирования)."""
    st = st if st is not None else load_status()
    pub = {"configured": bool(cfg and cfg["dests"]), "dests": [], "blocked": bool(_stopped().get("blocked")),
           "notify": notify_state(cfg),
           "deferred": st.get("deferred"), "pending": bool(st.get("pending")),
           "missed": missed_at(cfg, st, now) if cfg else None}
    present = {d["id"] for d in (cfg or {}).get("dests", [])}
    for d in (cfg or {}).get("dests", []):
        s = st["dests"].get(d["id"], {})
        groups = [g for g in s.get("going") or [] if d.get("freq", {}).get(g, "off") != "off"]
        state = dest_state(s)
        if state == "wait" and s["error"]["code"] == "dest_missing" and time.time() - s.get("since", time.time()) >= ABSENT_AFTER:
            state = "absent"
        # Без ошибки, но ждёт: настройки и программы прерваны, и ради повтора их пришлось бы остановить
        if not state and "sys" in groups and needs_stop(cfg, st, (d["id"], "sys"), present):
            state = "paused"
        done, total = saved_amount(s, groups)
        pub["dests"].append({"id": d["id"], "name": d.get("name"), "kind": d.get("kind"), "freq": d.get("freq", {}),
                             "last": s.get("last"), "error": s.get("error"), "state": state, "going": groups,
                             "done": done, "total": total,
                             "stops": any(needs_stop(cfg, st, (d["id"], g), present) for g in groups)})
    pub["restore"] = restore_info()
    write_json(RUN / "public.json", pub, 0o644)


# ---------------------------------------------------------------- ключ восстановления

def wordlist() -> list[str]:
    return (Path(__file__).resolve().parent / "backup_words.txt").read_text(encoding="utf-8").split()


def new_key() -> str:
    words = wordlist()
    return "-".join(secrets.choice(words) for _ in range(6))           # 66 бит; restic добавляет scrypt


def normalize_key(text: str) -> str:
    """Ввод с пульта: любые разделители и регистр → «слово-слово-…»."""
    return "-".join(re.findall(r"[a-z]+", str(text or "").lower()))


def key_file() -> Path:
    return ETC / "key"


def _children(pid: int) -> list[int]:
    out = []
    for f in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            out += [int(x) for x in f.read_text().split()]
        except (OSError, ValueError):
            pass
    return out


def restic_io(pid: int, field: str = "wchar") -> int | None:
    """Сколько байт записал (wchar) или прочитал (rchar) процесс restic: сам pid или его потомок (timeout → restic)."""
    todo = [pid]
    for _ in range(12):
        if not todo:
            break
        p = todo.pop(0)
        try:
            if Path(f"/proc/{p}/comm").read_text().strip() == "restic":
                for row in Path(f"/proc/{p}/io").read_text().splitlines():
                    k, _, v = row.partition(":")
                    if k == field:
                        return int(v)
                return None
        except (OSError, ValueError):
            continue
        todo += _children(p)
    return None


# ---------------------------------------------------------------- ошибки ввода-вывода

def as_error(e: Exception) -> BackupError:
    """Сбой диска (вынут, переключился в режим «только чтение», не читается) — обычная ошибка назначения с кодом: она
    записывается в состояние и не мешает копиям на остальные места."""
    if isinstance(e, BackupError):
        return e
    if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT):
        return BackupError("no_space")
    if isinstance(e, OSError):
        return BackupError("dest_io", output=e.strerror or str(e)[:200])
    return BackupError("internal", output=str(e)[:200])


# Файл исчез или недоступен по правам — не поломка диска
NOT_DISK = {errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EACCES, errno.EPERM, errno.ETXTBSY, errno.ESTALE}


def unreadable(paths: list[str], limit: float = 600.0) -> str | None:
    """Первый из путей, который диск не отдаёт. restic --json причину не называет, поэтому читаем файл сами.
    Исчезнувший за время копии файл — не ошибка."""
    end = time.monotonic() + limit
    for p in dict.fromkeys(paths):
        try:
            mode = os.lstat(p).st_mode
            if stat.S_ISDIR(mode):
                os.listdir(p)
            elif stat.S_ISREG(mode):
                with open(p, "rb", buffering=0) as f:
                    while f.read(1 << 20):
                        if time.monotonic() > end:
                            return None
        except OSError as e:
            if e.errno not in NOT_DISK:
                return p
    return None


# ---------------------------------------------------------------- диски назначения

def lsblk_nodes(runner: Runner) -> list[dict]:
    r = runner.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,TRAN,FSTYPE,UUID,LABEL,MOUNTPOINTS,RO"],
                   check=False, timeout=30)
    try:
        tree = json.loads(r.stdout or "{}").get("blockdevices") or []
    except ValueError:
        return []
    out: list[dict] = []
    seen: set[str] = set()

    def walk(node, tran, model):
        tran = node.get("tran") or tran
        model = (node.get("model") or "").strip() or model
        n = {**node, "tran": tran, "model": model}
        if n.get("uuid") and n["uuid"] not in seen:      # массив виден под каждым своим диском — берём один раз
            seen.add(n["uuid"])
            out.append(n)
        for ch in node.get("children") or []:
            walk(ch, tran, model)

    for node in tree:
        walk(node, None, "")
    return out


def media_dir() -> Path:
    return TIPI / "media"


MOUNTINFO = Path("/proc/self/mountinfo")
STORAGE_HELPER = "/usr/local/sbin/slimhub-storage"
STORAGE_RUN = "/run/slimhub-storage/"       # здесь диск постоянно подключён «Хранилищами» только для чтения (storagectl.py)
FILES_MNT = "/run/slimhub-files/mnt/"      # здесь USB-диск подключён окном «Файлы» только для чтения (filesctl.py)


FSTAB = Path("/etc/fstab")


def extra_raids() -> dict[str, str]:
    """Дополнительные массивы из fstab: {имя: UUID}."""
    try:
        rows = [ln.split() for ln in FSTAB.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return {}
    return {os.path.basename(f[1]): f[0].partition("=")[2] for f in rows
            if len(f) > 3 and f[0].startswith("UUID=") and os.path.dirname(f[1]) == str(EXTRA_DIR) and EXTRA_RE.match(os.path.basename(f[1]))}


def require_online(paths: list[Path], excl: list[Path] = ()) -> None:
    """Диск из fstab, на котором лежат эти папки, должен быть подключён. Иначе вместо медиатеки скопировалась бы почти
    пустая папка под точкой подключения, а хорошие копии со временем вытеснились бы такими."""
    try:
        rows = [ln.split() for ln in FSTAB.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return
    under = lambda p, top: p == top or top in p.parents      # noqa: E731
    mounted = mount_roots()                                  # не ismount: bind-подключение того же диска он не видит
    for f in rows:
        if len(f) < 4 or f[0].startswith("#") or not f[1].startswith("/") or f[1] == "/" or "noauto" in f[3].split(","):
            continue
        m = Path(re.sub(r"\\([0-7]{3})", lambda x: chr(int(x.group(1), 8)), f[1]))
        if any(under(m, x) for x in excl) or str(m) in mounted:
            continue
        if any(under(p, m) or under(m, p) for p in paths):
            raise BackupError("media_offline", mount=str(m))


def mount_roots() -> dict[str, str]:
    """{точка монтирования: корень внутри файловой системы}. «/» — смонтирована вся ФС, иначе это bind-монтирование
    подпапки (например, папка фильмов того же RAID): lsblk их не различает, а копия в такой подпапке оказалась бы
    среди фильмов и вне исключения из копирования."""
    out: dict[str, str] = {}
    try:
        lines = MOUNTINFO.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        f = line.split(" ")
        if len(f) > 5:
            unesc = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)
            out[unesc(f[4])] = unesc(f[3])
    return out


def candidates(nodes: list[dict]) -> list[dict]:
    """Файловые системы, на которые можно копировать: RAID (md) и диски USB. Системный диск не подходит."""
    out = []
    roots = mount_roots()
    for n in nodes:
        fs = n.get("fstype")
        if fs not in FILESYSTEMS or str(n.get("ro")) in ("1", "True", "true"):
            continue
        mounts = [m for m in n.get("mountpoints") or [] if m]
        if any(m == "/" or m.startswith("/boot") for m in mounts):
            continue
        # Копию кладём в корень файловой системы: подпапки (bind-монтирования) не годятся, при их отсутствии
        # дальше смонтируем всю ФС во временную папку
        whole = [m for m in mounts if roots.get(m, "/") == "/" and not m.startswith((FILES_MNT, STORAGE_RUN))]
        md = str(n.get("type") or "").startswith("raid")
        if md:
            kind = "raid" if str(media_dir()) in mounts else "raid2"
        elif n.get("tran") == "usb":
            kind = "usb"
        else:
            continue
        uuid = str(n["uuid"])
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", uuid):
            continue
        out.append({"id": "fs-" + uuid, "uuid": uuid, "kind": kind, "path": n.get("path"), "fstype": fs,
                    "size": int(n.get("size") or 0), "name": (n.get("label") or n.get("model") or n.get("name") or "").strip(),
                    "device": n.get("name"), "mount": whole[0] if whole else None,
                    **({"viewed": viewed} if (viewed := [m for m in mounts if m.startswith(FILES_MNT)]) else {}),
                    **({"storage": True} if any(m.startswith(STORAGE_RUN) for m in mounts) else {})})
    order = {"raid": 0, "raid2": 1, "usb": 2}
    out.sort(key=lambda d: (order[d["kind"]], d["device"] or ""))
    return out


class Mounted:
    """Подключённая файловая система назначения: уже смонтированная или временно в /run/slimhub-backup/mnt."""

    def __init__(self, dest_id: str, runner: Runner, cands: list[dict] | None = None):
        self.runner = runner
        self.temp: Path | None = None
        cands = cands if cands is not None else candidates(lsblk_nodes(runner))
        self.cand = next((c for c in cands if c["id"] == dest_id), None)
        if not self.cand:
            raise BackupError("dest_missing")

    def __enter__(self) -> Path:
        if self.cand["mount"]:
            return Path(self.cand["mount"])
        if self.cand.get("storage"):                  # хранилище Фильмотеки: ядро держит диск только для чтения
            raise BackupError("dest_storage")
        for m in self.cand.get("viewed") or []:      # открыт в «Файлах» только для чтения: копия так не запишется
            if self.runner.run(["umount", m], check=False, timeout=60).returncode != 0:
                raise BackupError("dest_viewed")
        tmp = RUN / "mnt" / self.cand["uuid"]
        tmp.mkdir(parents=True, exist_ok=True)
        opts = "nosuid,nodev,noexec"
        self.runner.run(["mount", "-o", opts, self.cand["path"], str(tmp)], timeout=120)
        self.temp = tmp
        return tmp

    def __exit__(self, *a):
        if self.temp:
            self.runner.run(["umount", str(self.temp)], check=False, timeout=600)
            try:
                self.temp.rmdir()
            except OSError:
                pass
            self.temp = None


def free_bytes(path: Path) -> int:
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize


def repo_path(mount: Path) -> Path:
    repo = mount / REPO_DIR
    if repo.is_symlink() or (repo.exists() and not repo.is_dir()):
        raise BackupError("repo_unsafe")
    return repo


# ---------------------------------------------------------------- облака
# Вход в облако делают «Хранилища» (storagectl.py); данные входа и запуск rclone — в общем модуле cloudstore.py.

is_cloud = cloud.is_cloud
cloud_file = cloud.cloud_file
list_clouds = cloud.list_clouds


class Place:
    """Место, где лежит копия: диск (подключается на время работы) или облако."""

    def __init__(self, did: str, runner: Runner, cands: list[dict] | None = None):
        self.id, self.runner = did, runner
        self.cloud = is_cloud(did)
        self.mounted = self.remote = self.root = None
        self.env: dict = {}
        if self.cloud:
            self.remote = cloud.Remote(did)
            self.info = self.remote.info
        elif did != STAGE:
            self.mounted = Mounted(did, runner, cands)

    def __enter__(self) -> "Place":
        if self.cloud:
            self.repo = "rclone:cloud:" + (self.info.get("path") or cloud.FOLDER)
            self.env = self.remote.__enter__().env
        elif self.id == STAGE:
            self.root = STATE
            self.repo = STATE / STAGE
        else:
            self.root = self.mounted.__enter__()
            self.repo = repo_path(self.root)
        return self

    def __exit__(self, *a):
        if self.remote:
            self.remote.__exit__()
        if self.mounted:
            self.mounted.__exit__()

    def rclone(self, *args: str, timeout: float = 25) -> subprocess.CompletedProcess:
        return self.remote.rclone(self.runner, *args, timeout=timeout)

    def has_repo(self) -> bool:
        if not self.cloud:
            return (self.repo / "config").is_file()
        return self.remote.has_repo(self.runner)

    def free(self) -> int | None:
        """Свободное место; None — облако его не сообщает."""
        if not self.cloud:
            return free_bytes(self.root)
        return self.remote.free(self.runner)

    def refresh(self) -> dict:
        """Проверяет вход и запоминает место и наличие копии — экран показывает их без обращения к облаку."""
        return self.remote.refresh(self.runner)

    def restic(self, pw: Path | None = None, limit: dict | None = None) -> "Restic":
        return Restic(self.repo, self.runner, pw, place=self, limit=limit if limit is not None else load_limit())


def all_dests(runner: Runner) -> list[dict]:
    return candidates(lsblk_nodes(runner)) + list_clouds()


# ---------------------------------------------------------------- что копируется

def list_apps() -> list[tuple[str, str]]:
    """[(идентификатор, папка app-data)] установленных приложений Runtipi: app-data/<магазин>/<приложение>."""
    base = TIPI / "app-data"
    out = []
    try:
        top = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []
    for p in top:
        if (p / "data").is_dir() or (p / "app.env").is_file():          # прежняя раскладка без магазина
            out.append((f"app:{p.name}", p.name))
            continue
        for q in sorted(x for x in p.iterdir() if x.is_dir() and not x.is_symlink()):
            out.append((f"app:{p.name}/{q.name}", f"{p.name}/{q.name}"))
    return [(i, rel) for i, rel in out if APP_RE.match(i)]


def config_home(cfg: dict | None) -> Path | None:
    uid = (cfg or {}).get("user_uid")
    if not isinstance(uid, int) or uid <= 0:
        return None
    try:
        return Path(pwd.getpwuid(uid).pw_dir)
    except KeyError:
        return None


def slim_paths(cfg: dict | None) -> list[Path]:
    home = config_home(cfg)
    paths = [SLIMHUB_CONFIG, ETC / "config.json"]
    if home:
        paths.append(home / ".config" / "slimhub")
    paths += [TIPI / x for x in (".env", "VERSION", "state", "data", "traefik", "user-config")]
    paths.append(storage_list())
    return paths


def storage_list() -> Path:
    """Список «Хранилищ» без паролей и ключей (его ведёт slimhub-storage). Входы в облака в копию не попадают."""
    return cloud.ETC / cloud.LIST_NAME


def import_storages(data, dest: str, runner: Runner) -> int:
    """Хранилища из копии добавляет их помощник: в облака останется войти снова. Сколько добавлено."""
    if not isinstance(data, dict) or not os.access(STORAGE_HELPER, os.X_OK):
        return 0
    try:
        r = runner.run([STORAGE_HELPER, "import"], check=False, timeout=120, input=json.dumps({"list": data, "dest": dest}))
        res = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (BackupError, ValueError, IndexError):
        res = {}
    if not res.get("ok"):
        print(f"<4>хранилища из копии не добавлены: {res.get('error') or 'нет ответа'}", file=sys.stderr)
    return int(res.get("added") or 0)


def item_paths(item: str, cfg: dict | None) -> tuple[list[Path], list[Path]]:
    """(что копировать, что исключить) для элемента: slim, app:…, photo, film, rest."""
    media = media_dir()
    if item == "slim":
        return slim_paths(cfg), []
    if APP_RE.match(item):
        rel = item[4:]
        if ".." in rel.split("/"):
            raise BackupError("bad_item", item=item)
        return [TIPI / "app-data" / rel, TIPI / "user-config" / rel], []
    if item in MEDIA_GROUPS:
        return [media / p for p in MEDIA_GROUPS[item]], []
    if item == "rest":
        excl = [media / p for ps in MEDIA_GROUPS.values() for p in ps]
        excl += [media / REPO_DIR, media / "lost+found", media / RESTORE_DIR, media / CACHE_DIR]
        excl += [media / "data" / n for n in extra_raids()]           # второй массив, показанный в медиатеке: своя группа
        return [media], excl
    if m := RAID_ITEM.match(item):
        top = EXTRA_DIR / m.group(1)
        return [top], [top / REPO_DIR, top / "lost+found", top / RESTORE_DIR]
    raise BackupError("bad_item", item=item)


def group_items(group: str, dest: str | None = None) -> list[str]:
    """Элементы группы. Массив, на котором лежит сама копия (dest), в неё не входит: там она не защитит."""
    if group == "raids":
        return [f"raid:{n}" for n, uuid in extra_raids().items() if dest != "fs-" + uuid]
    if group == "sys":
        return ["slim"] + [i for i, _ in list_apps()]
    return [group]


def item_group(item: str) -> str:
    return "sys" if item == "slim" or item.startswith("app:") else "raids" if item.startswith("raid:") else item


def tree_size(paths: list[Path], exclude: list[Path] = ()) -> int:
    skip = {str(p) for p in exclude}
    total = 0
    stack = [str(p) for p in paths if os.path.lexists(p) and str(p) not in skip]
    while stack:
        p = stack.pop()
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not os.path.isdir(p) or os.path.islink(p):
            total += st.st_size
            continue
        try:
            with os.scandir(p) as it:
                stack.extend(e.path for e in it if e.path not in skip)
        except OSError:
            continue
    return total


def sizes(cfg: dict | None) -> dict:
    out = {}
    for item in ["slim"] + [i for i, _ in list_apps()] + [*MEDIA_GROUPS, "rest"] + group_items("raids"):
        paths, excl = item_paths(item, cfg)
        out[item] = tree_size(paths, excl)
    write_json(STATE / "sizes.json", {"ts": time.time(), "sizes": out})
    return out


# ---------------------------------------------------------------- restic

class Restic:
    def __init__(self, repo: Path | str, runner: Runner, password_file: Path | None = None, place: Place | None = None,
                 limit: dict | None = None):
        self.repo, self.runner = repo, runner
        self.pw = password_file or key_file()
        self.place, self.limit = place, limit
        self.cloud = bool(place and place.cloud)
        self.deadline = None                 # когда закончить отправку, если она идёт несколькими командами

    def __call__(self, *args: str, check: bool = True, timeout: float | None = None, progress=None) -> subprocess.CompletedProcess:
        """progress(сделано, всего | None) — ход в байтах для долгих команд (backup, copy, restore)."""
        cache = STATE / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        cmd = ["restic", "-r", str(self.repo), "--password-file", str(self.pw), "--cache-dir", str(cache), "--retry-lock", "5m"]
        env = dict(self.place.env) if self.place else {}
        long = args[0] in ("backup", "copy", "restore")
        rc = False
        if self.cloud:
            cmd += ["-o", "rclone.program=rclone", "-o", "rclone.args=serve restic --stdio"]
            # Скорость ограничивает rclone, отдельно отправку и загрузку. Через его пульт (rc) ограничение
            # меняется на ходу: окно «Скорость сети» вызывает команду limit.
            env["RCLONE_BWLIMIT"] = bwlimit(self.limit)
            if long:
                env.update(rc_start())
                rc = True
            if args[0] in ("backup", "copy"):
                # по истечении времени restic сам закрывает копию (SIGINT): отправленное остаётся, в следующий раз — остальное
                cmd = ["timeout", "--foreground", "-s", "INT", "-k", "300", str(self._time_left()), *cmd]
        try:
            if progress and long:
                r = self._watched([*cmd], list(args), env, timeout, progress)
            else:
                r = self.runner.run([*cmd, *args], check=False, timeout=timeout, env=env or None)
        finally:
            if rc:
                rc_stop()
        if self.cloud and r.returncode == 124:
            raise BackupError("cloud_partial")
        if check and r.returncode != 0:
            raise self.error(r)
        return r

    def _time_left(self) -> int:
        if self.deadline is None:
            return CLOUD_HOURS * 3600
        left = int(self.deadline - time.monotonic())
        if left < 60:
            raise BackupError("cloud_partial")
        return left

    def _watched(self, cmd: list[str], args: list[str], env: dict, timeout, progress) -> subprocess.CompletedProcess:
        """backup сообщает ход сам (--json); у copy и restore ход — сколько байт restic уже записал."""
        env["RESTIC_PROGRESS_FPS"] = "0.5"
        line = tick = None
        if args[0] == "backup":
            def line(s: str):
                if '"status"' not in s:
                    return
                m = json.loads(s)
                if m.get("message_type") == "status":
                    progress(int(m.get("bytes_done") or 0), int(m.get("total_bytes") or 0) or None)
        else:
            def tick(pid: int):
                n = restic_io(pid, "wchar")
                if n is not None:
                    progress(n, None)
        return self.runner.watch([*cmd, *args], tick=tick, line=line, timeout=timeout, env=env)

    def error(self, r: subprocess.CompletedProcess) -> BackupError:
        text = (r.stderr or "") + (r.stdout or "")
        if "wrong password" in text:
            return BackupError("wrong_key")
        if "no space left" in text.lower() or "disk quota" in text.lower():
            return BackupError("no_space")
        code = cloud.classify(text) if self.cloud else None
        return BackupError(code or "restic_failed", rc=r.returncode, output=text.strip()[-400:])

    def exists(self) -> bool:
        return self.place.has_repo() if self.place else (Path(self.repo) / "config").is_file()

    def init(self):
        """Создаёт хранилище; существующее проверяет нашим ключом (чужое не трогаем)."""
        if self.exists():
            try:
                self("cat", "config")
            except BackupError as e:
                if e.code == "wrong_key":
                    raise BackupError("repo_other_key")
                raise
            self("unlock", check=False)      # снимает только брошенные блокировки (выключение посреди копии)
            return
        if not self.cloud:
            Path(self.repo).mkdir(mode=0o700, exist_ok=True)
        self("init")

    def copy_from(self, source: "Restic", ids: list[str], progress=None) -> None:
        """Снимки из локального хранилища в это; отправляются только данные, которых здесь ещё нет."""
        self("copy", "--from-repo", str(source.repo), "--from-password-file", str(source.pw), *ids, progress=progress)

    def _tagged(self) -> list[tuple[dict, dict]]:
        r = self("snapshots", "--json", "--no-lock")
        try:
            data = json.loads(r.stdout or "[]") or []
        except ValueError:
            raise BackupError("restic_failed", output="snapshots")
        return [(s, dict(t.split("=", 1) for t in s.get("tags") or [] if "=" in t)) for s in data]

    def snapshots(self) -> list[dict]:
        """Законченные копии. Снимки частей (метка part) сюда не входят: восстанавливать из них нельзя."""
        out = []
        for s, tags in self._tagged():
            item, run = tags.get("item"), tags.get("run")
            if item and run and run.isdigit():
                try:
                    paths, _ = item_paths(item, None)
                except BackupError:
                    continue
                size = tags.get("size") or ""
                out.append({"id": s["id"], "item": item, "run": int(run), "paths": s.get("paths") or [],
                            "size": int(size) if size.isdigit() else None})
        return out

    def parts(self) -> list[dict]:
        return [{"id": s["id"], "item": t["part"], "run": int(t["run"]), "paths": s.get("paths") or []}
                for s, t in self._tagged() if t.get("part") and t.get("run", "").isdigit()]

    def drop_parts(self, keep: set[str]) -> None:
        """Части групп, которые больше не докопируются (группу выключили), держали бы место вечно."""
        ids = [p["id"] for p in self.parts() if item_group(p["item"]) not in keep]
        if ids:
            self("forget", *ids, check=False)

    def left(self, item: str, cfg: dict) -> tuple[list[tuple[str, int]], str | None, list[str]]:
        """(чего ещё нет в копии: файл и размер; последняя часть; все части). Новизна — по времени изменения файла (ctime):
        restic всё равно сверит содержимое, здесь нужна только прикидка, как разделить работу."""
        paths, excl = item_paths(item, cfg)
        full = max((s["run"] for s in self.snapshots() if s["item"] == item), default=0)
        parts = [p for p in self.parts() if p["item"] == item]
        part = max((p for p in parts if p["run"] >= full), key=lambda p: p["run"], default=None)
        have = set(part["paths"]) if part else set()
        skip, todo = {str(p) for p in excl}, []
        stack = [(str(p), False) for p in reversed(paths) if os.path.lexists(p)]
        while stack:
            p, inside = stack.pop()
            if p in skip:
                continue
            inside = inside or p in have
            try:
                s = os.lstat(p)
                if stat.S_ISDIR(s.st_mode):
                    stack += [(os.path.join(p, n), inside) for n in sorted(os.listdir(p), reverse=True)]
                elif s.st_ctime >= max(full, part["run"] if part and inside else 0):
                    todo.append((p, s.st_size))
            except OSError:
                continue
        return todo, part["id"] if part else None, [p["id"] for p in parts]

    def in_parts(self, item: str, cfg: dict, progress=None, saved=None, total: int = 0) -> tuple[str | None, list[str]]:
        """Копирует новое частями, кроме последней: её вместе с готовой копией запишет backup().

        restic сохраняет сделанное, только когда копия закончена, или примерно раз в 10 минут. На медленном или рвущемся
        канале это часы, отправленные заново. Поэтому каждая часть — законченный снимок с меткой part: в нём всё, что
        уже скопировано. Следующая берёт его за основу (--parent) и готовых файлов не читает. Готовая копия части
        заменяет, до неё они ещё и не дают очистке удалить отправленное."""
        todo, base, old = self.left(item, cfg)
        paths, excl = item_paths(item, cfg)
        size = PART_FIRST
        if saved:
            saved(max(0, total - sum(n for _, n in todo)), total)
        while sum(n for _, n in todo) > size * 1.5:
            take = got = 0
            while take < len(todo) and got < size:
                got += todo[take][1]
                take += 1
            if take >= len(todo):
                break
            args = ["backup", "--json", "--host", RESTIC_HOST, "--tag", f"slimhub,part={item},run={int(time.time())}"]
            for p in excl:
                args += ["--exclude", str(p)]
            if base:
                args += ["--parent", base]
            began = time.monotonic()
            with tempfile.NamedTemporaryFile(dir=ensure_run(), prefix="part-") as f:
                f.write(b"".join(os.fsencode(p) + b"\0" for p in without(paths, {p for p, _ in todo[take:]}, excl)))
                f.flush()
                r = self(*args, "--files-from-raw", f.name, check=False, progress=progress)
            if r.returncode not in (0, 3):           # 3 — не всё прочиталось: разберётся последняя, полная копия
                raise self.error(r)
            snap = next((x.get("snapshot_id") for x in _json_lines(r.stdout or "") if x.get("message_type") == "summary"), None)
            if not snap:
                break
            if old:
                self("forget", *old, check=False)
            base, old, todo = str(snap), [str(snap)], todo[take:]
            if saved:
                saved(max(0, total - sum(n for _, n in todo)), total)
            pace = got / max(1.0, time.monotonic() - began) * PART_SECONDS
            size = int(min(PART_MAX, size * 4, max(PART_MIN, pace)))
        return base, old

    def check(self, n: int, of: int) -> None:
        """Целостность хранилища: структура целиком и часть данных n из of, прочитанная и сверенная по контрольным суммам."""
        r = self("check", f"--read-data-subset={n}/{of}", check=False)
        if r.returncode != 0:
            if m := DAMAGED.search(f"{r.stderr or ''}\n{r.stdout or ''}"):
                raise BackupError("repo_damaged", output=m.group(0)[:200])
            raise self.error(r)                      # нет связи, нет места для кэша — о самой копии это ничего не говорит

    def backup(self, item: str, run: int, cfg: dict, progress=None, saved=None) -> bool:
        paths, excl = item_paths(item, cfg)
        have = [str(p) for p in paths if p.exists()]
        if not have:
            return False
        # размер — в метке: экран восстановления узнаёт его сразу, без чтения всего хранилища
        size = tree_size(paths, excl)
        base, parts = None, []
        if item_group(item) != "sys":
            if self.cloud and self.deadline is None:
                self.deadline = time.monotonic() + CLOUD_HOURS * 3600
            if progress:
                progress = steady(progress, size)
            base, parts = self.in_parts(item, cfg, progress, saved, size)
        args = ["backup", "--json", "--host", RESTIC_HOST, "--tag", f"slimhub,item={item},run={run},size={size}"]
        for p in excl:
            args += ["--exclude", str(p)]
        if base:
            args += ["--parent", base]
        r = self(*args, *have, check=False, progress=progress)
        if r.returncode == 3:            # часть файлов не прочиталась: удалены во время копии или не читается диск
            rows = _json_lines(f"{r.stderr or ''}\n{r.stdout or ''}")
            bad = unreadable([str(x["item"]) for x in rows if x.get("message_type") == "error" and x.get("item")])
            if bad:
                self._drop_incomplete(rows, size)
                raise BackupError("read_error", item=bad)
        elif r.returncode != 0:
            raise self.error(r)
        if parts:
            self("forget", *parts, check=False)
        return True

    def _drop_incomplete(self, rows: list[dict], size: int) -> None:
        """Диск отвалился посреди копии, в снимок попала только часть файлов: восстанавливать из него нечего. Если не
        прочиталось лишь несколько файлов, снимок остаётся."""
        s = next((x for x in rows if x.get("message_type") == "summary"), {})
        done = int(s.get("total_bytes_processed") or 0)
        if s.get("snapshot_id") and (not done or done < size * 0.9):
            self("forget", str(s["snapshot_id"]), check=False)

    def restore_missing(self, snap: str, target: Path, total: int, meter: "Meter") -> None:
        """Продолжает оборванное восстановление: готовые файлы (совпали размер и время) заново не скачиваются.
        restic ставит время файла после содержимого, поэтому недописанный файл по времени не совпадёт."""
        r = self("ls", "--json", "--no-lock", snap)
        nodes = [x for x in _json_lines(r.stdout or "") if x.get("struct_type") == "node" and x.get("path")]
        parents = {os.path.dirname(x["path"]) for x in nodes}
        todo, sizes_ = [], {}
        for x in nodes:
            if x.get("type") == "dir" and x["path"] in parents:
                continue                                 # непустую папку создадут её файлы
            have = str(target) + x["path"]
            if restored(have, x):
                continue
            if x.get("type") == "file" and os.path.isfile(have) and not os.path.islink(have):
                os.unlink(have)
            todo.append(x["path"])
            sizes_[x["path"]] = int(x.get("size") or 0)
        done = max(0, total - sum(sizes_.values()))      # уже скачанное
        cb, end = meter.part(done)
        cb(done)
        end()
        for i in range(0, len(todo), RESTORE_BATCH):
            batch = todo[i:i + RESTORE_BATCH]
            args = [a for path in batch for a in ("--include", re.sub(r"([\\*?\[])", r"\\\1", path))]
            cb, end = meter.part(sum(sizes_[x] for x in batch))
            self("restore", snap, "--target", str(target), *args, progress=cb)
            end()

    def size_of(self, snap: dict) -> int:
        return snap["size"] if snap.get("size") is not None else self.restore_size([snap["id"]])

    def restore_size(self, ids: list[str]) -> int:
        if not ids:
            return 0
        r = self("stats", "--json", "--no-lock", "--mode", "restore-size", *ids)
        try:
            return int(json.loads(r.stdout or "{}").get("total_size") or 0)
        except ValueError:
            return 0


# Так restic check сообщает о повреждении. Обрыв связи во время проверки тоже кончается словами «repository contains errors»
DAMAGED = re.compile(r"pack [0-9a-f]{8,}: (?:does not exist|unexpected file size)[^\n]*|Pack ID does not match[^\n]*|repository is damaged|"
                     r"[^\n]*ciphertext verification failed|[^\n]*(?:hash|ID) (?:mismatch|does not match)[^\n]*|"
                     r"[^\n]*not (?:found in|contained in) (?:the )?index[^\n]*", re.I)


def restored(path: str, node: dict) -> bool:
    """Уже восстановлено: то, что лежит по этому пути, совпадает с записью restic ls."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if node.get("type") != "file":
        return True
    m = re.match(r"(.*?T\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)$", str(node.get("mtime")))
    if not m or not stat.S_ISREG(st.st_mode) or st.st_size != int(node.get("size") or 0):
        return False
    t = dt.datetime.fromisoformat(m[1] + (m[2] or "")[:7] + ("+00:00" if m[3] == "Z" else m[3])).timestamp()
    return abs(st.st_mtime - t) < 0.001


def without(paths: list[Path], later: set[str], excl: list[Path] = ()) -> list[str]:
    """Что передать restic, чтобы скопировать всё, кроме later: папки, где откладывать нечего, — целиком."""
    skip, open_dirs = later | {str(p) for p in excl}, set()
    for f in skip:
        while (f := os.path.dirname(f)) not in open_dirs:
            open_dirs.add(f)
    out, stack = [], [str(p) for p in paths if os.path.lexists(p)]
    while stack:
        p = stack.pop()
        if p in skip:
            continue
        if p in open_dirs and os.path.isdir(p) and not os.path.islink(p):
            try:
                stack += [os.path.join(p, n) for n in os.listdir(p)]
            except OSError:
                continue
        else:
            out.append(p)
    return sorted(out)


def steady(progress, size: int):
    """Каждая часть считает байты заново, начиная с уже готовых. На экране ход не должен прыгать назад."""
    top = [0]

    def cb(done: int, total: int | None = None):
        top[0] = max(top[0], done)
        progress(top[0], max(size, total or 0) or None)
    return cb


def _json_lines(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def forget_args(keep: dict) -> list[str]:
    """Политика хранения. --keep-monthly 1 оставил бы только текущий месяц, поэтому прошлые месяцы — на один больше."""
    args = ["--keep-last", "1"]
    if keep.get("daily"):
        args += ["--keep-daily", str(keep["daily"])]
    if keep.get("weekly"):
        args += ["--keep-weekly", str(keep["weekly"])]
    if keep.get("monthly"):
        args += ["--keep-monthly", str(keep["monthly"] + 1)]
    return args


# ---------------------------------------------------------------- программы (Docker)

def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _stopped() -> dict:
    d = read_json(STATE / "stopped.json") or {}
    if d.get("blocked") and d.get("boot") != boot_id():
        d["blocked"] = False                 # после перезагрузки правил nftables уже нет
    return d


def _set_stopped(**kw) -> None:
    d = _stopped()
    d.update(kw)
    write_json(STATE / "stopped.json", d)


def runtipi_containers(runner: Runner, skip: re.Pattern | None = None) -> list[str]:
    """Работающие контейнеры Runtipi (его службы и приложения); чужие контейнеры не трогаем."""
    if not shutil.which("docker"):
        return []
    fmt = '{{.ID}}|{{.Names}}|{{.Label "runtipi.managed"}}|{{.Label "com.docker.compose.project.working_dir"}}'
    r = runner.run(["docker", "ps", "--no-trunc", "--format", fmt], timeout=60)
    out = []
    for line in r.stdout.splitlines():
        f = line.split("|")
        if len(f) != 4:
            continue
        cid, name, managed, wd = f
        if skip and skip.search(name):
            continue
        if managed == "true" or name.startswith("runtipi") or wd == str(TIPI) or wd.startswith(str(TIPI) + "/"):
            db = 0 if re.search(r"db|postgres|redis|mariadb|mysql|mongo|valkey", name) else 1
            out.append((db, name, cid))
    return [c for _, _, c in sorted(out)]           # базы первыми — так же и запускаем


def stop_apps(runner: Runner, keep_dns: bool = False) -> list[str]:
    ids = runtipi_containers(runner, DNS_APPS if keep_dns else None)
    if ids:
        # запоминаем до остановки: после сбоя tick запустит их снова (и те, что не запустились в прошлый раз)
        _set_stopped(containers=[c for c in _stopped().get("containers") or [] if c not in ids] + ids)
        runner.run(["docker", "stop", "-t", "60", *reversed(ids)], timeout=900)
    return ids


def start_apps(runner: Runner) -> list[str]:
    """Запускает остановленные программы. Не запустившиеся остаются в списке, их снова запустит проверка расписания:
    Docker мог быть выключен (сервер завершал работу, мастер RAID остановил службы). Сколько раз Docker ответил отказом,
    считается для каждой программы: дольше START_TRIES проверок не пробуем."""
    s = _stopped()
    ids, tries = list(s.get("containers") or []), dict(s.get("tries") or {})
    failed, left = [], []
    down = False
    for cid in ids:
        if down:
            failed.append(cid)
            left.append(cid)
            continue
        try:
            r = runner.run(["docker", "start", cid], check=False, timeout=300)
            rc, why = r.returncode, (r.stderr or "").lower()
        except BackupError as e:                         # не ответил за отведённое время
            rc, why = 1, e.code
        if rc == 0 or "no such container" in why:        # удалена, пока шла копия, — запускать нечего
            tries.pop(cid, None)
            continue
        failed.append(cid)
        if "docker daemon" in why or why == "command_missing":
            down = True                                  # Docker не работает: остальные тоже не запустятся
        else:
            tries[cid] = tries.get(cid, 0) + 1
        if tries.get(cid, 0) < START_TRIES:
            left.append(cid)
    _set_stopped(containers=left, tries={c: n for c, n in tries.items() if c in left})
    return failed


# ---------------------------------------------------------------- VPN и блокировка интернета

def vpn_request(body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(VPN_API, data=data, headers={"Content-Type": "application/json"} if data else {},
                                 method="POST" if data else "GET")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}


def vpn_connected() -> bool:
    return vpn_request().get("state") == "connected"


def cgroup_of(pid: str) -> str | None:
    try:
        for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
            if line.startswith("0::/") and len(line) > 4:
                return line[4:]
    except OSError:
        pass
    return None


def vpn_cgroups(runner: Runner) -> list[str]:
    found = []
    r = runner.run(["pgrep", "-f", "adguardvpn"], check=False, timeout=10)
    for pid in r.stdout.split():
        cg = cgroup_of(pid)
        if cg:
            found.append(cg)
    found.append(VPN_UNIT_CGROUP)
    return [c for i, c in enumerate(found)
            if c not in found[:i] and re.fullmatch(r"[A-Za-z0-9_.@\\:/-]+", c) and Path("/sys/fs/cgroup", c).is_dir()]


def local_networks(runner: Runner) -> tuple[list[str], list[str]]:
    """Подсети, подключённые напрямую (кроме туннелей): домашняя сеть и сети Docker."""
    v4, v6 = [], []
    for fam, out in (("-4", v4), ("-6", v6)):
        r = runner.run(["ip", "-j", fam, "route", "show"], check=False, timeout=10)
        try:
            routes = json.loads(r.stdout or "[]")
        except ValueError:
            continue
        for x in routes:
            dst, dev = x.get("dst") or "", x.get("dev") or ""
            if dst == "default" or x.get("gateway") or "/" not in dst or re.match(r"tun|tap|wg|utun|ppp", dev):
                continue
            if int(dst.split("/")[1]) >= (8 if fam == "-4" else 32) and re.fullmatch(r"[0-9a-fA-F.:/]+", dst):
                out.append(dst)
    return v4, v6


def block_rules(cgroups: list[str], v4: list[str], v6: list[str]) -> str:
    """Правила nftables: наружу — только сама VPN; домашняя сеть, пульт и Docker работают."""
    nets4 = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "224.0.0.0/4",
             "255.255.255.255"]
    nets4 += [n for n in v4 if not _inside(n, nets4)]
    nets6 = ["::1", "fe80::/10", "fc00::/7", "ff00::/8"]
    nets6 += [n for n in v6 if not _inside(n, nets6)]
    lan = f"    ip daddr {{ {', '.join(nets4)} }} accept\n    ip6 daddr {{ {', '.join(nets6)} }} accept\n"
    allow = "".join(f'    socket cgroupv2 level {len(c.split("/"))} "{c}" accept\n' for c in cgroups)
    return (f"table inet {NFT_TABLE}\ndelete table inet {NFT_TABLE}\ntable inet {NFT_TABLE} {{\n"
            "  chain output {\n    type filter hook output priority 0; policy accept;\n"
            f'    oifname "lo" accept\n{lan}{allow}    counter reject\n  }}\n'
            "  chain forward {\n    type filter hook forward priority 0; policy accept;\n"
            f"{lan}    counter reject\n  }}\n}}\n")


def _inside(net: str, nets: list[str]) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_network(net, strict=False)
        return any(a.version == b.version and a.subnet_of(b)
                   for b in (ipaddress.ip_network(x, strict=False) for x in nets))
    except ValueError:
        return True                                  # непонятную запись в правила не добавляем


def block_internet(runner: Runner, also_self: bool = False) -> None:
    cg = vpn_cgroups(runner)
    if also_self:                                    # для уведомления ntfy — единственное исключение
        own = cgroup_of("self")
        if own:
            cg.append(own)
    v4, v6 = local_networks(runner)
    runner.run(["nft", "-f", "-"], input=block_rules(cg, v4, v6), timeout=30)
    _set_stopped(blocked=True, boot=boot_id())


def unblock_internet(runner: Runner) -> None:
    runner.run(["nft", "delete", "table", "inet", NFT_TABLE], check=False, timeout=30)
    _set_stopped(blocked=False)
    publish(load_config())


def reconnect_vpn(runner: Runner, wait: float | None = None) -> bool:
    """Ждёт VPN и только после этого снимает блокировку. False — блокировка остаётся."""
    wait = float(os.environ.get("SLIMHUB_BACKUP_VPN_WAIT") or 120) if wait is None else wait
    end = time.monotonic() + wait
    asked = False
    while True:
        if vpn_connected():
            unblock_internet(runner)
            return True
        if not asked:
            vpn_request({"action": "connect"})
            asked = True
        if time.monotonic() >= end:
            return False
        time.sleep(min(5.0, max(wait / 4, 0.2)))


# ---------------------------------------------------------------- уведомления

NOTIFY_LOG_KEEP = 20


def notify_state(cfg: dict | None) -> str:
    """Для строки «Уведомления» в настройках: on — включены, off — были включены и выключены, none — не настроены."""
    n = (cfg or {}).get("notify") or {}
    return "on" if n.get("url") else "off" if n.get("ever") else "none"


def notify_log() -> list[dict]:
    log = read_json(STATE / "notify.json") or []
    return [x for x in log if isinstance(x, dict)][-NOTIFY_LOG_KEEP:]


def _log_notify(event: str, text: str, sent: bool) -> None:
    """Последние отправленные уведомления: их показывает окно «Уведомления»."""
    try:
        write_json(STATE / "notify.json", (notify_log() + [{"ts": int(time.time()), "event": event, "text": text, "sent": sent}])[-NOTIFY_LOG_KEEP:])
    except OSError:
        pass


def notify(cfg: dict | None, event: str, text: str, runner: Runner) -> None:
    n = (cfg or {}).get("notify") or {}
    url = n.get("url")
    if not url or not NTFY_RE.match(url) or not (n.get("events") or {}).get(event):
        return
    blocked = _stopped().get("blocked")
    sent = False
    try:
        if blocked:
            block_internet(runner, also_self=True)
        req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST", headers={"Title": "Slimhub"})
        urllib.request.urlopen(req, timeout=20).close()
        sent = True
    except (OSError, ValueError, BackupError):
        pass
    finally:
        if blocked:
            try:
                block_internet(runner)
            except BackupError:
                pass
        _log_notify(event, text, sent)


# Тексты уведомлений: помощник ставится отдельно от лаунчера, поэтому свои, на языке из настроек.
TEXTS = {
    "ru": {"error": "Копия не удалась: {x}", "nospace": "Не хватает места для копии: {x}",
           "vpn": "VPN не подключился после копии. Интернет на сервере заблокирован.",
           "missed": "Копия не сделана: сервер был выключен.",
           "restore": "Восстановление прервалось. Запустите его снова.",
           "stuck": "Облако или диск копии не отвечает: {x}. Попытки продолжаются.",
           "stale": "Копии давно не было: {x}", "success": "Копия готова: {x}"},
    "de": {"error": "Sicherung fehlgeschlagen: {x}", "nospace": "Nicht genug Platz für die Sicherung: {x}",
           "vpn": "VPN wurde nach der Sicherung nicht verbunden. Das Internet des Servers ist gesperrt.",
           "missed": "Sicherung nicht erstellt: Der Server war ausgeschaltet.",
           "restore": "Die Wiederherstellung wurde unterbrochen. Starten Sie sie erneut.",
           "stuck": "Cloud oder Sicherungsdatenträger antwortet nicht: {x}. Es wird weiter versucht.",
           "stale": "Seit längerem keine Sicherung: {x}", "success": "Sicherung fertig: {x}"},
    "en": {"error": "Backup failed: {x}", "nospace": "Not enough space for the backup: {x}",
           "vpn": "VPN did not reconnect after the backup. The server's internet access is blocked.",
           "missed": "Backup not made: the server was switched off.",
           "restore": "The restore was interrupted. Start it again.",
           "stuck": "The backup cloud or drive is not responding: {x}. Retrying.",
           "stale": "No backup for a while: {x}", "success": "Backup finished: {x}"},
}


def text(cfg: dict | None, event: str, x: str = "") -> str:
    return TEXTS.get((cfg or {}).get("language"), TEXTS["en"])[event].format(x=x)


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


def playing(runner: Runner) -> bool:
    """Идёт ли что-то на телевизоре: играет звуковой выход (любой плеер, в том числе браузер) или запущен mpv."""
    for f in ASOUND.glob("card*/pcm*p/sub*/status"):
        try:
            if "state: RUNNING" in f.read_text():
                return True
        except OSError:
            continue
    return runner.run(["pgrep", "-x", "mpv"], check=False, timeout=10).returncode == 0


def busy(runner: Runner, seconds: float = 3.0) -> str | None:
    """«playback» — идёт фильм; «download» — сеть сильно занята. Иначе None."""
    if playing(runner):
        return "playback"
    iface = default_iface()
    if iface:
        a = net_bytes(iface)
        time.sleep(seconds)
        if (net_bytes(iface) - a) / max(seconds, 0.1) > BUSY_BYTES_PER_SEC:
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
    used = {f for d in cfg["dests"] for f in d.get("freq", {}).values() if f in PERIOD_DAYS}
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
        for g in GROUPS:
            freq = d.get("freq", {}).get(g, "off")
            if freq not in PERIOD_DAYS or (g == "raids" and not group_items(g, d["id"])):
                continue
            if g in (s.get("going") or []) and (s.get("error") or {}).get("code") not in NEED_USER:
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
                if boot <= today + LATE_START and t < today + RETRY_WINDOW:
                    due.append((d["id"], g))
            elif not last or (s.get("resume") and "going" not in s) or boot <= at + LATE_START:
                due.append((d["id"], g))                 # самая первая копия срока не ждёт
            else:
                missed[(d["id"], g)] = at
    return due, missed


def missed_at(cfg: dict, st: dict, now: dt.datetime | None = None) -> float | None:
    return max(plan(cfg, st, now or dt.datetime.now())[1].values(), default=None)


# ---------------------------------------------------------------- сеть и продолжение

def lan_cloud(did: str) -> bool:
    """Хранилище в домашней сети (свой WebDAV, SFTP): для него интернет не нужен."""
    try:
        conf = cloud.read_sections(cloud_file(did, "conf").read_text(encoding="utf-8")).get("cloud") or {}
        raw = conf.get("url") or conf.get("endpoint") or conf.get("host") or ""
        host = urllib.parse.urlsplit(raw if "://" in raw else "//" + raw).hostname
        if not host:
            return False
        ip = ipaddress.ip_address(socket.getaddrinfo(host, None)[0][4][0].split("%")[0])
    except (OSError, ValueError, BackupError, configparser.Error):
        return False
    return ip.is_loopback or (ip.is_private and default_iface() is not None)


def online(did: str) -> bool:
    """Есть ли сеть до облака. Нет — это не «облако не отвечает»: ждём сеть, не считая попыток."""
    if lan_cloud(did):
        return True
    for host in NET_HOSTS:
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
    if code in WAIT_CODES:
        return "wait"
    if code in NEED_USER:
        return "user"
    return "stuck" if d.get("tries", 0) >= TRIES else "retry"


def note_failure(d: dict, e: BackupError, started: float) -> None:
    """Неудача назначения (или восстановления) d. started — когда началась попытка: от него считается пауза."""
    now = time.time()
    if e.code in WAIT_CODES:
        d.pop("tries", None)                     # считаем только попытки при работающей сети и подключённом диске
    elif e.code not in NEED_USER:
        d["tries"] = d.get("tries", 0) + 1
    d["tried"] = started
    d.setdefault("since", now)
    d["error"] = {**e.detail, "code": e.code, "ts": now}


def clear_failure(d: dict) -> None:
    for k in ("error", "tries", "tried", "since", "told"):
        d.pop(k, None)


def tell(cfg: dict, d: dict, name: str, runner: Runner) -> None:
    """ntfy о назначении, когда без пользователя уже не обойтись; об одном и том же — не чаще раза в сутки."""
    state, now = dest_state(d), time.time()
    absent = state == "wait" and d["error"]["code"] == "dest_missing" and now - d.get("since", now) >= ABSENT_AFTER
    if state not in ("user", "stuck") and not absent:
        return
    code, told = d["error"]["code"], d.get("told") or {}
    if isinstance(told, dict) and told.get("code") == code and now - told.get("ts", 0) < 86400:
        return
    d["told"] = {"code": code, "ts": now}
    event = "nospace" if code == "no_space" else "error"
    words = "stuck" if state == "stuck" else event
    notify(cfg, event, text(cfg, words, name), runner)


def may_retry(d: dict, stops: bool = False) -> bool:
    """Прошла ли пауза после неудачи. После перезагрузки сервера пробуем сразу."""
    err = d.get("error")
    if not err:
        return True
    tried = d.get("tried") or err.get("ts", 0)
    if tried < boot_time() and not stops:
        return True
    if stops:
        gap = STOP_GAP
    else:
        gap = 0 if err.get("code") in WAIT_CODES else SLOW_GAP if d.get("tries", 0) >= TRIES else RETRY_GAP
    return time.time() - tried >= gap


def night(now: dt.datetime, sch: dict) -> bool:
    """Время расписания, когда программы можно остановить ради повтора."""
    today = last_slot("daily", now, sch).timestamp()
    return boot_time() <= today + LATE_START and today <= now.timestamp() < today + RETRY_WINDOW


def local_source(cfg: dict, st: dict, present: set[str]) -> tuple[str | None, float]:
    """Самая новая копия программ на диске или в своём хранилище, любой давности."""
    ids = [d["id"] for d in cfg["dests"] if not is_cloud(d["id"]) and d["id"] in present] + [STAGE]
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
    return not is_cloud(did) or not (fresh_source(cfg, st, present) or owed_source(cfg, st, did, present))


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


# ---------------------------------------------------------------- ход операции

class Job:
    """Ход операции для окна (job.json). steps — первая часть: пока она идёт, программы могут быть остановлены
    и окно не закрывается. bg — фоновая часть (большие файлы, фото, фильмы, музыка): state уже done, bgActive.

    У этапа: est — прикидка в секундах; unit "s" (только время) или "B" (байты: done из total). Остаток времени окно
    считает само по настоящей скорости; started — когда этап начался."""
    SAVE_EVERY = 2.0

    def __init__(self, kind: str, steps: list, bg: list | None = None, limit: dict | None = None):
        self.data = {"kind": kind, "state": "running", "steps": [self._item(s) for s in steps],
                     "bg": [self._item(s) for s in bg or []], "bgActive": False, "limit": norm_limit(limit),
                     "started": time.time(), "finished": None, "error": None, "result": None, "pid": os.getpid()}
        self.saved = 0.0
        self.save()

    @staticmethod
    def _item(s) -> dict:
        x = {"id": s, "status": "wait"} if isinstance(s, str) else {"status": "wait", **s}
        x.setdefault("unit", "s")
        x.setdefault("est", STEP_EST.get(x["id"].split(":")[0], 60))
        x["est"] = max(1, int(x["est"]))
        x.setdefault("done", 0)
        x.setdefault("total", x["est"] if x["unit"] == "s" else 0)
        return x

    def save(self):
        self.saved = time.monotonic()
        write_json(RUN / "job.json", self.data, 0o644)

    def _list(self, sid: str) -> list:
        return self.data["steps"] if any(s["id"] == sid for s in self.data["steps"]) else self.data["bg"]

    def find(self, sid: str) -> dict | None:
        return next((s for s in self.data["steps"] + self.data["bg"] if s["id"] == sid), None)

    def step(self, sid: str, status: str = "run"):
        for s in self._list(sid):
            if status == "run" and s["status"] == "run":
                s["status"] = "ok"
            if s["id"] == sid:
                s["status"] = status
                if status == "run":
                    s["started"] = time.time()
        self.save()

    def plan(self, sid: str, **kw):
        """Уточнить этап: сколько байт, прикидка времени, облако."""
        x = self.find(sid)
        if x:
            x.update(kw)
            if x["unit"] == "s" and "est" in kw:
                x["total"] = x["est"]
            self.save()

    def set_bg(self, items: list):
        self.data["bg"] = [self._item(s) for s in items]
        self.save()

    def progress(self, sid: str, done: int, total: int | None = None):
        x = self.find(sid)
        if not x:
            return
        x["done"] = int(done)
        if total:
            x["total"] = int(total)
        if x["total"] < x["done"]:
            x["total"] = x["done"]
        if time.monotonic() - self.saved >= self.SAVE_EVERY:
            self.save()

    def drop(self, *ids: str):
        """Этапы, которые не понадобились."""
        for k in ("steps", "bg"):
            self.data[k] = [s for s in self.data[k] if s["id"] not in ids]
        self.save()

    def background(self, result: dict | None = None):
        """Первая часть позади: программы работают, окно можно закрыть, дальше — фон."""
        for s in self.data["steps"]:
            if s["status"] in ("run", "wait"):
                s["status"] = "ok"
        self.data.update(state="done", bgActive=any(s["status"] == "wait" for s in self.data["bg"]))
        if result is not None:
            self.data["result"] = result
        self.save()

    def finish(self, result: dict | None = None):
        for s in self.data["steps"] + self.data["bg"]:
            if s["status"] in ("run", "wait"):
                s["status"] = "ok"
        self.data.update(state="done", bgActive=False, finished=time.time(), result=result)
        self.save()

    def fail(self, err: BackupError, result: dict | None = None):
        for s in self.data["steps"] + self.data["bg"]:
            if s["status"] == "run":
                s["status"] = "error"
        self.data.update(state="error", bgActive=False, finished=time.time(), error=err.as_dict(), result=result)
        self.save()


class Meter:
    """Ход этапа из нескольких команд restic: сделанное прошлыми командами плюс текущая."""

    def __init__(self, job: Job, sid: str, total: int = 0, seen=None):
        self.job, self.sid, self.base, self.total, self.seen = job, sid, 0, total, seen

    def part(self, planned: int):
        """Обратный вызов для одной команды (planned — её объём) и функция «команда закончилась»."""
        start, seen = self.base, [max(0, int(planned or 0))]

        def cb(done: int, total: int | None = None):
            if total:
                seen[0] = total
            self.job.progress(self.sid, start + min(done, seen[0] or done), max(self.total, start + seen[0]))
            if self.seen:
                self.seen(self.job.find(self.sid)["done"])

        def end():
            self.base = start + seen[0]
            self.job.progress(self.sid, self.base, max(self.total, self.base))
        return cb, end


class Lock:
    """Одновременно идёт одна операция."""

    def __init__(self):
        self.f = open(ensure_run() / "lock", "w")

    def acquire(self, wait: int = 0):
        for left in range(wait, -1, -1):
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if not left:
                    raise BackupError("busy")
                time.sleep(1)

    def release(self):
        fcntl.flock(self.f, fcntl.LOCK_UN)


# ---------------------------------------------------------------- копирование

def recover(runner: Runner, show: bool = True) -> None:
    """После сбоя или выключения: вернуть прежнее, если восстановление оборвалось посреди замены, запустить остановленные
    программы, снять блокировку, если VPN уже есть. Вызывается под замком: других операций сейчас нет.
    show=False — уже начинается новая операция, сообщать о прошлой в её окне не нужно."""
    s = _stopped()
    if undo_restore() and s.get("containers"):
        start_apps(runner)
    if s.get("blocked") and vpn_connected():
        unblock_internet(runner)
    report_broken_restore(runner, show)


def fresh_source(cfg: dict, st: dict, present: set[str]) -> str | None:
    """Недавняя копия программ на диске (или в своём хранилище): в облако можно отправить её, ничего не останавливая."""
    ids = [d["id"] for d in cfg["dests"] if not is_cloud(d["id"]) and d["id"] in present] + [STAGE]
    ok = {did: ((st["dests"].get(did) or {}).get("last") or {}).get("sys") or 0 for did in ids}
    best = max(ok, key=lambda k: ok[k])
    return best if time.time() - ok[best] < FRESH_HOURS * 3600 else None


def cached_sizes() -> dict:
    """Размеры элементов из последнего подсчёта (sizes.json): для прикидки времени, точный объём сообщает restic."""
    return (read_json(STATE / "sizes.json") or {}).get("sizes") or {}


def group_bytes(sz: dict, group: str) -> int:
    return sum(v or 0 for k, v in sz.items() if _group_of(k) == group)


def _group_of(item: str) -> str | None:
    try:
        return item_group(item)
    except BackupError:
        return None


def speed_of(did: str, limit: dict, way: str = "up") -> float:
    """Прикидка скорости до первых замеров: облако — по ограничению, иначе SPEED_CLOUD; диск — SPEED_DISK."""
    if not is_cloud(did):
        return SPEED_DISK
    return (limit.get(way) or 0) * 10 ** 6 or SPEED_CLOUD


def run_backup(cfg: dict, pairs: list[tuple[str, str]], runner: Runner, reuse: bool = False, resume: bool = False) -> dict:
    """Копирует пары (назначение, группа). Ошибка одного назначения не отменяет остальные.

    В облако настройки и программы уходят не напрямую: пока программы остановлены, интернет может быть заблокирован,
    а отправка идёт часами. Поэтому сначала копия на диск (RAID, USB или своё хранилище), затем, при работающих
    программах, снимки отправляются в облако. reuse — взять готовую свежую копию с диска и программы не останавливать.
    resume — продолжается начатое: годится копия на диске любой давности, если в облаке её ещё нет.

    Первая часть (job.steps) — пока программы остановлены. Всё остальное — фон (job.bg): отправка в облако,
    большие файлы и очистка старых версий; окно в это время можно закрыть."""
    st = load_status()
    cands = candidates(lsblk_nodes(runner))
    local_sys = [d for d, g in pairs if g == "sys" and not is_cloud(d)]
    cloud_sys = [d for d, g in pairs if g == "sys" and is_cloud(d)]
    big = sorted([(d, g) for d, g in pairs if g != "sys"], key=lambda p: is_cloud(p[0]))      # диски быстрее — сначала они
    present = {c["id"] for c in cands}
    source = fresh_source(cfg, st, present) if cloud_sys and reuse and not local_sys else None
    if resume and cloud_sys and not local_sys and not source:
        source = next(filter(None, (owed_source(cfg, st, d, present) for d in cloud_sys)), None)
    wanted_cloud_sys = list(cloud_sys)
    started = time.time()
    will_block = bool(local_sys or (cloud_sys and not source)) and vpn_connected()
    offline = bool(_stopped().get("blocked"))            # интернет закрыт с прошлого раза, VPN так и не подключился
    name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}
    limit = cfg["limit"]
    sz = cached_sizes()
    last_of = lambda did, g: ((st["dests"].get(did) or {}).get("last") or {}).get(g)      # noqa: E731

    def planned(did: str, g: str) -> tuple[int, int]:
        """(объём, прикидка секунд): первая копия — всё, дальше — только изменения (примерно 3 %)."""
        n = group_bytes(sz, g)
        work = n if not last_of(did, g) else n * 0.03
        return n, max(30, round(work / speed_of(did, limit)))

    stop_steps = ["block", "stop", "copy", "start", "vpn"]
    steps = ["check"]
    if local_sys or (cloud_sys and not source):
        steps += [x for x in stop_steps if will_block or x not in ("block", "vpn")]
    sys_targets = local_sys or ([STAGE] if cloud_sys and not source else [])
    if "copy" in steps:
        n = group_bytes(sz, "sys") * len(sys_targets)
        fresh = not all(last_of(d, "sys") for d in sys_targets)
        steps[steps.index("copy")] = {"id": "copy", "unit": "B", "total": n, "est": max(30, round((n if fresh else n * 0.03) / SPEED_DISK))}
    bg: list = []
    if cloud_sys:
        n, est = planned(cloud_sys[0], "sys")
        bg.append({"id": "upload", "unit": "B", "net": "up", "total": n * len(cloud_sys), "est": est * len(cloud_sys)})
    for did, g in big:
        n, est = planned(did, g)
        bg.append({"id": f"files:{g}:{did}", "group": g, "dest": name.get(did, did), "unit": "B", "total": n, "est": est,
                   "net": "up" if is_cloud(did) else None})
    bg.append("keep")
    job = Job("backup", steps, bg, limit)
    run = int(time.time())
    errors: dict[str, str] = {}
    done: list[tuple[str, str]] = []
    waiting: dict[str, str] = {}                         # облако: отправка продолжится сама — «vpn» или «partial»

    def keep(**fields):
        """Итог на диск сразу, а не в конце: отправка идёт часами, и после сбоя готовое не должно пропасть. Остальное
        состояние перечитывается: за это время окно могло изменить расписание."""
        cur = load_status()
        cur.update(fields, dests=st["dests"])
        save_status(cur)

    def going(did: str, g: str, on: bool):
        d = st["dests"].setdefault(did, {})
        d["going"] = [x for x in d.get("going") or [] if x != g] + ([g] if on else [])
        if on and is_cloud(did):
            d.setdefault("resume", "partial")

    def fail_dest(did: str, e: BackupError):
        if e.code not in NEED_USER and e.code not in WAIT_CODES:
            # не отвечает облако или просто нет сети; диск сломался или его вынули
            if is_cloud(did):
                if not online(did):
                    e = BackupError("no_network")
            elif did not in {c["id"] for c in candidates(lsblk_nodes(runner))}:
                e = BackupError("dest_missing")
        errors[did] = e.code
        d = st["dests"].setdefault(did, {})
        note_failure(d, e, started)
        tell(cfg, d, name.get(did, did), runner)
        keep()

    def responds(did: str):
        """Назначение снова принимает копию: уведомление о нём пропадает сразу, не дожидаясь конца копии."""
        d = st["dests"].setdefault(did, {})
        if d.pop("error", None):
            d.pop("since", None)
            keep()

    def saved(did: str, group: str, done: int, total: int):
        """Сколько уже лежит в копии: это переживает обрыв и перезагрузку и видно в окне и в «Требует внимания»."""
        d = st["dests"].setdefault(did, {})
        rows = d.setdefault("progress", {})
        if done > (rows.get(group) or {}).get("done", done):
            d.pop("tries", None)                         # копия продвинулась: неудачи считаются заново
        rows[group] = {"done": int(done), "total": int(total), "ts": time.time()}
        keep()

    def forget_saved(did: str, group: str):
        (st["dests"].get(did) or {}).get("progress", {}).pop(group, None)

    def room(place: Place, need: int):
        free = place.free()
        if free is not None and need > free:
            raise BackupError("no_space", need=need, free=free)

    def copy(did: str, group: str, meter: Meter | None = None):
        for i in group_items(group, did):
            require_online(*item_paths(i, cfg))
        with Place(did, runner, cands) as place:
            restic = place.restic(limit=limit)
            restic.init()
            if did != STAGE:
                responds(did)
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            items = group_items(group, did)
            whole = {i: tree_size(*item_paths(i, cfg)) for i in items} if did != STAGE else {}
            before = 0                                   # объём уже скопированных элементов группы
            if not last.get(group):              # первая копия — полная: место проверяем заранее
                # уже скопированные части места больше не требуют: иначе после обрыва оно «кончилось» бы на полпути
                room(place, sum(tree_size(*item_paths(i, cfg)) for i in items) if group == "sys"
                     else sum(n for i in items for _, n in restic.left(i, cfg)[0]))
            copied, bad = [], None
            for i in items:
                cb, end = meter.part(sz.get(i) or 0) if meter else (None, None)
                note = None
                if did != STAGE:
                    def note(done, total, base=before):
                        saved(did, group, base + done, sum(whole.values()))
                try:
                    copied.append(restic.backup(i, run, cfg, progress=cb, saved=note))
                    if note:
                        before += whole[i]
                        note(0, 0, before)
                except BackupError as e:
                    if e.code != "read_error":
                        raise
                    bad = bad or e                   # остальное всё равно копируем
                if end:
                    end()
            if bad:
                raise bad                            # не «готово»: старые версии остаются, пользователь узнаёт о диске
            if any(copied):
                last[group] = time.time()
                if did != STAGE:
                    done.append((did, group))
            else:
                st["dests"][did].setdefault("empty", {})[group] = time.time()
            forget_saved(did, group)
            going(did, group, False)
            keep()

    def upload(did: str, src: Place, snaps: list[dict], meter: Meter):
        with Place(did, runner) as place:
            restic = place.restic(limit=limit)
            restic.init()
            responds(did)
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            total, got = sum(x["size"] or 0 for x in snaps), 0
            if not last.get("sys"):
                room(place, total)
            restic.deadline = time.monotonic() + CLOUD_HOURS * 3600
            saved(did, "sys", 0, total)
            for x in snaps:              # по одному: видно, сколько дошло; уже отправленные restic пропускает
                cb, end = meter.part(x["size"] or 0)
                restic.copy_from(src.restic(), [x["id"]], progress=cb)
                end()
                got += x["size"] or 0
                saved(did, "sys", got, total)
            made = ((st["dests"].get(src.id) or {}).get("last") or {}).get("sys") or time.time()
            last["sys"] = made                  # в облаке копия того времени, когда она сделана, а не отправлена
            st["dests"][did].setdefault("sent", {})["sys"] = time.time()
            done.append((did, "sys"))
            forget_saved(did, "sys")
            going(did, "sys", False)
            keep()

    def to_cloud(did: str, action):
        """Отправка в облако: «не закончено» — не ошибка, продолжится при следующей проверке расписания."""
        if did in errors or did in waiting:
            return
        try:
            action()
        except (BackupError, OSError) as e:
            if isinstance(e, BackupError) and e.code == "cloud_partial":
                waiting[did] = "partial"
            else:
                fail_dest(did, as_error(e))

    def partial() -> dict:
        res = {"done": [list(x) for x in done], "errors": dict(errors), "names": name}
        if waiting:
            res["waiting"] = dict(waiting)
        if vpn_down:
            res["vpn"] = "failed"                    # интернет остаётся заблокированным: окно предложит подключить VPN
        return res

    vpn_down = False
    try:
        # Начатое: если сервер выключится посреди работы или пропадёт связь, эти части продолжатся сами
        for did, g in pairs:
            going(did, g, True)
        keep()
        job.step("check")
        # Облако проверяем до остановки программ: ради недоступного облака их не трогаем
        for did in dict.fromkeys(cloud_sys + [d for d, _ in big if is_cloud(d)]):
            if offline:
                waiting[did] = "vpn"
                continue
            try:
                with Place(did, runner) as place:
                    place.refresh()
            except (BackupError, OSError) as e:
                fail_dest(did, as_error(e))
        cloud_sys = [d for d in cloud_sys if d not in errors and (d not in waiting or not source)]
        own = bool(cloud_sys) and not source and not local_sys
        if not local_sys and not own:
            job.drop(*stop_steps)
        if local_sys or own:
            try:
                if will_block:
                    job.step("block")
                    block_internet(runner)
                job.step("stop")
                stop_apps(runner)
                job.step("copy")
                meter = Meter(job, "copy", job.find("copy")["total"])
                for did in local_sys:
                    try:
                        copy(did, "sys", meter)
                        source = source or did
                    except (BackupError, OSError) as e:
                        fail_dest(did, as_error(e))
                if cloud_sys and not source:
                    try:
                        copy(STAGE, "sys", meter)
                        source = STAGE
                    except (BackupError, OSError) as e:
                        e = as_error(e)
                        if e.code == "no_space":
                            e = BackupError("no_space_stage", **e.detail)
                        for did in cloud_sys:
                            fail_dest(did, e)
            finally:
                job.step("start")
                failed = start_apps(runner)
                if failed:
                    errors["apps"] = "apps_not_started"
                    notify(cfg, "error", text(cfg, "error", "docker start"), runner)
        if will_block and (local_sys or own):
            job.step("vpn")
            if not reconnect_vpn(runner):
                vpn_down = True              # данные скопированы: это предупреждение в конце, а не ошибка копии
                job.step("vpn", "error")
                notify(cfg, "vpn", text(cfg, "vpn"), runner)
                for did in dict.fromkeys(cloud_sys + [d for d, _ in big if is_cloud(d)]):
                    waiting.setdefault(did, "vpn")
        if source:
            for did in wanted_cloud_sys:
                going(did, "sys", True)                  # копия на диске есть, осталось отправить её (пусть и позже)
            keep()
        job.background(partial())                        # программы работают: дальше — в фоне
        if job.find("upload"):
            if cloud_sys and source:
                job.step("upload")
                meter = Meter(job, "upload", job.find("upload")["total"])
                try:
                    with Place(source, runner, cands) as src:
                        # Свежий снимок каждого элемента: последняя копия на диск могла сорваться на середине
                        snaps = list(pick_snapshots(src.restic().snapshots(), run, group_items("sys")).values())
                        for did in cloud_sys:
                            to_cloud(did, lambda did=did: upload(did, src, snaps, meter))
                except (BackupError, OSError) as e:      # диск с готовой копией вынули
                    for did in cloud_sys:
                        if did not in errors:
                            fail_dest(did, as_error(e))
                if any(d in errors for d in cloud_sys):
                    job.step("upload", "error")
            else:
                job.step("upload", "skip")
        for did, g in big:
            sid = f"files:{g}:{did}"
            if did in errors or did in waiting:
                job.step(sid, "error" if did in errors else "skip")
                continue
            job.step(sid)
            meter = Meter(job, sid, job.find(sid)["total"])
            if is_cloud(did):
                to_cloud(did, lambda did=did, g=g: copy(did, g, meter))
            else:
                try:
                    copy(did, g, meter)
                except (BackupError, OSError) as e:
                    fail_dest(did, as_error(e))
            if did in errors or did in waiting:
                job.step(sid, "error" if did in errors else "skip")
        job.step("keep")
        for did in dict.fromkeys(d for d, _ in done):
            if did in errors or did in waiting:
                continue
            try:
                with Place(did, runner, cands) as place:
                    maintain(cfg, st, did, place.restic())
                    if place.cloud:
                        place.refresh()
            except (BackupError, OSError) as e:
                fail_dest(did, as_error(e))
        tidy_stage(cfg, st, runner)
        for did in dict.fromkeys(d for d, _ in pairs):
            d = st["dests"].setdefault(did, {})
            if did not in errors:
                clear_failure(d)
            if did in waiting:
                d["resume"] = waiting[did]
            else:
                d.pop("resume", None)
        keep(pending=False, deferred=None, last_run=time.time())
        result = partial()
        dest_errors = [v for k, v in errors.items() if k != "apps"]
        if dest_errors:
            job.fail(BackupError(dest_errors[0]), result)
        else:
            job.finish(result)
            if done:
                notify(cfg, "success", text(cfg, "success", ", ".join(dict.fromkeys(name[d] for d, _ in done))), runner)
        return result
    except Exception as e:  # noqa: BLE001 — ход операции не должен остаться «идёт»
        err = e if isinstance(e, BackupError) else BackupError("internal", output=str(e)[:200])
        job.fail(err)
        # Ошибка записывается всем, до кого очередь не дошла: иначе проверка расписания через 5 минут начала бы всё
        # заново и снова остановила программы
        for did in dict.fromkeys(d for d, _ in pairs):
            if did not in errors and any(p not in done for p in pairs if p[0] == did):
                fail_dest(did, err)
        raise


def tidy_stage(cfg: dict, st: dict, runner: Runner) -> None:
    """Своё хранилище держит только последнюю копию и не нужно, если облаков с программами больше нет."""
    if not (STATE / STAGE).is_dir():
        return
    if not any(is_cloud(d["id"]) and d.get("freq", {}).get("sys", "off") != "off" for d in cfg["dests"]):
        shutil.rmtree(STATE / STAGE, ignore_errors=True)
        st["dests"].pop(STAGE, None)
        return
    try:
        Restic(STATE / STAGE, runner)("forget", "--host", RESTIC_HOST, "--group-by", "host,paths", "--keep-last", "1", "--prune")
    except BackupError:
        pass                                             # место освободится в следующий раз


def maintain(cfg: dict, st: dict, did: str, restic: Restic) -> None:
    """Раз в месяц — проверка целостности, пробное восстановление и очистка места; старые версии — каждый раз.
    Сначала проверка: из повреждённой копии ничего не удаляем."""
    d = st["dests"].setdefault(did, {})
    now = time.time()
    bad = d.get("bad")
    if (cfg["keep"].get("test") and now - d.get("tested", 0) > CHECK_DAYS * 86400) or (bad and now - bad["ts"] > RECHECK_DAYS * 86400):
        n, of = (bad["n"], bad["of"]) if bad else next_check(restic, d.get("check"))
        try:
            restic.check(n, of)
        except BackupError as e:
            if e.code == "repo_damaged":             # та же часть перечитывается, пока копия не станет исправной
                d.update(bad={"n": n, "of": of, "ts": now, "output": e.detail.get("output")}, tested=now)
            raise
        d.pop("bad", None)
        d["check"] = [n, of]
        test_restore(restic)
        d["tested"] = now
    elif bad:
        raise BackupError("repo_damaged", output=bad.get("output"))
    restic("forget", "--host", RESTIC_HOST, "--group-by", "host,paths", *forget_args(cfg["keep"]))
    if now - d.get("pruned", 0) > 30 * 86400:
        if d.get("pruned"):
            restic.drop_parts(set(d.get("going") or []))
            restic("prune")
        d["pruned"] = now                 # в первый раз очищать ещё нечего — только отсчёт


def next_check(restic: Restic, last: list | None) -> tuple[int, int]:
    """Какую часть данных прочитать в этот раз. С диска — двенадцатую часть, за год всю копию; из облака — около
    CHECK_CLOUD. Маленькая копия читается целиком. Части идут по кругу."""
    newest: dict[str, dict] = {}
    for s in restic.snapshots():
        if s["run"] >= newest.get(s["item"], s)["run"]:
            newest[s["item"]] = s
    total = sum(s["size"] or 0 for s in newest.values())
    of = max(1, min(256, -(-total // CHECK_CLOUD)))
    if not restic.cloud:
        of = min(12, of)
    return ((last[0] if last else 0) % of) + 1, of


def test_restore(restic: Restic, files: int = 3) -> int:
    """Пробное восстановление: несколько маленьких файлов из свежей копии, с проверкой содержимого."""
    snaps = [s for s in restic.snapshots() if s["item"] == "slim" or s["item"].startswith("app:")]
    if not snaps:
        return 0
    snap = max(snaps, key=lambda s: s["run"])
    r = restic("ls", "--json", "--no-lock", snap["id"])
    picked = []
    for line in r.stdout.splitlines():
        try:
            n = json.loads(line)
        except ValueError:
            continue
        if n.get("type") == "file" and 0 < n.get("size", 0) < 1024 * 1024 and not re.search(r"[*?\[\\\n]", n["path"]):
            picked.append(n["path"])
            if len(picked) >= files:
                break
    if not picked:
        return 0
    with tempfile.TemporaryDirectory(prefix="slimhub-test-", dir=STATE) as tmp:
        args = ["restore", snap["id"], "--target", tmp, "--verify"]
        for p in picked:
            args += ["--include", p]
        restic(*args)
        missing = [p for p in picked if not os.path.isfile(tmp + p)]
        if missing:
            raise BackupError("test_restore_failed")
    return len(picked)


# ---------------------------------------------------------------- восстановление

def extra_space(item: str, restore_size: int, cfg: dict) -> int:
    """Сколько места добавит восстановление. Настройки и программы пишутся рядом с прежними (их откладывают),
    а фото и файлы медиатеки — поверх имеющихся."""
    if item_group(item) == "sys":
        return restore_size
    paths, excl = item_paths(item, cfg)
    return max(0, restore_size - tree_size(paths, excl))


def dates_of(snaps: list[dict]) -> list[dict]:
    runs: dict[int, set] = {}
    for s in snaps:
        runs.setdefault(s["run"], set()).add(s["item"])
    return [{"run": r, "items": sorted(v)} for r, v in sorted(runs.items(), reverse=True)]


def pick_snapshots(snaps: list[dict], run: int, items: list[str]) -> dict[str, dict]:
    """Для каждого элемента — самая свежая копия не новее выбранной даты."""
    out = {}
    for item in items:
        have = [s for s in snaps if s["item"] == item and s["run"] <= run]
        if have:
            out[item] = max(have, key=lambda s: s["run"])
    return out


def mode_items(mode: str, snaps: list[dict], run: int, picked: list[str]) -> list[str]:
    have = []
    for s in snaps:
        if s["run"] <= run and s["item"] not in have:
            have.append(s["item"])
    if mode == "full":
        chosen = have
    elif mode == "apps":
        chosen = [i for i in have if item_group(i) == "sys"]
    elif mode == "slim":
        chosen = [i for i in have if i == "slim"]
    elif mode == "pick":
        chosen = [i for i in have if i in picked]
    else:
        raise BackupError("bad_request")
    return sorted(chosen, key=lambda i: (i != "slim", i))


def _safe_parent(path: Path, home: Path | None) -> bool:
    """Папку в домашнем каталоге не восстанавливаем через подставленную ссылку."""
    if home and str(path).startswith(str(home) + "/"):
        real = os.path.realpath(path.parent)
        return real == os.path.realpath(home) or real.startswith(os.path.realpath(home) + "/")
    return True


def _chown_tree(path: Path, uid: int, gid: int) -> None:
    for root, dirs, files in os.walk(path):
        for n in [root] + [os.path.join(root, x) for x in dirs + files]:
            try:
                os.lchown(n, uid, gid)
            except OSError:
                pass


def outward_link(roots: list[Path], base: Path) -> str | None:
    """Ссылка, ведущая из медиатеки наружу. Восстановление идёт от root поверх имеющихся файлов: по такой ссылке
    (её может оставить программа из контейнера) файлы записались бы в другое место сервера."""
    top = os.path.realpath(base)

    def outside(p: str) -> bool:
        real = os.path.realpath(p)
        return real != top and not real.startswith(top + "/")

    for root in roots:
        if os.path.lexists(root) and outside(str(root)):
            return str(root)
        for folder, dirs, files in os.walk(root):
            for name in dirs + files:
                p = os.path.join(folder, name)
                if os.path.islink(p) and outside(p):
                    return p
    return None


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def open_inside(path: Path, base: Path) -> int:
    """Каталог внутри base, открытый по частям без перехода по ссылкам; недостающие части создаются.
    Ссылка на пути — ошибка unsafe_link: программы работают, и такую ссылку мог подложить контейнер."""
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.relative_to(base).parts:
            try:
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o755, dir_fd=fd)
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError:
                raise BackupError("unsafe_link", item=str(path))
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def merge_dir(sfd: int, dfd: int, where: str) -> None:
    """Переносит содержимое каталога sfd в dfd (одна файловая система): файлы заменяются, каталоги сливаются,
    каталог, которого нет, переносится целиком. Все действия — относительно открытых каталогов, ссылки не проходятся."""
    for name in os.listdir(sfd):
        st = os.stat(name, dir_fd=sfd, follow_symlinks=False)
        try:
            dst = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            dst = None
        if stat.S_ISDIR(st.st_mode) and dst is not None and stat.S_ISDIR(dst.st_mode):
            s2 = os.open(name, _DIR_FLAGS, dir_fd=sfd)
            try:
                try:
                    d2 = os.open(name, _DIR_FLAGS, dir_fd=dfd)
                except OSError:
                    raise BackupError("unsafe_link", item=os.path.join(where, name))
                try:
                    merge_dir(s2, d2, os.path.join(where, name))
                finally:
                    os.close(d2)
            finally:
                os.close(s2)
            continue
        if dst is not None and stat.S_ISDIR(dst.st_mode):
            continue                                   # на месте файла теперь каталог: его не трогаем
        if stat.S_ISDIR(st.st_mode) and dst is not None:
            os.unlink(name, dir_fd=dfd)                # файл или ссылка на месте каталога: встаёт восстановленный каталог
        os.replace(name, name, src_dir_fd=sfd, dst_dir_fd=dfd)


def merge_into(src: Path, dst: Path, base: Path) -> None:
    if not os.path.lexists(src):
        return
    sfd = os.open(src, _DIR_FLAGS)
    try:
        dfd = open_inside(dst, base)
        try:
            merge_dir(sfd, dfd, str(dst))
        finally:
            os.close(dfd)
    finally:
        os.close(sfd)


def safe_media(items: list[str], cfg: dict) -> None:
    bad = outward_link([p for i in items for p in item_paths(i, cfg)[0]], media_dir())
    if bad:
        raise BackupError("unsafe_link", item=bad)


def journal_file() -> Path:
    return STATE / "restore.json"


def _remove(path: Path) -> None:
    if os.path.lexists(path):
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()


def _move(src: Path, dst: Path) -> None:
    """Перенос, который можно оборвать в любой момент: на новом месте — либо ничего, либо всё, на прежнем — так же."""
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    new, old = Path(f"{dst}.slimhub-new"), Path(f"{src}.slimhub-old")        # другая файловая система (отдельный /home)
    _remove(new)
    r = subprocess.run(["cp", "-a", "-T", str(src), str(new)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode != 0:
        _remove(new)
        raise BackupError("command_failed", command="cp", rc=r.returncode, output=(r.stderr or "").strip()[-300:])
    os.sync()
    os.rename(new, dst)
    os.rename(src, old)
    _remove(old)


def swap_in(staging: Path, previous: Path, items: list[str], cfg: dict) -> None:
    """Ставит восстановленное на место; прежнее сначала откладывается в previous.

    Каждый шаг заранее записан в журнал (restore.json): сбой посреди замены или выключение сервера — и undo_restore
    возвращает всё, как было. Смесь прежних и восстановленных программ не запускается."""
    home = config_home(cfg)
    moves: list[dict] = []
    write_json(journal_file(), {"phase": "swap", "moves": moves})
    for item in items:
        paths, _ = item_paths(item, cfg)
        for dst in paths:
            if dst == storage_list():
                continue                                    # не файл на место файла, а добавить недостающее: import_storages
            src = Path(str(staging) + str(dst))
            if home and dst == home / ".config" / "slimhub" and not os.path.lexists(src):
                # на новой установке пользователя могли назвать иначе: берём настройки из его прежней папки
                src = next(iter(sorted(staging.glob("home/*/.config/slimhub"))), src)
            if not os.path.lexists(src) or not _safe_parent(dst, home):
                continue
            in_home = bool(home) and dst == home / ".config" / "slimhub"
            new_parent = in_home and not dst.parent.exists()
            if any(Path(m["dst"]) in dst.parents for m in moves):
                _remove(dst)                                # прежнее уже отложено вместе с внешней папкой
            else:
                old = Path(str(previous) + str(dst)) if os.path.lexists(dst) else None
                moves.append({"dst": str(dst), "old": str(old) if old else None})
                write_json(journal_file(), {"phase": "swap", "moves": moves})
                if old:
                    old.parent.mkdir(parents=True, exist_ok=True)
                    _move(dst, old)
            dst.parent.mkdir(parents=True, exist_ok=True)
            _move(src, dst)
            if in_home:
                u = pwd.getpwuid(cfg["user_uid"])
                _chown_tree(dst, u.pw_uid, u.pw_gid)
                if new_parent:
                    os.lchown(dst.parent, u.pw_uid, u.pw_gid)
    os.sync()                                               # программы запускаются только на том, что уже на диске
    write_json(journal_file(), {"phase": "swapped"})


def undo_restore() -> bool:
    """Замена оборвалась на середине: вернуть прежнее. True — программы можно запускать.
    Не удалось — программы ждут следующей проверки; после трёх неудач запускаются как есть, чтобы не стоять вечно."""
    j = read_json(journal_file())
    if not isinstance(j, dict) or j.get("phase") != "swap":
        return True
    try:
        for m in reversed(j.get("moves") or []):
            dst, old = Path(m["dst"]), Path(m["old"]) if m.get("old") else None
            if old and not os.path.lexists(old):
                continue                                    # прежнее ещё не откладывали: оно на месте
            _remove(dst)
            if old:
                _move(old, dst)
        os.sync()
    except (OSError, BackupError) as e:
        n = int(j.get("tries") or 0) + 1
        print(f"<3>прежние настройки и программы не возвращены (попытка {n}): {e}", file=sys.stderr)
        write_json(journal_file(), {**j, "tries": n, "phase": "swap" if n < 3 else "stuck"})
        return n >= 3
    print("<4>восстановление оборвалось посреди замены: прежние настройки и программы возвращены", file=sys.stderr)
    write_json(journal_file(), {"phase": "undone"})
    return True


def resume_file() -> Path:
    return STATE / "resume.json"


def resume_key() -> Path:
    """Ключ копии, пока восстановление не закончено (только root): введённый вручную иначе пришлось бы спрашивать снова."""
    return STATE / "resume.key"


def save_resume(rec: dict) -> None:
    write_json(resume_file(), rec)
    publish(load_config())


def drop_resume(rec: dict | None = None) -> None:
    """Восстановление закончено или отменено: убрать скачанное, но не поставленное на место, и ключ."""
    for base in [media_dir()] + [EXTRA_DIR / n for n in extra_raids()]:
        shutil.rmtree(base / RESTORE_DIR, ignore_errors=True)
    resume_key().unlink(missing_ok=True)
    resume_file().unlink(missing_ok=True)


def restore_info() -> dict | None:
    """Незаконченное восстановление — для лаунчера, без ключа."""
    rec = read_json(resume_file())
    if not isinstance(rec, dict):
        return None
    p = rec.get("progress") or {}
    return {"dest": rec["req"].get("dest"), "state": "manual" if rec.get("manual") else dest_state(rec) or "wait",
            "error": rec.get("error"), "done": p.get("done") or 0, "total": p.get("total") or 0,
            "stops": not rec.get("sys_done")}


def note_restore(rec: dict, e: BackupError, cfg: dict, runner: Runner) -> BackupError:
    """Восстановление не дошло до конца: продолжить позже или отменить совсем."""
    if e.code in ("wrong_key", "nothing_selected", "raid_missing", "bad_request", "bad_item"):
        drop_resume(rec)
        publish(load_config())
        return e
    dest = rec["req"]["dest"]
    if e.code not in NEED_USER and e.code not in WAIT_CODES:
        if is_cloud(dest):
            if not online(dest):
                e = BackupError("no_network")
        elif dest not in {c["id"] for c in candidates(lsblk_nodes(runner))}:
            e = BackupError("dest_missing")
    note_failure(rec, e, rec.get("tried") or time.time())
    if dest_state(rec) in ("stuck", "user") and not rec.get("told"):
        rec["told"] = True
        notify(cfg, "error", text(cfg, "restore"), runner)
    save_resume(rec)
    return e


def tick_restore(runner: Runner) -> dict | None:
    """Продолжает оборванное восстановление. Не None — в этот раз копии по расписанию не делаются."""
    rec = read_json(resume_file())
    if not isinstance(rec, dict) or rec.get("manual"):
        return None
    age = time.time() - rec.get("started", 0)
    if not rec.get("sys_done") and age > RESTORE_SYS_AUTO:       # спустя сутки программы без спроса не заменяются
        rec["manual"] = True
        save_resume(rec)
        return None
    hold = {"ok": True, "skipped": "restore"} if age < 86400 else None
    dest = rec["req"]["dest"]
    if dest_state(rec) == "user" or not may_retry(rec):     # нет места, нужен вход и т. п.: ждём «Продолжить»
        return hold
    gone = None
    if is_cloud(dest):
        if _stopped().get("blocked"):
            return hold
        if not online(dest):
            gone = "no_network"
    elif dest not in {c["id"] for c in candidates(lsblk_nodes(runner))}:
        gone = "dest_missing"
    if gone:
        if (rec.get("error") or {}).get("code") != gone:
            note_failure(rec, BackupError(gone), time.time())
            save_resume(rec)
        return hold
    why = busy(runner)
    if why:
        return {"ok": True, "skipped": why}
    try:
        run_restore({**rec["req"], "resume": True}, runner)
    except BackupError:
        pass                                             # записано в журнал продолжения
    return {"ok": True, "restore": True}


def report_broken_restore(runner: Runner, show: bool = True) -> None:
    """Восстановление, которое оборвали выключение или сбой. Скачивание продолжится само (tick_restore); если
    оборвалась замена настроек и программ — прежнее возвращено, и решает пользователь."""
    j = read_json(journal_file())
    if not isinstance(j, dict) or j.get("phase") == "swap":
        return
    rec = read_json(resume_file())
    if isinstance(rec, dict):
        shutil.rmtree(TIPI / ".slimhub-restore", ignore_errors=True)
        journal_file().unlink(missing_ok=True)
        if j.get("phase") not in ("undone", "stuck"):
            note_failure(rec, BackupError("interrupted"), 0)
            save_resume(rec)
            return
        rec["manual"] = True
        note_failure(rec, BackupError("interrupted"), 0)
        save_resume(rec)
    if show:
        cfg, now = load_config(), time.time()
        write_json(RUN / "job.json", {"kind": "restore", "state": "error", "steps": [], "bg": [], "bgActive": False,
                                      "limit": load_limit(), "started": now, "finished": now, "result": None, "pid": None,
                                      "error": BackupError("interrupted").as_dict()}, 0o644)
        notify(cfg, "error", text(cfg, "restore"), runner)
    if isinstance(rec, dict):
        return
    shutil.rmtree(TIPI / ".slimhub-restore", ignore_errors=True)
    for base in [media_dir()] + [EXTRA_DIR / n for n in extra_raids()]:
        shutil.rmtree(base / RESTORE_DIR, ignore_errors=True)
    journal_file().unlink(missing_ok=True)


def restart_runtipi(runner: Runner) -> bool:
    """Перезапускает Runtipi, чтобы он прочитал восстановленные настройки. True — служба после этого не работает.
    runtipi-cli сначала убирает свои контейнеры, а затем скачивает образы и создаёт их заново: без интернета
    служба остаётся выключенной, а приложения продолжают работать. Сбой не считается ошибкой отката."""
    cli = TIPI / "runtipi-cli"
    if not cli.is_file():
        return False
    try:
        runner.run([str(cli), "restart"], check=False, timeout=900)
        r = runner.run(["docker", "ps", "--filter", "name=^runtipi$", "--filter", "status=running",
                        "--format", "{{.Names}}"], check=False, timeout=60)
    except BackupError:
        return True
    return "runtipi" not in r.stdout.split()


def run_restore(req: dict, runner: Runner) -> dict:
    """req: dest, run, mode, items, pw (файл с ключом), user_uid.

    Первая часть — настройки и программы: программы останавливаются, интернет может быть закрыт. Фото, фильмы,
    музыка и остальные файлы — фоном, когда программы уже работают: они восстанавливаются в отдельную папку
    медиатеки и переносятся на место переименованием (см. merge_into), поэтому программы для них не останавливаются."""
    cfg = load_config() or {"dests": [], "keep": dict(DEFAULT_KEEP), "schedule": dict(DEFAULT_SCHEDULE),
                            "notify": {"url": None, "events": dict(DEFAULT_EVENTS)}, "limit": load_limit()}
    cfg.setdefault("user_uid", req.get("user_uid"))
    pw = Path(req["pw"])
    will_block = vpn_connected()
    from_cloud = is_cloud(req["dest"])
    limit = cfg["limit"]
    rec = read_json(resume_file()) if req.get("resume") else None
    if not isinstance(rec, dict):
        drop_resume()                                    # новое восстановление заменяет незаконченное
        saved_pw = key_file()
        if pw != key_file() and pw.is_file():
            saved_pw = resume_key()
            write_secret(saved_pw, pw.read_text().strip())
        rec = {"req": {**{k: req.get(k) for k in ("dest", "run", "mode", "items", "user_uid")}, "pw": str(saved_pw)},
               "started": time.time(), "stamp": time.strftime("%Y%m%d-%H%M%S"), "done": [], "sizes": {}}
    rec.pop("manual", None)
    rec["tried"] = time.time()
    save_resume(rec)
    job = Job("restore", ["check", {"id": "download", "unit": "B", "net": "down" if from_cloud else None}]
              + (["block"] if will_block else []) + ["stop", "replace", "start"] + (["vpn"] if will_block else []), limit=limit)
    stamp = rec["stamp"]
    staging = TIPI / ".slimhub-restore" / stamp
    previous = TIPI / ".slimhub-previous" / stamp
    media_stage = media_dir() / RESTORE_DIR
    stopped = killed = False
    written = [0.0]

    def keep_progress(item: str | None = None, done: int = 0, force: bool = True):
        """Сколько уже скачано: в журнал не чаще раза в 10 секунд."""
        if not force and time.monotonic() - written[0] < 10:
            return
        written[0] = time.monotonic()
        total = sum(rec["sizes"].values())
        got = sum(rec["sizes"].get(i, 0) for i in rec["done"]) + (min(done, rec["sizes"].get(item, 0)) if item else 0)
        if got > (rec.get("progress") or {}).get("done", got):
            rec.pop("tries", None)                       # продвинулось: неудачи считаются заново
        rec["progress"] = {"done": got, "total": total}
        save_resume(rec)
    umask = os.umask(0o022)          # восстановленные папки должны быть доступны программам
    try:
        write_json(journal_file(), {"phase": "start"})      # выключат сервер — после включения об этом узнает recover
        job.step("check")
        with Place(req["dest"], runner) as place:
            restic = place.restic(pw, limit)
            snaps = restic.snapshots()
            items = mode_items(req.get("mode"), snaps, int(req["run"]), req.get("items") or [])
            chosen = pick_snapshots(snaps, int(req["run"]), items)
            if not chosen:
                raise BackupError("nothing_selected")
            if rec.pop("error", None):                   # копия снова читается: уведомление пропадает
                rec.pop("since", None)
                save_resume(rec)
            items = [i for i in items if i not in rec["done"]]
            sys_items = [i for i in items if i in chosen and item_group(i) == "sys"]
            media_items = [i for i in items if i in chosen and item_group(i) != "sys"]
            # Второго массива здесь нет (новый сервер): остальное восстанавливается, а выбранный отдельно — ошибка
            lost = [i for i in media_items if item_group(i) == "raids" and i[5:] not in extra_raids()]
            if lost and req.get("mode") != "full":
                raise BackupError("raid_missing", name=lost[0][5:])
            media_items = [i for i in media_items if i not in lost]
            for i in media_items:
                require_online(item_paths(i, cfg)[0])        # иначе файлы легли бы на системный диск
            TIPI.mkdir(parents=True, exist_ok=True)
            media_dir().mkdir(parents=True, exist_ok=True)
            size = {i: restic.size_of(chosen[i]) for i in sys_items + media_items}
            rec["sizes"].update(size)
            keep_progress()
            have = tree_size([media_stage_of(i, cfg) / stamp for i in media_items if i == rec.get("staging")])
            need_sys = sum(size[i] for i in sys_items)
            need_media = sum(extra_space(i, size[i], cfg) for i in media_items if item_group(i) != "raids")
            need_media = max(0, need_media - have)       # уже скачанное место второй раз не требует
            for i in media_items:
                if (item_group(i) == "raids" and i != rec.get("staging")
                        and extra_space(i, size[i], cfg) > free_bytes(item_paths(i, cfg)[0][0])):
                    raise BackupError("no_space", need=extra_space(i, size[i], cfg), free=free_bytes(item_paths(i, cfg)[0][0]))
            same_fs = os.stat(TIPI).st_dev == os.stat(media_dir()).st_dev
            for where, need in ((TIPI, need_sys + (need_media if same_fs else 0)),
                                (media_dir(), 0 if same_fs else need_media)):
                if need and need > free_bytes(where):
                    raise BackupError("no_space", need=need, free=free_bytes(where))
            speed = speed_of(req["dest"], limit, "down")
            job.plan("download", total=need_sys, est=max(10, round(need_sys / speed)))
            job.set_bg([{"id": f"media:{i}", "group": i, "unit": "B", "total": size[i], "est": max(30, round(size[i] / speed)),
                         "net": "down" if from_cloud else None} for i in media_items])
            if not sys_items:
                will_block = False
                job.drop("download", "block", "stop", "replace", "start", "vpn")
            else:
                job.step("download")
                shutil.rmtree(staging.parent, ignore_errors=True)
                staging.mkdir(parents=True, mode=0o700)
                os.chmod(staging.parent, 0o700)
                meter = Meter(job, "download", need_sys)
                for i in sys_items:
                    cb, end = meter.part(size[i])
                    restic("restore", chosen[i]["id"], "--target", str(staging), progress=cb)
                    end()
        if sys_items:
            if will_block:
                job.step("block")
                block_internet(runner)
            job.step("stop")
            stop_apps(runner)
            stopped = True
            job.step("replace")
            shutil.rmtree(previous.parent, ignore_errors=True)        # хранится только одно прежнее состояние
            previous.mkdir(parents=True, mode=0o700)
            os.chmod(previous.parent, 0o700)
            stores = read_json(Path(str(staging) + str(storage_list()))) if "slim" in sys_items else None
            swap_in(staging, previous, sys_items, cfg)
            import_storages(stores, req["dest"], runner)
            rec["done"] += sys_items
            rec["sys_done"] = True
            keep_progress()
            job.step("start")
            failed = start_apps(runner)
            stopped = False
        else:
            failed = []
        adopt(req, pw)
        rec["sys_done"] = True
        save_resume(rec)
        result = {"items": items, "apps_failed": len(failed), **({"skipped": [i[5:] for i in lost]} if lost else {})}
        internet = True
        if will_block:
            job.step("vpn")
            if not reconnect_vpn(runner):
                internet = False
                job.step("vpn", "error")
                notify(cfg, "vpn", text(cfg, "vpn"), runner)
                result["vpn"] = "failed"             # данные восстановлены: это предупреждение в конце, а не ошибка отката
        # Runtipi перезапускаем только когда интернет есть: runtipi-cli при перезапуске заново скачивает образы
        if "slim" in sys_items:
            if not internet:
                result["runtipi"] = "skipped"
            elif restart_runtipi(runner):
                result["runtipi"] = "not_started"    # тоже не ошибка: окно предложит запустить Runtipi вручную
        job.background(result)                       # программы работают: библиотеки — фоном
        if media_items:
            if from_cloud and not internet:
                for i in media_items:
                    job.step(f"media:{i}", "error")
                raise BackupError("cloud_blocked")       # программы восстановлены, а фото и файлы — нет: это уже ошибка
            # меньшие библиотеки первыми: их можно смотреть раньше
            with Place(req["dest"], runner) as place:
                restic = place.restic(pw, limit)
                for i in sorted(media_items, key=lambda x: size[x]):
                    sid = f"media:{i}"
                    job.step(sid)
                    # Переносится переименованием, поэтому временная папка — на том же массиве, что и сами файлы
                    base = item_paths(i, cfg)[0][0] if item_group(i) == "raids" else media_dir()
                    media_stage = base / RESTORE_DIR
                    target = media_stage / stamp
                    again = rec.get("staging") == i and target.is_dir()      # часть уже скачана до обрыва
                    if not again:
                        shutil.rmtree(media_stage, ignore_errors=True)
                        media_stage.mkdir(mode=0o700)
                    rec["staging"] = i
                    save_resume(rec)
                    meter = Meter(job, sid, size[i], seen=lambda n, i=i: keep_progress(i, n, force=False))
                    try:
                        if again:
                            restic.restore_missing(chosen[i]["id"], target, size[i], meter)
                        else:
                            cb, end = meter.part(size[i])
                            restic("restore", chosen[i]["id"], "--target", str(target), progress=cb)
                            end()
                    finally:
                        keep_progress(i, job.find(sid)["done"])
                    for p in item_paths(i, cfg)[0]:
                        merge_into(Path(str(target) + str(p)), p, base)
                    shutil.rmtree(media_stage, ignore_errors=True)
                    rec.pop("staging", None)
                    rec["done"].append(i)
                    keep_progress()
        drop_resume(rec)
        publish(load_config())
        job.finish(result)
        return result
    except BackupError as e:
        e = note_restore(rec, e, cfg, runner)
        job.fail(e)
        raise e
    except Exception as e:  # noqa: BLE001
        err = as_error(e) if isinstance(e, OSError) else BackupError("internal", output=str(e)[:200])
        job.fail(note_restore(rec, err, cfg, runner))
        raise
    except BaseException:                    # SIGTERM: сервер выключается — журнал остаётся для recover
        killed = True
        raise
    finally:
        os.umask(umask)
        undone = undo_restore()              # замена не закончена: сначала вернуть прежнее, потом запускать программы
        if stopped and undone:
            start_apps(runner)
        if not killed and (read_json(journal_file()) or {}).get("phase") != "swap":
            journal_file().unlink(missing_ok=True)
        if _stopped().get("blocked") and vpn_connected():
            unblock_internet(runner)
        shutil.rmtree(staging.parent, ignore_errors=True)
        if not resume_file().exists():                   # иначе скачанные файлы ждут продолжения
            shutil.rmtree(media_stage, ignore_errors=True)
        if req.get("temp_pw"):
            try:
                pw.unlink()
            except OSError:
                pass


def media_stage_of(item: str, cfg: dict) -> Path:
    """Временная папка восстановления — на том же массиве, что и сами файлы."""
    return (item_paths(item, cfg)[0][0] if item_group(item) == "raids" else media_dir()) / RESTORE_DIR


def adopt(req: dict, pw: Path) -> None:
    """Новая установка: запоминаем ключ (и настройки из копии), чтобы копии продолжались."""
    if key_file().exists() or not pw.is_file():
        return
    write_secret(key_file(), pw.read_text().strip())
    cfg = load_config()
    if cfg:
        if req.get("user_uid"):
            cfg["user_uid"] = req["user_uid"]
        # Данных входа в облако в копии нет. Облако, из которого восстановили, продолжает работать под новым входом;
        # для остальных окно предложит войти снова.
        here = {c["id"]: c for c in list_clouds()}
        src = here.get(req.get("dest"))
        old = [d for d in cfg["dests"] if is_cloud(d["id"]) and d["id"] not in here]
        same = [d for d in old if src and d.get("kind") == src["kind"]]
        if same and src["id"] not in {d["id"] for d in cfg["dests"]}:
            pick = next((d for d in same if d.get("name") == src["name"]), same[0])
            pick["id"], pick["name"] = src["id"], src["name"]
        save_config(cfg)


# ---------------------------------------------------------------- команды

def _dest_report(c: dict, runner: Runner) -> dict:
    info = dict(c, free=None, has_repo=False)
    try:
        with Mounted(c["id"], runner, [c]) as mnt:
            info["free"] = free_bytes(mnt)
            info["has_repo"] = (repo_path(mnt) / "config").is_file()
    except BackupError as e:
        info["error"] = e.code
    for k in ("mount", "path", "viewed", "storage"):
        info.pop(k, None)
    return info


def relogged(st: dict) -> bool:
    """В облако вошли снова («Хранилища»): прежняя ошибка входа больше не держит расписание. True — что-то снято."""
    logins = {c["id"]: c.get("login_ts", 0) for c in list_clouds()}
    changed = False
    for did, s in st["dests"].items():
        err = s.get("error") or {}
        if did in logins and err.get("code") in ("cloud_login", "cloud_hostkey") and logins[did] > err.get("ts", 0):
            clear_failure(s)
            changed = True
    return changed


def cmd_scan(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    base = cfg or {"user_uid": req.get("user_uid")}
    cached = read_json(STATE / "sizes.json")
    fresh = cached and time.time() - cached.get("ts", 0) < 900
    if not fresh:
        _spawn("_sizes", {"user_uid": base.get("user_uid")})
    st = load_status()
    if relogged(st):
        save_status(st)
    cands = candidates(lsblk_nodes(runner))
    running = (read_json(RUN / "job.json") or {}).get("state") == "running"
    dests = [_dest_report(c, runner) if (c["mount"] or not running) else {**c, "free": None} for c in cands]
    for d in dests:                                          # этот диск — сам дополнительный массив: его данные сюда не копируются
        d["raids"] = len(group_items("raids", d["id"]))
    dests += [{k: v for k, v in c.items() if k not in ("mount", "path", "viewed", "ts")} for c in list_clouds()]
    return {"ok": True, "restic": shutil.which("restic") is not None, "dests": dests,
            "sizes": (cached or {}).get("sizes"), "sizing": not fresh,
            "apps": [i for i, _ in list_apps()], "raids": list(extra_raids()), "has_key": key_file().is_file(), "vpn": vpn_connected(),
            "playing": playing(runner), "raid_present": any(c["kind"] == "raid" for c in cands),
            "cloud": cloud.cloud_state(runner),
            "config": None if not cfg else {"dests": cfg["dests"], "keep": cfg["keep"], "notify": cfg["notify"], "limit": cfg["limit"], "schedule": cfg["schedule"],
                                            "show_key": cfg.get("show_key", True)},
            "next": next_slot(cfg) if cfg else None, "missed": missed_at(cfg, st) if cfg else None,
            "status": st, "blocked": bool(_stopped().get("blocked")), "notify_log": notify_log(),
            "restore": restore_info(), "pending": pending_info(cfg, st, {c["id"] for c in cands})}


def pending_info(cfg: dict | None, st: dict, present: set[str]) -> list[dict]:
    """Незаконченные копии для окна: по назначениям — состояние, сколько уже в копии и остановятся ли программы."""
    out = []
    for d in (cfg or {}).get("dests", []):
        s = st["dests"].get(d["id"], {})
        groups = [g for g in s.get("going") or [] if d.get("freq", {}).get(g, "off") != "off"]
        if not groups and not s.get("error"):
            continue
        done, total = saved_amount(s, groups)
        out.append({"id": d["id"], "kind": d.get("kind"), "name": d.get("name"), "groups": groups, "state": dest_state(s),
                    "done": done, "total": total, "stops": any(needs_stop(cfg, st, (d["id"], g), present) for g in groups)})
    return out


def cmd_keygen(req: dict, runner: Runner) -> dict:
    if key_file().exists() and load_config():
        raise BackupError("already_configured")
    k = new_key()
    write_secret(ETC / "key.pending", k)
    return {"ok": True, "key": k}


def _dest_entry(req: dict, cands: list[dict]) -> dict:
    c = next((x for x in cands if x["id"] == req.get("id")), None)
    if not c:
        raise BackupError("dest_missing")
    if c.get("cloud") and not cloud_file(c["id"], "conf").is_file():
        raise BackupError("cloud_login")
    freq = {g: (req.get("freq") or {}).get(g, "off") for g in GROUPS}
    if any(v not in FREQ for v in freq.values()):
        raise BackupError("bad_request")
    if c["kind"] == "raid":                       # фото и файлы уже лежат на этом RAID — копия там не защитит
        freq = {g: (v if g in ("sys", "raids") else "off") for g, v in freq.items()}
    if all(v == "off" for v in freq.values()):
        raise BackupError("nothing_selected")
    return {"id": c["id"], "kind": c["kind"], "name": c["name"], "freq": freq}


def cmd_setup(req: dict, runner: Runner) -> dict:
    """Первая настройка или новое назначение: {dests: [{id, freq}], show_key, user_uid, language}."""
    if not shutil.which("restic"):
        raise BackupError("restic_missing")
    cfg = load_config()
    wanted = req.get("dests") or []
    if not wanted:
        raise BackupError("nothing_selected")
    cands = all_dests(runner)
    entries = [_dest_entry(d, cands) for d in wanted]
    if not cfg:
        pending = ETC / "key.pending"
        if not pending.is_file():
            raise BackupError("no_key")
        cfg = {"version": 1, "user_uid": req.get("user_uid"), "dests": [], "keep": dict(DEFAULT_KEEP), "schedule": dict(DEFAULT_SCHEDULE),
               "notify": {"url": None, "events": dict(DEFAULT_EVENTS)}, "show_key": bool(req.get("show_key", True))}
        pw = pending
    else:
        pw = key_file()
    for e in entries:                              # сначала проверяем все хранилища, потом сохраняем
        with Place(e["id"], runner, cands) as place:
            restic = place.restic(pw)
            if not place.cloud or restic.exists():      # в облаке хранилище создаст первая копия: это небыстро
                restic.init()
    if pw.name == "key.pending":
        os.replace(pw, key_file())
    cfg["language"] = req.get("language") if req.get("language") in TEXTS else cfg.get("language", "en")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] not in {e["id"] for e in entries}] + entries
    save_config(cfg)
    return {"ok": True}


def new_schedule() -> None:
    """Расписание изменилось: сроки до этой минуты не считаются пропущенными."""
    st = load_status()
    st["since"] = time.time()
    save_status(st)


def cmd_edit(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg or not any(d["id"] == req.get("id") for d in cfg["dests"]):
        raise BackupError("not_configured")
    entry = _dest_entry(req, all_dests(runner))
    if entry["freq"] != next(d for d in cfg["dests"] if d["id"] == entry["id"]).get("freq"):
        new_schedule()
    cfg["dests"] = [entry if d["id"] == entry["id"] else d for d in cfg["dests"]]
    save_config(cfg)
    return {"ok": True}


def cmd_remove(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg:
        raise BackupError("not_configured")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] != req.get("id")]
    save_config(cfg)                               # сами копии не удаляются, вход в облако остаётся в «Хранилищах»
    st = load_status()
    d = st["dests"].get(str(req.get("id"))) or {}
    clear_failure(d)                               # начатое в убранное назначение больше не продолжается
    for k in ("going", "resume", "progress"):
        d.pop(k, None)
    save_status(st)
    return {"ok": True}


def cmd_settings(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg:
        raise BackupError("not_configured")
    if req.get("language") in TEXTS:
        cfg["language"] = req["language"]
    keep = req.get("keep")
    if keep is not None:
        for k, choices in KEEP_CHOICES.items():
            if keep.get(k, cfg["keep"][k]) not in choices:
                raise BackupError("bad_request")
            cfg["keep"][k] = keep.get(k, cfg["keep"][k])
        cfg["keep"]["test"] = bool(keep.get("test", cfg["keep"]["test"]))
    if req.get("limit") is not None:
        cfg["limit"] = valid_limit(req["limit"])
        save_limit(cfg["limit"])
    sch = req.get("schedule")
    if sch is not None:
        if not (isinstance(sch, dict) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(sch.get("time")))
                and type(sch.get("wday")) is int and 0 <= sch["wday"] <= 6 and type(sch.get("mday")) is int and 1 <= sch["mday"] <= 28):
            raise BackupError("bad_request")
        sch = {k: sch[k] for k in DEFAULT_SCHEDULE}
        if sch != cfg["schedule"]:
            cfg["schedule"] = sch
            new_schedule()
    n = req.get("notify")
    if n is not None:
        if n.get("enable") and not cfg["notify"]["url"]:
            cfg["notify"]["url"] = "https://ntfy.sh/slimhub-" + secrets.token_urlsafe(12)
            cfg["notify"]["ever"] = True
        if n.get("enable") is False:
            cfg["notify"]["url"] = None
        for k in EVENTS:
            if k in (n.get("events") or {}):
                cfg["notify"]["events"][k] = bool(n["events"][k])
    save_config(cfg)
    return {"ok": True, "notify": cfg["notify"], "keep": cfg["keep"], "limit": cfg["limit"], "schedule": cfg["schedule"]}


def valid_limit(value) -> dict:
    if not (isinstance(value, dict) and all(type(value.get(k, 0)) is int and value.get(k, 0) in NET_LIMITS for k in ("up", "down"))):
        raise BackupError("bad_request")
    return {k: value.get(k, 0) for k in ("up", "down")}


def cmd_limit(req: dict, runner: Runner) -> dict:
    """Ограничение скорости облаков, в том числе на ходу: идущая отправка или загрузка получает его сразу."""
    limit = valid_limit({k: req.get(k, 0) for k in ("up", "down")})
    save_limit(limit)
    j = read_json(RUN / "job.json")
    if isinstance(j, dict) and j.get("state") in ("running", "done") and (j.get("state") == "running" or j.get("bgActive")):
        j["limit"] = limit
        write_json(RUN / "job.json", j, 0o644)
    return {"ok": True, "limit": limit, "applied": rc_bwlimit(limit)}


def cmd_key(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg:
        raise BackupError("not_configured")
    if not cfg.get("show_key", True):
        raise BackupError("key_hidden")
    return {"ok": True, "key": key_file().read_text().strip()}


def cmd_hide_key(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg:
        raise BackupError("not_configured")
    cfg["show_key"] = False
    save_config(cfg)
    return {"ok": True}


def _password_for(req: dict) -> tuple[Path, bool]:
    """Файл с ключом: сохранённый или введённый пользователем (временный, права 0600)."""
    typed = normalize_key(req.get("key"))
    if not typed:
        if not key_file().is_file():
            raise BackupError("no_key")
        return key_file(), False
    p = ensure_run() / ("key." + secrets.token_hex(6))
    write_secret(p, typed)
    return p, True


def _existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def cmd_open(req: dict, runner: Runner) -> dict:
    """Даты и состав копии. Облако отвечает дольше, чем ждёт экран: его читает фоновая задача, а экран спрашивает
    результат по token."""
    if req.get("token"):
        if not re.match(r"^[0-9a-f]{12}$", str(req["token"])):
            raise BackupError("bad_request")
        f = ensure_run() / f"open.{req['token']}.json"
        out = read_json(f)
        if out is None:
            return {"ok": True, "pending": True, "token": req["token"]}
        f.unlink(missing_ok=True)
        return out
    pw, temp = _password_for(req)
    dest = str(req.get("dest"))
    if is_cloud(dest):
        for f in ensure_run().glob("open.*.json"):               # ответы, за которыми никто не пришёл
            f.unlink(missing_ok=True)
        token = secrets.token_hex(6)
        _spawn("_open", {"dest": dest, "run": req.get("run"), "pw": str(pw), "temp_pw": temp, "token": token})
        return {"ok": True, "pending": True, "token": token}
    return open_copy(dest, req.get("run"), pw, temp, runner)


def open_copy(dest: str, run, pw: Path, temp: bool, runner: Runner) -> dict:
    try:
        with Place(dest, runner) as place:
            restic = place.restic(pw)
            if not restic.exists():
                raise BackupError("no_copy_here")
            snaps = restic.snapshots()
            dates = dates_of(snaps)[:24]
            out = []
            for d in dates:
                chosen = pick_snapshots(snaps, d["run"], sorted({s["item"] for s in snaps}))
                out.append({"run": d["run"], "items": sorted(chosen, key=lambda i: (i != "slim", i))})
            total, extra = {}, {}
            run = run if isinstance(run, int) else (out[0]["run"] if out else 0)
            for item, s in pick_snapshots(snaps, run, sorted({s["item"] for s in snaps})).items():
                total[item] = restic.size_of(s)
                extra[item] = extra_space(item, total[item], load_config() or {})
            tipi, media = _existing(TIPI), _existing(media_dir())
            return {"ok": True, "dates": out, "sizes": total, "need": extra, "free": free_bytes(tipi),
                    "free_media": free_bytes(media), "same_fs": os.stat(tipi).st_dev == os.stat(media).st_dev}
    finally:
        if temp:
            pw.unlink(missing_ok=True)


def _spawn(command: str, params: dict) -> None:
    """Долгая операция отдельно от вызывающего: своя служба systemd (переживает перезапуск лаунчера)."""
    f = ensure_run() / f"params.{secrets.token_hex(6)}.json"
    write_json(f, {"command": command, "params": params})
    me = [sys.executable, "-I", str(Path(__file__).resolve()), "_worker", "--params", str(f)]
    if shutil.which("systemd-run") and Path("/run/systemd/system").is_dir():
        # After=docker: при выключении сервера служба останавливается раньше Docker и успевает запустить программы снова
        r = subprocess.run(["systemd-run", "--collect", "--quiet", "--no-block", "--property=After=docker.service",
                            f"--unit=slimhub-backup-{command.strip('_')}-{secrets.token_hex(3)}", *me],
                           capture_output=True)
        if r.returncode == 0:
            return
    subprocess.Popen(me, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def worker(command: str, params: dict, runner: Runner | None = None) -> None:
    runner = runner or Runner()
    if command == "_sizes":
        lock = open(ensure_run() / "sizes.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        sizes(load_config() or params)
        return
    if command == "_open":
        try:
            out = open_copy(params["dest"], params.get("run"), Path(params["pw"]), params.get("temp_pw"), runner)
        except BackupError as e:
            out = e.as_dict()
        write_json(RUN / f"open.{params['token']}.json", out)
        return
    lock = Lock()
    lock.acquire(wait=60)                # расписание могло занять замок на пару секунд
    try:
        recover(runner, show=False)
        if command == "_run":
            cfg = load_config()
            if cfg:
                run_backup(cfg, [tuple(p) for p in params["pairs"]], runner, reuse=bool(params.get("resume")),
                           resume=bool(params.get("resume")))
        elif command == "_restore":
            run_restore(params, runner)
    finally:
        lock.release()


def _start_job(command: str, params: dict, kind: str) -> dict:
    lock = Lock()
    lock.acquire()
    Job(kind, ["check"])                 # интерфейс сразу видит новую операцию, а не прошлый результат
    lock.release()
    _spawn(command, params)
    return {"ok": True, "started": True}


def all_pairs(cfg: dict) -> list[tuple[str, str]]:
    return [(d["id"], g) for d in cfg["dests"] for g in GROUPS
            if d.get("freq", {}).get(g, "off") != "off" and (g != "raids" or group_items(g, d["id"]))]


def cmd_resume(req: dict, runner: Runner) -> dict:
    """«Продолжить»: начатое идёт сразу, не дожидаясь паузы после неудач и времени расписания."""
    if req.get("restore") or req.get("cancel_restore"):
        rec = read_json(resume_file())
        if not rec:
            return {"ok": True, "started": False}
        if req.get("cancel_restore"):
            lock = Lock()
            lock.acquire()
            try:
                drop_resume(rec)
                publish(load_config())
            finally:
                lock.release()
            return {"ok": True}
        return _start_job("_restore", {**rec["req"], "resume": True}, "restore")
    cfg = load_config()
    if not cfg or not cfg["dests"]:
        raise BackupError("not_configured")
    st = load_status()
    pairs = pending_pairs(cfg, st)
    if not pairs:
        return {"ok": True, "started": False}
    for did in {d for d, _ in pairs}:
        st["dests"].setdefault(did, {}).pop("tried", None)
        st["dests"][did].pop("tries", None)
    if req.get("later"):
        st["pending"] = "resume"
        save_status(st)
        return {"ok": True, "later": True}
    save_status(st)
    return _start_job("_run", {"pairs": pairs, "resume": True}, "backup")


def cmd_run(req: dict, runner: Runner) -> dict:
    if req.get("resume") or req.get("cancel_restore"):      # то же действие sudo, что и «Сделать копию сейчас»
        return cmd_resume(req, runner)
    cfg = load_config()
    if not cfg or not cfg["dests"]:
        raise BackupError("not_configured")
    if req.get("later"):
        st = load_status()
        st["pending"] = True
        save_status(st)
        return {"ok": True, "later": True}
    return _start_job("_run", {"pairs": all_pairs(cfg)}, "backup")


def cmd_restore(req: dict, runner: Runner) -> dict:
    if not isinstance(req.get("run"), int) or req.get("mode") not in ("full", "apps", "slim", "pick"):
        raise BackupError("bad_request")
    items = req.get("items") or []
    if not all(isinstance(i, str) and (i in ("slim", *MEDIA_GROUPS, "rest") or APP_RE.match(i) or RAID_ITEM.match(i)) for i in items):
        raise BackupError("bad_request")
    pw, temp = _password_for(req)
    params = {"dest": str(req.get("dest")), "run": req["run"], "mode": req["mode"], "items": items,
              "pw": str(pw), "temp_pw": temp, "user_uid": req.get("user_uid")}
    try:
        return _start_job("_restore", params, "restore")
    except BackupError:
        if temp:
            pw.unlink(missing_ok=True)
        raise


def cmd_vpn_retry(req: dict, runner: Runner) -> dict:
    if not _stopped().get("blocked"):
        return {"ok": True, "connected": vpn_connected()}
    block_internet(runner)                        # правила заново: VPN могла перейти в другую группу процессов
    if not reconnect_vpn(runner, float(os.environ.get("SLIMHUB_BACKUP_VPN_WAIT") or 20)):
        return {"ok": True, "connected": False}
    j = read_json(RUN / "job.json")
    if j and (j.get("result") or {}).get("vpn") == "failed":
        j["result"].pop("vpn")                        # предупреждение снято
        for s in j["steps"]:
            if s["id"] == "vpn":
                s["status"] = "ok"
        write_json(RUN / "job.json", j, 0o644)
    return {"ok": True, "connected": True}


def cmd_tick(req: dict, runner: Runner, now: dt.datetime | None = None) -> dict:
    lock = Lock()
    try:
        lock.acquire()
    except BackupError:
        return {"ok": True, "skipped": "busy"}
    try:
        recover(runner)
        j = read_json(RUN / "job.json")
        if j and j.get("state") == "running" and time.time() - j.get("started", 0) > 90:   # оборвалась (выключение, сбой)
            j.update(state="error", error={"ok": False, "error": "interrupted"}, finished=time.time())
            write_json(RUN / "job.json", j, 0o644)
        elif j and j.get("bgActive"):                    # фоновую часть убили, а замок свободен: её больше никто не ведёт
            for x in j.get("bg") or []:
                if x.get("status") == "run":
                    x["status"] = "error"
            j.update(state="error", bgActive=False, error={"ok": False, "error": "interrupted"}, finished=time.time())
            write_json(RUN / "job.json", j, 0o644)
        now = now or dt.datetime.now()
        restoring = tick_restore(runner)
        if restoring:
            return restoring
        cfg = load_config()
        if not cfg or not cfg["dests"]:
            publish(cfg)
            return {"ok": True, "skipped": "not_configured"}
        st = load_status()
        if not st.get("since"):                          # первое расписание: прежние сроки не пропущены
            st["since"] = now.timestamp()
            save_status(st)
        if relogged(st):
            save_status(st)
        resume_asked = st.get("pending") == "resume"      # «Продолжить после фильма»
        manual = bool(st.get("pending")) and not resume_asked
        due, missed = plan(cfg, st, now)
        pairs = pending_pairs(cfg, st) if resume_asked else all_pairs(cfg) if manual else due
        if not manual and _stopped().get("blocked"):
            pairs = [p for p in pairs if not is_cloud(p[0])]          # интернет закрыт до подключения VPN
        _missed(cfg, st, missed, runner)
        _stale(cfg, st, runner)
        if not pairs:
            publish(cfg, st, now)
            return {"ok": True, "skipped": "not_due"}
        present = {c["id"] for c in all_dests(runner)}
        name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}
        # Назначения нет: диск вынут — ждём его молча, облако убрано из «Хранилищ» — нужен вход
        for did in {d for d, _ in pairs} - present:
            d = st["dests"].setdefault(did, {})
            code = "cloud_login" if is_cloud(did) else "dest_missing"
            if (d.get("error") or {}).get("code") != code:
                note_failure(d, BackupError(code), time.time())
            d["going"] = list(dict.fromkeys((d.get("going") or []) + [g for x, g in pairs if x == did]))
            tell(cfg, d, name.get(did, did), runner)
        if not manual:                                   # диск с готовой копией вынут: без него пришлось бы остановить программы
            now_due = pending_pairs(cfg, st) if resume_asked else plan(cfg, st, now, present)[0]
            pairs = [p for p in pairs if p in now_due]
        if not manual and not resume_asked:
            pairs = [p for p in pairs if ready(cfg, st, p, present)]
        pairs = [p for p in pairs if p[0] in present]
        if not pairs:
            save_status(st)
            return {"ok": True, "skipped": "waiting"}
        why = busy(runner)
        if why:
            st["deferred"] = why
            save_status(st)
            return {"ok": True, "skipped": why}
        cloud_sys = [d for d, g in pairs if g == "sys" and is_cloud(d)]
        local_sys = [d for d, g in pairs if g == "sys" and not is_cloud(d)]
        # Досылаем прежнюю копию, программы не трогаем; во время расписания вместо неё делается свежая
        resume = resume_asked or bool(not manual and cloud_sys and not local_sys and not night(now, cfg["schedule"])
                                      and all(owed_source(cfg, st, d, present) for d in cloud_sys))
        st["pending"] = False
        save_status(st)
        run_backup(cfg, pairs, runner, reuse=not manual, resume=resume)
        return {"ok": True, "ran": [list(p) for p in pairs]}
    finally:
        lock.release()


def ready(cfg: dict, st: dict, pair: tuple[str, str], present: set[str]) -> bool:
    """Пора ли пробовать: прошла пауза, и то, чего ждали, появилось (без этого операция только мелькала бы на экране)."""
    did, g = pair
    d = st["dests"].get(did) or {}
    if not may_retry(d, needs_stop(cfg, st, pair, present)):
        return False
    code = (d.get("error") or {}).get("code")
    if code == "no_network":
        return online(did)
    if code == "media_offline":
        try:
            for i in group_items(g, did):
                require_online(*item_paths(i, cfg))
        except BackupError:
            return False
    return True


def _missed(cfg: dict, st: dict, missed: dict, runner: Runner) -> None:
    """Сообщение о пропущенной копии: одно на срок."""
    at = max(missed.values(), default=0)
    if at > st.get("missed_told", 0):
        notify(cfg, "missed", text(cfg, "missed"), runner)
        st["missed_told"] = at
        save_status(st)


def _stale(cfg: dict, st: dict, runner: Runner) -> None:
    """Напоминание, если копии нет дольше трёх периодов; не чаще раза в неделю."""
    if time.time() - st.get("stale_told", 0) < 7 * 86400:
        return
    for d in cfg["dests"]:
        last = st["dests"].get(d["id"], {}).get("last") or {}
        for g, f in d.get("freq", {}).items():
            if f in PERIOD_DAYS and last.get(g) and time.time() - last[g] > 3 * PERIOD_DAYS[f] * 86400:
                notify(cfg, "stale", text(cfg, "stale", d.get("name") or d["id"]), runner)
                st["stale_told"] = time.time()
                save_status(st)
                return


COMMANDS = {"scan": cmd_scan, "keygen": cmd_keygen, "setup": cmd_setup, "edit": cmd_edit, "remove": cmd_remove,
            "settings": cmd_settings, "key": cmd_key, "hide-key": cmd_hide_key, "open": cmd_open, "run": cmd_run,
            "restore": cmd_restore, "vpn-retry": cmd_vpn_retry, "tick": cmd_tick, "limit": cmd_limit}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-backup")
    p.add_argument("command", choices=[*COMMANDS, "_worker"])
    p.add_argument("--params")
    args = p.parse_args(argv)
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))       # finally-блоки запустят программы снова
    try:
        if os.geteuid() != 0 and not os.environ.get("SLIMHUB_BACKUP_ALLOW_USER"):
            raise BackupError("need_root")
        try:
            cloud.migrate(ETC)                    # входы в облака прежних версий — в «Хранилища»
        except OSError:
            pass
        if args.command == "_worker":
            f = Path(args.params or "")
            if f.parent != RUN:
                raise BackupError("bad_request")
            data = read_json(f) or {}
            f.unlink(missing_ok=True)
            worker(data.get("command"), data.get("params") or {})
            return 0
        req = {}
        if not sys.stdin.isatty():
            raw = sys.stdin.read(65536).strip()
            if raw:
                req = json.loads(raw)
        if not isinstance(req, dict):
            raise BackupError("bad_request")
        # Пользователь экрана ТВ — тот, кто вызвал sudo; из запроса это поле не берётся.
        uid = os.environ.get("SUDO_UID", "")
        req["user_uid"] = int(uid) if uid.isdigit() and int(uid) > 0 else None
        out = COMMANDS[args.command](req, Runner())
    except BackupError as e:
        out = e.as_dict()
    except (ValueError, OSError) as e:
        out = {"ok": False, "error": "internal", "output": str(e)[:200]}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
