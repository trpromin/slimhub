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

Помощник не доверяет вызывающему: назначения берутся только из своего списка дисков, пути данных заданы здесь,
ключ и параметры передаются через stdin (их не видно в списке процессов). Ошибки — коды BackupError.code,
тексты на языке пользователя подбирает лаунчер. Только стандартная библиотека Python, restic, nft и docker.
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
EVENTS = ("error", "nospace", "vpn", "stale", "success")
DEFAULT_EVENTS = {"error": True, "nospace": True, "vpn": True, "stale": True, "success": False}
MEDIA_GROUPS = {"photo": ("data/images",), "film": ("data/movies", "data/shows", "data/tv")}
FILESYSTEMS = ("ext2", "ext3", "ext4", "xfs", "btrfs", "ntfs", "exfat", "vfat", "f2fs")
BUSY_BYTES_PER_SEC = 1024 * 1024            # сеть занята сильнее — идёт просмотр с другого устройства или загрузка
SCHEDULE_HOUR = 3
APP_RE = re.compile(r"^app:(?:[A-Za-z0-9][A-Za-z0-9._-]{0,63}/)?[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
NTFY_RE = re.compile(r"^https://[A-Za-z0-9.-]+(:\d+)?/[A-Za-z0-9_-]{8,64}$")


class BackupError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, **self.detail}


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


