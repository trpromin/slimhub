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
        slimhub-raid add --array md0 --disk sdc [--ignore-smart]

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
SHARES_HELPER = "/usr/local/sbin/slimhub-shares"
FS_LABEL = "media"
DISK_RE = re.compile(r"^(sd[a-z]+|vd[a-z]+|hd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+|loop\d+)$")
MD_RE = re.compile(r"^md\d+$")
MD_TYPES = ("raid0", "raid1", "raid4", "raid5", "raid6", "raid10", "linear", "md", "mdraid")

# Пути можно переопределить переменными окружения: так работают тесты и проверка на loop-устройствах.
SYS_BLOCK = Path(os.environ.get("SLIMHUB_RAID_SYS", "/sys/block"))
STATE_DIR = Path(os.environ.get("SLIMHUB_RAID_STATE", "/run/slimhub-raid"))
FSTAB = Path(os.environ.get("SLIMHUB_RAID_FSTAB", "/etc/fstab"))
MDADM_CONF = Path(os.environ.get("SLIMHUB_RAID_MDADM_CONF", "/etc/mdadm/mdadm.conf"))
DOCKER_DROPIN = Path(os.environ.get("SLIMHUB_RAID_DOCKER_DROPIN", "/etc/systemd/system/docker.service.d/slimhub-media.conf"))
DEV_DIR = Path(os.environ.get("SLIMHUB_RAID_DEV", "/dev"))
ALLOW_LOOP = os.environ.get("SLIMHUB_RAID_ALLOW_LOOP") == "1"
SKIP_INITRAMFS = os.environ.get("SLIMHUB_RAID_SKIP_INITRAMFS") == "1"      # только для проверки; sudo сбрасывает окружение

