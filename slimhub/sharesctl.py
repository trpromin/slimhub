#!/usr/bin/env python3
"""slimhub-shares — сетевые папки (SMB, Samba) для лаунчера Slimhub.

Один файл служит двум целям, как raidctl.py:

  · лаунчер (обычный пользователь) импортирует его: читает состояние, просматривает папки, проверяет ввод;
  · тот же файл в /usr/local/lib/slimhub-shares/ (root:root) запускается через sudo как
    /usr/local/sbin/slimhub-shares и выполняет всё, что требует прав root. Параметры (и пароль) — JSON через stdin:

        slimhub-shares setup | share-save | share-del | user-save | user-del | opts | power | mkdir | status
        slimhub-shares apply | clean | teardown          (только root: install.sh, таймер, uninstall.sh)

Правила доступа:
  · вход только по имени и паролю, только из частных (домашних) сетей; SMB 1 выключен;
  · все операции с файлами идут от владельца медиатеки (force user): права на диске не меняются, файлы,
    скопированные по сети, доступны Jellyfin, Immich и другим программам;
  · открыть можно только папки внутри медиатеки и подключённых дисков (/mnt, /srv, /media); папку, внутри
    которой лежат фото Immich, и папку резервных копий — нельзя; фото Immich — только для просмотра.

Состояние (без паролей): /var/lib/slimhub-shares/state.json. Только стандартная библиотека Python.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pwd
import grp
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path


def _env(name: str, default: str) -> Path:
    # Пути можно переопределить переменными окружения — так работают тесты; sudo окружение сбрасывает.
    return Path(os.environ.get("SLIMHUB_SHARES_" + name) or default)


MEDIA = _env("MEDIA", "/opt/runtipi/media" if os.path.isdir("/opt/runtipi") else "/srv/media")
ROOTS = [Path(x) for x in (os.environ.get("SLIMHUB_SHARES_ROOTS") or "/mnt:/srv:/media").split(":") if x]
STATE_DIR = _env("STATE", "/var/lib/slimhub-shares")
RUN_DIR = _env("RUN", "/run/slimhub-shares")
SMB_CONF = _env("SMBCONF", "/etc/samba/smb.conf")
AVAHI_FILE = _env("AVAHI", "/etc/avahi/services/slimhub-smb.service")
SYSTEMD = _env("SYSTEMD", "/run/systemd/system")

SERVER_NAME = "SLIMHUB"
MARK = "# slimhub-shares: файл создаётся Slimhub (Настройки → Диски и копии → Сетевые папки), правки будут перезаписаны"
BACKUP_NAME = "slimhub-backup"           # папка копий на RAID и USB: по сети не открывается
TRASH_DIR = ".recycle"
TRASH_DAYS = 30
USER_RE = re.compile(r"^[a-z][a-z0-9_-]{1,30}$")
NAME_BAD = re.compile(r'[\\/\[\]:|<>+=;,*?"%#\x00-\x1f\x7f]')
PATH_BAD = re.compile(r'[%"\\\x00-\x1f\x7f]')
RESERVED = ("global", "homes", "printers", "print$", "ipc$", "admin$")
RIGHTS = ("no", "ro", "rw")
PASS_MIN, PASS_MAX = 8, 127
PRIVATE_NETS = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")
DEFAULT_OPTS = {"discover": True, "smb2": False, "encrypt": False}
# Готовые папки: (id, путь внутри медиатеки, только просмотр). Названия на языке интерфейса присылает лаунчер.
PRESETS = (("share", "share", False), ("movies", "data/movies", False), ("tv", "data/tv", False),
           ("music", "data/music", False), ("photo", "data/images/immich", True), ("down", "torrents/complete", False))
SETUP_STEPS = ["samba", "folders", "config", "user", "services"]


class ShareError(Exception):
    """Ошибка с кодом; параметры нужны для текста на языке пользователя."""

    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, **self.detail}


# ---------------------------------------------------------------- проверки ввода

def check_user_name(name) -> str:
    if not isinstance(name, str) or not USER_RE.match(name):
        raise ShareError("bad_user")
    return name


def check_password(value) -> str:
    if not isinstance(value, str) or not PASS_MIN <= len(value) <= PASS_MAX or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ShareError("bad_password", min=PASS_MIN)
    return value


def check_share_name(name) -> str:
    n = name.strip() if isinstance(name, str) else ""
    if not n or len(n) > 60 or NAME_BAD.search(n) or n.lower() in RESERVED or n.startswith(".") or n.endswith("."):
        raise ShareError("bad_name")
    return n


def check_folder_name(name) -> str:
    n = name.strip() if isinstance(name, str) else ""
    if not n or len(n.encode()) > 200 or n.startswith(".") or "/" in n or PATH_BAD.search(n) or n == BACKUP_NAME:
        raise ShareError("bad_name")
    return n


def immich_dir() -> Path:
    return MEDIA / "data" / "images" / "immich"


def _inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def browsable(path: Path) -> bool:
    """Папка внутри разрешённых мест: медиатека или диски /mnt, /srv, /media."""
    return _inside(path, MEDIA) or any(_inside(path, r) for r in ROOTS)


def refuse_reason(path: Path) -> str | None:
    """Почему эту папку нельзя открыть для сети целиком: root | immich | backup | hidden. None — можно."""
    if not browsable(path) or path in ROOTS or path == MEDIA:
        return "root"
    if BACKUP_NAME in path.parts:
        return "backup"
    if any(p.startswith(".") or p == "lost+found" for p in path.parts[1:]):
        return "hidden"
    if path != immich_dir() and path in immich_dir().parents:
        return "immich"
    try:
        if (path / BACKUP_NAME).is_dir():
            return "backup"
    except OSError:
        pass
    return None


def read_only_path(path: Path) -> bool:
    return _inside(path, immich_dir())


def check_path(value, must_exist: bool = True) -> Path:
    if not isinstance(value, str) or not value.startswith("/") or PATH_BAD.search(value) or value != value.strip():
        raise ShareError("bad_path", path=str(value))
    path = Path(os.path.normpath(value))
    reason = refuse_reason(path)
    if reason:
        raise ShareError("path_" + reason, path=str(path))
    if must_exist:
        # ссылка в пути увела бы доступ за пределы разрешённых мест
        if not path.is_dir() or os.path.realpath(path) != str(path):
            raise ShareError("path_missing", path=str(path))
    return path


def preset_path(pid: str) -> Path:
    for i, rel, _ro in PRESETS:
        if i == pid:
            return MEDIA / rel
    raise ShareError("bad_args")


# ---------------------------------------------------------------- состояние

def state_file() -> Path:
    return STATE_DIR / "state.json"


def load_state() -> dict:
    try:
        with open(state_file(), encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict):
            raise ValueError
    except (OSError, ValueError):
        st = {}
    st.setdefault("on", False)
    st.setdefault("configured", False)
    st.setdefault("shares", [])
    st.setdefault("users", [])
    st["opts"] = {**DEFAULT_OPTS, **(st.get("opts") or {})}
    return st


def _write_json(path: Path, data, mode: int = 0o644) -> None:
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def save_state(st: dict) -> None:
    _write_json(state_file(), st)


def job_file() -> Path:
    return RUN_DIR / "job.json"


def read_job() -> dict | None:
    try:
        with open(job_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class Job:
    def __init__(self, steps: list[str]):
        self.data = {"state": "running", "steps": [{"id": s, "status": "wait"} for s in steps], "error": None,
                     "ts": int(time.time())}
        self.current = None
        self.save()

    def save(self):
        _write_json(job_file(), self.data)

    def step(self, sid: str):
        for s in self.data["steps"]:
            if s["id"] == self.current:
                s["status"] = "ok"
            if s["id"] == sid:
                s["status"] = "run"
        self.current = sid
        self.save()

    def done(self):
        for s in self.data["steps"]:
            s["status"] = "ok"
        self.data["state"] = "done"
        self.save()

    def fail(self, err: ShareError):
        for s in self.data["steps"]:
            if s["id"] == self.current:
                s["status"] = "fail"
        self.data["state"] = "error"
        self.data["error"] = err.as_dict()
        self.save()


# ---------------------------------------------------------------- просмотр папок (без root)

def listdir(value: str) -> dict:
    """Папки для окна выбора. Пустой путь — список мест: медиатека и подключённые диски."""
    if not value:
        dirs = []
        if MEDIA.is_dir():
            dirs.append({"path": str(MEDIA), "kind": "media"})
        for root in ROOTS:
            for d in _subdirs(root):
                if _inside(MEDIA, d):
                    continue                      # медиатека уже в списке
                # /media/<пользователь>/<диск> — показываем сами диски, а не папку пользователя
                subs = _subdirs(d) if root.name == "media" and not os.path.ismount(d) else []
                mounted = [s for s in subs if os.path.ismount(s)]
                dirs += [{"path": str(x), "kind": "disk"} for x in (mounted or [d])]
        return {"ok": True, "path": "", "up": "", "reason": None, "dirs": [{**d, "name": os.path.basename(d["path"])} for d in dirs]}
    path = Path(os.path.normpath(value))
    if not value.startswith("/") or not browsable(path) or os.path.realpath(path) != str(path) or not path.is_dir():
        raise ShareError("path_missing", path=value)
    top = path == MEDIA or path.parent in ROOTS or os.path.ismount(path)
    return {"ok": True, "path": str(path), "up": "" if top else str(path.parent), "reason": refuse_reason(path),
            "ro": read_only_path(path), "dirs": [{"path": str(d), "name": d.name} for d in _subdirs(path)]}


def _subdirs(path: Path) -> list[Path]:
    try:
        with os.scandir(path) as it:
            found = [Path(e.path) for e in it if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                     and e.name not in ("lost+found", BACKUP_NAME) and not PATH_BAD.search(e.name)]
    except OSError:
        return []
    return sorted(found, key=lambda p: p.name.lower())


# ---------------------------------------------------------------- система (root)

class Runner:
    def run(self, cmd: list[str], check: bool = True, timeout: float = 120.0, input: str | None = None):
        try:
            r = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout,
                               env={**os.environ, "LC_ALL": "C.UTF-8"})
        except FileNotFoundError:
            if check:
                raise ShareError("command_missing", command=cmd[0])
            return subprocess.CompletedProcess(cmd, 127, "", "")
        except (OSError, subprocess.TimeoutExpired) as e:
            if check:
                raise ShareError("command_failed", command=cmd[0], rc=-1, output=str(e)[:200])
            return subprocess.CompletedProcess(cmd, 1, "", str(e))
        if check and r.returncode != 0:
            raise ShareError("command_failed", command=cmd[0], rc=r.returncode, output=(r.stderr or r.stdout).strip()[-200:])
        return r


def samba_installed() -> bool:
    return all(shutil.which(c) or os.path.exists("/usr/sbin/" + c) for c in ("smbd", "smbpasswd", "testparm"))


def recycle_installed() -> bool:
    """Модуль корзины — отдельный пакет samba-vfs-modules; без него папки с корзиной не открываются."""
    return any(Path("/usr/lib").glob("*/samba/vfs/recycle.so"))


def media_owner() -> str:
    """От чьего имени читаются и пишутся файлы: владелец медиатеки, иначе пользователь, вызвавший помощника."""
    uids = []
    try:
        uids.append(os.stat(MEDIA).st_uid)
    except OSError:
        pass
    try:
        uids.append(int(os.environ.get("SUDO_UID") or 0))
    except ValueError:
        pass
    uids.append(1000)
    for uid in uids:
        if 1000 <= uid < 60000:
            try:
                return pwd.getpwuid(uid).pw_name
            except KeyError:
                continue
    raise ShareError("no_owner")


def make_dirs(path: Path, owner: str) -> None:
    """Создаёт недостающие папки; владельцем новых становится владелец медиатеки. Путь проходится по одной папке
    без перехода по ссылкам: подменить часть пути ссылкой, пока помощник работает от root, не получится."""
    info = pwd.getpwnam(owner)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            new = False
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                try:
                    os.mkdir(part, 0o775, dir_fd=fd)
                    nxt = os.open(part, flags, dir_fd=fd)
                except OSError as e:
                    raise ShareError("os_error", strerror=e.strerror or str(e))
                new = True
            except OSError:
                raise ShareError("path_missing", path=str(path))     # файл или ссылка на месте папки
            os.close(fd)
            fd = nxt
            if new:
                os.fchown(fd, info.pw_uid, info.pw_gid)
                os.fchmod(fd, 0o775)
    finally:
        os.close(fd)


# ---------- пользователи ----------
def account(name: str):
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


def check_account(name: str, st: dict) -> None:
    """Имя годится: новое, обычный пользователь сервера или уже наше. Служебные учётные записи не трогаем."""
    if any(u["name"] == name for u in st["users"]):
        return
    a = account(name)
    if a is not None:
        if not 1000 <= a.pw_uid < 60000:
            raise ShareError("user_taken", name=name)
        return
    try:
        grp.getgrnam(name)
    except KeyError:
        return
    raise ShareError("user_taken", name=name)


def set_user(runner: Runner, st: dict, name: str, password: str) -> None:
    check_account(name, st)
    entry = next((u for u in st["users"] if u["name"] == name), None)
    created = False
    if account(name) is None:
        runner.run(["useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                    "--shell", "/usr/sbin/nologin", "--comment", "Slimhub SMB", name])
        created = True
    try:
        runner.run(["smbpasswd", "-c", str(SMB_CONF), "-s", "-a", name], input=password + "\n" + password + "\n")
    except ShareError:
        if created:
            runner.run(["userdel", name], check=False)
        raise
    if entry is None:
        st["users"].append({"name": name, "created": created})
    elif created:
        entry["created"] = True


def drop_user(runner: Runner, entry: dict) -> None:
    runner.run(["smbpasswd", "-c", str(SMB_CONF), "-x", entry["name"]], check=False)
    # удаляются только учётные записи, созданные Slimhub: пароль и файлы обычных пользователей не трогаются
    a = account(entry["name"])
    if entry.get("created") and a is not None and a.pw_uid < 1000:
        runner.run(["userdel", entry["name"]], check=False)


# ---------- конфигурация ----------
def _mount_point(path: Path) -> Path | None:
    for p in (path, *path.parents):
        if str(p) != "/" and os.path.ismount(p):
            return p
    return None


def _fstab_mounts() -> list[Path]:
    try:
        lines = Path("/etc/fstab").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = [Path(f[1]) for f in (ln.split() for ln in lines) if len(f) > 1 and not f[0].startswith("#") and f[1] != "/"]
    return sorted(out, key=lambda p: -len(p.parts))


def render_conf(st: dict, owner: str) -> str:
    opts = st["opts"]
    group = grp.getgrgid(pwd.getpwnam(owner).pw_gid).gr_name
    lines = [
        MARK,
        "[global]",
        "   workgroup = WORKGROUP",
        "   server string = Slimhub",
        f"   netbios name = {SERVER_NAME}",
        "   server role = standalone server",
        "   security = user",
        "   passdb backend = tdbsam",
        "   map to guest = never",
        "   server min protocol = " + ("SMB2_02" if opts["smb2"] else "SMB3_00"),
        "   server smb encrypt = " + ("required" if opts["encrypt"] and not opts["smb2"] else "default"),
        "   hosts allow = 127.0.0.0/8 ::1 " + " ".join(PRIVATE_NETS),
        "   hosts deny = 0.0.0.0/0 ::/0",
        "   load printers = no",
        "   printing = bsd",
        "   printcap name = /dev/null",
        "   disable spoolss = yes",
        "   log file = /var/log/samba/log.%m",
        "   max log size = 1000",
    ]
    # только для проверки (tests/integration/shares-samba.sh): отдельные порт и каталоги Samba; sudo сбрасывает окружение
    lines += [x for x in (os.environ.get("SLIMHUB_SHARES_EXTRA") or "").splitlines() if x.strip()]
    known = {u["name"] for u in st["users"]}
    mounts = _fstab_mounts()
    for s in st["shares"]:
        try:
            name = check_share_name(s["name"])
            path = check_path(s["path"])
            ok = True
        except ShareError:
            name, path, ok = s["name"], Path(s["path"]), False      # папки нет: раздел остаётся, но закрыт
            if NAME_BAD.search(name) or PATH_BAD.search(str(path)):
                continue
        ro_only = read_only_path(path)
        rw = [u for u, r in s["access"].items() if r == "rw" and u in known and not ro_only]
        ro = [u for u, r in s["access"].items() if u in known and u not in rw and r in ("ro", "rw")]
        lines += ["", f"[{name}]", f"   path = {path}", "   browseable = yes", "   guest ok = no", "   read only = yes"]
        if not ok or not (rw or ro):
            lines.append("   available = no")     # пустой «valid users» означал бы «всем», поэтому раздел выключается
            continue
        lines += ["   valid users = " + " ".join(sorted(rw + ro)), f"   force user = {owner}", f"   force group = {group}"]
        if rw:
            lines += ["   write list = " + " ".join(sorted(rw)), "   create mask = 0664", "   directory mask = 0775",
                      "   force create mode = 0644", "   force directory mode = 0755"]
        if s.get("trash") and not ro_only:
            lines += ["   vfs objects = recycle", f"   recycle:repository = {TRASH_DIR}/%U", "   recycle:keeptree = yes",
                      "   recycle:versions = yes", "   recycle:touch_mtime = yes", "   recycle:directory_mode = 0775",
                      "   recycle:subdir_mode = 0775"]
        mnt = next((m for m in mounts if _inside(path, m)), None)
        if mnt is not None and re.match(r"^[\w./-]+$", str(mnt)):
            # диск из fstab не подключён — не пускать: иначе файлы лягут на системный диск под точкой подключения
            lines += [f"   root preexec = /usr/bin/mountpoint -q {mnt}", "   root preexec close = yes"]
    return "\n".join(lines) + "\n"


def foreign_config() -> bool:
    """Есть своя настройка Samba с открытыми папками — не от Slimhub."""
    try:
        text = SMB_CONF.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if text.startswith(MARK):
        return False
    sections = re.findall(r"^\s*\[([^\]]+)\]", text, re.M)
    return any(s.strip().lower() not in ("global", "printers", "print$", "homes") for s in sections)


def write_conf(runner: Runner, st: dict, owner: str) -> None:
    text = render_conf(st, owner)
    SMB_CONF.parent.mkdir(parents=True, exist_ok=True)
    tmp = SMB_CONF.with_name("smb.conf.slimhub-new")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o644)
    runner.run(["testparm", "-s", str(tmp)])
    backup = SMB_CONF.with_name(SMB_CONF.name + ".before-slimhub")
    if SMB_CONF.exists() and not backup.exists() and not SMB_CONF.read_text(encoding="utf-8", errors="replace").startswith(MARK):
        shutil.copy2(SMB_CONF, backup)
    os.replace(tmp, SMB_CONF)


AVAHI_XML = """<?xml version="1.0" standalone='no'?>
<!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group>
  <name>{name}</name>
  <service><type>_smb._tcp</type><port>445</port></service>
