#!/usr/bin/env python3
"""slimhub-raid — диски и программный RAID (mdadm) для лаунчера Slimhub.

Один файл служит двум целям:

  · лаунчер (обычный пользователь) импортирует его и вызывает scan(): список дисков и массивов
    читается без прав root (lsblk и /sys);
  · тот же файл, установленный в /usr/local/lib/slimhub-raid/ (root:root), запускается через
    sudo как /usr/local/sbin/slimhub-raid и выполняет действия, которые меняют диски:

        slimhub-raid scan
        slimhub-raid smart --disks sdb,sdc              (только чтение: признаки износа по SMART)
        slimhub-raid create --level 1|5|6|10 --disks sdb,sdc[,...] [--mount /opt/runtipi/media] [--owner-uid 1000]
        slimhub-raid create --level … --disks … --extra [--in-media]     (ещё один массив: /srv/raid2, /srv/raid3…)
        slimhub-raid media --name raid2 --show|--hide   (показывать ли его внутри медиатеки: media/data/raid2)
        slimhub-raid add --array md0 --disk sdc [--ignore-smart]
        slimhub-raid start                              (запустить остановленный массив и подключить медиатеку)
        slimhub-raid boot                               (служба slimhub-raid-boot при загрузке; через sudo не вызывается)

Помощник не доверяет вызывающему: перед любым действием он сам заново читает состояние дисков и отказывается
работать с системным диском, смонтированным, входящим в другой массив, LVM, ZFS, USB-накопителем и т. п.
Ошибки — это коды (RaidError.code) с параметрами; тексты на языке пользователя подбирает лаунчер.

Ход долгой операции пишется в /run/slimhub-raid/job.json (читается всеми), одновременно идёт одна операция.
Только стандартная библиотека Python.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LEVELS = ("1", "5", "6", "10")
MIN_DISKS = {"1": 2, "5": 3, "6": 4, "10": 4}
MAX_DISKS = {"1": 4}                      # зеркало из пяти и более дисков смысла не имеет
MIN_DISK_BYTES = int(os.environ.get("SLIMHUB_RAID_MIN_BYTES") or 8 * 10 ** 9)     # переменная — только для проверки на малых loop-файлах; sudo сбрасывает окружение
MOUNT_PREFIXES = ("/opt/", "/mnt/", "/srv/", "/media/")
DEFAULT_MOUNT = "/opt/runtipi/media"
# Дополнительные массивы: каждый в своей папке /srv/raidN и, по желанию, ещё и внутри медиатеки (media/data/raidN)
EXTRA_DIR = os.environ.get("SLIMHUB_RAID_EXTRA_DIR", "/srv")
EXTRA_RE = re.compile(r"^raid\d{1,2}$")
SHARES_HELPER = "/usr/local/sbin/slimhub-shares"
FS_LABEL = "media"
DISK_RE = re.compile(r"^(sd[a-z]+|vd[a-z]+|hd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+|loop\d+)$")
MD_RE = re.compile(r"^md\d+$")
MD_TYPES = ("raid0", "raid1", "raid4", "raid5", "raid6", "raid10", "linear", "md", "mdraid")

# Пути можно переопределить переменными окружения: так работают тесты и проверка на loop-устройствах.
SYS_BLOCK = Path(os.environ.get("SLIMHUB_RAID_SYS", "/sys/block"))
PROC_MOUNTS = Path(os.environ.get("SLIMHUB_RAID_MOUNTS", "/proc/self/mounts"))
STATE_DIR = Path(os.environ.get("SLIMHUB_RAID_STATE", "/run/slimhub-raid"))
LIB_DIR = Path(os.environ.get("SLIMHUB_RAID_LIB", "/var/lib/slimhub-raid"))       # переживает перезагрузку: журнал создания массива
FSTAB = Path(os.environ.get("SLIMHUB_RAID_FSTAB", "/etc/fstab"))
MDADM_CONF = Path(os.environ.get("SLIMHUB_RAID_MDADM_CONF", "/etc/mdadm/mdadm.conf"))
DOCKER_DROPIN = Path(os.environ.get("SLIMHUB_RAID_DOCKER_DROPIN", "/etc/systemd/system/docker.service.d/slimhub-media.conf"))
DEV_DIR = Path(os.environ.get("SLIMHUB_RAID_DEV", "/dev"))
ALLOW_LOOP = os.environ.get("SLIMHUB_RAID_ALLOW_LOOP") == "1"
BOOT_WAIT = float(os.environ.get("SLIMHUB_RAID_BOOT_WAIT") or 30)       # столько же ждёт mdadm-last-resort
SKIP_INITRAMFS = os.environ.get("SLIMHUB_RAID_SKIP_INITRAMFS") == "1"      # только для проверки; sudo сбрасывает окружение

DOCKER_AFTER_MEDIA = """# Slimhub: Docker запускается после подключения медиатеки Runtipi (/opt/runtipi/media — RAID или отдельный диск).
# Иначе приложения (Jellyfin, Immich, торренты) запишут файлы на системный диск под точкой подключения.
# Wants, а не Requires: если диск не подключился, Docker и остальные сервисы всё равно запустятся.
[Unit]
Wants=opt-runtipi-media.mount
After=opt-runtipi-media.mount
"""


DOCKER_AFTER_LINK = """# Slimhub: дополнительный массив @NAME@ показан в медиатеке (media/data/@NAME@). Контейнер видит только те подключения,
# которые были при его запуске, поэтому Docker ждёт и его. Wants, а не Requires: без массива остальное всё равно запустится.
[Unit]
Wants=opt-runtipi-media-data-@NAME@.mount
After=opt-runtipi-media-data-@NAME@.mount
"""


class RaidError(Exception):
    """Ошибка с кодом; параметры нужны для текста на языке пользователя."""

    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, **self.detail}


# ---------------------------------------------------------------- расчёты

def capacity(level: str, sizes: list[int]) -> int:
    """Полезный объём массива в байтах (размер ограничивает самый маленький диск)."""
    n, s = len(sizes), min(sizes) if sizes else 0
    if level == "1":
        return s
    if level == "5":
        return s * (n - 1)
    if level == "6":
        return s * (n - 2)
    if level == "10":
        return s * n // 2
    return 0


def fault_tolerance(level: str, n: int) -> int:
    """Сколько дисков можно потерять без потери данных."""
    return {"1": n - 1, "5": 1, "6": 2, "10": 1}.get(level, 0)


def level_check(level: str, n: int) -> str | None:
    """None — число дисков подходит; иначе код ошибки."""
    if level not in LEVELS:
        return "bad_level"
    if n < MIN_DISKS[level]:
        return "too_few_disks"
    if n > MAX_DISKS.get(level, 64):
        return "too_many_disks"
    return None


# ---------------------------------------------------------------- диски

def _run_text(cmd: list[str], timeout: float = 15.0) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def lsblk_tree() -> list[dict]:
    out = _run_text(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,TRAN,ROTA,RM,RO,FSTYPE,UUID,MOUNTPOINTS"])
    if not out:
        return []
    try:
        return json.loads(out).get("blockdevices") or []
    except ValueError:
        return []


def _flag(v) -> bool:
    return v in (True, 1, "1", "true")


def _walk(node: dict):
    yield node
    for ch in node.get("children") or []:
        yield from _walk(ch)


def analyze_disk(node: dict) -> dict:
    """Один диск верхнего уровня lsblk → описание и пригодность для нового массива.

    reason — почему диск использовать нельзя; has_data — что на нём найдено (диск пригоден,
    но данные будут стёрты, поэтому интерфейс просит подтверждение).
    """
    nodes = list(_walk(node))
    reason = None
    has_data: list[str] = []
    mounts: list[str] = []
    for n in nodes:
        for m in n.get("mountpoints") or []:
            if m:
                mounts.append(m)
    children = nodes[1:]
    fstypes = [n.get("fstype") for n in nodes if n.get("fstype")]
    if node.get("tran") == "usb":
        reason = "usb"
    elif _flag(node.get("ro")):
        reason = "readonly"
    elif _flag(node.get("rm")):
        reason = "removable"
    elif int(node.get("size") or 0) < MIN_DISK_BYTES:
        reason = "too_small"
    elif mounts:
        reason = "mounted"
    elif "swap" in fstypes:
        reason = "swap"
    elif any((n.get("type") or "") in MD_TYPES or (n.get("type") or "").startswith("raid") for n in children):
        reason = "md_member"
    elif any((n.get("type") or "") in ("lvm", "crypt", "dm") for n in children):
        reason = "lvm"
    elif "zfs_member" in fstypes:
        reason = "zfs"
    if reason is None:
        for n in nodes:
            t = n.get("type")
            if n.get("fstype"):
                has_data.append(n["fstype"])
            elif t == "part":
                has_data.append("partition")
    seen: list[str] = []
    for x in has_data:
        if x not in seen:
            seen.append(x)
    return {
        "name": node.get("name"),
        "path": node.get("path") or "/dev/" + str(node.get("name")),
        "size": int(node.get("size") or 0),
        "model": (node.get("model") or "").strip(),
        "serial": (node.get("serial") or "").strip(),
        "tran": node.get("tran") or "",
        "rotational": _flag(node.get("rota")),
        "partitions": [c.get("path") or "/dev/" + str(c.get("name")) for c in children if c.get("type") == "part"],
        "eligible": reason is None,
        "reason": reason,
        "has_data": seen,
    }


def analyze_disks(tree: list[dict]) -> list[dict]:
    out = []
    # Btrfs на нескольких дисках: lsblk показывает подключение только у одного, остальные узнаются по тому же UUID
    busy = {(n.get("fstype"), n["uuid"]) for top in tree for n in _walk(top) if n.get("uuid") and any(n.get("mountpoints") or [])}
    for node in tree:
        t = node.get("type")
        name = node.get("name") or ""
        if t == "disk" or (t == "loop" and ALLOW_LOOP and name.startswith("loop")):
            if not DISK_RE.match(name):
                continue
            d = analyze_disk(node)
            if d["eligible"] and any((n.get("fstype"), n.get("uuid")) in busy for n in _walk(node)):
                d["eligible"], d["reason"] = False, "mounted"
            out.append(d)
    return out


# ---------------------------------------------------------------- массивы

def _read(p: Path, default: str = "") -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return default


def _parent_disk(sys_block: Path, dev: str) -> str:
    """sda1 → sda; sda → sda. У раздела каталог /sys/class/block/<имя> лежит внутри каталога диска и содержит файл partition."""
    cls = sys_block.parent / "class" / "block" / dev
    try:
        if cls.exists():
            real = Path(os.path.realpath(cls))
            if (real / "partition").exists():
                return real.parent.name
    except OSError:
        pass
    return dev


def sata_port(name: str, sys_block: Path | None = None) -> int | None:
    """Номер SATA-порта диска по пути в /sys (…/ata2/host1/…/sdb → 2). Не SATA (NVMe, USB, loop) — None.
    Это нумерация Linux (ataN): обычно совпадает с SATA N на плате, но не всегда; надёжнее сверять серийный номер."""
    try:
        m = re.search(r"/ata(\d+)/", os.path.realpath((sys_block or SYS_BLOCK) / name) + "/")
    except OSError:
        return None
    return int(m.group(1)) if m else None


def _uuid(text) -> str:
    """UUID массива без разделителей: mdadm пишет его через «:», lsblk — через «-»."""
    return re.sub(r"[^0-9a-f]", "", str(text or "").lower())


def known_arrays() -> set[str]:
    """UUID массивов из mdadm.conf: это массивы сервера, а не случайный диск из чужого NAS."""
    text = "\n".join(ln for ln in _read(MDADM_CONF).splitlines() if not ln.lstrip().startswith("#"))
    return {_uuid(x) for x in re.findall(r"\bUUID=([0-9A-Fa-f:]+)", text)}


def mounted_at(mount: str) -> bool:
    """Подключено ли что-нибудь в эту папку. Не ismount: лаунчеру родительская папка может быть недоступна."""
    return any(len(f) > 1 and f[1].replace("\\040", " ") == mount for f in (ln.split() for ln in _read(PROC_MOUNTS).splitlines()))


def extra_mount(name: str) -> str:
    if not EXTRA_RE.match(name or ""):
        raise RaidError("bad_name", name=str(name)[:40])
    return f"{EXTRA_DIR}/{name}"


def link_dir(name: str) -> str:
    """Папка массива внутри медиатеки: приложения Runtipi видят только её."""
    extra_mount(name)
    return f"{DEFAULT_MOUNT}/data/{name}"


def extras() -> list[dict]:
    """Дополнительные массивы из fstab: {name, mount, uuid, online, link — показывать в медиатеке, linked — показан сейчас}."""
    out = []
    for ln in _read(FSTAB).splitlines():
        f = ln.split()
        if len(f) < 4 or f[0].startswith("#") or os.path.dirname(f[1]) != EXTRA_DIR or not EXTRA_RE.match(os.path.basename(f[1])):
            continue
        name = os.path.basename(f[1])
        out.append({"name": name, "mount": f[1], "uuid": f[0].partition("=")[2] if f[0].startswith("UUID=") else "", "online": mounted_at(f[1]),
                    "link": bool(fstab_lines(link_dir(name))), "linked": mounted_at(link_dir(name))})
    return sorted(out, key=lambda x: (len(x["name"]), x["name"]))


def offline_mounts() -> list[str]:
    """Что записано в fstab, но не подключено: медиатека, дополнительные массивы, их папки в медиатеке — в порядке подключения."""
    ex = extras()
    return ([DEFAULT_MOUNT] if media_offline() else []) + [x["mount"] for x in ex if not x["online"]] \
        + [link_dir(x["name"]) for x in ex if x["link"] and not x["linked"]]


def media_offline(mount: str | None = None) -> bool:
    """Медиатека записана в fstab, но не подключена: приложения пишут на системный диск под точкой подключения."""
    mount = mount or DEFAULT_MOUNT
    for ln in _read(FSTAB).splitlines():
        f = ln.split()
        if len(f) > 3 and not f[0].startswith("#") and f[1] == mount and "noauto" not in f[3].split(","):
            return not mounted_at(mount)
    return False


def fstab_lines(mount: str) -> list[str]:
    """Строки fstab, которые подключают что-нибудь в эту папку."""
    return [ln for ln in _read(FSTAB).splitlines() if len(f := ln.split()) >= 2 and not f[0].startswith("#") and f[1] == mount]


def fstab_stale(mount: str, tree: list[dict], arrays: list[dict]) -> bool:
    """Папка записана за диском, которого в сервере больше нет (оба диска RAID заменили новыми). При любом сомнении — нет:
    если не собран какой-нибудь массив или его диск на месте, прежние данные могут быть там."""
    lines = fstab_lines(mount)
    if not lines or mounted_at(mount) or any(a["stopped"] for a in arrays):
        return False
    nodes = [n for top in tree for n in _walk(top)]
    running = {m["name"] for a in arrays for m in a["members"]}
    if not nodes or any(n.get("fstype") == "linux_raid_member" and n.get("name") not in running for n in nodes):
        return False
    here = {str(n.get("uuid")).lower() for n in nodes if n.get("uuid")}
    m = [re.match(r"UUID=\"?([0-9A-Za-z-]+)", ln.split()[0]) for ln in lines]
    return all(m) and not any(x.group(1).lower() in here for x in m)


def read_arrays(sys_block: Path | None = None, mounts_text: str | None = None) -> list[dict]:
    sys_block = sys_block or SYS_BLOCK
    if mounts_text is None:
        mounts_text = _read(Path("/proc/mounts"))
    mounts: dict[str, list[str]] = {}
    for line in mounts_text.splitlines():
        f = line.split()
        if len(f) >= 2:
            mounts.setdefault(f[0], []).append(f[1].replace("\\040", " "))

    def main_mount(dev: str) -> str | None:                  # сам массив, а не его папка внутри медиатеки
        ms = mounts.get(dev) or [None]
        return next((m for m in ms if m == DEFAULT_MOUNT or not str(m).startswith(DEFAULT_MOUNT + "/")), ms[0])
    arrays = []
    try:
        names = sorted(p.name for p in sys_block.iterdir() if MD_RE.match(p.name))
    except OSError:
        return []
    for name in names:
        md = sys_block / name / "md"
        if not md.is_dir():
            continue
        raid_disks = int(_read(md / "raid_disks", "0") or 0)
        members = []
        for d in sorted(md.glob("dev-*")):
            state = _read(d / "state")
            block = ""
            try:
                block = os.path.basename(os.path.realpath(d / "block"))
            except OSError:
                pass
            if not block:
                block = d.name[4:]
            parent = _parent_disk(sys_block, block)
            members.append({"name": block, "disk": parent, "whole_disk": parent == block,
                            "state": state, "in_sync": "in_sync" in state.split(","),
                            "faulty": "faulty" in state.split(","), "spare": "spare" in state.split(",")})
        active = sum(1 for m in members if m["in_sync"])
        action = _read(md / "sync_action", "idle")
        done = _read(md / "sync_completed")
        progress = None
        m = re.match(r"^(\d+)\s*/\s*(\d+)$", done)
        if m and int(m.group(2)):
            progress = round(100 * int(m.group(1)) / int(m.group(2)), 1)
        eta = None
        speed = _read(md / "sync_speed")
        mm = re.match(r"^(\d+)\s*/\s*(\d+)$", done)
        if mm and speed.isdigit() and int(speed) > 0:
            eta = int((int(mm.group(2)) - int(mm.group(1))) / 2 / int(speed))        # сектора по 512 Б → КиБ → секунды
        size = int(_read(sys_block / name / "size", "0") or 0) * 512
        comp = int(_read(md / "component_size", "0") or 0) * 1024
        # Остановленный массив: диски найдены, но запускать его ядро не стало (не хватает диска). Число дисков оно
        # тогда не сообщает (0). Контейнеры IMSM и DDF «inactive» всегда — это не поломка.
        stopped = _read(md / "array_state") == "inactive" and not _read(md / "metadata_version").startswith("external")
        arrays.append({
            "stopped": stopped, "offline": stopped,
            "name": name, "path": "/dev/" + name, "level": _read(md / "level"), "state": _read(md / "array_state"),
            "raid_disks": raid_disks, "active": active, "missing": max(0, raid_disks - active),
            "degraded": raid_disks > 0 and active < raid_disks,
            "members": members, "failed": [m["name"] for m in members if m["faulty"]],
            "recovering": action in ("recover", "resync", "reshape"), "action": action, "progress": progress, "eta": eta,
            "size": size, "component_size": comp, "mount": main_mount("/dev/" + name),
            "whole_disk_members": all(m["whole_disk"] for m in members) if members else True,
        })
    return arrays


def scan(tree: list[dict] | None = None, sys_block: Path | None = None, smart: dict | None = None) -> dict:
    """Состояние для интерфейса: диски, массивы и куда можно добавить диск.

    smart — {имя диска: [признаки износа]} от команды `smart` (нужен root, поэтому его передаёт вызывающий):
    такие диски помечаются и не предлагаются для замены.
    """
    tree = tree if tree is not None else lsblk_tree()
    disks = analyze_disks(tree)
    uuids = {n.get("name"): _uuid(n.get("uuid")) for top in tree for n in _walk(top) if n.get("fstype") == "linux_raid_member"}
    for d in disks:
        d["port"] = sata_port(d["name"], sys_block)
        d["smart"] = list((smart or {}).get(d["name"]) or [])
    arrays = read_arrays(sys_block)
    members = {m["disk"] for a in arrays for m in a["members"]}
    known = known_arrays()
    for a in arrays:
        a["uuid"] = next((uuids[m["name"]] for m in a["members"] if uuids.get(m["name"])), "")
        a["offline"] = a["stopped"] and (a["uuid"] in known or not a["uuid"])      # чужой остановленный массив — не авария
    waiting = known - {a["uuid"] for a in arrays if not a["stopped"]}              # массивы сервера, которые не работают
    for d in disks:
        if d["name"] in members and d["eligible"]:   # на случай, если lsblk не показал md-потомка
            d["eligible"], d["reason"] = False, "md_member"
        elif d["eligible"] and waiting & {uuids.get(d["name"]), *(uuids.get(Path(p).name) for p in d["partitions"])}:
            d["eligible"], d["reason"] = False, "md_member"      # массив сервера не собран: на диске могут быть единственные данные
    free = [d for d in disks if d["eligible"]]
    healthy = sorted((d for d in free if not d["smart"]), key=lambda d: bool(d["has_data"]))       # сначала пустые диски
    broken = [a for a in arrays if a["degraded"] and not a["recovering"] and a["whole_disk_members"]]
    replace = []
    for d in healthy:
        # Свободный диск предлагается одному массиву: самому большому из тех, в которые он помещается.
        # Диск не меньше компонента — необходимое условие; служебную область (у диска такого же размера она та же) и
        # итоговое решение берёт на себя mdadm: «not large enough» превращается в ошибку disk_too_small при добавлении.
        fits = [a for a in broken if d["size"] >= a["component_size"]]
        if fits:
            replace.append({"array": max(fits, key=lambda a: a["component_size"])["name"], "disk": d["name"]})
    return {"ok": True, "mdadm": shutil.which("mdadm") is not None, "disks": disks, "arrays": arrays,
            "free": [d["name"] for d in free], "replace": replace, "media_offline": media_offline(),
            "media_taken": bool(fstab_lines(DEFAULT_MOUNT)), "extras": extras(), "offline_mounts": offline_mounts(),
            "fstab_stale": fstab_stale(DEFAULT_MOUNT, tree, arrays)}


# ---------------------------------------------------------------- выполнение

class Runner:
    """Запуск команд. В тестах заменяется записывающей подделкой."""

    def __init__(self, log=None):
        self.log = log or (lambda *a: None)

    def run(self, cmd: list[str], check: bool = True, timeout: float = 600.0, quiet_fail: bool = False) -> subprocess.CompletedProcess:
        self.log("run", cmd)
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                               env={**os.environ, "LC_ALL": "C"})
        except subprocess.TimeoutExpired:
            raise RaidError("command_timeout", command=cmd[0])
        except OSError as e:
            raise RaidError("command_missing", command=cmd[0], strerror=e.strerror)
        if check and r.returncode != 0:
            raise RaidError("command_failed", command=cmd[0], rc=r.returncode, output=(r.stderr or r.stdout or "").strip()[-400:])
        return r


class Job:
    """Состояние операции в STATE_DIR/job.json (атомарная запись, читается всеми)."""

    def __init__(self, kind: str, steps: list[str], path: Path | None = None):
        self.path = path or (STATE_DIR / "job.json")
        self.data = {"kind": kind, "state": "running", "steps": [{"id": s, "status": "wait"} for s in steps],
                     "started": time.time(), "finished": None, "error": None, "result": None}
        self.save()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".job")
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f)
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def step(self, sid: str, status: str):
        for s in self.data["steps"]:
            if s["id"] == sid:
                s["status"] = status
        self.save()

    def done(self, result: dict | None = None):
        self.data.update(state="done", finished=time.time(), result=result)
        self.save()

    def fail(self, err: RaidError):
        for s in self.data["steps"]:
            if s["status"] == "run":
                s["status"] = "error"
        self.data.update(state="error", finished=time.time(), error=err.as_dict())
        self.save()


def read_job(path: Path | None = None) -> dict | None:
    try:
        return json.loads((path or (STATE_DIR / "job.json")).read_text())
    except (OSError, ValueError):
        return None


def smart_problems(path: str, runner: Runner) -> list[str]:
    """Тревожные признаки SMART: общий отказ, переназначенные и нестабильные сектора. Нет smartctl — пусто."""
    if not shutil.which("smartctl"):
        return []
    try:
        r = runner.run(["smartctl", "-H", "-A", "-j", path], check=False, timeout=30)
        data = json.loads(r.stdout or "{}")
    except (RaidError, ValueError):
        return []
    out = []
    if (data.get("smart_status") or {}).get("passed") is False:
        out.append("health_failed")
    for a in (data.get("ata_smart_attributes") or {}).get("table") or []:
        if a.get("id") in (5, 197, 198) and int((a.get("raw") or {}).get("value") or 0) > 0:
            out.append({5: "reallocated", 197: "pending", 198: "uncorrectable"}[a["id"]])
    nvme = data.get("nvme_smart_health_information_log") or {}
    if nvme.get("critical_warning"):
        out.append("nvme_warning")
    return out


def smart_disks(names: list[str], runner: Runner, state: dict | None = None) -> dict:
    """{диск: [признаки износа]} для перечисленных дисков (только существующие целые диски; нужен root для smartctl)."""
    state = state or scan()
    known = {d["name"]: d for d in state["disks"]}
    return {n: smart_problems(known[n]["path"], runner) for n in names if DISK_RE.match(n) and n in known}


def _select(names: list[str], state: dict) -> list[dict]:
    """Проверка выбранных дисков по свежему состоянию. Любое сомнение — отказ."""
    by_name = {d["name"]: d for d in state["disks"]}
    if len(set(names)) != len(names):
        raise RaidError("duplicate_disk")
    chosen = []
    for n in names:
        if not DISK_RE.match(n) or n not in by_name:
            raise RaidError("disk_unknown", disk=n)
        d = by_name[n]
        if not d["eligible"]:
            raise RaidError("disk_unavailable", disk=n, reason=d["reason"])
        chosen.append(d)
    return chosen


def _wipe(runner: Runner, disk: dict):
    for p in disk.get("partitions") or []:
        runner.run(["wipefs", "-a", "-f", p], check=False)
    runner.run(["wipefs", "-a", "-f", disk["path"]])
    runner.run(["mdadm", "--zero-superblock", "--force", disk["path"]], check=False)


def _free_md(arrays: list[dict]) -> str:
    used = {a["name"] for a in arrays}
    try:
        used |= {p.name for p in DEV_DIR.glob("md[0-9]*")}
    except OSError:
        pass
    for i in range(0, 128):
        if f"md{i}" not in used:
            return f"md{i}"
    raise RaidError("no_free_md")


def _check_mount(mount: str, stale: bool = False):
    if not mount.startswith(MOUNT_PREFIXES) or ".." in mount.split("/") or "//" in mount or mount.endswith("/") or re.search(r"\s", mount):
        raise RaidError("bad_mount", mount=mount)
    if os.path.ismount(mount):
        raise RaidError("mount_busy", mount=mount)
    if not stale and fstab_lines(mount):
        raise RaidError("mount_in_fstab", mount=mount)


def _append_once(path: Path, line: str, key: str):
    """Дописывает строку в файл, если там ещё нет key; предварительно копия <файл>.slimhub-bak (один раз)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text() if path.exists() else ""
    if key in text:
        return
    bak = path.with_name(path.name + ".slimhub-bak")
    if path.exists() and not bak.exists():
        shutil.copy2(path, bak)
    if text and not text.endswith("\n"):
        text += "\n"
    _replace(path, text + line + "\n")