DOCKER_AFTER_MEDIA = """# Slimhub: Docker запускается после подключения медиатеки Runtipi (/opt/runtipi/media — RAID или отдельный диск).
# Иначе приложения (Jellyfin, Immich, торренты) запишут файлы на системный диск под точкой подключения.
# Wants, а не Requires: если диск не подключился, Docker и остальные сервисы всё равно запустятся.
[Unit]
Wants=opt-runtipi-media.mount
After=opt-runtipi-media.mount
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
    out = _run_text(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,TRAN,ROTA,RM,RO,FSTYPE,MOUNTPOINTS"])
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
    for node in tree:
        t = node.get("type")
        name = node.get("name") or ""
        if t == "disk" or (t == "loop" and ALLOW_LOOP and name.startswith("loop")):
            if not DISK_RE.match(name):
                continue
            out.append(analyze_disk(node))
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


def read_arrays(sys_block: Path | None = None, mounts_text: str | None = None) -> list[dict]:
    sys_block = sys_block or SYS_BLOCK
    if mounts_text is None:
        mounts_text = _read(Path("/proc/mounts"))
    mounts = {}
    for line in mounts_text.splitlines():
        f = line.split()
        if len(f) >= 2:
            mounts[f[0]] = f[1].replace("\\040", " ")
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
        arrays.append({
            "name": name, "path": "/dev/" + name, "level": _read(md / "level"), "state": _read(md / "array_state"),
            "raid_disks": raid_disks, "active": active, "missing": max(0, raid_disks - active),
            "degraded": raid_disks > 0 and active < raid_disks,
            "members": members, "failed": [m["name"] for m in members if m["faulty"]],
            "recovering": action in ("recover", "resync", "reshape"), "action": action, "progress": progress, "eta": eta,
            "size": size, "component_size": comp, "mount": mounts.get("/dev/" + name),
            "whole_disk_members": all(m["whole_disk"] for m in members) if members else True,
        })
    return arrays


def scan(tree: list[dict] | None = None, sys_block: Path | None = None, smart: dict | None = None) -> dict:
    """Состояние для интерфейса: диски, массивы и куда можно добавить диск.

    smart — {имя диска: [признаки износа]} от команды `smart` (нужен root, поэтому его передаёт вызывающий):
    такие диски помечаются и не предлагаются для замены.
    """
    disks = analyze_disks(tree if tree is not None else lsblk_tree())
    for d in disks:
        d["port"] = sata_port(d["name"], sys_block)
        d["smart"] = list((smart or {}).get(d["name"]) or [])
    arrays = read_arrays(sys_block)
    members = {m["disk"] for a in arrays for m in a["members"]}
    for d in disks:
        if d["name"] in members and d["eligible"]:   # на случай, если lsblk не показал md-потомка
            d["eligible"], d["reason"] = False, "md_member"
    free = [d for d in disks if d["eligible"]]
    healthy = [d for d in free if not d["smart"]]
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
            "free": [d["name"] for d in free], "replace": replace}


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


def _check_mount(mount: str):
    if not mount.startswith(MOUNT_PREFIXES) or ".." in mount.split("/") or "//" in mount or mount.endswith("/") or re.search(r"\s", mount):
        raise RaidError("bad_mount", mount=mount)
    if os.path.ismount(mount):
        raise RaidError("mount_busy", mount=mount)
    try:
        for line in FSTAB.read_text().splitlines():
            f = line.split()
            if len(f) >= 2 and not line.lstrip().startswith("#") and f[1] == mount:
                raise RaidError("mount_in_fstab", mount=mount)
    except OSError:
        pass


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
    tmp = path.with_name(path.name + ".slimhub-new")
    tmp.write_text(text + line + "\n")
    shutil.copymode(path, tmp) if path.exists() else os.chmod(tmp, 0o644)
    os.replace(tmp, path)


CREATE_STEPS = ["wipe", "array", "format", "copy", "config", "initramfs", "mount", "docker"]


def create(level: str, names: list[str], mount: str, owner_uid: int, runner: Runner, state: dict | None = None,
           job: Job | None = None, restart_docker: bool = True) -> dict:
    """Создаёт массив на новых дисках, форматирует в ext4, подключает в mount. Диски будут стёрты."""
    state = state or scan()
    bad = level_check(level, len(names))
    if bad:
        raise RaidError(bad, level=level, count=len(names))
    if not state["mdadm"]:
        raise RaidError("mdadm_missing")
    _check_mount(mount)
    disks = _select(names, state)
    md = _free_md(state["arrays"])
    dev = "/dev/" + md
    job = job or Job("create", CREATE_STEPS)
    cur = None
    samba = False

    def step(sid):
        nonlocal cur
        if cur:
            job.step(cur, "ok")
        cur = sid
        job.step(sid, "run")

    try:
        step("wipe")
        for d in disks:
            _wipe(runner, d)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        step("array")
        runner.run(["mdadm", "--create", dev, "--run", "--level=" + level, f"--raid-devices={len(disks)}",
                    "--metadata=1.2"] + [d["path"] for d in disks], timeout=300)
        runner.run(["udevadm", "settle"], check=False, timeout=60)
        step("format")
        runner.run(["mkfs.ext4", "-F", "-q", "-L", FS_LABEL, "-m", "1", dev], timeout=3600)
        uuid = runner.run(["blkid", "-s", "UUID", "-o", "value", dev]).stdout.strip()
        if not uuid:
            raise RaidError("no_uuid")
        step("copy")
        # Сетевые папки: пока файлы переносятся, по сети в них не пишут (служба вернётся после подключения массива).
        samba = mount == DEFAULT_MOUNT and runner.run(["systemctl", "is-active", "smbd"], check=False).stdout.strip() == "active"
        if samba:
            runner.run(["systemctl", "stop", "smbd"], check=False, timeout=60)
        _copy_existing(runner, dev, mount, owner_uid)
        step("config")
        _append_once(FSTAB, f"UUID={uuid} {mount} ext4 defaults,nofail,x-systemd.device-timeout=120s 0 2", f"UUID={uuid}")
        scan_line = runner.run(["mdadm", "--detail", "--scan", dev]).stdout.strip()
        if scan_line:
            m = re.search(r"UUID=(\S+)", scan_line)
            _append_once(MDADM_CONF, scan_line, m.group(1) if m else scan_line)
        if mount == DEFAULT_MOUNT:
            DOCKER_DROPIN.parent.mkdir(parents=True, exist_ok=True)
            DOCKER_DROPIN.write_text(DOCKER_AFTER_MEDIA)
        step("initramfs")
        if shutil.which("update-initramfs") and not SKIP_INITRAMFS:
            runner.run(["update-initramfs", "-u"], timeout=900)
        step("mount")
        runner.run(["systemctl", "daemon-reload"], check=False, timeout=60)
        Path(mount).mkdir(parents=True, exist_ok=True)
        # Обычный случай — /etc/fstab. -T нужен только при проверке с подменённым файлом (SLIMHUB_RAID_FSTAB).
        runner.run(["mount", *(["-T", str(FSTAB)] if str(FSTAB) != "/etc/fstab" else []), mount])
        step("docker")
        restarted = False
        if restart_docker and mount == DEFAULT_MOUNT:
            active = runner.run(["systemctl", "is-active", "docker"], check=False).stdout.strip() == "active"
            if active:
                runner.run(["systemctl", "restart", "docker"], check=False, timeout=300)
                restarted = True
        job.step("docker", "ok")
    except RaidError as e:
        job.fail(e)
        raise
    finally:
        if samba:
            runner.run(["systemctl", "start", "smbd"], check=False, timeout=60)
    if os.path.exists(SHARES_HELPER):
        # массив появился в fstab: настройка сетевых папок должна проверять, что он подключён
        runner.run([SHARES_HELPER, "apply"], check=False, timeout=60)
    result = {"array": md, "level": level, "mount": mount, "capacity": capacity(level, [d["size"] for d in disks]),
              "disks": [d["name"] for d in disks], "docker_restarted": restarted}
    job.done(result)
    return result


def _copy_existing(runner: Runner, dev: str, mount: str, owner_uid: int):
    """Переносит то, что уже лежит в каталоге подключения (структура папок Runtipi, файлы), на новый массив."""
    tmp = tempfile.mkdtemp(prefix="slimhub-raid-")
    try:
        runner.run(["mount", dev, tmp])
        try:
            src = Path(mount)
            if src.is_dir() and any(src.iterdir()):
                if shutil.which("rsync"):
                    runner.run(["rsync", "-a", str(src) + "/", tmp + "/"], timeout=7200)
                else:
                    runner.run(["cp", "-a", str(src) + "/.", tmp + "/"], timeout=7200)
            runner.run(["chown", "-R", f"{owner_uid}:{owner_uid}", tmp])
            runner.run(["chown", "root:root", tmp + "/lost+found"], check=False)
        finally:
            runner.run(["umount", tmp], check=False)
    finally:
        try:
            os.rmdir(tmp)
        except OSError:
            pass


ADD_STEPS = ["check", "clean", "add"]


def check_add(array: str, name: str, state: dict) -> tuple[dict, dict]:
    """Можно ли добавить диск в массив: (массив, диск) или RaidError. Вызывается до запуска операции."""
    if not MD_RE.match(array):
        raise RaidError("array_unknown", array=array)
    arr = next((a for a in state["arrays"] if a["name"] == array), None)
    if not arr:
        raise RaidError("array_unknown", array=array)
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
    c.add_argument("--owner-uid", type=int, default=1000)
    c.add_argument("--no-docker-restart", action="store_true")
    a = sub.add_parser("add")
    a.add_argument("--array", required=True)
    a.add_argument("--disk", required=True)
    a.add_argument("--ignore-smart", action="store_true")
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
        lock.acquire()
        state = scan()
        if args.cmd == "create":
            names = [x for x in args.disks.split(",") if x]
            bad = level_check(args.level, len(names))
            if bad:
                raise RaidError(bad, level=args.level, count=len(names))
            _check_mount(args.mount)
            _select(names, state)
            if not state["mdadm"]:
                raise RaidError("mdadm_missing")
            job = Job("create", CREATE_STEPS)
            _emit({"ok": True, "started": True})
            _detach_stdout()
            try:
                create(args.level, names, args.mount, args.owner_uid, Runner(), state, job, not args.no_docker_restart)
            except RaidError as e:
                if job.data["state"] == "running":
                    job.fail(e)
                raise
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
