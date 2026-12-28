"""slimhub-backup: общее: ошибки, запуск команд, пути и значения по умолчанию, файлы состояния, ключ восстановления, ошибки ввода-вывода."""
from __future__ import annotations

import base64
import errno
import json
import os
import re
import secrets
import socket
import stat
import tempfile
import time
import urllib.request
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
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
NET_LIMITS = (0, 2, 5, 10, 20, 50)           # Мбит/с отдельно для отправки в облако и загрузки из него, 0 — без ограничения
MBIT = 125_000                               # байт в секунду в одном Мбит/с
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
    """{"up": Мбит/с, "down": Мбит/с}. Прежний формат — одно число КиБ/с на отправку.
    Раньше окно считало в МБ/с: сохранённое «1» (МБ/с) уже не вариант и становится наименьшим, 2 Мбит/с, —
    ограничение не пропадает молча."""
    def one(v):
        if type(v) is not int or v <= 0:
            return 0
        return v if v in NET_LIMITS else NET_LIMITS[1] if v < NET_LIMITS[1] else 0
    if isinstance(value, dict):
        return {k: one(value.get(k)) for k in ("up", "down")}
    if value in CLOUD_LIMITS and value:
        return {"up": min(NET_LIMITS[1:], key=lambda c: abs(c - value * 1024 * 8 / 1e6)), "down": 0}
    return {"up": 0, "down": 0}


def load_limit(old=None) -> dict:
    """Ограничение скорости облаков. Лежит отдельно от настроек: оно нужно и восстановлению на новой установке."""
    saved = read_json(ETC / "limit.json")
    return norm_limit(saved if isinstance(saved, dict) else old)


def current_limit(fallback: dict | None = None) -> dict:
    """Ограничение, какое выбрано сейчас: файл — единственный источник правды (его пишут и окно «Скорость сети»,
    и «Параметры хранения»). Снимок, сделанный при старте операции, устаревает, если ограничение изменили на ходу.
    Файла ещё нет — берём переданное."""
    saved = read_json(ETC / "limit.json")
    return norm_limit(saved if isinstance(saved, dict) else fallback)


def save_limit(limit: dict) -> None:
    write_json(ETC / "limit.json", norm_limit(limit))


def bwlimit(limit: dict | None) -> str:
    """Для rclone: «отправка:загрузка» в байтах в секунду (суффикс B), off — без ограничения."""
    lim = norm_limit(limit)
    return ":".join(f"{lim[k] * MBIT}B" if lim[k] else "off" for k in ("up", "down"))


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


# ---------------------------------------------------------------- ключ восстановления

def wordlist() -> list[str]:
    return (Path(__file__).resolve().parent.parent / "backup_words.txt").read_text(encoding="utf-8").split()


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