def _comment_out(path: Path, lines: list[str]) -> None:
    """Прежний диск вынут: его строки остаются в файле закомментированными, вернуть их можно вручную."""
    if lines:
        text = path.read_text()
        bak = path.with_name(path.name + ".slimhub-bak")
        if not bak.exists():
            shutil.copy2(path, bak)
        _replace(path, "".join("# slimhub, прежний диск: " + ln if ln.rstrip("\n") in lines else ln for ln in text.splitlines(keepends=True)))


def _replace(path: Path, text: str) -> None:
    """Замена файла целиком и сразу на диск: сбой питания оставит либо прежний текст, либо новый."""
    tmp = path.with_name(path.name + ".slimhub-new")
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    shutil.copymode(path, tmp) if path.exists() else os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _drop_line(path: Path, line: str):
    """Убирает строку, которую дописал _append_once."""
    text = path.read_text() if path.exists() else ""
    kept = "".join(ln for ln in text.splitlines(keepends=True) if ln.rstrip("\n") != line)
    if kept != text:
        _replace(path, kept)


# Программы, которые пишут в медиатеку. docker.socket — тоже: иначе Docker запустится от первого же обращения лаунчера.
APPS = ("docker.socket", "docker.service", "smbd.service")


def _is_active(runner: Runner, unit: str) -> bool:
    return runner.run(["systemctl", "is-active", unit], check=False, timeout=30).stdout.strip() == "active"


