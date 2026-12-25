"""Состояние хранилища данных: ZFS (zpool/zfs) или программный RAID mdadm (/proc/mdstat)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from slimhub import i18n

VDEV_PREFIXES = ("mirror", "raidz", "draid", "spare", "logs", "cache", "special", "dedup", "replacing")
DEV_STATES = {"ONLINE", "DEGRADED", "FAULTED", "OFFLINE", "UNAVAIL", "REMOVED", "AVAIL", "INUSE"}


MEDIA = "/opt/runtipi/media"


def _run(cmd: list[str], timeout: float = 5.0) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


# ---------------- ZFS ----------------

def parse_zpool_status(text: str) -> dict:
    """Разбор `zpool status <pool>`: состояние пула, тип vdev и листовые устройства."""
    state = None
    vtype = None
    devices: list[tuple[str, str]] = []
    in_config = False
    pool_indent = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("state:"):
            state = s.split(":", 1)[1].strip()
            continue
        if s.startswith("config:"):
            in_config = True
            continue
        if not in_config:
            continue
        if s.startswith("errors:"):
            break
        if not s or s.startswith("NAME"):
            continue
        parts = s.split()
        indent = len(line) - len(line.lstrip())
        if pool_indent is None:
            pool_indent = indent  # первая строка — сам пул
            continue
        name = parts[0]
        st = parts[1] if len(parts) > 1 else ""
        if name.startswith(VDEV_PREFIXES):
            if vtype is None and name.startswith(("mirror", "raidz", "draid")):
                vtype = re.sub(r"-\d+$", "", name)
            continue
        if st in DEV_STATES or st == "":
            devices.append((name, st))
    if vtype is None and devices:
        vtype = "stripe" if len(devices) > 1 else "single"
    return {"state": state, "type": vtype, "devices": devices}


def _dev_size(name: str) -> int | None:
    for cand in (name, "/dev/" + name, "/dev/disk/by-id/" + name, "/dev/disk/by-partuuid/" + name, "/dev/disk/by-uuid/" + name):
        try:
            real = os.path.realpath(cand)
            base = os.path.basename(real)
            p = Path("/sys/class/block") / base / "size"
            if p.exists():
                return int(p.read_text()) * 512
        except (OSError, ValueError):
            continue
    return None


def zfs_info(pool: str = "") -> dict | None:
    if not shutil.which("zpool"):
        return None
    out = _run(["zpool", "list", "-H", "-o", "name"])
    if not out:
        return None
    pools = [p for p in out.split() if p]
    if not pools:
        return None
    name = pool if pool in pools else pools[0]
    st = parse_zpool_status(_run(["zpool", "status", name]) or "")
    used = total = 0
    z = _run(["zfs", "list", "-Hp", "-o", "used,avail", name])
    if z:
        try:
            u, a = (int(x) for x in z.split()[:2])
            used, total = u, u + a
        except ValueError:
            pass
    if not total:  # zfs list не дал данных (датасет не смонтирован при деградации) — берём ёмкость пула
        zp = _run(["zpool", "list", "-Hp", "-o", "alloc,size", name])
        if zp:
            try:
                u, t = (int(x) for x in zp.split()[:2])
                used, total = u, t
            except ValueError:
                pass
    devs = st["devices"]
    ok_devs = sum(1 for _, s in devs if s == "ONLINE")
    sizes = [s for s in (_dev_size(d) for d, _ in devs) if s]
    return {
        "kind": "zfs", "name": name,
        "used": used, "total": total,
        "ok": st["state"] == "ONLINE",
        "devices": ok_devs, "devicesTotal": len(devs),
        "describe": describe("ZFS " + (st["type"] or ""), len(devs), sizes, name),
    }


# ---------------- mdadm ----------------

def parse_mdstat(text: str) -> list[dict]:
    """Разбор /proc/mdstat → список массивов с уровнем, участниками и [n/m]."""
    arrays = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(md\S+)\s*:\s*(\S+)\s+(?:\(\S+\)\s+)?(raid\d+|linear)?\s*(.*)$", line)
        if not m:
            continue
        name, active, level, rest = m.groups()
        members = re.findall(r"(\S+?)\[\d+\](\([FS]\))?", rest)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        counts = re.search(r"\[(\d+)/(\d+)\]", nxt)
        total, working = (int(counts.group(1)), int(counts.group(2))) if counts else (len(members), len(members))
        blk = re.search(r"(\d+)\s+blocks", nxt)
        recovering = i + 2 < len(lines) and re.search(r"(recovery|resync|reshape)\s*=", lines[i + 2]) is not None
        arrays.append({
            "name": name, "active": active == "active", "level": level or "",
            "members": [mm[0] for mm in members if not mm[1]],
            "total": total, "working": working, "recovering": recovering,
            "size": int(blk.group(1)) * 1024 if blk else 0,
        })
    return arrays


def _mount_of(dev: str) -> str | None:
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            f = line.split()
            if len(f) >= 2 and os.path.realpath(f[0]) == os.path.realpath("/dev/" + dev):
                return f[1].replace("\\040", " ")
    except OSError:
        pass
    return None


def mdadm_info(name: str = "", mount: str = "") -> dict | None:
    try:
        arrays = parse_mdstat(Path("/proc/mdstat").read_text())
    except OSError:
        return None
    if not arrays:
        return None
    # Полоса «RAID-хранилище» — массив медиатеки; дополнительные массивы показывает raid.hint
    arr = next((a for a in arrays if a["name"] == name), None) or next((a for a in arrays if _mount_of(a["name"]) == MEDIA), arrays[0])
    mnt = mount or _mount_of(arr["name"])
    used: int | None = None  # None — заполнение неизвестно (массив не смонтирован)
    total = 0
    if mnt:
        try:
            u = shutil.disk_usage(mnt)
            used, total = u.total - u.free, u.total
        except OSError:
            pass
    if not total:  # массив не смонтирован или недоступен — хотя бы ёмкость из mdstat
        total = arr.get("size", 0)
    sizes = [s for s in (_dev_size(m) for m in arr["members"]) if s]
    ok = arr["active"] and arr["working"] == arr["total"]
    return {
        "kind": "mdadm", "name": arr["name"],
        "used": used, "total": total, "ok": ok, "stopped": not arr["active"],
        "devices": arr["working"], "devicesTotal": arr["total"],
        "describe": describe("mdadm " + arr["level"].upper(), arr["total"], sizes, arr["name"]),
    }


# ---------------- общее ----------------

def human_disk(n: int) -> str:
    """Размер диска в десятичных единицах, как на наклейке: 1 ТБ, 500 ГБ."""
    tb = n / 1e12
    if tb >= 0.95:
        v = round(tb, 1)
        num = str(int(v)) if v == int(v) else str(v).replace(".", i18n.decimal_separator())
        return num + " " + i18n.t("unit.tb")
    return str(round(n / 1e9)) + " " + i18n.t("unit.gb")


def describe(kind: str, count: int, sizes: list[int], name: str) -> str:
    kind = kind.strip()
    if count and sizes and len(set(round(s / 1e10) for s in sizes)) == 1:
        return f"{kind}, {count} × {human_disk(sizes[0])} · {name}"
    if count:
        return f"{kind}, {i18n.t('storage.disks_count', count=count)} · {name}"
    return f"{kind} · {name}"


_last: dict[str, tuple[int, int]] = {}


def storage_info(cfg: dict) -> dict:
    t = (cfg.get("type") or "auto").lower()
    name = cfg.get("name") or ""
    res = None
    if t in ("auto", "zfs"):
        res = zfs_info(name)
    if res is None and t in ("auto", "mdadm"):
        res = mdadm_info(name, cfg.get("mount") or "")
    if not res:
        return {"kind": "none"}
    # Деградация не должна обнулять объём: если сейчас данных нет — берём последние известные.
    last = _last.get(res["kind"] + ":" + res["name"])
    if res["total"] and res["used"] is not None:
        _last[res["kind"] + ":" + res["name"]] = (res["used"], res["total"])
    elif last and res["used"] is None:
        res["used"], res["total"] = last
    return res