def publish(cfg: dict | None, st: dict | None = None) -> None:
    """Сводка без секретов — лаунчер читает её без sudo (строка состояния, главный экран копирования)."""
    st = st if st is not None else load_status()
    pub = {"configured": bool(cfg and cfg["dests"]), "dests": [], "blocked": bool(_stopped().get("blocked")),
           "deferred": st.get("deferred"), "pending": bool(st.get("pending"))}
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
    def __init__(self, repo: Path, runner: Runner, password_file: Path | None = None):
        self.repo, self.runner = repo, runner
        self.pw = password_file or key_file()

    def __call__(self, *args: str, check: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
        cache = STATE / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        r = self.runner.run(["restic", "-r", str(self.repo), "--password-file", str(self.pw), "--cache-dir", str(cache),
                             "--retry-lock", "5m", *args], check=False, timeout=timeout)
        if check and r.returncode != 0:
            text = (r.stderr or "") + (r.stdout or "")
            if "wrong password" in text:
                raise BackupError("wrong_key")
            if "no space left" in text.lower() or "disk quota" in text.lower():
                raise BackupError("no_space")
            raise BackupError("restic_failed", rc=r.returncode, output=text.strip()[-400:])
        return r

    def exists(self) -> bool:
        return (self.repo / "config").is_file()

    def init(self):
        """Создаёт хранилище; существующее проверяет нашим ключом (чужое не трогаем)."""
        if self.exists():
            try:
                self("cat", "config")
            except BackupError as e:
                if e.code == "wrong_key":
                    raise BackupError("repo_other_key")
                raise
            return
        self.repo.mkdir(mode=0o700, exist_ok=True)
        self("init")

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
                out.append({"id": s["id"], "item": item, "run": int(run), "paths": s.get("paths") or []})
        return out

    def backup(self, item: str, run: int, cfg: dict) -> bool:
        paths, excl = item_paths(item, cfg)
        have = [str(p) for p in paths if p.exists()]
        if not have:
            return False
        args = ["backup", "--host", RESTIC_HOST, "--tag", f"slimhub,item={item},run={run}"]
        for p in excl:
            args += ["--exclude", str(p)]
        r = self(*args, *have, check=False)
        if r.returncode == 3:            # часть файлов не прочиталась (например, удалены во время копии)
            return True
        if r.returncode != 0:
            text = (r.stderr or "").lower()
            if "no space left" in text or "disk quota" in text:
                raise BackupError("no_space")
            if "wrong password" in text:
                raise BackupError("wrong_key")
            raise BackupError("restic_failed", rc=r.returncode, output=(r.stderr or "").strip()[-400:])
        return True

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


def runtipi_containers(runner: Runner) -> list[str]:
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
        if managed == "true" or name.startswith("runtipi") or wd == str(TIPI) or wd.startswith(str(TIPI) + "/"):
            db = 0 if re.search(r"db|postgres|redis|mariadb|mysql|mongo|valkey", name) else 1
            out.append((db, name, cid))
    return [c for _, _, c in sorted(out)]           # базы первыми — так же и запускаем


def stop_apps(runner: Runner) -> list[str]:
    ids = runtipi_containers(runner)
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
           "stale": "Копии давно не было: {x}", "success": "Копия готова: {x}"},
    "de": {"error": "Sicherung fehlgeschlagen: {x}", "nospace": "Nicht genug Platz für die Sicherung: {x}",
           "vpn": "VPN wurde nach der Sicherung nicht verbunden. Das Internet des Servers ist gesperrt.",
           "stale": "Seit längerem keine Sicherung: {x}", "success": "Sicherung fertig: {x}"},
    "en": {"error": "Backup failed: {x}", "nospace": "Not enough space for the backup: {x}",
           "vpn": "VPN did not reconnect after the backup. The server's internet access is blocked.",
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


def is_due(last: float | None, freq: str, now: dt.datetime) -> bool:
    """Копия за период нужна с 03:00 того дня, когда период прошёл."""
    if freq not in PERIOD_DAYS:
        return False
    if not last:
        return True
    then = dt.datetime.fromtimestamp(last) - dt.timedelta(hours=SCHEDULE_HOUR)
    today = (now - dt.timedelta(hours=SCHEDULE_HOUR)).date()
    return (today - then.date()).days >= PERIOD_DAYS[freq]


def due_pairs(cfg: dict, st: dict, now: dt.datetime) -> list[tuple[str, str]]:
    out = []
    for d in cfg["dests"]:
        last = st["dests"].get(d["id"], {}).get("last") or {}
        for g in GROUPS:
            if is_due(last.get(g), d.get("freq", {}).get(g, "off"), now):
                out.append((d["id"], g))
    return out


def in_window(cfg: dict, st: dict, pairs: list[tuple[str, str]], now: dt.datetime) -> bool:
    """Ночью (03–07) копируем сразу; днём — только пропущенную больше чем на сутки или ни разу не сделанную."""
    if SCHEDULE_HOUR <= now.hour < SCHEDULE_HOUR + 4:
        return True
    for did, g in pairs:
        last = (st["dests"].get(did, {}).get("last") or {}).get(g)
        freq = next(d for d in cfg["dests"] if d["id"] == did)["freq"][g]
        if not last or time.time() - last > (PERIOD_DAYS[freq] + 1) * 86400:
            return True
    return False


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


def run_backup(cfg: dict, pairs: list[tuple[str, str]], runner: Runner) -> dict:
    """Копирует пары (назначение, группа). Ошибка одного назначения не отменяет остальные."""
    st = load_status()
    sys_dests = [d for d, g in pairs if g == "sys"]
    big = [(d, g) for d, g in pairs if g != "sys"]
    will_block = bool(sys_dests) and vpn_connected()
    steps = ["check"]
    if sys_dests:
        steps += (["block"] if will_block else []) + ["stop", "copy", "start"] + (["vpn"] if will_block else [])
    steps += (["files"] if big else []) + ["keep"]
    job = Job("backup", steps)
    run = int(time.time())
    errors: dict[str, str] = {}
    done: list[tuple[str, str]] = []
    cands = candidates(lsblk_nodes(runner))
    name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}

    def fail_dest(did: str, e: BackupError):
        errors[did] = e.code
        st["dests"].setdefault(did, {})["error"] = {"code": e.code, "ts": time.time(), **e.detail}
        notify(cfg, "nospace" if e.code == "no_space" else "error", text(cfg, "nospace" if e.code == "no_space" else "error", name[did]), runner)

    def copy(did: str, group: str):
        with Mounted(did, runner, cands) as mnt:
            restic = Restic(repo_path(mnt), runner)
            restic.init()
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            items = group_items(group)
            if not last.get(group):              # первая копия — полная: место проверяем заранее
                need = sum(tree_size(*item_paths(i, cfg)) for i in items)
                free = free_bytes(mnt)
                if need > free:
                    raise BackupError("no_space", need=need, free=free)
            copied = [restic.backup(i, run, cfg) for i in items]
            if any(copied):
                last[group] = time.time()
                done.append((did, group))

    try:
        job.step("check")
        if sys_dests:
            try:
                if will_block:
                    job.step("block")
                    block_internet(runner)
                job.step("stop")
                stop_apps(runner)
                job.step("copy")
                for did in sys_dests:
                    try:
                        copy(did, "sys")
                    except BackupError as e:
                        fail_dest(did, e)
            finally:
                job.step("start")
                failed = start_apps(runner)
                if failed:
                    errors["apps"] = "apps_not_started"
                    notify(cfg, "error", text(cfg, "error", "docker start"), runner)
        vpn_down = False
        if will_block:
            job.step("vpn")
            if not reconnect_vpn(runner):
                vpn_down = True              # данные скопированы: это предупреждение в конце, а не ошибка копии
                job.step("vpn", "error")
                notify(cfg, "vpn", text(cfg, "vpn"), runner)
        if big:
            job.step("files")
            for did, g in big:
                if did not in errors:
                    try:
                        copy(did, g)
                    except BackupError as e:
                        fail_dest(did, e)
        job.step("keep")
        for did in dict.fromkeys(d for d, _ in done):
            try:
                with Mounted(did, runner, cands) as mnt:
                    maintain(cfg, st, did, Restic(repo_path(mnt), runner))
            except BackupError as e:
                fail_dest(did, e)
        for did in dict.fromkeys(d for d, _ in pairs):
            if did not in errors:
                st["dests"].setdefault(did, {}).pop("error", None)
        st["pending"], st["deferred"] = False, None
        st["last_run"] = time.time()
        save_status(st)
        result = {"done": [list(x) for x in done], "errors": errors, "names": name}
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
    cfg = load_config() or {"dests": [], "keep": dict(DEFAULT_KEEP), "notify": {"url": None, "events": dict(DEFAULT_EVENTS)}}
    cfg.setdefault("user_uid", req.get("user_uid"))
    pw = Path(req["pw"])
    will_block = vpn_connected()
    job = Job("restore", ["check", "download"] + (["block"] if will_block else []) + ["stop", "replace", "start"]
              + (["vpn"] if will_block else []))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    staging = TIPI / ".slimhub-restore" / stamp
    previous = TIPI / ".slimhub-previous" / stamp
    stopped = False
    umask = os.umask(0o022)          # восстановленные папки должны быть доступны программам
    try:
        job.step("check")
        with Mounted(req["dest"], runner) as mnt:
            restic = Restic(repo_path(mnt), runner, pw)
            snaps = restic.snapshots()
            items = mode_items(req.get("mode"), snaps, int(req["run"]), req.get("items") or [])
            chosen = pick_snapshots(snaps, int(req["run"]), items)
            if not chosen:
                raise BackupError("nothing_selected")
            sys_items = [i for i in items if i in chosen and item_group(i) == "sys"]
            media_items = [i for i in items if i in chosen and item_group(i) != "sys"]
            TIPI.mkdir(parents=True, exist_ok=True)
            media_dir().mkdir(parents=True, exist_ok=True)
            need_sys = restic.restore_size([chosen[i]["id"] for i in sys_items])
            need_media = sum(extra_space(i, restic.restore_size([chosen[i]["id"]]), cfg) for i in media_items)
            same_fs = os.stat(TIPI).st_dev == os.stat(media_dir()).st_dev
            for where, need in ((TIPI, need_sys + (need_media if same_fs else 0)),
                                (media_dir(), 0 if same_fs else need_media)):
                if need and need > free_bytes(where):
                    raise BackupError("no_space", need=need, free=free_bytes(where))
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
            job.step("stop")
            stop_apps(runner)
            stopped = True
            job.step("replace")
            # проверяем после остановки программ: пока они не работают, новую ссылку подложить некому
            bad = outward_link([p for i in media_items for p in item_paths(i, cfg)[0]], media_dir())
            if bad:
                raise BackupError("unsafe_link", item=bad)
            if sys_items:
                shutil.rmtree(previous.parent, ignore_errors=True)        # хранится только одно прежнее состояние
                previous.mkdir(parents=True, mode=0o700)
                os.chmod(previous.parent, 0o700)
                swap_in(staging, previous, sys_items, cfg)
            for i in media_items:
                restic("restore", chosen[i]["id"], "--target", "/", "--include", str(media_dir()))
        job.step("start")
        stopped = False
        failed = start_apps(runner)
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
    return {"ok": True, "restic": shutil.which("restic") is not None, "dests": dests,
            "sizes": (cached or {}).get("sizes"), "sizing": not fresh,
            "apps": [i for i, _ in list_apps()], "has_key": key_file().is_file(), "vpn": vpn_connected(),
            "playing": playing(runner), "raid_present": any(c["kind"] == "raid" for c in cands),
            "config": None if not cfg else {"dests": cfg["dests"], "keep": cfg["keep"], "notify": cfg["notify"],
                                            "show_key": cfg.get("show_key", True)},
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
    cands = candidates(lsblk_nodes(runner))
    entries = [_dest_entry(d, cands) for d in wanted]
    if not cfg:
        pending = ETC / "key.pending"
        if not pending.is_file():
            raise BackupError("no_key")
        cfg = {"version": 1, "user_uid": req.get("user_uid"), "dests": [], "keep": dict(DEFAULT_KEEP),
               "notify": {"url": None, "events": dict(DEFAULT_EVENTS)}, "show_key": bool(req.get("show_key", True))}
        pw = pending
    else:
        pw = key_file()
    for e in entries:                              # сначала проверяем все хранилища, потом сохраняем
        with Mounted(e["id"], runner, cands) as mnt:
            Restic(repo_path(mnt), runner, pw).init()
    if pw.name == "key.pending":
        os.replace(pw, key_file())
    cfg["language"] = req.get("language") if req.get("language") in TEXTS else cfg.get("language", "en")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] not in {e["id"] for e in entries}] + entries
    save_config(cfg)
    return {"ok": True}