def pause_apps(runner: Runner, units: list[str]) -> None:
    """Останавливает службы из units. Не остановились — ошибка: записанное ими осталось бы под точкой подключения."""
    if not units:
        return
    runner.run(["systemctl", "stop", *units], check=False, timeout=600)
    still = [u for u in units if _is_active(runner, u)]
    if still:
        raise RaidError("apps_busy", output=", ".join(still))


def resume_apps(runner: Runner, units: list[str]) -> None:
    if units:
        try:
            runner.run(["systemctl", "start", *units], check=False, timeout=600)
        except RaidError:
            pass                                             # массив подключён; о программах скажет «Требует внимания»


def _seal(path: str) -> None:
    """Пустая папка под подключение: пока массив не подключён, в неё нельзя писать никому, даже root (chattr +i). Иначе приложения
    складывали бы файлы на другой диск, и после подключения их не было бы видно."""
    p = Path(path)
    if p.is_symlink():
        raise RaidError("mount_dirty", mount=path)
    p.mkdir(parents=True, exist_ok=True)
    if any(p.iterdir()):
        raise RaidError("mount_dirty", mount=path)
    _attr("+i", path)


def _attr(flag: str, path: str) -> None:
    try:                                                     # не всякая файловая система это умеет — тогда просто без защиты
        subprocess.run(["chattr", flag, path], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def _unseal(path: str) -> None:
    _attr("-i", path)
    try:
        os.rmdir(path)
    except OSError:
        pass


def free_extra() -> str:
    """Имя для нового массива: raid2, raid3… Папка с чужими файлами или запись в fstab — имя занято."""
    used = {x["name"] for x in extras()}
    for n in range(2, 100):
        name = f"raid{n}"
        places = [Path(extra_mount(name)), Path(link_dir(name))]
        if name not in used and not fstab_lines(link_dir(name)) \
                and all(not p.is_symlink() and (not p.exists() or (p.is_dir() and not any(p.iterdir()))) for p in places):
            return name
    raise RaidError("no_free_md")


CREATE_STEPS = ["wipe", "array", "format", "copy", "config", "initramfs", "stop", "mount", "docker"]
EXTRA_STEPS = ["wipe", "array", "format", "config", "initramfs", "mount"]
LINK_STEPS = ["stop", "link", "docker"]


def create(level: str, names: list[str], mount: str, owner_uid: int, runner: Runner, state: dict | None = None,
           job: Job | None = None, restart_docker: bool = True, extra: str | None = None, in_media: bool = False) -> dict:
    """Создаёт массив на новых дисках, форматирует в ext4, подключает в mount. Диски будут стёрты.

    Файлы, которые уже лежат в mount, переносятся в два приёма: основная часть — пока приложения работают, затем приложения
    останавливаются и переносится то, что изменилось. Массив подключается до их запуска, поэтому ничего не остаётся
    под точкой подключения. fstab пишется последним. Ошибка до подключения отменяет всё: исходные файлы на месте,
    диски снова свободны, приложения запущены. Выключение сервера посреди создания отменяет undo_create при загрузке:
    всё, что нужно для отмены, заранее записано в журнал.

    extra — имя дополнительного массива (raid2): своя папка /srv/raid2, приложения не останавливаются. in_media — сразу
    показать его в медиатеке; если это не удалось, массив остаётся, а причина — в result.link_error."""
    state = state or scan()
    bad = level_check(level, len(names))
    if bad:
        raise RaidError(bad, level=level, count=len(names))
    if not state["mdadm"]:
        raise RaidError("mdadm_missing")
    stale = mount == DEFAULT_MOUNT and bool(state.get("fstab_stale"))
    _check_mount(mount, stale)
    disks = _select(names, state)
    md = _free_md(state["arrays"])
    dev = "/dev/" + md
    job = job or Job("create", (EXTRA_STEPS + (LINK_STEPS if in_media else [])) if extra else CREATE_STEPS)
    cur = None
    created = mounted = False
    paused: list[str] = []
    added: list[tuple[Path, str]] = []                       # строки, дописанные в файлы настроек
    dropin = False
    before: dict[Path, str] = {}                             # файлы, где закомментированы строки прежнего диска

    note = {"uuid": ":".join(secrets.token_hex(4) for _ in range(4)), "fs": "", "added": [], "before": {}, "dropin": False,
            "extra": extra, "n": len(disks)}

    def remember(**kw):
        note.update(kw)
        LIB_DIR.mkdir(parents=True, exist_ok=True)
        _replace(journal_file(), json.dumps(note))

    def retire(path: Path, lines: list[str]):
        if lines:
            before[path] = path.read_text()
            remember(before={str(p): t for p, t in before.items()})
            _comment_out(path, lines)

    def step(sid):
        nonlocal cur
        if cur:
            job.step(cur, "ok")
        cur = sid
        job.step(sid, "run")

    def append(path: Path, line: str, key: str):
        if key not in (path.read_text() if path.exists() else ""):
            added.append((path, line))
            remember(added=[[str(p), ln] for p, ln in added])
        _append_once(path, line, key)

    try:
        step("wipe")
        for d in disks:
            _wipe(runner, d)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        step("array")
        remember()
        created = True
        runner.run(["mdadm", "--create", dev, "--run", "--level=" + level, f"--raid-devices={len(disks)}",
                    "--metadata=1.2", "--uuid=" + note["uuid"]] + [d["path"] for d in disks], timeout=300)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        step("format")
        runner.run(["mkfs.ext4", "-F", "-q", "-L", extra or FS_LABEL, "-m", "1", dev], timeout=3600)
        uuid = runner.run(["blkid", "-s", "UUID", "-o", "value", dev]).stdout.strip()
        if not uuid:
            raise RaidError("no_uuid")
        remember(fs=uuid)
        step("copy")
        _copy_existing(runner, dev, mount, owner_uid, last=False)
        step("config")
        if stale and all(x["online"] for x in extras()):     # массивы, от которых в сервере не осталось ни диска
            alive = {a.get("uuid") for a in state["arrays"]}
            retire(MDADM_CONF, [ln for ln in _read(MDADM_CONF).splitlines() if ln.startswith("ARRAY")
                                and (u := re.search(r"\bUUID=([0-9A-Fa-f:]+)", ln)) and _uuid(u.group(1)) not in alive])
        scan_line = runner.run(["mdadm", "--detail", "--scan", dev]).stdout.strip()
        if scan_line:
            m = re.search(r"UUID=(\S+)", scan_line)
            append(MDADM_CONF, scan_line, m.group(1) if m else scan_line)
        if mount == DEFAULT_MOUNT and not DOCKER_DROPIN.exists():
            remember(dropin=True)
            DOCKER_DROPIN.parent.mkdir(parents=True, exist_ok=True)
            DOCKER_DROPIN.write_text(DOCKER_AFTER_MEDIA)
            dropin = True
        step("initramfs")
        if shutil.which("update-initramfs") and not SKIP_INITRAMFS:
            runner.run(["update-initramfs", "-u"], timeout=900)
        if not extra:
            step("stop")
        if restart_docker and mount == DEFAULT_MOUNT:
            paused = [u for u in APPS if _is_active(runner, u)]
            pause_apps(runner, paused)
        _copy_existing(runner, dev, mount, owner_uid, last=True)
        step("mount")
        if stale:
            retire(FSTAB, fstab_lines(mount))
        append(FSTAB, f"UUID={uuid} {mount} ext4 defaults,nofail,x-systemd.device-timeout={90 if extra else 120}s 0 2", f"UUID={uuid}")
        runner.run(["systemctl", "daemon-reload"], check=False, timeout=60)
        if extra:
            _seal(mount)
        else:
            Path(mount).mkdir(parents=True, exist_ok=True)
        _mount(runner, mount)
        mounted = True
        journal_file().unlink(missing_ok=True)
        if not extra:
            step("docker")
            resume_apps(runner, paused)
        job.step(cur, "ok")
    except Exception as e:  # noqa: BLE001 — ход операции не должен остаться «идёт», а приложения — остановленными
        err = e if isinstance(e, RaidError) else RaidError("internal", output=str(e)[:300])
        if not mounted:
            if created:
                _rollback(runner, dev, disks, added, dropin, before)
                if extra:
                    _unseal(mount)
                journal_file().unlink(missing_ok=True)
            resume_apps(runner, paused)
        job.fail(err)
        raise err from None
    if os.path.exists(SHARES_HELPER):
        # массив появился в fstab: настройка сетевых папок должна проверять, что он подключён
        runner.run([SHARES_HELPER, "apply"], check=False, timeout=60)
    result = {"array": md, "level": level, "mount": mount, "capacity": capacity(level, [d["size"] for d in disks]),
              "disks": [d["name"] for d in disks], "docker_restarted": "docker.service" in paused}
    if extra:
        result.update(extra=extra, linked=False)
        if in_media:
            try:
                link(runner, extra, True, job)
                result["linked"] = True
            except RaidError as e:
                job.data.update(state="running", error=None, finished=None)
                result["link_error"] = e.as_dict()
    job.done(result)
    return result


def journal_file() -> Path:
    return LIB_DIR / "create.json"


def undo_create(runner: Runner, wait: float = 15.0, sleep=time.sleep, clock=time.monotonic, look=None) -> bool:
    """Создание массива оборвало выключение сервера: отменить его, чтобы диски снова были свободны и мастер можно было
    пройти заново. Файлы медиатеки при этом на прежнем месте: на массив они только копировались.

    Массив узнаётся по UUID, который мастер выбрал сам. Записан в fstab или подключён — создание закончено, не трогаем.
    True — отменено."""
    try:
        j = json.loads(journal_file().read_text())
        uuid, added, before = _uuid(j["uuid"]), [(Path(p), ln) for p, ln in j["added"]], {Path(p): t for p, t in j["before"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    end = clock() + wait
    while True:
        st = (look or scan)()
        arr = next((a for a in st["arrays"] if uuid and a.get("uuid") == uuid), None)
        if (arr and len(arr["members"]) >= int(j.get("n") or 0)) or clock() >= end:
            break                                            # собран из всех дисков; недостающие ждём до конца срока
        sleep(1)
    names = {"UUID=" + str(j.get("fs") or "-")} | ({arr["path"]} if arr else set())
    used = [ln.split()[0].replace('"', "") for ln in _read(FSTAB).splitlines() if ln.split() and not ln.lstrip().startswith("#")]
    if any(u in names for u in used) or (arr and arr["mount"]):
        journal_file().unlink(missing_ok=True)
        return False
    disks = [{"path": "/dev/" + m["name"]} for m in arr["members"]] if arr else []
    _rollback(runner, arr["path"] if arr else "", disks, added, bool(j.get("dropin")), before, initramfs=False)
    if j.get("extra"):
        _unseal(extra_mount(j["extra"]))
    # Настройки возвращены один раз; если журнал ещё понадобится для дисков, позднейшие правки он не тронет
    _replace(journal_file(), json.dumps({**j, "added": [], "before": {}, "dropin": False, "extra": None}))
    if not arr:
        return False                                         # диски ещё не появились: журнал остаётся до следующей загрузки
    if any(a.get("uuid") == uuid for a in (look or scan)()["arrays"]):
        print("<3>незаконченный массив не удалось убрать", flush=True)
        return False
    if len(disks) < int(j.get("n") or 0):
        return False                                         # остальные диски освободим, когда они появятся
    journal_file().unlink(missing_ok=True)
    print("<4>создание массива было прервано и отменено: диски свободны, файлы на прежнем месте", flush=True)
    return True


def link_dropin(name: str) -> Path:
    return DOCKER_DROPIN.with_name(f"slimhub-media-{name}.conf")


def link(runner: Runner, name: str, on: bool, job: Job) -> None:
    """Показать дополнительный массив внутри медиатеки (bind-подключение media/data/raidN) или убрать его оттуда.

    Не символическая ссылка: приложения живут в контейнерах и видят только медиатеку, ссылка на /srv для них вела бы в никуда.
    Приложения на это время останавливаются: контейнер видит подключения, которые были при его запуске."""
    src, dst = extra_mount(name), link_dir(name)
    line = f"{src} {dst} none bind,nofail,x-systemd.requires-mounts-for={src},x-systemd.requires-mounts-for={DEFAULT_MOUNT} 0 0"
    paused: list[str] = []
    fresh = False
    try:
        job.step("stop", "run")
        x = next((e for e in extras() if e["name"] == name), None)
        if not x:
            raise RaidError("array_unknown", array=name)
        if on and (not x["online"] or media_offline()):
            raise RaidError("media_not_mounted", mount=src if not x["online"] else DEFAULT_MOUNT, output="")
        paused = [u for u in APPS if _is_active(runner, u)]
        pause_apps(runner, paused)
        job.step("stop", "ok")
        job.step("link", "run")
        if on and not x["linked"]:
            data = os.path.dirname(dst)
            _owned_dir(data, DEFAULT_MOUNT)
            if os.path.realpath(data) != data:
                raise RaidError("mount_dirty", mount=data)
            for sub in ("movies", "tv", "music"):            # готовые папки: Фильмотека добавит их к своим медиатекам
                _owned_dir(f"{src}/{sub}", data)
            _seal(dst)
            fresh = True
            if not x["link"]:
                _append_once(FSTAB, line, f" {dst} ")
            runner.run(["systemctl", "daemon-reload"], check=False, timeout=60)
            _mount(runner, dst)
            link_dropin(name).parent.mkdir(parents=True, exist_ok=True)
            link_dropin(name).write_text(DOCKER_AFTER_LINK.replace("@NAME@", name))
        elif not on:
            _unlink(runner, name, x["linked"])
        runner.run(["systemctl", "daemon-reload"], check=False, timeout=60)
        job.step("link", "ok")
        job.step("docker", "run")
        resume_apps(runner, paused)
        job.step("docker", "ok")
    except Exception as e:  # noqa: BLE001 — приложения не должны остаться остановленными
        err = e if isinstance(e, RaidError) else RaidError("internal", output=str(e)[:300])
        if fresh:
            try:
                _unlink(runner, name, mounted_at(dst))
            except (RaidError, OSError):
                pass
        resume_apps(runner, paused)
        job.fail(err)
        raise err from None


def _unlink(runner: Runner, name: str, mounted: bool) -> None:
    dst = link_dir(name)
    if mounted and runner.run(["umount", dst], check=False, timeout=120).returncode != 0:
        runner.run(["umount", "-l", dst], timeout=60)        # папку держит открытый файл: отпустит сама
    for ln in fstab_lines(dst):
        _drop_line(FSTAB, ln)
    link_dropin(name).unlink(missing_ok=True)
    _unseal(dst)


def _owned_dir(path: str, like: str) -> None:
    """Папка с тем же владельцем, что у like (создаёт её root, а пишут в неё приложения)."""
    if not os.path.lexists(path):
        os.makedirs(path)
        st = os.stat(like)
        os.chown(path, st.st_uid, st.st_gid)


def _mount(runner: Runner, mount: str):
    # Обычный случай — /etc/fstab. -T нужен только при проверке с подменённым файлом (SLIMHUB_RAID_FSTAB).
    runner.run(["mount", *(["-T", str(FSTAB)] if str(FSTAB) != "/etc/fstab" else []), mount], timeout=300)


def _rollback(runner: Runner, dev: str, disks: list[dict], added: list[tuple[Path, str]], dropin: bool, before: dict[Path, str],
              initramfs: bool = True):
    """Отменяет неудавшееся создание: массив ещё не подключён, на нём только копия, исходные файлы целы."""
    for path, line in added:
        try:
            _drop_line(path, line)
        except OSError:
            pass
    for path, text in before.items():
        try:
            _replace(path, text)
        except OSError:
            pass
    if dropin:
        DOCKER_DROPIN.unlink(missing_ok=True)
    todo = ([["mdadm", "--stop", dev]] if dev else []) + [["mdadm", "--zero-superblock", "--force", d["path"]] for d in disks]
    if initramfs and any(path == MDADM_CONF for path, _ in added) and shutil.which("update-initramfs") and not SKIP_INITRAMFS:
        todo.append(["update-initramfs", "-u"])
    for cmd in [["systemctl", "daemon-reload"], *todo, ["udevadm", "settle"]]:
        try:
            runner.run(cmd, check=False, timeout=900)
        except RaidError:
            pass                                             # отменяем, что получится; причина сбоя важнее


def _copy_existing(runner: Runner, dev: str, mount: str, owner_uid: int, last: bool):
    """Переносит то, что уже лежит в каталоге подключения (структура папок Runtipi, файлы), на новый массив.

    last=False — основная часть, приложения работают: исчезнувшие и меняющиеся файлы не ошибка (коды rsync 24 и 23).
    last=True — приложения остановлены: переносятся изменения, удалённое за это время удаляется и на массиве."""
    src = Path(mount)
    full = src.is_dir() and any(src.iterdir())
    rsync = shutil.which("rsync")
    if not last and not (full and rsync):
        return                                               # без rsync — всё за один раз, когда приложения остановлены
    tmp = tempfile.mkdtemp(prefix="slimhub-raid-")
    try:
        runner.run(["mount", dev, tmp])
        try:
            if full and rsync:
                cmd = ["rsync", "-a", *(["--delete", "--exclude=/lost+found"] if last else []), str(src) + "/", tmp + "/"]
                r = runner.run(cmd, check=False, timeout=7200)
                if r.returncode not in ((0, 24) if last else (0, 23, 24)):
                    raise RaidError("command_failed", command="rsync", rc=r.returncode, output=(r.stderr or "").strip()[-400:])
            elif full:
                runner.run(["cp", "-a", str(src) + "/.", tmp + "/"], timeout=7200)
            if last:
                runner.run(["chown", "-R", f"{owner_uid}:{owner_uid}", tmp])
                runner.run(["chown", "root:root", tmp + "/lost+found"], check=False)
        finally:
            runner.run(["umount", tmp], check=False)
    finally:
        try:
            os.rmdir(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- запуск остановленного массива

START_STEPS = ["assemble", "stop", "mount", "docker"]


def check_start(state: dict) -> list[dict]:
    """Остановленные массивы сервера. RaidError — запускать и подключать нечего."""
    arrays = [a for a in state["arrays"] if a["offline"]]
    if not arrays and not state["offline_mounts"]:
        raise RaidError("nothing_to_start")
    return arrays


def _run_array(runner: Runner, arr: dict) -> str:
    """Запускает массив без недостающего диска. '' — работает, иначе объяснение mdadm (например, дисков слишком мало)."""
    r = runner.run(["mdadm", "--run", arr["path"]], check=False, timeout=120)
    state = _read(SYS_BLOCK / arr["name"] / "md" / "array_state")
    return "" if state not in ("inactive", "clear", "") else (r.stderr or r.stdout or "").strip()[-300:] or "inactive"


def start(runner: Runner, state: dict | None = None, job: Job | None = None) -> dict:
    """Запускает остановленные массивы сервера и подключает медиатеку. Приложения на время подключения останавливаются."""
    arrays = check_start(state or scan())
    job = job or Job("start", START_STEPS)
    paused: list[str] = []
    try:
        job.step("assemble", "run")
        dead = [RaidError("array_not_started", array=a["name"], output=why) for a in arrays if (why := _run_array(runner, a))]
        if not arrays and known_arrays():                    # массив не собран вовсе: диски появились после загрузки
            runner.run(["mdadm", "--assemble", "--scan", "--run"], check=False, timeout=120)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        job.step("assemble", "ok")
        todo = offline_mounts()
        # Один массив не запустился — остальные всё равно подключаем. Подключать нечего — приложения не останавливаем.
        if dead and len([m for m in todo if not m.startswith(DEFAULT_MOUNT + "/")]) <= len(dead):
            raise dead[0]
        if todo:
            job.step("stop", "run")
            if any(m == DEFAULT_MOUNT or m.startswith(DEFAULT_MOUNT + "/") for m in todo):
                paused = [u for u in APPS if _is_active(runner, u)]
                pause_apps(runner, paused)
            job.step("stop", "ok")
            job.step("mount", "run")
            bad = dead[0] if dead else None
            for m in todo:                                   # неудача с одним массивом не мешает подключить другой
                try:
                    if os.path.dirname(m) == f"{DEFAULT_MOUNT}/data" and not mounted_at(extra_mount(os.path.basename(m))):
                        continue                             # самого массива нет: показывать в медиатеке нечего
                    _mount(runner, m)
                except RaidError as e:
                    bad = bad or RaidError("media_not_mounted", mount=m, output=e.detail.get("output") or e.code)
            if bad:
                raise bad
        elif dead:
            raise dead[0]
        for s in ("stop", "mount"):
            job.step(s, "ok")
        job.step("docker", "run")
        resume_apps(runner, paused)
        job.step("docker", "ok")
    except Exception as e:  # noqa: BLE001 — приложения не должны остаться остановленными
        err = e if isinstance(e, RaidError) else RaidError("internal", output=str(e)[:300])
        resume_apps(runner, paused)
        job.fail(err)
        raise err from None
    result = {"arrays": [a["name"] for a in arrays], "mounts": todo}
    job.done(result)
    return result


def boot(runner: Runner, wait: float = BOOT_WAIT, sleep=time.sleep, clock=time.monotonic, look=scan) -> list[str]:
    """При загрузке: диск массива не появился — запустить массив без него, пока systemd ещё ждёт медиатеку (120 с).

    Обычно это делает mdadm-last-resort, но его таймер создаёт udev, а если диск определился ещё в initramfs, этого не
    происходит, и массив остаётся остановленным (https://bugs.launchpad.net/ubuntu/+source/mdadm/+bug/1825075)."""
    known = known_arrays()
    end = clock() + wait
    while known:
        arrays = look()["arrays"]
        if known <= {a["uuid"] for a in arrays if not a["stopped"]}:
            return []                                        # все массивы сервера работают
        if clock() >= end:
            break
        sleep(1)
    else:
        return []
    started = []
    for a in arrays:
        if a["offline"]:
            why = _run_array(runner, a)
            print(f"<3>{a['name']}: не запущен: {why}" if why else f"<4>{a['name']}: запущен без недостающего диска", flush=True)
            if not why:
                started.append(a["name"])
    return started


ADD_STEPS = ["check", "clean", "add"]


def check_add(array: str, name: str, state: dict) -> tuple[dict, dict]:
    """Можно ли добавить диск в массив: (массив, диск) или RaidError. Вызывается до запуска операции."""
    if not MD_RE.match(array):
        raise RaidError("array_unknown", array=array)
    arr = next((a for a in state["arrays"] if a["name"] == array), None)
    if not arr:
        raise RaidError("array_unknown", array=array)
    if arr.get("stopped"):
        raise RaidError("array_stopped", array=array)
    if not arr["degraded"]:
        raise RaidError("array_healthy", array=array)
    if arr["recovering"]:
        raise RaidError("array_rebuilding", array=array)
    if not arr["whole_disk_members"]:
        raise RaidError("layout_unsupported", array=array)
    (disk,) = _select([name], state)
    if disk["size"] < arr["component_size"]:
        raise RaidError("disk_too_small", disk=name, need=arr["component_size"], size=disk["size"])
    return arr, disk


def add(array: str, name: str, runner: Runner, state: dict | None = None, job: Job | None = None,
        ignore_smart: bool = False) -> dict:
    """Добавляет новый диск в деградировавший массив вместо сбойного; перестройка идёт в фоне."""
    state = state or scan()
    arr, disk = check_add(array, name, state)
    job = job or Job("add", ADD_STEPS)
    cur = None
    try:
        cur = "check"
        job.step("check", "run")
        problems = [] if ignore_smart else smart_problems(disk["path"], runner)
        if problems:
            raise RaidError("smart_bad", disk=name, problems=problems)
        job.step("check", "ok")
        cur = "clean"
        job.step("clean", "run")
        for flag in ("failed", "detached"):
            runner.run(["mdadm", arr["path"], "--remove", flag], check=False)
        _wipe(runner, disk)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        job.step("clean", "ok")
        cur = "add"
        job.step("add", "run")
        try:
            runner.run(["mdadm", "--manage", arr["path"], "--add", disk["path"]])
        except RaidError as e:
            if "not large enough" in str(e.detail.get("output", "")):
                raise RaidError("disk_too_small", disk=name, need=arr["component_size"], size=disk["size"])
            raise
        job.step("add", "ok")
    except RaidError as e:
        job.fail(e)
        raise
    result = {"array": array, "disk": name}
    job.done(result)
    return result


# ---------------------------------------------------------------- командная строка

class _Lock:
    def __init__(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.f = open(STATE_DIR / "lock", "w")

    def acquire(self):
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RaidError("busy")

    def release(self):
        fcntl.flock(self.f, fcntl.LOCK_UN)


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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-raid")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("job")
    sm = sub.add_parser("smart")
    sm.add_argument("--disks", required=True)
    c = sub.add_parser("create")
    c.add_argument("--level", required=True)
    c.add_argument("--disks", required=True)
    c.add_argument("--mount", default=DEFAULT_MOUNT)
    c.add_argument("--extra", action="store_true")
    c.add_argument("--in-media", action="store_true")
    md = sub.add_parser("media")
    md.add_argument("--name", required=True)
    way = md.add_mutually_exclusive_group(required=True)
    way.add_argument("--show", action="store_true")
    way.add_argument("--hide", action="store_true")
    c.add_argument("--owner-uid", type=int, default=1000)
    c.add_argument("--no-docker-restart", action="store_true")
    a = sub.add_parser("add")
    a.add_argument("--array", required=True)
    a.add_argument("--disk", required=True)
    a.add_argument("--ignore-smart", action="store_true")
    sub.add_parser("start")
    sub.add_parser("boot")
    args = p.parse_args(argv)
    try:
        if args.cmd == "scan":
            _emit(scan())
            return 0
        if args.cmd == "smart":
            if os.geteuid() != 0:
                raise RaidError("need_root")
            _emit({"ok": True, "smart": smart_disks([x for x in args.disks.split(",") if x], Runner())})
            return 0
        if args.cmd == "job":
            _emit({"ok": True, "job": read_job()})
            return 0
        if os.geteuid() != 0:
            raise RaidError("need_root")
        lock = _Lock()
        if args.cmd == "boot":
            if journal_file().exists():
                lock.acquire()                               # мастер работает прямо сейчас — отменять нечего (busy)
                undo_create(Runner())
                lock.release()
            boot(Runner())
            return 0
        lock.acquire()
        if args.cmd == "create":
            undo_create(Runner(), wait=0)                    # прошлая попытка оборвалась, а при загрузке отменить её не вышло
        state = scan()
        if args.cmd == "create":
            names = [x for x in args.disks.split(",") if x]
            bad = level_check(args.level, len(names))
            if bad:
                raise RaidError(bad, level=args.level, count=len(names))
            extra = free_extra() if args.extra else None
            if extra:
                args.mount = extra_mount(extra)
            _check_mount(args.mount, args.mount == DEFAULT_MOUNT and state["fstab_stale"])
            _select(names, state)
            if not state["mdadm"]:
                raise RaidError("mdadm_missing")
            job = Job("create", (EXTRA_STEPS + (LINK_STEPS if args.in_media else [])) if extra else CREATE_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            try:
                create(args.level, names, args.mount, args.owner_uid, Runner(), state, job, not args.no_docker_restart, extra, bool(extra and args.in_media))
            except RaidError as e:
                if job.data["state"] == "running":
                    job.fail(e)
                raise
        elif args.cmd == "media":
            if args.name not in {x["name"] for x in state["extras"]}:
                raise RaidError("array_unknown", array=args.name)
            job = Job("media", LINK_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            link(Runner(), args.name, args.show, job)
            job.done({"name": args.name, "linked": args.show})
        elif args.cmd == "start":
            check_start(state)
            job = Job("start", START_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            start(Runner(), state, job)
        else:
            check_add(args.array, args.disk, state)          # отказ — сразу в ответе, а не в журнале задачи
            job = Job("add", ADD_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            try:
                add(args.array, args.disk, Runner(), state, job, args.ignore_smart)
            except RaidError as e:
                if job.data["state"] == "running":
                    job.fail(e)
                raise
        return 0
    except RaidError as e:
        _emit(e.as_dict())
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
