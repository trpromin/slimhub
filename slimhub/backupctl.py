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
    slimhub-backup cloud-keys|cloud-start|cloud-poll|cloud-form     вход в облако (backupcloud.py)
    slimhub-backup tick                 расписание, отложенные копии, восстановление после сбоя

Помощник не доверяет вызывающему: назначения берутся только из своего списка дисков, пути данных заданы здесь,
ключ и параметры передаются через stdin (их не видно в списке процессов). Ошибки — коды BackupError.code,
тексты на языке пользователя подбирает лаунчер. Только стандартная библиотека Python, restic, rclone, nft и docker.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import pwd
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

try:
    from slimhub import backupcloud as cloud                       # лаунчер и тесты
except ImportError:                                                # помощник: python3 -I, файл лежит рядом (каталог root)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import backupcloud as cloud

BackupError = cloud.BackupError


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
GROUPS = ("sys", "photo", "film", "rest")
FREQ = ("daily", "weekly", "monthly", "off")
PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}
KEEP_CHOICES = {"daily": (0, 3, 7, 14), "weekly": (0, 2, 4, 8, 12), "monthly": (0, 1, 3, 6, 12)}
DEFAULT_KEEP = {"daily": 3, "weekly": 4, "monthly": 1, "test": True}
EVENTS = ("error", "nospace", "vpn", "missed", "stale", "success")
DEFAULT_EVENTS = {"error": True, "nospace": True, "vpn": True, "missed": True, "stale": True, "success": False}
MEDIA_GROUPS = {"photo": ("data/images",), "film": ("data/movies", "data/shows", "data/tv")}
FILESYSTEMS = ("ext2", "ext3", "ext4", "xfs", "btrfs", "ntfs", "exfat", "vfat", "f2fs")
BUSY_BYTES_PER_SEC = 1024 * 1024            # сеть занята сильнее — идёт просмотр с другого устройства или загрузка
DEFAULT_SCHEDULE = {"time": "03:00", "wday": 6, "mday": 1}   # wday: 0 — понедельник; mday: 1…28, чтобы был в каждом месяце
LATE_START = 30 * 60                         # сервер включился не позже чем через столько после срока — копия идёт
RETRY_WINDOW = 4 * 3600                      # после ошибки повторяем только в эти часы после срока: каждый повтор останавливает программы
STAGE = "stage"                              # своё хранилище на системном диске: из него программы уходят в облако
CLOUD_LIMITS = (0, 1024, 2048, 4096)         # КиБ/с для отправки в облако, 0 — без ограничения
CLOUD_HOURS = 20                             # дольше одна отправка не идёт: ночная копия программ не должна ждать неделю
FRESH_HOURS = 20                             # копия на диске не старше — в облако уходит она, программы не останавливаются
DNS_APPS = re.compile(r"adguard|pi-?hole", re.I)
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


def write_json(path: Path, data, mode: int = 0o600) -> None:
    if path.parent == RUN:
        ensure_run()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def write_secret(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")          # mkstemp создаёт файл с правами 0600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    os.replace(tmp, path)


def load_config() -> dict | None:
    cfg = read_json(ETC / "config.json")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("dests"), list):
        return None
    cfg["keep"] = {**DEFAULT_KEEP, **(cfg.get("keep") or {})}
    cfg["notify"] = {"url": None, **(cfg.get("notify") or {})}
    cfg["notify"]["events"] = {**DEFAULT_EVENTS, **(cfg["notify"].get("events") or {})}
    cfg["limit"] = cfg.get("limit") if cfg.get("limit") in CLOUD_LIMITS else 0
    cfg["schedule"] = {**DEFAULT_SCHEDULE, **(cfg.get("schedule") or {})}
    return cfg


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
           "deferred": st.get("deferred"), "pending": bool(st.get("pending")),
           "missed": missed_at(cfg, st, now) if cfg else None}
    for d in (cfg or {}).get("dests", []):
        s = st["dests"].get(d["id"], {})
        pub["dests"].append({"id": d["id"], "name": d.get("name"), "kind": d.get("kind"), "freq": d.get("freq", {}),
                             "last": s.get("last"), "error": s.get("error")})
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


# ---------------------------------------------------------------- команды системы

class Runner:
    """Запуск внешних программ. В тестах заменяется подделкой."""

    def run(self, cmd: list[str], check: bool = True, timeout: float | None = 600, input: str | None = None,
            env: dict | None = None) -> subprocess.CompletedProcess:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input,
                               stdin=subprocess.DEVNULL if input is None else None,
                               env={**os.environ, "LC_ALL": "C", **(env or {})})
        except subprocess.TimeoutExpired:
            raise BackupError("command_timeout", command=cmd[0])
        except OSError as e:
            raise BackupError("command_missing", command=cmd[0], strerror=e.strerror)
        if check and r.returncode != 0:
            raise BackupError("command_failed", command=cmd[0], rc=r.returncode,
                              output=(r.stderr or r.stdout or "").strip()[-400:])
        return r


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
        whole = [m for m in mounts if roots.get(m, "/") == "/"]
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
                    "device": n.get("name"), "mount": whole[0] if whole else None})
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
# На каждое облако — свой rclone.conf (раздел «cloud»): rclone сам переписывает файл, когда обновляет токен.

def is_cloud(did) -> bool:
    return isinstance(did, str) and bool(cloud.ID_RE.match(did))


def cloud_file(cid: str, ext: str) -> Path:
    if not is_cloud(cid):
        raise BackupError("bad_request")
    return ETC / "clouds" / f"{cid}.{ext}"