</service-group>
"""


def firewall(runner: Runner, on: bool, discover: bool) -> None:
    """Правила ufw, если он включён: Samba и обнаружение — только из частных сетей."""
    r = runner.run(["ufw", "status"], check=False)
    if r.returncode != 0 or "Status: active" not in r.stdout:
        return
    rules = []
    for net in PRIVATE_NETS:
        rules.append((["from", net, "to", "any", "app", "Samba"], on))
        for port, proto in (("3702", "udp"), ("5357", "tcp"), ("5353", "udp")):
            rules.append((["from", net, "to", "any", "port", port, "proto", proto], on and discover))
    for spec, want in rules:
        if want:
            runner.run(["ufw", "allow", *spec, "comment", "slimhub-shares"], check=False)
        else:
            runner.run(["ufw", "delete", "allow", *spec], check=False)


def apply_services(runner: Runner, st: dict, close: list[str] | None = None) -> None:
    """Службы, объявление в сети и firewall по состоянию; close — разделы, чьи открытые сеансы нужно закрыть."""
    on, discover = st["on"], st["on"] and st["opts"]["discover"]
    if discover:
        if AVAHI_FILE.parent.is_dir():
            AVAHI_FILE.write_text(AVAHI_XML.format(name=SERVER_NAME), encoding="utf-8")
    else:
        AVAHI_FILE.unlink(missing_ok=True)
    if SYSTEMD.is_dir():
        if on:
            runner.run(["systemctl", "enable", "smbd"])
            runner.run(["systemctl", "start", "smbd"])
        else:
            runner.run(["systemctl", "disable", "--now", "smbd"])
        for unit in ("nmbd", "wsdd2"):
            runner.run(["systemctl", "enable" if discover else "disable", "--now", unit], check=False)
            if discover:
                runner.run(["systemctl", "restart", unit], check=False)
        if discover:
            runner.run(["systemctl", "enable", "--now", "avahi-daemon"], check=False)
    if on:
        runner.run(["smbcontrol", "-s", str(SMB_CONF), "smbd", "reload-config"], check=False)
        for name in close or []:
            runner.run(["smbcontrol", "-s", str(SMB_CONF), "smbd", "close-share", name], check=False)
    firewall(runner, on, discover)


def commit(runner: Runner, st: dict, close: list[str] | None = None) -> None:
    write_conf(runner, st, st.get("owner") or media_owner())
    save_state(st)
    apply_services(runner, st, close)


def clients(runner: Runner, st: dict) -> list[dict]:
    if not st["on"]:
        return []
    r = runner.run(["smbstatus", "-s", str(SMB_CONF), "--json"], check=False, timeout=15)
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return []
    sessions = data.get("sessions") or {}
    by_name_ = {s["name"].lower(): s["id"] for s in st["shares"]}
    out = []
    for t in (data.get("tcons") or {}).values():
        sid = by_name_.get(str(t.get("service") or "").lower())
        s = sessions.get(str(t.get("session_id"))) or {}
        if not sid or not s:
            continue
        host = s.get("remote_machine") or t.get("machine") or s.get("hostname") or ""
        out.append({"share": sid, "user": s.get("username") or "", "host": str(host)})
    return out


# ---------------------------------------------------------------- действия (root)

def _find(st: dict, sid) -> dict:
    for s in st["shares"]:
        if s["id"] == sid:
            return s
    raise ShareError("share_unknown")


def _new_id(st: dict) -> str:
    n = 1
    while any(s["id"] == f"s{n}" for s in st["shares"]):
        n += 1
    return f"s{n}"


def _require(st: dict) -> None:
    if not st["configured"]:
        raise ShareError("not_configured")


def plan_setup(data: dict) -> tuple[dict, str, str]:
    """Проверки перед первым включением — до любых изменений. (новое состояние, имя, пароль)."""
    if not samba_installed() or not recycle_installed():
        raise ShareError("samba_missing")
    old = load_state()
    if old["configured"]:
        raise ShareError("already_configured")
    name = check_user_name(data.get("user"))
    password = check_password(data.get("pass"))
    check_account(name, old)
    presets = data.get("presets")
    if not isinstance(presets, list) or not presets:
        raise ShareError("bad_args")
    st = {**old, "shares": [], "on": False, "owner": media_owner()}
    for item in presets:
        if not isinstance(item, dict):
            raise ShareError("bad_args")
        path = preset_path(item.get("id"))
        check_path(str(path), must_exist=False)
        share = check_share_name(item.get("name"))
        if any(s["name"].lower() == share.lower() for s in st["shares"]):
            raise ShareError("name_taken", name=share)
        ro = read_only_path(path)
        st["shares"].append({"id": _new_id(st), "name": share, "path": str(path), "trash": not ro,
                             "access": {name: "ro" if ro else "rw"}})
    return st, name, password


def do_setup(runner: Runner, st: dict, name: str, password: str, job: Job) -> None:
    job.step("samba")
    runner.run(["testparm", "--version"])
    job.step("folders")
    for s in st["shares"]:
        path = Path(s["path"])
        if not path.is_dir():
            make_dirs(path, st["owner"])
        check_path(s["path"])
    job.step("config")                      # конфигурация раньше пользователя: smbpasswd читает smb.conf
    st["users"] = [u for u in st["users"] if u["name"] != name]
    write_conf(runner, {**st, "on": True}, st["owner"])
    try:
        job.step("user")
        set_user(runner, st, name, password)
        save_state(st)                      # учётная запись уже есть: не потерять её при сбое дальше
        job.step("services")
        st["on"], st["configured"] = True, True
        write_conf(runner, st, st["owner"])
        apply_services(runner, st)
        save_state(st)
    except (ShareError, OSError):
        # настройка не удалась: вернуть прежний smb.conf, чтобы не оставить половину новой
        st["on"], st["configured"] = False, False
        try:
            apply_services(runner, st)
        except ShareError:
            pass
        restore_conf()
        save_state(st)
        raise
    job.done()


def restore_conf() -> None:
    backup = SMB_CONF.with_name(SMB_CONF.name + ".before-slimhub")
    if backup.exists():
        os.replace(backup, SMB_CONF)


def share_save(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    old = _find(st, data["id"]) if data.get("id") else None
    name = check_share_name(data.get("name"))
    if any(s is not old and s["name"].lower() == name.lower() for s in st["shares"]):
        raise ShareError("name_taken", name=name)
    path = check_path(old["path"] if old else data.get("path"), must_exist=False)
    if not path.is_dir():
        if old or str(path) not in [str(MEDIA / rel) for _i, rel, _ro in PRESETS]:
            raise ShareError("path_missing", path=str(path))
        make_dirs(path, st.get("owner") or media_owner())
    check_path(str(path))
    if old is None and any(s["path"] == str(path) for s in st["shares"]):
        raise ShareError("path_taken", path=str(path))
    access = data.get("access")
    known = {u["name"] for u in st["users"]}
    if not isinstance(access, dict) or any(u not in known or r not in RIGHTS for u, r in access.items()):
        raise ShareError("bad_args")
    if read_only_path(path):
        access = {u: "ro" if r == "rw" else r for u, r in access.items()}
    item = {"id": old["id"] if old else _new_id(st), "name": name, "path": str(path),
            "trash": bool(data.get("trash")) and not read_only_path(path), "access": access}
    close = [old["name"]] if old else []
    if old:
        st["shares"][st["shares"].index(old)] = item
    else:
        st["shares"].append(item)
    commit(runner, st, close)


def share_del(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    old = _find(st, data.get("id"))
    st["shares"].remove(old)
    commit(runner, st, [old["name"]])


def user_save(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    name, password = check_user_name(data.get("name")), check_password(data.get("pass"))
    new = not any(u["name"] == name for u in st["users"])
    set_user(runner, st, name, password)
    if new:
        for s in st["shares"]:
            s["access"][name] = "no"
    commit(runner, st)


def user_del(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    entry = next((u for u in st["users"] if u["name"] == data.get("name")), None)
    if entry is None:
        raise ShareError("user_unknown")
    if len(st["users"]) < 2:
        raise ShareError("last_user")
    st["users"].remove(entry)
    for s in st["shares"]:
        s["access"].pop(entry["name"], None)
    commit(runner, st, [s["name"] for s in st["shares"]])   # сначала закрыть доступ, потом удалить учётную запись
    drop_user(runner, entry)


def set_opts(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    for k in DEFAULT_OPTS:
        if k in data:
            st["opts"][k] = bool(data[k])
    if st["opts"]["smb2"] and st["opts"]["encrypt"]:
        if "encrypt" in data and data["encrypt"]:
            raise ShareError("encrypt_smb2")
        st["opts"]["encrypt"] = False
    # ослабление или усиление протокола действует для новых подключений: открытые закрываются
    commit(runner, st, [s["name"] for s in st["shares"]] if ("smb2" in data or "encrypt" in data) else [])


def set_power(runner: Runner, data: dict) -> None:
    st = load_state()
    _require(st)
    st["on"] = bool(data.get("on"))
    commit(runner, st)


def mkdir(data: dict) -> str:
    parent = Path(os.path.normpath(str(data.get("path") or "/")))
    name = check_folder_name(data.get("name"))
    if not browsable(parent) or parent in ROOTS or os.path.realpath(parent) != str(parent) or not parent.is_dir() \
            or BACKUP_NAME in parent.parts or read_only_path(parent):
        raise ShareError("path_missing", path=str(parent))
    path = parent / name
    if os.path.lexists(path):
        raise ShareError("exists")
    make_dirs(path, load_state().get("owner") or media_owner())
    return str(path)


# ---------- корзина и удаление ----------
def clean_trash(path: Path, days: int = TRASH_DAYS, now: float | None = None) -> int:
    """Удаляет из корзины раздела всё старше срока. Ссылки не раскрываются."""
    top = path / TRASH_DIR
    try:
        if not stat.S_ISDIR(os.lstat(top).st_mode):
            return 0
    except OSError:
        return 0
    limit = (now or time.time()) - days * 86400
    removed = 0
    for root, dirs, files in os.walk(top, topdown=False, followlinks=False):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            p = os.path.join(root, name)
            try:
                if os.lstat(p).st_mtime < limit:
                    os.unlink(p)
                    removed += 1
            except OSError:
                pass
        if root != str(top):
            try:
                os.rmdir(root)          # только опустевшие
            except OSError:
                pass
    return removed


def clean() -> int:
    """Очистка корзин от имени владельца файлов, а не root: подменённая по пути ссылка не даст лишних прав."""
    st = load_state()
    if not st["configured"]:
        return 0
    if os.geteuid() == 0:
        info = pwd.getpwnam(st.get("owner") or media_owner())
        os.initgroups(info.pw_name, info.pw_gid)
        os.setgid(info.pw_gid)
        os.setuid(info.pw_uid)
    total = 0
    for s in st["shares"]:
        try:
            total += clean_trash(check_path(s["path"]))
        except ShareError:
            pass
    return total


def teardown(runner: Runner, purge: bool = False) -> None:
    """Выключает доступ и возвращает прежнюю настройку Samba (uninstall.sh)."""
    st = load_state()
    st["on"] = False
    if st["configured"]:
        apply_services(runner, st)
        restore_conf()
        save_state(st)
    if purge:
        for entry in st["users"]:
            drop_user(runner, entry)
        shutil.rmtree(STATE_DIR, ignore_errors=True)


# ---------------------------------------------------------------- командная строка

ACTIONS = {"share-save": share_save, "share-del": share_del, "user-save": user_save, "user-del": user_del,
           "opts": set_opts, "power": set_power}


class _Lock:
    def acquire(self):
        RUN_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        self.f = open(RUN_DIR / "lock", "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ShareError("busy")


def _emit(obj: dict):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _detach_stdout():
    """После первого ответа вызывающий закрывает канал; дальше пишем в никуда, а не падаем на SIGPIPE."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
    except OSError:
        pass