def cmd_edit(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg or not any(d["id"] == req.get("id") for d in cfg["dests"]):
        raise BackupError("not_configured")
    entry = _dest_entry(req, candidates(lsblk_nodes(runner)))
    cfg["dests"] = [entry if d["id"] == entry["id"] else d for d in cfg["dests"]]
    save_config(cfg)
    return {"ok": True}


def cmd_remove(req: dict, runner: Runner) -> dict:
    cfg = load_config()
    if not cfg:
        raise BackupError("not_configured")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] != req.get("id")]
    save_config(cfg)                               # сами копии на диске не удаляются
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
    return {"ok": True, "notify": cfg["notify"], "keep": cfg["keep"]}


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
    pw, temp = _password_for(req)
    try:
        with Mounted(str(req.get("dest")), runner) as mnt:
            restic = Restic(repo_path(mnt), runner, pw)
            if not restic.exists():
                raise BackupError("no_copy_here")
            snaps = restic.snapshots()
            dates = dates_of(snaps)[:24]
            out = []
            for d in dates:
                chosen = pick_snapshots(snaps, d["run"], sorted({s["item"] for s in snaps}))
                out.append({"run": d["run"], "items": sorted(chosen, key=lambda i: (i != "slim", i))})
            total, extra = {}, {}
            run = req.get("run") if isinstance(req.get("run"), int) else (out[0]["run"] if out else 0)
            for item, s in pick_snapshots(snaps, run, sorted({s["item"] for s in snaps})).items():
                total[item] = restic.restore_size([s["id"]])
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
        pairs = all_pairs(cfg) if st.get("pending") else due_pairs(cfg, st, now)
        _stale(cfg, st, runner)
        if not pairs or not (st.get("pending") or in_window(cfg, st, pairs, now)):
            publish(cfg, st)
            return {"ok": True, "skipped": "not_due"}
        why = busy(runner)
        if why:
            st["deferred"] = why
            save_status(st)
            return {"ok": True, "skipped": why}
        # Отсутствующий USB-диск не повод останавливать программы каждые пять минут: повтор раз в 6 часов.
        present = {c["id"] for c in candidates(lsblk_nodes(runner))}
        for did in {d for d, _ in pairs} - present:
            err = st["dests"].setdefault(did, {}).get("error") or {}
            if time.time() - err.get("ts", 0) > 6 * 3600:
                st["dests"][did]["error"] = {"code": "dest_missing", "ts": time.time()}
                name = next(d.get("name") or d["id"] for d in cfg["dests"] if d["id"] == did)
                notify(cfg, "error", text(cfg, "error", name), runner)
        pairs = [(d, g) for d, g in pairs if d in present
                 and time.time() - (st["dests"].get(d, {}).get("error") or {}).get("ts", 0) > 3600]
        st["pending"] = False
        save_status(st)
        if not pairs:
            return {"ok": True, "skipped": "no_destination"}
        run_backup(cfg, pairs, runner)
        return {"ok": True, "ran": [list(p) for p in pairs]}
    finally:
        lock.release()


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
            "restore": cmd_restore, "vpn-retry": cmd_vpn_retry, "tick": cmd_tick}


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