def list_clouds() -> list[dict]:
    """Облака, в которые выполнен вход, — в том же виде, что диски в candidates()."""
    out = []
    for p in sorted((ETC / "clouds").glob("cloud-*.json")):
        d = read_json(p)
        if isinstance(d, dict) and is_cloud(p.stem) and d.get("kind") in cloud.KINDS and cloud_file(p.stem, "conf").is_file():
            out.append({"id": p.stem, "kind": d["kind"], "name": d.get("name") or d["kind"], "cloud": True, "mount": None,
                        "path": d.get("path"), "free": d.get("free"), "has_repo": bool(d.get("has_repo")), "ts": d.get("ts", 0)})
    return out


def save_cloud(cid: str, section: dict, info: dict) -> None:
    write_secret(cloud_file(cid, "conf"), cloud.dump_sections({"cloud": section}))
    os.chmod(cloud_file(cid, "conf").parent, 0o700)
    write_json(cloud_file(cid, "json"), {**info, "ts": time.time()})


def drop_cloud(cid: str) -> None:
    for ext in ("conf", "json", "hosts"):
        cloud_file(cid, ext).unlink(missing_ok=True)


class Place:
    """Место, где лежит копия: диск (подключается на время работы) или облако."""

    def __init__(self, did: str, runner: Runner, cands: list[dict] | None = None):
        self.id, self.runner = did, runner
        self.cloud = is_cloud(did)
        self.mounted = self.relay = self.root = None
        self.env: dict = {}
        if self.cloud:
            self.info = next((c for c in list_clouds() if c["id"] == did), None)
            if not self.info:
                raise BackupError("cloud_login")
        elif did != STAGE:
            self.mounted = Mounted(did, runner, cands)

    def __enter__(self) -> "Place":
        if self.cloud:
            self.repo = "rclone:cloud:" + self.info["path"]
            conf = cloud_file(self.id, "conf")
            self.env = {"RCLONE_CONFIG": str(conf)}
            sec = cloud.read_sections(conf.read_text(encoding="utf-8")).get("cloud") or {}
            if sec.get("type") == "onedrive" and sec.get("client_id") and not sec.get("client_secret"):
                self.relay = cloud.TokenRelay().__enter__()
                self.env["RCLONE_ONEDRIVE_TOKEN_URL"] = self.relay.url
        elif self.id == STAGE:
            self.root = STATE
            self.repo = STATE / STAGE
        else:
            self.root = self.mounted.__enter__()
            self.repo = repo_path(self.root)
        return self

    def __exit__(self, *a):
        if self.relay:
            self.relay.__exit__()
        if self.mounted:
            self.mounted.__exit__()

    def rclone(self, *args: str, timeout: float = 25) -> subprocess.CompletedProcess:
        r = self.runner.run(["rclone", "--contimeout", "10s", "--timeout", "20s", "--retries", "1", "--low-level-retries", "2",
                             *args], check=False, timeout=timeout, env=self.env)
        if r.returncode not in (0, 3):                     # 3 — папки нет
            text = (r.stderr or "") + (r.stdout or "")
            raise BackupError(cloud.classify(text) or "cloud_failed", output=text.strip()[-300:])
        return r

    def has_repo(self) -> bool:
        if not self.cloud:
            return (self.repo / "config").is_file()
        r = self.rclone("lsf", "--files-only", "cloud:" + self.info["path"])
        return r.returncode == 0 and "config" in r.stdout.split("\n")

    def free(self) -> int | None:
        """Свободное место; None — облако его не сообщает."""
        if not self.cloud:
            return free_bytes(self.root)
        try:
            d = json.loads(self.rclone("about", "--json", "cloud:").stdout or "{}")
        except (BackupError, ValueError):
            return None
        n = d.get("free")
        if n is None and d.get("total"):
            n = d["total"] - (d.get("used") or 0) - (d.get("trashed") or 0)
        return max(0, int(n)) if n is not None else None

    def refresh(self) -> dict:
        """Проверяет вход и запоминает место и наличие копии — экран показывает их без обращения к облаку."""
        info = read_json(cloud_file(self.id, "json")) or {}
        info.update(has_repo=self.has_repo(), free=self.free(), ts=time.time())
        write_json(cloud_file(self.id, "json"), info)
        return info

    def restic(self, pw: Path | None = None, limit: int = 0) -> "Restic":
        return Restic(self.repo, self.runner, pw, place=self, limit=limit)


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
    return paths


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
        excl += [media / REPO_DIR, media / "lost+found"]
        return [media], excl
    raise BackupError("bad_item", item=item)


def group_items(group: str) -> list[str]:
    if group == "sys":
        return ["slim"] + [i for i, _ in list_apps()]
    return [group]


def item_group(item: str) -> str:
    return "sys" if item == "slim" or item.startswith("app:") else item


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
    for item in ["slim"] + [i for i, _ in list_apps()] + ["photo", "film", "rest"]:
        paths, excl = item_paths(item, cfg)
        out[item] = tree_size(paths, excl)
    write_json(STATE / "sizes.json", {"ts": time.time(), "sizes": out})
    return out


# ---------------------------------------------------------------- restic