def _stdin_json() -> dict:
    try:
        data = json.loads(sys.stdin.read(65536) or "{}")
    except ValueError:
        raise ShareError("bad_args")
    if not isinstance(data, dict):
        raise ShareError("bad_args")
    return data


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-shares")
    p.add_argument("cmd", choices=["setup", "mkdir", "status", "apply", "clean", "teardown", *ACTIONS])
    p.add_argument("--purge", action="store_true")
    args = p.parse_args(argv)
    os.umask(0o022)
    runner = Runner()
    try:
        if os.geteuid() != 0:
            raise ShareError("need_root")
        if args.cmd == "status":
            st = load_state()
            _emit({"ok": True, "clients": clients(runner, st), "foreign": not st["configured"] and foreign_config()})
            return 0
        if args.cmd == "clean":
            _emit({"ok": True, "removed": clean()})
            return 0
        lock = _Lock()
        lock.acquire()
        if args.cmd == "teardown":
            teardown(runner, args.purge)
        elif args.cmd == "apply":                       # после обновления Slimhub
            st = load_state()
            if st["configured"]:
                commit(runner, st)
        elif args.cmd == "mkdir":
            _emit({"ok": True, "path": mkdir(_stdin_json())})
            return 0
        elif args.cmd == "setup":
            st, name, password = plan_setup(_stdin_json())      # отказ — сразу в ответе, а не в ходе операции
            job = Job(SETUP_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            try:
                do_setup(runner, st, name, password, job)
            except ShareError as e:
                job.fail(e)
                return 1
            except OSError as e:
                job.fail(ShareError("os_error", strerror=e.strerror or str(e)))
                return 1
            return 0
        else:
            ACTIONS[args.cmd](runner, _stdin_json())
        _emit({"ok": True})
        return 0
    except ShareError as e:
        _emit(e.as_dict())
        return 1
    except OSError as e:
        _emit({"ok": False, "error": "os_error", "strerror": e.strerror or str(e)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