class Restic:
    def __init__(self, repo: Path | str, runner: Runner, password_file: Path | None = None, place: Place | None = None, limit: int = 0):
        self.repo, self.runner = repo, runner
        self.pw = password_file or key_file()
        self.place, self.limit = place, limit
        self.cloud = bool(place and place.cloud)

    def __call__(self, *args: str, check: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
        cache = STATE / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        cmd = ["restic", "-r", str(self.repo), "--password-file", str(self.pw), "--cache-dir", str(cache), "--retry-lock", "5m"]
        if self.cloud:
            cmd += ["-o", "rclone.program=rclone", "-o", "rclone.args=serve restic --stdio"]
            if self.limit:
                cmd += ["--limit-upload", str(self.limit)]
            if args[0] in ("backup", "copy"):
                # по истечении времени restic сам закрывает копию (SIGINT): отправленное остаётся, в следующий раз — остальное
                cmd = ["timeout", "--foreground", "-s", "INT", "-k", "300", str(CLOUD_HOURS * 3600), *cmd]
        r = self.runner.run([*cmd, *args], check=False, timeout=timeout, env=self.place.env if self.place else None)
        if self.cloud and r.returncode == 124:
            raise BackupError("cloud_partial")
        if check and r.returncode != 0:
            raise self.error(r)
        return r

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

    def copy_from(self, source: "Restic", ids: list[str]) -> None:
        """Снимки из локального хранилища в это; отправляются только данные, которых здесь ещё нет."""
        self("copy", "--from-repo", str(source.repo), "--from-password-file", str(source.pw), *ids)

    def snapshots(self) -> list[dict]:
        r = self("snapshots", "--json", "--no-lock")
        try:
            data = json.loads(r.stdout or "[]") or []
        except ValueError:
            raise BackupError("restic_failed", output="snapshots")
        out = []
        for s in data:
            tags = dict(t.split("=", 1) for t in s.get("tags") or [] if "=" in t)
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

    def backup(self, item: str, run: int, cfg: dict) -> bool:
        paths, excl = item_paths(item, cfg)
        have = [str(p) for p in paths if p.exists()]
        if not have:
            return False
        # размер — в метке: экран восстановления узнаёт его сразу, без чтения всего хранилища
        args = ["backup", "--host", RESTIC_HOST, "--tag", f"slimhub,item={item},run={run},size={tree_size(paths, excl)}"]
        for p in excl:
            args += ["--exclude", str(p)]
        r = self(*args, *have, check=False)
        if r.returncode == 3:            # часть файлов не прочиталась (например, удалены во время копии)
            return True
        if r.returncode != 0:
            raise self.error(r)
        return True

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
        _set_stopped(containers=ids)                # запоминаем до остановки: после сбоя tick запустит их снова
        runner.run(["docker", "stop", "-t", "60", *reversed(ids)], timeout=900)
    return ids


def start_apps(runner: Runner) -> list[str]:
    ids = _stopped().get("containers") or []
    failed = []
    for cid in ids:
        if runner.run(["docker", "start", cid], check=False, timeout=300).returncode != 0:
            failed.append(cid)
    _set_stopped(containers=[])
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

def notify(cfg: dict | None, event: str, text: str, runner: Runner) -> None:
    n = (cfg or {}).get("notify") or {}
    url = n.get("url")
    if not url or not NTFY_RE.match(url) or not (n.get("events") or {}).get(event):
        return
    blocked = _stopped().get("blocked")
    try:
        if blocked:
            block_internet(runner, also_self=True)
        req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST", headers={"Title": "Slimhub"})
        urllib.request.urlopen(req, timeout=20).close()
    except (OSError, ValueError, BackupError):
        pass
    finally:
        if blocked:
            try:
                block_internet(runner)
            except BackupError:
                pass


# Тексты уведомлений: помощник ставится отдельно от лаунчера, поэтому свои, на языке из настроек.
TEXTS = {
    "ru": {"error": "Копия не удалась: {x}", "nospace": "Не хватает места для копии: {x}",
           "vpn": "VPN не подключился после копии. Интернет на сервере заблокирован.",
           "missed": "Копия не сделана: сервер был выключен.",
           "stale": "Копии давно не было: {x}", "success": "Копия готова: {x}"},
    "de": {"error": "Sicherung fehlgeschlagen: {x}", "nospace": "Nicht genug Platz für die Sicherung: {x}",
           "vpn": "VPN wurde nach der Sicherung nicht verbunden. Das Internet des Servers ist gesperrt.",
           "missed": "Sicherung nicht erstellt: Der Server war ausgeschaltet.",
           "stale": "Seit längerem keine Sicherung: {x}", "success": "Sicherung fertig: {x}"},
    "en": {"error": "Backup failed: {x}", "nospace": "Not enough space for the backup: {x}",
           "vpn": "VPN did not reconnect after the backup. The server's internet access is blocked.",
           "missed": "Backup not made: the server was switched off.",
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


def plan(cfg: dict, st: dict, now: dt.datetime) -> tuple[list[tuple[str, str]], dict[tuple[str, str], float]]:
    """(что копировать сейчас, что пропущено: пара → срок).

    Копия идёт, если к сроку сервер был включён, даже когда её отложил фильм. Если он был выключен, сам он копию не
    догоняет: программы не должны остановиться посреди дня. Лаунчер показывает предупреждение, следующая — в свой срок."""
    due, missed = [], {}
    boot, t, sch = boot_time(), now.timestamp(), cfg["schedule"]
    today = last_slot("daily", now, sch).timestamp()
    for d in cfg["dests"]:
        s = st["dests"].get(d["id"], {})
        for g in GROUPS:
            freq = d.get("freq", {}).get(g, "off")
            if freq not in PERIOD_DAYS:
                continue
            last, at = (s.get("last") or {}).get(g), last_slot(freq, now, sch).timestamp()
            if last and (last >= at or at <= st.get("since", 0)):
                continue                                 # сделана, или срок относится к прежнему расписанию
            if s.get("error"):
                if boot <= today + LATE_START and t < today + RETRY_WINDOW:
                    due.append((d["id"], g))
            elif not last or s.get("resume") or boot <= at + LATE_START:
                due.append((d["id"], g))                 # самая первая копия срока не ждёт
            else:
                missed[(d["id"], g)] = at
    return due, missed


def missed_at(cfg: dict, st: dict, now: dt.datetime | None = None) -> float | None:
    return max(plan(cfg, st, now or dt.datetime.now())[1].values(), default=None)


# ---------------------------------------------------------------- ход операции

class Job:
    def __init__(self, kind: str, steps: list[str]):
        self.data = {"kind": kind, "state": "running", "steps": [{"id": s, "status": "wait"} for s in steps],
                     "started": time.time(), "finished": None, "error": None, "result": None, "pid": os.getpid()}
        self.save()

    def save(self):
        write_json(RUN / "job.json", self.data, 0o644)

    def step(self, sid: str, status: str = "run"):
        for s in self.data["steps"]:
            if status == "run" and s["status"] == "run":
                s["status"] = "ok"
            if s["id"] == sid:
                s["status"] = status
        self.save()

    def drop(self, *ids: str):
        """Этапы, которые не понадобились."""
        self.data["steps"] = [s for s in self.data["steps"] if s["id"] not in ids]
        self.save()

    def finish(self, result: dict | None = None):
        for s in self.data["steps"]:
            if s["status"] in ("run", "wait"):
                s["status"] = "ok"
        self.data.update(state="done", finished=time.time(), result=result)
        self.save()

    def fail(self, err: BackupError, result: dict | None = None):
        for s in self.data["steps"]:
            if s["status"] == "run":
                s["status"] = "error"
        self.data.update(state="error", finished=time.time(), error=err.as_dict(), result=result)
        self.save()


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

def recover(runner: Runner) -> None:
    """После сбоя или выключения: запустить остановленные программы, снять блокировку, если VPN уже есть."""
    s = _stopped()
    if s.get("containers"):
        start_apps(runner)
    if s.get("blocked") and vpn_connected():
        unblock_internet(runner)


def fresh_source(cfg: dict, st: dict, present: set[str]) -> str | None:
    """Недавняя копия программ на диске (или в своём хранилище): в облако можно отправить её, ничего не останавливая."""
    ids = [d["id"] for d in cfg["dests"] if not is_cloud(d["id"]) and d["id"] in present] + [STAGE]
    ok = {did: ((st["dests"].get(did) or {}).get("last") or {}).get("sys") or 0 for did in ids}
    best = max(ok, key=lambda k: ok[k])
    return best if time.time() - ok[best] < FRESH_HOURS * 3600 else None


def run_backup(cfg: dict, pairs: list[tuple[str, str]], runner: Runner, reuse: bool = False) -> dict:
    """Копирует пары (назначение, группа). Ошибка одного назначения не отменяет остальные.

    В облако настройки и программы уходят не напрямую: пока программы остановлены, интернет может быть заблокирован,
    а отправка идёт часами. Поэтому сначала копия на диск (RAID, USB или своё хранилище), затем, при работающих
    программах, снимки отправляются в облако. reuse — взять готовую свежую копию с диска и программы не останавливать."""
    st = load_status()
    cands = candidates(lsblk_nodes(runner))
    local_sys = [d for d, g in pairs if g == "sys" and not is_cloud(d)]
    cloud_sys = [d for d, g in pairs if g == "sys" and is_cloud(d)]
    big = [(d, g) for d, g in pairs if g != "sys"]
    source = fresh_source(cfg, st, {c["id"] for c in cands}) if cloud_sys and reuse and not local_sys else None
    will_block = bool(local_sys or (cloud_sys and not source)) and vpn_connected()
    offline = bool(_stopped().get("blocked"))            # интернет закрыт с прошлого раза, VPN так и не подключился
    stop_steps = ["block", "stop", "copy", "start", "vpn"]
    steps = ["check"]
    if local_sys or (cloud_sys and not source):
        steps += [x for x in stop_steps if will_block or x not in ("block", "vpn")]
    steps += (["upload"] if cloud_sys else []) + (["files"] if big else []) + ["keep"]
    job = Job("backup", steps)
    run = int(time.time())
    errors: dict[str, str] = {}
    done: list[tuple[str, str]] = []
    waiting: dict[str, str] = {}                         # облако: отправка продолжится сама — «vpn» или «partial»
    name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}

    def fail_dest(did: str, e: BackupError):
        errors[did] = e.code
        d = st["dests"].setdefault(did, {})
        old, now = d.get("error") or {}, time.time()
        told = old.get("told") if old.get("code") == e.code and now - (old.get("told") or 0) < 86400 else None
        d["error"] = {"code": e.code, "ts": now, "told": told or now, **e.detail}
        if not told:                                     # об одной и той же ошибке — не чаще раза в сутки
            notify(cfg, "nospace" if e.code == "no_space" else "error",
                   text(cfg, "nospace" if e.code == "no_space" else "error", name.get(did, did)), runner)

    def room(place: Place, need: int):
        free = place.free()
        if free is not None and need > free:
            raise BackupError("no_space", need=need, free=free)

    def copy(did: str, group: str):
        with Place(did, runner, cands) as place:
            restic = place.restic(limit=cfg.get("limit") or 0)
            restic.init()
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            items = group_items(group)
            if not last.get(group):              # первая копия — полная: место проверяем заранее
                room(place, sum(tree_size(*item_paths(i, cfg)) for i in items))
            copied = [restic.backup(i, run, cfg) for i in items]
            if any(copied):
                last[group] = time.time()
                if did != STAGE:
                    done.append((did, group))

    def upload(did: str, src: Place, snaps: list[dict]):
        with Place(did, runner) as place:
            restic = place.restic(limit=cfg.get("limit") or 0)
            restic.init()
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            if not last.get("sys"):
                room(place, sum(x["size"] or 0 for x in snaps))
            restic.copy_from(src.restic(), [x["id"] for x in snaps])
            last["sys"] = time.time()
            done.append((did, "sys"))

    def to_cloud(did: str, action):
        """Отправка в облако: «не закончено» — не ошибка, продолжится при следующей проверке расписания."""
        if did in errors or did in waiting:
            return
        try:
            action()
        except BackupError as e:
            if e.code == "cloud_partial":
                waiting[did] = "partial"
            else:
                fail_dest(did, e)

    try:
        job.step("check")
        # Облако проверяем до остановки программ: ради недоступного облака их не трогаем
        for did in dict.fromkeys(cloud_sys + [d for d, _ in big if is_cloud(d)]):
            if offline:
                waiting[did] = "vpn"
                continue
            try:
                with Place(did, runner) as place:
                    place.refresh()
            except BackupError as e:
                fail_dest(did, e)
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
                for did in local_sys:
                    try:
                        copy(did, "sys")
                        source = source or did
                    except BackupError as e:
                        fail_dest(did, e)
                if cloud_sys and not source:
                    try:
                        copy(STAGE, "sys")
                        source = STAGE
                    except BackupError as e:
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
        vpn_down = False
        if will_block and (local_sys or own):
            job.step("vpn")
            if not reconnect_vpn(runner):
                vpn_down = True              # данные скопированы: это предупреждение в конце, а не ошибка копии
                job.step("vpn", "error")
                notify(cfg, "vpn", text(cfg, "vpn"), runner)
                for did in dict.fromkeys(cloud_sys + [d for d, _ in big if is_cloud(d)]):
                    waiting.setdefault(did, "vpn")
        if cloud_sys and source:
            job.step("upload")
            with Place(source, runner, cands) as src:
                snaps = [x for x in src.restic().snapshots() if item_group(x["item"]) == "sys"]
                newest = max((x["run"] for x in snaps), default=0)
                snaps = [x for x in snaps if x["run"] == newest]
                for did in cloud_sys:
                    to_cloud(did, lambda did=did: upload(did, src, snaps))
        if big:
            job.step("files")
            for did, g in sorted(big, key=lambda p: is_cloud(p[0])):         # диски быстрее — сначала они
                if is_cloud(did):
                    to_cloud(did, lambda did=did, g=g: copy(did, g))
                elif did not in errors:
                    try:
                        copy(did, g)
                    except BackupError as e:
                        fail_dest(did, e)
        job.step("keep")
        for did in dict.fromkeys(d for d, _ in done):
            if did in errors or did in waiting:
                continue
            try:
                with Place(did, runner, cands) as place:
                    maintain(cfg, st, did, place.restic())
                    if place.cloud:
                        place.refresh()
            except BackupError as e:
                fail_dest(did, e)
        tidy_stage(cfg, st, runner)
        for did in dict.fromkeys(d for d, _ in pairs):
            d = st["dests"].setdefault(did, {})
            if did not in errors:
                d.pop("error", None)
            if did in waiting:
                d["resume"] = waiting[did]
            else:
                d.pop("resume", None)
        st["pending"], st["deferred"] = False, None
        st["last_run"] = time.time()
        save_status(st)
        result = {"done": [list(x) for x in done], "errors": errors, "names": name}
        if waiting:
            result["waiting"] = waiting
        if vpn_down:
            result["vpn"] = "failed"                 # интернет остаётся заблокированным: окно предложит подключить VPN
        dest_errors = [v for k, v in errors.items() if k != "apps"]
        if dest_errors:
            job.fail(BackupError(dest_errors[0]), result)
        else:
            job.finish(result)
            if done:
                notify(cfg, "success", text(cfg, "success", ", ".join(dict.fromkeys(name[d] for d, _ in done))), runner)
        return result
    except BackupError as e:
        job.fail(e)
        save_status(st)
        notify(cfg, "error", text(cfg, "error", e.code), runner)
        raise
    except Exception as e:  # noqa: BLE001 — ход операции не должен остаться «идёт»
        job.fail(BackupError("internal", output=str(e)[:200]))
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
    """Старые версии; раз в месяц — очистка места и пробное восстановление."""
    restic("forget", "--host", RESTIC_HOST, "--group-by", "host,paths", *forget_args(cfg["keep"]))
    d = st["dests"].setdefault(did, {})
    now = time.time()
    if now - d.get("pruned", 0) > 30 * 86400:
        if d.get("pruned"):
            restic("prune")
        d["pruned"] = now                 # в первый раз очищать ещё нечего — только отсчёт
    if cfg["keep"].get("test") and now - d.get("tested", 0) > 30 * 86400:
        test_restore(restic)
        d["tested"] = now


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


def safe_media(items: list[str], cfg: dict) -> None:
    bad = outward_link([p for i in items for p in item_paths(i, cfg)[0]], media_dir())
    if bad:
        raise BackupError("unsafe_link", item=bad)


def swap_in(staging: Path, previous: Path, items: list[str], cfg: dict) -> None:
    """Ставит восстановленное на место; прежнее сначала откладывается в previous."""
    home = config_home(cfg)
    for item in items:
        paths, _ = item_paths(item, cfg)
        for dst in paths:
            src = Path(str(staging) + str(dst))
            if home and dst == home / ".config" / "slimhub" and not os.path.lexists(src):
                # на новой установке пользователя могли назвать иначе: берём настройки из его прежней папки
                src = next(iter(sorted(staging.glob("home/*/.config/slimhub"))), src)
            if not os.path.lexists(src) or not _safe_parent(dst, home):
                continue
            if os.path.lexists(dst):
                old = Path(str(previous) + str(dst))
                if os.path.lexists(old):                    # уже отложено вместе с внешней папкой
                    shutil.rmtree(dst) if dst.is_dir() and not dst.is_symlink() else dst.unlink()
                else:
                    old.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dst), str(old))
            in_home = bool(home) and dst == home / ".config" / "slimhub"
            new_parent = in_home and not dst.parent.exists()
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            if in_home:
                u = pwd.getpwuid(cfg["user_uid"])
                _chown_tree(dst, u.pw_uid, u.pw_gid)
                if new_parent:
                    os.lchown(dst.parent, u.pw_uid, u.pw_gid)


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
    """req: dest, run, mode, items, pw (файл с ключом), user_uid."""
    cfg = load_config() or {"dests": [], "keep": dict(DEFAULT_KEEP), "schedule": dict(DEFAULT_SCHEDULE), "notify": {"url": None, "events": dict(DEFAULT_EVENTS)}}
    cfg.setdefault("user_uid", req.get("user_uid"))
    pw = Path(req["pw"])
    will_block = vpn_connected()
    from_cloud = is_cloud(req["dest"])
    job = Job("restore", ["check", "download"] + (["block"] if will_block else []) + ["stop", "replace", "start"]
              + (["vpn"] if will_block else []) + (["media"] if from_cloud else []))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    staging = TIPI / ".slimhub-restore" / stamp
    previous = TIPI / ".slimhub-previous" / stamp
    stopped = False
    umask = os.umask(0o022)          # восстановленные папки должны быть доступны программам
    try:
        job.step("check")
        with Place(req["dest"], runner) as place:
            restic = place.restic(pw)
            snaps = restic.snapshots()
            items = mode_items(req.get("mode"), snaps, int(req["run"]), req.get("items") or [])
            chosen = pick_snapshots(snaps, int(req["run"]), items)
            if not chosen:
                raise BackupError("nothing_selected")
            sys_items = [i for i in items if i in chosen and item_group(i) == "sys"]
            media_items = [i for i in items if i in chosen and item_group(i) != "sys"]
            TIPI.mkdir(parents=True, exist_ok=True)
            media_dir().mkdir(parents=True, exist_ok=True)
            need_sys = sum(restic.size_of(chosen[i]) for i in sys_items)
            need_media = sum(extra_space(i, restic.size_of(chosen[i]), cfg) for i in media_items)
            same_fs = os.stat(TIPI).st_dev == os.stat(media_dir()).st_dev
            for where, need in ((TIPI, need_sys + (need_media if same_fs else 0)),
                                (media_dir(), 0 if same_fs else need_media)):
                if need and need > free_bytes(where):
                    raise BackupError("no_space", need=need, free=free_bytes(where))
            # Из облака фото и файлы загружаются в конце: при остановленных программах интернет может быть закрыт
            later = media_items if from_cloud else []
            now_media = [] if from_cloud else media_items
            if not later:
                job.drop("media")
            if later and not sys_items:
                will_block = False
                job.drop("download", "block", "stop", "replace", "start", "vpn")
            job.step("download")
            if sys_items:
                shutil.rmtree(staging.parent, ignore_errors=True)
                staging.mkdir(parents=True, mode=0o700)
                os.chmod(staging.parent, 0o700)
                for i in sys_items:
                    restic("restore", chosen[i]["id"], "--target", str(staging))
            if will_block:
                job.step("block")
                block_internet(runner)
            if sys_items or now_media:
                job.step("stop")
                stop_apps(runner)
                stopped = True
                job.step("replace")
            # проверяем после остановки программ: пока они не работают, новую ссылку подложить некому
            safe_media(now_media, cfg)
            if sys_items:
                shutil.rmtree(previous.parent, ignore_errors=True)        # хранится только одно прежнее состояние
                previous.mkdir(parents=True, mode=0o700)
                os.chmod(previous.parent, 0o700)
                swap_in(staging, previous, sys_items, cfg)
            for i in now_media:
                restic("restore", chosen[i]["id"], "--target", "/", "--include", str(media_dir()))
        job.step("start")
        failed = start_apps(runner) if stopped else []
        stopped = False
        adopt(req, pw)
        result = {"items": items, "apps_failed": len(failed)}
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
        if later:
            if not internet:
                raise BackupError("cloud_blocked")       # программы восстановлены, а фото и файлы — нет: это уже ошибка
            job.step("media")
            # DNS-сервер (AdGuard Home, Pi-hole) продолжает работать: без него облако не найти
            stop_apps(runner, keep_dns=True)
            stopped = True
            safe_media(later, cfg)
            with Place(req["dest"], runner) as place:
                restic = place.restic(pw)
                for i in later:
                    restic("restore", chosen[i]["id"], "--target", "/", "--include", str(media_dir()))
            result["apps_failed"] += len(start_apps(runner))
            stopped = False
        job.finish(result)
        return result
    except BackupError as e:
        job.fail(e)
        raise
    except Exception as e:  # noqa: BLE001
        job.fail(BackupError("internal", output=str(e)[:200]))
        raise
    finally:
        os.umask(umask)
        if stopped:
            start_apps(runner)
        if _stopped().get("blocked") and vpn_connected():
            unblock_internet(runner)
        shutil.rmtree(staging.parent, ignore_errors=True)
        if req.get("temp_pw"):
            try:
                pw.unlink()
            except OSError:
                pass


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
    for k in ("mount", "path"):
        info.pop(k, None)
    return info


def cmd_scan(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    base = cfg or {"user_uid": req.get("user_uid")}
    cached = read_json(STATE / "sizes.json")
    fresh = cached and time.time() - cached.get("ts", 0) < 900
    if not fresh:
        _spawn("_sizes", {"user_uid": base.get("user_uid")})
    st = load_status()
    cands = candidates(lsblk_nodes(runner))
    running = (read_json(RUN / "job.json") or {}).get("state") == "running"
    dests = [_dest_report(c, runner) if (c["mount"] or not running) else {**c, "free": None} for c in cands]
    dests += [{k: v for k, v in c.items() if k not in ("mount", "path", "ts")} for c in list_clouds()]
    return {"ok": True, "restic": shutil.which("restic") is not None, "dests": dests,
            "sizes": (cached or {}).get("sizes"), "sizing": not fresh,
            "apps": [i for i, _ in list_apps()], "has_key": key_file().is_file(), "vpn": vpn_connected(),
            "playing": playing(runner), "raid_present": any(c["kind"] == "raid" for c in cands),
            "cloud": cloud_state(runner),
            "config": None if not cfg else {"dests": cfg["dests"], "keep": cfg["keep"], "notify": cfg["notify"], "limit": cfg["limit"], "schedule": cfg["schedule"],
                                            "show_key": cfg.get("show_key", True)},
            "next": next_slot(cfg) if cfg else None, "missed": missed_at(cfg, st) if cfg else None,
            "status": st, "blocked": bool(_stopped().get("blocked"))}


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
        freq = {g: (v if g == "sys" else "off") for g, v in freq.items()}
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
    save_config(cfg)                               # сами копии не удаляются
    if is_cloud(req.get("id")):
        drop_cloud(req["id"])                      # а данные входа в облако — да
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
        if req["limit"] not in CLOUD_LIMITS:
            raise BackupError("bad_request")
        cfg["limit"] = req["limit"]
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
        if n.get("enable") is False:
            cfg["notify"]["url"] = None
        for k in EVENTS:
            if k in (n.get("events") or {}):
                cfg["notify"]["events"][k] = bool(n["events"][k])
    save_config(cfg)
    return {"ok": True, "notify": cfg["notify"], "keep": cfg["keep"], "limit": cfg["limit"], "schedule": cfg["schedule"]}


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


# ---------------------------------------------------------------- вход в облако

def rclone_backends(runner: Runner) -> set[str]:
    r = runner.run(["rclone", "help", "backends"], check=False, timeout=20)
    return {line.split()[0] for line in r.stdout.splitlines() if line.startswith("  ") and line.split()}


def cloud_state(runner: Runner) -> dict:
    """Какие облака можно выбрать: MEGA, например, есть не в каждой сборке rclone."""
    if not shutil.which("rclone"):
        return {"rclone": False, "kinds": [], "keys": []}
    have = rclone_backends(runner)
    keys = read_json(ETC / "cloud-keys.json") or {}
    return {"rclone": True, "kinds": [k for k, v in cloud.KINDS.items() if v["type"] is None or v["type"] in have],
            "keys": [k for k in keys if k in cloud.OAUTH]}


def _cloud_kind(req: dict, login: str) -> str:
    kind = req.get("kind")
    if kind not in cloud.KINDS or cloud.KINDS[kind]["login"] not in (login, "import" if login == "form" else login):
        raise BackupError("bad_request")
    if not shutil.which("rclone"):
        raise BackupError("rclone_missing")
    return kind


def _cloud_id(req: dict) -> str:
    """Новое облако или повторный вход в уже настроенное."""
    if req.get("id") is None:
        cfg = load_config()
        used = {d["id"] for d in (cfg or {}).get("dests", [])}
        for c in list_clouds():                       # входы, которыми так и не воспользовались
            if c["id"] not in used and time.time() - c["ts"] > 3600:
                drop_cloud(c["id"])
        return "cloud-" + secrets.token_hex(4)
    if not is_cloud(req["id"]):
        raise BackupError("bad_request")
    return req["id"]


def cmd_cloud_keys(req: dict, runner: Runner) -> dict:
    """Свои ключи приложения (один раз на вид облака). Пустой запрос — забыть."""
    kind = _cloud_kind(req, "device")
    keys = read_json(ETC / "cloud-keys.json") or {}
    if req.get("forget"):
        keys.pop(kind, None)
    else:
        cid, secret = cloud.clean(req.get("client_id")), cloud.clean(req.get("client_secret"))
        if not re.match(r"^[A-Za-z0-9._-]{8,200}$", cid):
            raise BackupError("cloud_field", field="client_id")
        if cloud.KINDS[kind]["secret"] and not secret:
            raise BackupError("cloud_field", field="client_secret")
        entry = {"client_id": cid, **({"client_secret": secret} if cloud.KINDS[kind]["secret"] else {})}
        cloud.device_start(kind, entry)               # сразу проверяем: облако должно выдать код
        keys[kind] = entry
    write_json(ETC / "cloud-keys.json", keys)
    return {"ok": True}


def cmd_cloud_start(req: dict, runner: Runner) -> dict:
    kind = _cloud_kind(req, "device")
    keys = (read_json(ETC / "cloud-keys.json") or {}).get(kind)
    if not keys:
        raise BackupError("cloud_no_keys")
    cid = _cloud_id(req)
    d = cloud.device_start(kind, keys)
    write_json(ETC / "cloud-pending.json", {"id": cid, "kind": kind, **d})
    return {"ok": True, "id": cid, "code": d["user_code"], "url": d["url"], "interval": d["interval"], "expires": d["expires"]}


def cmd_cloud_poll(req: dict, runner: Runner) -> dict:
    p = read_json(ETC / "cloud-pending.json")
    if not p or p["id"] != req.get("id"):
        raise BackupError("cloud_expired")
    keys = (read_json(ETC / "cloud-keys.json") or {}).get(p["kind"])
    if not keys or time.time() > p["expires"]:
        raise BackupError("cloud_expired")
    if time.time() - p.get("asked", 0) < p["interval"]:
        return {"ok": True, "state": "pending"}
    write_json(ETC / "cloud-pending.json", {**p, "asked": time.time()})
    token = cloud.device_poll(p["kind"], keys, p["device_code"])
    if not token:
        return {"ok": True, "state": "pending"}
    (ETC / "cloud-pending.json").unlink(missing_ok=True)
    return _connect(p["id"], p["kind"], cloud.device_section(p["kind"], keys, token), cloud.FOLDER,
                    cloud.KINDS[p["kind"]]["name"], runner)


def cmd_cloud_form(req: dict, runner: Runner) -> dict:
    kind = _cloud_kind(req, "form")
    fields = req.get("fields")
    if not isinstance(fields, dict):
        raise BackupError("bad_request")
    if kind == "other":
        section, path, name = cloud.import_section(fields.get("config"), fields.get("folder"))
    else:
        section, path, name = cloud.form_section(
            kind, fields, lambda pw: runner.run(["rclone", "obscure", "-"], input=pw, timeout=20).stdout.strip())
    if section["type"] not in rclone_backends(runner):
        raise BackupError("cloud_unsupported", output=section["type"])
    return _connect(_cloud_id(req), kind, section, path, name, runner)


def _connect(cid: str, kind: str, section: dict, path: str, name: str, runner: Runner) -> dict:
    """Сохраняет вход и проверяет его: создаёт папку копии. Не вышло — прежний вход остаётся как был."""
    old = [(cloud_file(cid, x), cloud_file(cid, x).read_bytes() if cloud_file(cid, x).is_file() else None)
           for x in ("conf", "json", "hosts")]
    if section["type"] == "sftp" and kind == "sftp":
        # ключ сервера запоминаем при входе: подменённому серверу пароль потом не отправится
        r = runner.run(["ssh-keyscan", "-T", "8", "-p", section["port"], section["host"]], check=False, timeout=20)
        hosts = "\n".join(x for x in r.stdout.splitlines() if x and not x.startswith("#"))
        if not hosts:
            raise BackupError("cloud_offline")
        write_secret(cloud_file(cid, "hosts"), hosts)
        section = {**section, "known_hosts_file": str(cloud_file(cid, "hosts"))}
    try:
        save_cloud(cid, section, {"kind": kind, "name": name, "path": path})
        with Place(cid, runner) as place:
            place.rclone("mkdir", "cloud:" + path)
            info = place.refresh()
    except BackupError:
        for f, data in old:
            if data is None:
                f.unlink(missing_ok=True)
            else:
                f.write_bytes(data)
        raise
    st = load_status()
    if (st["dests"].get(cid) or {}).pop("error", None):          # вошли снова: прежняя ошибка больше не держит расписание
        save_status(st)
        publish(load_config(), st)
    return {"ok": True, "state": "ok", "id": cid, "name": name, "free": info.get("free"), "has_repo": info.get("has_repo")}


def _spawn(command: str, params: dict) -> None:
    """Долгая операция отдельно от вызывающего: своя служба systemd (переживает перезапуск лаунчера)."""
    f = ensure_run() / f"params.{secrets.token_hex(6)}.json"
    write_json(f, {"command": command, "params": params})
    me = [sys.executable, "-I", str(Path(__file__).resolve()), "_worker", "--params", str(f)]
    if shutil.which("systemd-run") and Path("/run/systemd/system").is_dir():
        r = subprocess.run(["systemd-run", "--collect", "--quiet", "--no-block",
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
        recover(runner)
        if command == "_run":
            cfg = load_config()
            if cfg:
                run_backup(cfg, [tuple(p) for p in params["pairs"]], runner)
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
    return [(d["id"], g) for d in cfg["dests"] for g in GROUPS if d.get("freq", {}).get(g, "off") != "off"]


def cmd_run(req: dict, runner: Runner) -> dict:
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
    if not all(isinstance(i, str) and (i in ("slim", "photo", "film", "rest") or APP_RE.match(i)) for i in items):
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
        cfg = load_config()
        if not cfg or not cfg["dests"]:
            publish(cfg)
            return {"ok": True, "skipped": "not_configured"}
        now = now or dt.datetime.now()
        st = load_status()
        if not st.get("since"):                          # первое расписание: прежние сроки не пропущены
            st["since"] = now.timestamp()
            save_status(st)
        manual = bool(st.get("pending"))
        due, missed = plan(cfg, st, now)
        pairs = all_pairs(cfg) if manual else due
        if not manual and _stopped().get("blocked"):
            pairs = [p for p in pairs if not is_cloud(p[0])]          # интернет закрыт до подключения VPN
        _missed(cfg, st, missed, runner)
        _stale(cfg, st, runner)
        if not pairs:
            publish(cfg, st, now)
            return {"ok": True, "skipped": "not_due"}
        why = busy(runner)
        if why:
            st["deferred"] = why
            save_status(st)
            return {"ok": True, "skipped": why}
        # Отсутствующий USB-диск не повод останавливать программы каждые пять минут: повтор раз в 6 часов.
        present = {c["id"] for c in all_dests(runner)}
        for did in {d for d, _ in pairs} - present:
            err = st["dests"].setdefault(did, {}).get("error") or {}
            if time.time() - err.get("ts", 0) > (24 if is_cloud(did) else 6) * 3600:
                st["dests"][did]["error"] = {"code": "cloud_login" if is_cloud(did) else "dest_missing", "ts": time.time()}
                name = next(d.get("name") or d["id"] for d in cfg["dests"] if d["id"] == did)
                notify(cfg, "error", text(cfg, "error", name), runner)
        pairs = [(d, g) for d, g in pairs if d in present
                 and time.time() - (st["dests"].get(d, {}).get("error") or {}).get("ts", 0) > 3600]
        st["pending"] = False
        save_status(st)
        if not pairs:
            return {"ok": True, "skipped": "no_destination"}
        run_backup(cfg, pairs, runner, reuse=not manual)
        return {"ok": True, "ran": [list(p) for p in pairs]}
    finally:
        lock.release()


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
            "restore": cmd_restore, "vpn-retry": cmd_vpn_retry, "cloud-keys": cmd_cloud_keys, "cloud-start": cmd_cloud_start,
            "cloud-poll": cmd_cloud_poll, "cloud-form": cmd_cloud_form, "tick": cmd_tick}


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
