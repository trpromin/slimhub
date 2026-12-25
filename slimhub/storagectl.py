#!/usr/bin/env python3
"""slimhub-storage — «Хранилища»: облака, серверы и постоянные диски для Фильмотеки и резервных копий.

Устанавливается в /usr/local/lib/slimhub-storage/ (root:root) вместе с cloudstore.py и запускается как
/usr/local/sbin/slimhub-storage: лаунчер и Фильмотека — через sudo, загрузка и таймер — systemd.

    slimhub-storage scan                    хранилища, их состояние и кто ими пользуется, медиатеки, кэш
    slimhub-storage check                   проверить хранилище (облако отвечает, диск на месте)
    slimhub-storage cloud-keys|cloud-start|cloud-poll|cloud-form     вход в облако (cloudstore.py)
    slimhub-storage disk-add|rename|remove  постоянный диск, название, удаление хранилища
    slimhub-storage browse                  папки хранилища (выбор папки медиатеки)
    slimhub-storage cache                   где кэш облаков и сколько ему места
    slimhub-storage lib-add|lib-set|lib-remove   медиатеки Фильмотеки из хранилищ
    slimhub-storage ensure                  подключить отключившееся (Фильмотека открывает список)
    slimhub-storage copy|copy-cancel        фильм или сериал из хранилища в основную медиатеку
    slimhub-storage conflicts|resolve       совпадающие файлы: список и решение пользователя (conflicts.py)
    slimhub-storage boot|tick               загрузка и таймер: подключить медиатеки
    slimhub-storage _mount <id>             одна медиатека из облака (служба systemd: rclone mount)

Медиатека — папка хранилища, подключённая только для чтения в /run/slimhub-storage/lib/<id>. Jellyfin видит эту папку
как /media/storage/<id> (том rslave в user-config Runtipi). Папка медиатеки существует, только пока хранилище
подключено: при обрыве связи или вынутом диске её нет, и Jellyfin считает медиатеку недоступной, а не опустевшей —
записи и картинки не стираются. Это вне медиатеки сервера, поэтому в резервные копии и «Файлы» хранилища не попадают.
Помощник не доверяет вызывающему: пути и имена проверяются здесь, параметры приходят через stdin.
"""
from __future__ import annotations

import argparse
import datetime as dt
import errno
import fcntl
import functools
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from slimhub import cloudstore as cloud, conflicts             # лаунчер и тесты
except ImportError:                                                # помощник: python3 -I, файлы лежат рядом (каталог root)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cloudstore as cloud
    import conflicts

StoreError = cloud.StoreError
Runner = cloud.Runner
read_json, write_json = cloud.read_json, cloud.write_json


def _env_path(name: str, default: str) -> Path:
    return Path(os.environ.get(name) or default)


RUN = _env_path("SLIMHUB_STORAGE_RUN", "/run/slimhub-storage")
STATE = _env_path("SLIMHUB_STORAGE_STATE", "/var/lib/slimhub-storage")
TIPI = _env_path("SLIMHUB_STORAGE_TIPI", "/opt/runtipi")
BACKUP_CONFIG = _env_path("SLIMHUB_STORAGE_BACKUP_CONFIG", "/etc/slimhub-backup/config.json")
HELPER = "/usr/local/sbin/slimhub-storage"
_HERE = Path(__file__).resolve().parent
# Шаблон user-config Jellyfin: рядом с помощником (установка) или в репозитории (тесты)
TEMPLATES = (_HERE / "user-config-jellyfin.yml", _HERE.parent / "system" / "runtipi" / "user-config-jellyfin.yml")

CONTAINER_ROOT = "/media/storage"             # так папку медиатек видит Jellyfin
CACHE_DIR = ".slimhub-storage-cache"          # кэш облаков на диске медиатеки (копия его пропускает)
CACHE_GB = (10, 15, 20)
KINDS = ("movies", "tvshows")
LIB_RE = re.compile(r"^lib-[0-9a-f]{8}$")
DISK_RE = re.compile(r"^disk-[A-Za-z0-9-]{1,64}$")
UUID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
NAME_MAX = 60
RESERVE = 5 * 10 ** 9                          # столько остаётся свободным после копирования в медиатеку
MOUNT_WAIT = 25                                # секунд ждём, пока rclone подключит облако
PROBE_OK = 120                                 # облако, ответившее недавно, повторно не проверяем
PROBE_PAUSE = 5                                # одна неудача ещё не обрыв связи: повтор через столько секунд
PART = ".slimhub-part"                         # файл, который ещё копируется на замену имеющемуся
FILES_RUN = "/run/slimhub-files/"
BACKUP_RUN = "/run/slimhub-backup/"
EFI_PART = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
JUNK = {"system volume information", "$recycle.bin", "recycler", "lost+found", ".trashes", ".spotlight-v100",
        ".fseventsd", ".temporaryitems", "slimhub-backup"}
# Файловая система → способы подключения по очереди (как в окне «Файлы»): только чтение, журнал не проигрывается.
OWNED, PLAIN = "uid={uid},gid={gid},fmask=0133,dmask=0022", "uid={uid},gid={gid}"
MOUNTS = {
    "vfat": [("vfat", OWNED + ",utf8=1"), ("vfat", PLAIN)],
    "exfat": [("exfat", OWNED + ",iocharset=utf8"), ("exfat", PLAIN)],
    "ntfs": [("ntfs3", OWNED + ",iocharset=utf8"), ("ntfs3", PLAIN), ("ntfs-3g", OWNED)],
    "ext2": [("ext4", "noload"), ("ext2", "")],
    "ext3": [("ext4", "noload")],
    "ext4": [("ext4", "noload")],
    "xfs": [("xfs", "norecovery,nouuid")],
    "btrfs": [("btrfs", "")],
    "f2fs": [("f2fs", "")],
}


# ---------------------------------------------------------------- настройки и состояние

def ensure_run() -> Path:
    """/run/slimhub-storage: открыт на чтение (лаунчер и Фильмотека читают сводку без sudo)."""
    for d in (RUN, RUN / "lib"):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o755)
    (RUN / "disk").mkdir(mode=0o755, exist_ok=True)
    (RUN / "state").mkdir(mode=0o755, exist_ok=True)
    return RUN


class Lock:
    """Замок между процессами помощника (окно, Фильмотека, таймер). «storage» — настройки и подключения. Не вложенный."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        ensure_run()
        self.f = open(RUN / f"{self.name}.lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        self.f.close()


def _locked(fn):
    """Команда меняет настройки или подключения: таймер и другие окна ждут, пока она закончит."""
    @functools.wraps(fn)
    def run(*a, **k):
        with Lock("storage"):
            return fn(*a, **k)
    return run


def pending() -> conflicts.Store:
    """Совпадающие файлы, о которых пользователь ещё не решил."""
    return conflicts.Store(STATE / "conflicts.json")


def load() -> dict:
    cfg = read_json(cloud.ETC / "storage.json") or {}
    cfg.setdefault("disks", [])
    cfg.setdefault("libs", [])
    c = cfg.get("cache") if isinstance(cfg.get("cache"), dict) else {}
    cfg["cache"] = {"place": c.get("place") if c.get("place") in ("system", "media") else "system",
                    "gb": c.get("gb") if c.get("gb") in CACHE_GB else 15, "set": bool(c.get("set"))}
    return cfg


def save(cfg: dict) -> None:
    write_json(cloud.ETC / "storage.json", cfg)


def lib_of(cfg: dict, lid) -> dict:
    if not isinstance(lid, str) or not LIB_RE.match(lid):
        raise StoreError("bad_request")
    lib = next((x for x in cfg["libs"] if x["id"] == lid), None)
    if not lib:
        raise StoreError("lib_missing")
    return lib


def disk_of(cfg: dict, did) -> dict | None:
    return next((d for d in cfg["disks"] if d["id"] == did), None)


def check_name(value) -> str:
    s = re.sub(r"\s+", " ", cloud.clean(value, 200)).strip()
    if not s or len(s) > NAME_MAX:
        raise StoreError("bad_name")
    return s


def check_rel(value, allow_empty: bool = True) -> str:
    """Путь внутри хранилища: без «..», без начального «/», без управляющих символов."""
    raw = cloud.clean(value, 1024).replace("\\", "/")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise StoreError("bad_path")
    if not parts and not allow_empty:
        raise StoreError("bad_path")
    return "/".join(parts)


def media_dir() -> Path:
    return TIPI / "media"


def owner() -> tuple[int, int]:
    """Владелец медиатеки (пользователь ТВ, PUID контейнеров): ему принадлежат файлы хранилищ и копии."""
    for p in (media_dir(), TIPI):
        try:
            st = os.stat(p)
            if st.st_uid:
                return st.st_uid, st.st_gid
        except OSError:
            pass
    return 1000, 1000


def free_bytes(path: Path) -> int | None:
    try:
        s = os.statvfs(path)
        return s.f_bavail * s.f_frsize
    except OSError:
        return None


def _existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def backup_users() -> set[str]:
    """Хранилища, в которые идут резервные копии: их удаляют в окне «Резервные копии»."""
    cfg = read_json(BACKUP_CONFIG) or {}
    return {d.get("id") for d in cfg.get("dests") or [] if isinstance(d, dict)}


# ---------------------------------------------------------------- диски

def lsblk(runner: Runner) -> list[dict]:
    r = runner.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,VENDOR,MODEL,TRAN,FSTYPE,UUID,LABEL,PARTTYPE,MOUNTPOINTS"],
                   check=False, timeout=20)
    try:
        return json.loads(r.stdout or "{}").get("blockdevices") or []
    except ValueError:
        return []


def _tree(node: dict, top: dict | None = None):
    top = top or node
    yield node, top
    for ch in node.get("children") or []:
        yield from _tree(ch, top)


def disk_name(label, vendor, model) -> str:
    name = (label or "").strip() or " ".join(x for x in ((vendor or "").strip(), (model or "").strip()) if x) or "Disk"
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", name)).strip()[:NAME_MAX] or "Disk"


def disk_nodes(runner: Runner) -> list[dict]:
    """Файловые системы, которые можно сделать хранилищем: не системный диск, не fstab, не RAID-участник.
    mount — где подключил сам помощник; libs — папки медиатек с этого диска; files — где открыто окном «Файлы»;
    backup — занят копией или назначен для копий."""
    out, seen = [], set()
    ours, libs = str(RUN / "disk") + "/", str(RUN / "lib") + "/"
    dests = backup_users()
    for disk in lsblk(runner):
        nodes = list(_tree(disk))
        mounts = [m for n, _ in nodes for m in n.get("mountpoints") or [] if m]
        if any(m in ("/", "[SWAP]") or m.startswith("/boot") for m in mounts):
            continue                                                 # сервер загружен с этого диска
        for n, top in nodes:
            uuid, fs = str(n.get("uuid") or ""), n.get("fstype")
            if fs not in MOUNTS or not UUID_RE.match(uuid) or uuid in seen or str(n.get("parttype") or "").lower() == EFI_PART:
                continue
            ms = [m for m in n.get("mountpoints") or [] if m]
            # lsblk показывает и подключения папок этого диска (медиатеки): они тоже наши
            foreign = [m for m in ms if not m.startswith((ours, libs, FILES_RUN, BACKUP_RUN))]
            if foreign:
                continue                                             # подключён системой (fstab, медиатека Runtipi)
            seen.add(uuid)
            out.append({"uuid": uuid, "fstype": fs, "path": n.get("path"), "size": int(n.get("size") or 0),
                        "name": disk_name(n.get("label"), top.get("vendor"), top.get("model")),
                        "usb": top.get("tran") == "usb", "device": top.get("name"),
                        "mount": next((m for m in ms if m.startswith(ours)), None),
                        "libs": [m for m in ms if m.startswith(libs)],
                        "files": next((m for m in ms if m.startswith(FILES_RUN)), None),
                        "backup": any(m.startswith(BACKUP_RUN) for m in ms),
                        "backup_dest": "fs-" + uuid in dests})        # так диск называет помощник копий
    return out


def disk_dir(uuid: str) -> Path:
    if not UUID_RE.match(uuid):
        raise StoreError("bad_request")
    return RUN / "disk" / uuid


def mount_disk(disk: dict, runner: Runner, nodes: list[dict] | None = None) -> Path:
    """Постоянный диск хранилища — только для чтения в /run/slimhub-storage/disk/<uuid>. Нет диска — StoreError(disk_gone)."""
    target = disk_dir(disk["uuid"])
    node = next((n for n in (nodes if nodes is not None else disk_nodes(runner)) if n["uuid"] == disk["uuid"]), None)
    if os.path.ismount(target):
        if node and node["mount"] == str(target):
            return target
        # диск вынули, а возможно, уже вставили снова: точка ведёт на исчезнувшее устройство
        runner.run(["umount", "-l", str(target)], check=False, timeout=60)
        _rmdir(target)
    if not node:
        raise StoreError("disk_gone")
    ensure_run()
    target.mkdir(parents=True, exist_ok=True)
    if node.get("files"):                         # уже открыт в «Файлах» — подключаем то же самое
        r = runner.run(["mount", "--bind", node["files"], str(target)], check=False, timeout=60)
        if r.returncode == 0:
            node["mount"] = str(target)           # список дисков общий на весь обход медиатек
            return target
    uid, gid = owner()
    err = ""
    for fstype, opts in MOUNTS[node["fstype"]]:
        o = ",".join(x for x in ("ro,nosuid,nodev,noexec", opts.format(uid=uid, gid=gid)) if x)
        r = runner.run(["mount", "-t", fstype, "-o", o, node["path"], str(target)], check=False, timeout=90)
        if r.returncode == 0:
            node["mount"] = str(target)
            return target
        err = (r.stderr or r.stdout or "").strip()[-200:]
    _rmdir(target)
    raise StoreError("mount_failed", output=err)


def _rmdir(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def dead(path: Path) -> bool:
    """Подключение осталось, а программы за ним уже нет (rclone убит): ismount такую точку не узнаёт."""
    try:
        os.stat(path)
        return False
    except OSError as e:
        return e.errno in (errno.ENOTCONN, errno.EIO, errno.ESTALE)


def umount(path: Path, runner: Runner) -> None:
    if os.path.ismount(path) or dead(path):
        r = runner.run(["umount", str(path)], check=False, timeout=60)
        if r.returncode != 0:
            runner.run(["umount", "-l", str(path)], check=False, timeout=60)
    _rmdir(path)


# ---------------------------------------------------------------- хранилища

def storages(cfg: dict) -> list[dict]:
    out = []
    for c in cloud.list_clouds(True):
        chk = read_json(RUN / "state" / f"{c['id']}.json") or {}
        if c["lost"]:                                        # из резервной копии: входа в ней нет
            chk = {"state": "login", "code": "cloud_login", "ts": time.time()}
        out.append({"id": c["id"], "kind": c["kind"], "name": c["name"], "cloud": True, "free": c.get("free"),
                    "root": c.get("root") or "", "login_ts": c.get("login_ts", 0), "check": chk})
    for d in cfg["disks"]:
        out.append({"id": d["id"], "kind": "disk", "name": d.get("name") or d["uuid"], "cloud": False, "uuid": d["uuid"],
                    "fstype": d.get("fstype")})
    return out


def storage_of(cfg: dict, sid) -> dict:
    s = next((x for x in storages(cfg) if x["id"] == sid), None) if isinstance(sid, str) else None
    if not s:
        raise StoreError("storage_missing")
    return s


def cmd_check(req: dict, runner: Runner) -> dict:
    """Проверка хранилища: облако — вход и список папок (это обращение к сети), диск — на месте ли он."""
    cfg = load()
    s = storage_of(cfg, req.get("id"))
    ensure_run()
    if s["cloud"]:
        try:
            with cloud.Remote(s["id"]) as remote:
                info = remote.refresh(runner)
            res = {"state": "ok", "free": info.get("free")}
        except StoreError as e:
            res = {"state": "login" if e.code in ("cloud_login", "cloud_hostkey") else "offline", "code": e.code}
        write_json(RUN / "state" / f"{s['id']}.json", {**res, "ts": time.time()}, 0o644)
        return {"ok": True, "id": s["id"], **res}
    try:
        with Lock("storage"):
            path = mount_disk(disk_of(cfg, s["id"]), runner)
        return {"ok": True, "id": s["id"], "state": "ok", "free": free_bytes(path)}
    except StoreError as e:
        return {"ok": True, "id": s["id"], "state": "offline", "code": e.code}


@_locked
def cmd_disk_add(req: dict, runner: Runner) -> dict:
    cfg = load()
    uuid = str(req.get("uuid") or "")
    node = next((n for n in disk_nodes(runner) if n["uuid"] == uuid), None)
    if not node:
        raise StoreError("disk_gone")
    if node["backup_dest"]:
        raise StoreError("disk_backup")              # хранилище держало бы диск только для чтения: копия не записалась бы
    if node["backup"]:
        raise StoreError("disk_busy")
    did = "disk-" + uuid
    if disk_of(cfg, did):
        raise StoreError("storage_exists")
    disk = {"id": did, "uuid": uuid, "name": check_name(req["name"]) if req.get("name") else node["name"], "fstype": node["fstype"]}
    path = mount_disk(disk, runner)
    cfg["disks"].append(disk)
    save(cfg)
    publish(cfg)
    return {"ok": True, "id": did, "name": disk["name"], "free": free_bytes(path)}


@_locked
def cmd_rename(req: dict, runner: Runner) -> dict:
    cfg = load()
    s = storage_of(cfg, req.get("id"))
    name = check_name(req.get("name"))
    if s["cloud"]:
        cloud.update_cloud(s["id"], name=name, label=name)
    else:
        disk_of(cfg, s["id"])["name"] = name
        save(cfg)
    publish(cfg)
    return {"ok": True, "name": name}


@_locked
def cmd_remove(req: dict, runner: Runner) -> dict:
    """Удалить хранилище: его медиатеки отключаются и убираются, вход в облако забывается. Файлы в самом хранилище
    не трогаются. Хранилище с резервными копиями сначала убирают из копий."""
    cfg = load()
    s = storage_of(cfg, req.get("id"))
    if s["id"] in backup_users():
        raise StoreError("storage_in_backup")
    gone = [x for x in cfg["libs"] if x["storage"] == s["id"]]
    for lib in gone:
        stop_lib(lib, runner)
    cfg["libs"] = [x for x in cfg["libs"] if x["storage"] != s["id"]]
    if s["cloud"]:
        cloud.drop_cloud(s["id"])
        (RUN / "state" / f"{s['id']}.json").unlink(missing_ok=True)
    else:
        cfg["disks"] = [d for d in cfg["disks"] if d["id"] != s["id"]]
        umount(disk_dir(s["uuid"]), runner)
    save(cfg)
    publish(cfg)
    return {"ok": True, "removed": [{"id": x["id"], "jf": x.get("jf"), "name": x["name"]} for x in gone]}


def cmd_browse(req: dict, runner: Runner) -> dict:
    """Папки внутри папки хранилища (без файлов): для выбора папки медиатеки."""
    cfg = load()
    s = storage_of(cfg, req.get("id"))
    rel = check_rel(req.get("path"))
    if s["cloud"]:
        base = "/".join(x for x in (s["root"], rel) if x)
        with cloud.Remote(s["id"]) as remote:
            r = remote.rclone(runner, "lsf", "--dirs-only", "--max-depth", "1", "cloud:" + base, timeout=45)
        if r.returncode == 3:
            raise StoreError("bad_path")
        names = [x.rstrip("/") for x in r.stdout.splitlines() if x.strip()]
    else:
        with Lock("storage"):
            root = mount_disk(disk_of(cfg, s["id"]), runner)
        path = safe_join(root, rel)
        try:
            names = [e.name for e in os.scandir(path) if e.is_dir(follow_symlinks=False)]
        except OSError:
            raise StoreError("bad_path")
    names = sorted((n for n in names if n and not n.startswith(".") and n.lower() not in JUNK), key=str.casefold)
    return {"ok": True, "path": rel, "dirs": names[:2000]}


def safe_join(root: Path, rel: str) -> Path:
    """Путь внутри корня, без перехода по ссылкам наружу."""
    p = (root / rel) if rel else root
    real, base = os.path.realpath(p), os.path.realpath(root)
    if real != base and not real.startswith(base + os.sep):
        raise StoreError("bad_path")
    if not os.path.isdir(real):
        raise StoreError("bad_path")
    return Path(real)


@_locked
def cmd_cache(req: dict, runner: Runner) -> dict:
    cfg = load()
    place, gb = req.get("place"), req.get("gb")
    if place not in ("system", "media") or gb not in CACHE_GB:
        raise StoreError("bad_request")
    old, was = cfg["cache"], cache_root(cfg)
    cfg["cache"] = {"place": place, "gb": gb, "set": True}
    save(cfg)
    if (old["place"], old["gb"]) != (place, gb):             # облака переподключаются с новым кэшем
        for lib in cfg["libs"]:
            if cloud.is_cloud(lib["storage"]):
                stop_lib(lib, runner, None if old["place"] == place else was)      # с прежнего места кэш удаляется
        _ensure(cfg, runner)
    return {"ok": True, "cache": cfg["cache"]}


def cache_root(cfg: dict) -> Path:
    return (media_dir() / CACHE_DIR) if cfg["cache"]["place"] == "media" else (STATE / "cache")


def cache_info(cfg: dict) -> dict:
    tipi = _existing(TIPI)
    media = _existing(media_dir())
    try:
        same = os.stat(media).st_dev == os.stat(_existing(STATE)).st_dev
    except OSError:
        same = True
    places = [{"id": "system", "free": free_bytes(_existing(STATE))}]
    if not same or cfg["cache"]["place"] == "media":
        places.append({"id": "media", "free": free_bytes(media)})
    used = sum(f.stat().st_size for f in cache_root(cfg).rglob("*") if f.is_file()) if cache_root(cfg).is_dir() else 0
    free = free_bytes(_existing(cache_root(cfg)))
    need = cfg["cache"]["gb"] * 10 ** 9
    return {**cfg["cache"], "places": places, "used": used, "low": free is not None and free + used < need, "tipi": str(tipi)}


# ---------------------------------------------------------------- медиатеки

def lib_dir(lib: dict) -> Path:
    return RUN / "lib" / lib["id"]


def unit_of(lib: dict) -> str:
    return f"slimhub-storage-{lib['id']}.service"


def lib_state(lib: dict) -> dict:
    st = read_json(RUN / "state" / f"{lib['id']}.json") or {}
    if os.path.ismount(lib_dir(lib)):
        return {"state": "ok"}
    return {"state": st.get("state") or "off", **({"code": st["code"]} if st.get("code") else {}), "ts": st.get("ts", 0)}


def set_state(lib_id: str, state: str, code: str | None = None) -> None:
    ensure_run()
    write_json(RUN / "state" / f"{lib_id}.json", {"state": state, "ts": time.time(), **({"code": code} if code else {})}, 0o644)


def cmd_lib_add(req: dict, runner: Runner) -> dict:
    """Новая медиатека: запись в настройках, подключение и подготовка Jellyfin — фоновой задачей (ход в job.json)."""
    lib = _new_lib(req)
    try:
        start_job("_libadd", {"lib": lib["id"]}, "libadd", ["mount", "jellyfin"])
    except StoreError:                               # занято: запись без подключения мешала бы повторить
        with Lock("storage"):
            cfg = load()
            cfg["libs"] = [x for x in cfg["libs"] if x["id"] != lib["id"]]
            save(cfg)
        raise
    return {"ok": True, "id": lib["id"], "path": f"{CONTAINER_ROOT}/{lib['id']}"}


def cmd_lib_retry(req: dict, runner: Runner) -> dict:
    """Ещё раз подключить добавленную медиатеку и показать её Jellyfin."""
    lib = lib_of(load(), req.get("id"))
    start_job("_libadd", {"lib": lib["id"]}, "libadd", ["mount", "jellyfin"])
    return {"ok": True, "id": lib["id"]}


@_locked
def _new_lib(req: dict) -> dict:
    cfg = load()
    s = storage_of(cfg, req.get("storage"))
    folder = check_rel(req.get("folder"))
    kind = req.get("kind")
    if kind not in KINDS:
        raise StoreError("bad_request")
    name = check_name(req.get("name"))
    if any(x["name"].casefold() == name.casefold() for x in cfg["libs"]):
        raise StoreError("lib_exists")
    if any(x["storage"] == s["id"] and x["folder"] == folder for x in cfg["libs"]):
        raise StoreError("lib_same_folder")
    lib = {"id": "lib-" + secrets.token_hex(4), "storage": s["id"], "folder": folder, "kind": kind, "name": name,
           "previews": bool(req.get("previews")), "jf": None, "ts": time.time()}
    cfg["libs"].append(lib)
    if s["cloud"] and not cfg["cache"]["set"]:
        cfg["cache"]["set"] = True
    save(cfg)
    return lib


@_locked
def cmd_lib_set(req: dict, runner: Runner) -> dict:
    cfg = load()
    lib = lib_of(cfg, req.get("id"))
    if "name" in req:
        lib["name"] = check_name(req["name"])
    if "previews" in req:
        lib["previews"] = bool(req["previews"])
    if "jf" in req:
        jf = req["jf"]
        if jf is not None and not re.fullmatch(r"[0-9a-fA-F-]{16,64}", str(jf)):
            raise StoreError("bad_request")
        lib["jf"] = jf
    save(cfg)
    publish(cfg)
    return {"ok": True, "lib": lib}


@_locked
def cmd_lib_remove(req: dict, runner: Runner) -> dict:
    cfg = load()
    lib = lib_of(cfg, req.get("id"))
    stop_lib(lib, runner)
    cfg["libs"] = [x for x in cfg["libs"] if x["id"] != lib["id"]]
    save(cfg)
    publish(cfg)
    return {"ok": True, "jf": lib.get("jf"), "name": lib["name"]}


def stop_lib(lib: dict, runner: Runner, cache: Path | None | bool = True) -> None:
    """Отключить медиатеку. cache: True — удалить и её кэш, None — оставить, путь — удалить кэш в этой папке."""
    if cloud.is_cloud(lib["storage"]):
        runner.run(["systemctl", "stop", unit_of(lib)], check=False, timeout=60)
        runner.run(["systemctl", "reset-failed", unit_of(lib)], check=False, timeout=20)
        if cache is not None:
            shutil.rmtree((cache_root(load()) if cache is True else cache) / lib["id"], ignore_errors=True)
    umount(lib_dir(lib), runner)
    (RUN / "state" / f"{lib['id']}.json").unlink(missing_ok=True)


def mount_lib(lib: dict, cfg: dict, runner: Runner, nodes: list[dict] | None = None) -> dict:
    """Подключить медиатеку, если она отключена. Облако — служба systemd с rclone mount (подключится через секунды),
    диск — папка диска только для чтения."""
    target = lib_dir(lib)
    if cloud.is_cloud(lib["storage"]):
        st = lib_state(lib)
        info = cloud.cloud_info(lib["storage"])
        if not info:
            set_state(lib["id"], "login", "cloud_login")
            return lib_state(lib)
        if st["state"] == "login" and info.get("login_ts", 0) <= st.get("ts", 0):
            return st                                   # вход отклонён: ждём нового входа в «Хранилищах»
        active = runner.run(["systemctl", "is-active", "--quiet", unit_of(lib)], check=False, timeout=20).returncode == 0
        if not active:
            runner.run(["systemctl", "reset-failed", unit_of(lib)], check=False, timeout=20)
            r = runner.run(["systemd-run", "--quiet", "--no-block", f"--unit={unit_of(lib)}",
                            "--property=Restart=on-failure", "--property=RestartSec=30", "--property=TimeoutStopSec=30",
                            f"--description=Slimhub: хранилище {lib['id']}", HELPER, "_mount", lib["id"]],
                           check=False, timeout=30)
            if r.returncode != 0:
                set_state(lib["id"], "error", "mount_failed")
            elif st["state"] != "ok":
                set_state(lib["id"], "connecting")
        return lib_state(lib)
    disk = disk_of(cfg, lib["storage"])
    if not disk:
        return {"state": "error", "code": "storage_missing"}
    if os.path.ismount(target):
        node = next((n for n in (nodes if nodes is not None else disk_nodes(runner)) if n["uuid"] == disk["uuid"]), None)
        if node and node["mount"] == str(disk_dir(disk["uuid"])) and str(target) in node["libs"]:
            return {"state": "ok"}
        umount(target, runner)                          # диск вынули (или вставили заново): прежняя папка мертва
    try:
        root = mount_disk(disk, runner, nodes)
        src = safe_join(root, lib["folder"])
    except StoreError as e:
        set_state(lib["id"], "offline", e.code)
        return lib_state(lib)
    ensure_run()
    target.mkdir(exist_ok=True)
    r = runner.run(["mount", "--bind", str(src), str(target)], check=False, timeout=60)
    if r.returncode != 0:
        _rmdir(target)
        set_state(lib["id"], "error", "mount_failed")
    else:
        set_state(lib["id"], "ok")
    return lib_state(lib)


def probe_cloud(cid: str, runner: Runner) -> str | None:
    """Отвечает ли облако: None — да (или ошибка не о связи и не о входе), иначе код cloud_offline | cloud_login | cloud_hostkey.
    rclone mount при обрыве связи не завершается: папка остаётся, а чтение даёт ошибки, поэтому спрашиваем само облако."""
    for again in (True, False):
        try:
            with cloud.Remote(cid) as remote:
                remote.check(runner)
            return None
        except StoreError as e:
            if e.code in ("cloud_login", "cloud_hostkey"):
                return e.code
            if e.code not in ("cloud_offline", "command_timeout"):
                return None
        if again:
            time.sleep(PROBE_PAUSE)
    return "cloud_offline"


def probe_clouds(cfg: dict, runner: Runner) -> dict[str, str]:
    """Облака медиатек, которые сейчас недоступны: {облако: код}. Отвечавшие только что и ждущие нового входа не трогаем."""
    ensure_run()
    todo = []
    for cid in dict.fromkeys(x["storage"] for x in cfg["libs"] if cloud.is_cloud(x["storage"])):
        info, last = cloud.cloud_info(cid), read_json(RUN / "state" / f"{cid}.json") or {}
        fresh = last.get("state") == "ok" and 0 <= time.time() - last.get("ts", 0) < PROBE_OK
        waiting = all(st["state"] == "login" and (info or {}).get("login_ts", 0) <= st.get("ts", 0)
                      for st in (lib_state(x) for x in cfg["libs"] if x["storage"] == cid))
        if info and not fresh and not waiting:
            todo.append(cid)
    out = {}
    if todo:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for cid, code in zip(todo, pool.map(lambda c: probe_cloud(c, runner), todo)):
                state = "ok" if code is None else "offline" if code == "cloud_offline" else "login"
                write_json(RUN / "state" / f"{cid}.json", {"state": state, "ts": time.time(), **({"code": code} if code else {})}, 0o644)
                if code:
                    out[cid] = code
    return out


def suspend_lib(lib: dict, code: str, runner: Runner) -> None:
    """Облако недоступно: папка медиатеки убирается, чтобы Jellyfin видел обрыв, а не пустую папку. Кэш остаётся."""
    if os.path.ismount(lib_dir(lib)) or runner.run(["systemctl", "is-active", "--quiet", unit_of(lib)], check=False, timeout=20).returncode == 0:
        runner.run(["systemctl", "stop", unit_of(lib)], check=False, timeout=60)
    umount(lib_dir(lib), runner)
    set_state(lib["id"], "offline" if code == "cloud_offline" else "login", code)


def ensure(runner: Runner) -> dict:
    """Подключить отключившееся и убрать недоступное. Облака опрашиваются до замка: это долго, а окно ждать не должно."""
    down = probe_clouds(load(), runner)
    with Lock("storage"):
        return _ensure(load(), runner, down)          # за время опроса медиатеку могли убрать: настройки читаются заново


def _ensure(cfg: dict, runner: Runner, down: dict[str, str] | None = None) -> dict:
    nodes = disk_nodes(runner) if any(not cloud.is_cloud(x["storage"]) for x in cfg["libs"]) else []
    for lib in cfg["libs"]:
        try:
            if lib["storage"] in (down or {}):
                suspend_lib(lib, down[lib["storage"]], runner)
            else:
                mount_lib(lib, cfg, runner, nodes)
        except StoreError as e:
            set_state(lib["id"], "error", e.code)
    return publish(cfg)


def publish(cfg: dict | None = None) -> dict:
    """Сводка без секретов: её читают лаунчер и Фильмотека без sudo (точки состояния, «Требует внимания»)."""
    cfg = cfg or load()
    names = {s["id"]: s for s in storages(cfg)}
    libs = []
    for lib in cfg["libs"]:
        s = names.get(lib["storage"]) or {}
        libs.append({"id": lib["id"], "name": lib["name"], "kind": lib["kind"], "jf": lib.get("jf"), "storage": lib["storage"],
                     "previews": bool(lib.get("previews")), "ts": lib.get("ts") or 0,
                     "storageName": s.get("name") or "", "storageKind": s.get("kind") or "", "folder": lib["folder"],
                     "path": f"{CONTAINER_ROOT}/{lib['id']}", **lib_state(lib)})
    pub = {"libs": libs, "storages": len(names), "conflicts": pending().count(), "ts": time.time()}
    ensure_run()
    write_json(RUN / "public.json", pub, 0o644)
    keep_list(cfg)
    return pub


def keep_list(cfg: dict) -> None:
    """Список хранилищ и медиатек для резервной копии (backupctl.py): без паролей, ключей и токенов."""
    data = {"disks": [{k: d.get(k) for k in ("id", "uuid", "name", "fstype")} for d in cfg["disks"]],
            "libs": [{k: x.get(k) for k in ("id", "storage", "folder", "kind", "name", "previews")} for x in cfg["libs"]],
            "clouds": [{k: c.get(k) for k in ("id", "kind", "name", "path", "root")} for c in cloud.list_clouds(True)],
            "cache": cfg["cache"]}
    if (data["disks"] or data["libs"] or data["clouds"] or list_file().exists()) and read_json(list_file()) != data:
        write_json(list_file(), data)


def list_file() -> Path:
    return cloud.ETC / cloud.LIST_NAME


@_locked
def cmd_import(req: dict, runner: Runner) -> dict:
    """Хранилища из резервной копии (вызывает только slimhub-backup): недостающее добавляется, имеющееся не меняется.
    Входов в облака в копии нет: такие хранилища попросят войти снова. Медиатеки свяжутся с Jellyfin сами (jf пуст).
    dest — облако, из которого восстановили: в него уже вошли, и прежняя запись того же облака заменяется им."""
    cfg, data = load(), req.get("list")
    if not isinstance(data, dict):
        raise StoreError("bad_request")
    rows = lambda k: [x for x in data.get(k) or [] if isinstance(x, dict)]      # noqa: E731
    here, n, renamed = {c["id"]: c for c in cloud.list_clouds(True)}, 0, {}
    src = here.get(req.get("dest"))
    if src and src["id"] not in {c.get("id") for c in rows("clouds")}:
        twins = [c for c in rows("clouds") if c.get("kind") == src["kind"] and c.get("id") not in here]
        pick = next((c for c in twins if c.get("name") == src["name"]), twins[0] if len(twins) == 1 else None)
        if pick:
            renamed[pick["id"]] = src["id"]
    for c in rows("clouds"):
        if cloud.is_cloud(c.get("id")) and c["id"] not in here and c["id"] not in renamed and c.get("kind") in cloud.KINDS:
            name = check_name(c.get("name") or c["kind"])
            write_json(cloud.cloud_file(c["id"], "json"), {"kind": c["kind"], "name": name, "label": name, "path": check_rel(c.get("path")),
                                                           "root": check_rel(c.get("root")), "login_ts": 0, "ts": time.time()})
            os.chmod(cloud.cloud_file(c["id"], "json").parent, 0o700)
            n += 1
    for d in rows("disks"):
        uuid = str(d.get("uuid") or "")
        if re.fullmatch(r"[A-Za-z0-9-]{1,64}", uuid) and not disk_of(cfg, "disk-" + uuid):
            cfg["disks"].append({"id": "disk-" + uuid, "uuid": uuid, "name": check_name(d.get("name") or uuid), "fstype": str(d.get("fstype") or "")[:16]})
            n += 1
    known = {s["id"] for s in storages(cfg)}
    for x in rows("libs"):
        sid = renamed.get(x.get("storage"), x.get("storage"))
        if LIB_RE.match(str(x.get("id") or "")) and x["id"] not in {y["id"] for y in cfg["libs"]} and sid in known and x.get("kind") in KINDS:
            cfg["libs"].append({"id": x["id"], "storage": sid, "folder": check_rel(x.get("folder")), "kind": x["kind"], "name": check_name(x.get("name")),
                                "previews": bool(x.get("previews")), "jf": None, "ts": time.time()})
            n += 1
    old = data.get("cache")
    if isinstance(old, dict) and not cfg["cache"]["set"] and old.get("place") in ("system", "media") and old.get("gb") in CACHE_GB:
        cfg["cache"] = {"place": old["place"], "gb": old["gb"], "set": bool(old.get("set"))}
    save(cfg)
    _ensure(cfg, runner)
    return {"ok": True, "added": n}


def cmd_ensure(req: dict, runner: Runner) -> dict:
    return {"ok": True, **ensure(runner)}


def cmd_boot(req: dict, runner: Runner) -> dict:
    ensure_run()
    return {"ok": True, **ensure(runner)}


def cmd_tick(req: dict, runner: Runner) -> dict:
    return {"ok": True, **ensure(runner)}


# ---------------------------------------------------------------- rclone mount (служба systemd)

def mount_command(lib: dict, cfg: dict, info: dict) -> list[str]:
    uid, gid = owner()
    clouds = max(1, sum(1 for x in cfg["libs"] if cloud.is_cloud(x["storage"])))
    size = max(1, cfg["cache"]["gb"] // clouds)
    src = "cloud:" + "/".join(x for x in (info.get("root") or "", lib["folder"]) if x)
    return ["rclone", "mount", src, str(lib_dir(lib)), "--read-only", "--allow-other", "--uid", str(uid), "--gid", str(gid),
            "--umask", "022", "--dir-cache-time", "30m", "--attr-timeout", "10s",
            "--vfs-cache-mode", "full", "--vfs-cache-max-size", f"{size}G", "--vfs-cache-max-age", "720h",
            "--cache-dir", str(cache_root(cfg) / lib["id"]), "--vfs-read-chunk-size", "32M", "--buffer-size", "16M",
            "--contimeout", "15s", "--timeout", "60s", "--low-level-retries", "3", "--log-level", "NOTICE"]


def run_mount(lid: str, runner: Runner | None = None) -> int:
    """Тело службы slimhub-storage-<id>: rclone mount на переднем плане. Выход 0 — не перезапускать (нет входа)."""
    cfg = load()
    lib = lib_of(cfg, lid)
    target = lib_dir(lib)
    ensure_run()
    if os.path.ismount(target) or dead(target):         # остался от упавшего rclone
        subprocess.run(["fusermount3", "-uz", str(target)], capture_output=True, timeout=30)
        subprocess.run(["umount", "-l", str(target)], capture_output=True, timeout=30)
    try:
        remote = cloud.Remote(lib["storage"])
    except StoreError:
        set_state(lid, "login", "cloud_login")
        return 0
    cache = cache_root(cfg) / lib["id"]
    cache.mkdir(parents=True, exist_ok=True)
    os.chmod(cache.parent, 0o700)
    target.mkdir(exist_ok=True)
    err: list[str] = []
    with remote:
        p = subprocess.Popen(mount_command(lib, cfg, remote.info), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, text=True, env={**os.environ, "LC_ALL": "C", **remote.env})
        stop = threading.Event()

        def pump():
            for s in p.stderr:
                err.append(s)
                del err[:-40]
                sys.stderr.write(s)
        threading.Thread(target=pump, daemon=True).start()

        def watch():
            while not stop.wait(1):
                if os.path.ismount(target):
                    set_state(lid, "ok")
                    publish()
                    return
        threading.Thread(target=watch, daemon=True).start()
        signal.signal(signal.SIGTERM, lambda *a: p.terminate())
        rc = p.wait()
        stop.set()
    subprocess.run(["fusermount3", "-uz", str(target)], capture_output=True, timeout=30)
    _rmdir(target)
    code = cloud.classify("".join(err)) or ("mount_failed" if rc else None)
    if code in ("cloud_login", "cloud_hostkey"):
        set_state(lid, "login", code)
        publish()
        return 0
    set_state(lid, "offline" if code == "cloud_offline" else ("error" if code else "off"), code)
    publish()
    return 1 if rc else 0


# ---------------------------------------------------------------- Jellyfin в Runtipi

def jellyfin(runner: Runner) -> dict | None:
    """Контейнер Jellyfin из Runtipi: {id, name, store, mounts: [{Source, Destination, Propagation}]}."""
    r = runner.run(["docker", "ps", "-a", "--filter", "label=runtipi.appurn", "--format",
                    '{{.ID}}|{{.Names}}|{{.Label "runtipi.appurn"}}|{{.State}}'], check=False, timeout=20)
    for row in r.stdout.splitlines():
        f = row.split("|")
        if len(f) >= 4 and f[2].startswith("jellyfin:") and re.fullmatch(r"[A-Za-z0-9._-]+", f[2].split(":", 1)[1]):
            mounts = []
            m = runner.run(["docker", "inspect", "--format", "{{json .Mounts}}", f[0]], check=False, timeout=20)
            try:
                mounts = json.loads(m.stdout or "[]") or []
            except ValueError:
                pass
            return {"id": f[0], "name": f[1], "store": f[2].split(":", 1)[1], "running": f[3] == "running", "mounts": mounts}
    return None


def has_volume(jf: dict) -> bool:
    return any(m.get("Destination") == CONTAINER_ROOT and m.get("Source") == str(RUN / "lib") for m in jf.get("mounts") or [])


def override_path(store: str) -> Path:
    return TIPI / "user-config" / store / "jellyfin" / "docker-compose.yml"


def override_text() -> str:
    tpl = next((p for p in TEMPLATES if p.is_file()), None)
    if tpl is None:
        raise StoreError("internal", output="user-config-jellyfin.yml")
    text = tpl.read_text(encoding="utf-8")
    if not Path("/dev/dri/renderD128").exists():
        text = "\n".join(x for x in text.split("\n") if not x.rstrip().endswith("#dri"))
    return text


def write_override(store: str) -> str:
    """user-config Jellyfin с томом хранилищ. Свой файл пользователя (без метки slimhub-managed) не трогаем:
    'custom' — пользователь добавляет том сам."""
    p = override_path(store)
    cur = p.read_text(encoding="utf-8") if p.is_file() else None
    if cur is not None and "slimhub-managed" not in cur:
        return "ok" if CONTAINER_ROOT in cur else "custom"
    want = override_text()
    if cur != want:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(want, encoding="utf-8")
        os.chmod(p, 0o644)
    return "ok"


def jellyfin_info(runner: Runner) -> dict:
    jf = jellyfin(runner)
    if not jf:
        return {"installed": False}
    p = override_path(jf["store"])
    cur = p.read_text(encoding="utf-8") if p.is_file() else ""
    return {"installed": True, "running": jf["running"], "volume": has_volume(jf), "store": jf["store"],
            "custom": bool(cur) and "slimhub-managed" not in cur and CONTAINER_ROOT not in cur}


def restart_jellyfin(store: str, runner: Runner, alive=lambda: None) -> bool:
    """Перезапуск через Runtipi: только так он заново собирает docker-compose с user-config.
    runtipi-cli ходит в API Runtipi по INTERNAL_IP из .env рядом с собой, а этот адрес бывает недоступен (кабель
    отключён, сервер в сети по Wi-Fi): «no route to host». Поэтому сначала — временная копия CLI с .env, где
    INTERNAL_IP=127.0.0.1 (API на этом же сервере), затем сам CLI.
    Ответу CLI 4.x верить нельзя: при ошибке выходит с 0 («✗ Failed…»), а через 127.0.0.1 команду отдаёт, но затем
    падает, ожидая событие из очереди (RabbitMQ :5672 наружу не открыт). Итог проверяем по контейнеру.
    alive — между проверками: ход задачи и отмена добавления (исключение прерывает ожидание)."""
    cli = TIPI / "runtipi-cli"
    if not cli.exists():
        return False
    tmp = Path(tempfile.mkdtemp(prefix="slimhub-tipi-"))            # 0700, только root: в .env секрет JWT
    try:
        clis = [cli]
        env = TIPI / ".env"
        if env.is_file():
            text = re.sub(r"(?m)^INTERNAL_IP=.*$", "INTERNAL_IP=127.0.0.1", env.read_text(encoding="utf-8"))
            (tmp / ".env").write_text(text, encoding="utf-8")
            os.chmod(tmp / ".env", 0o600)
            shutil.copy2(cli, tmp / "runtipi-cli")
            clis.insert(0, tmp / "runtipi-cli")
        for what, running in (("stop", False), ("start", True)):
            for x in clis:
                r = runner.run([str(x), "app", what, f"jellyfin:{store}"], check=False, timeout=600)
                if _tipi_ok(r) or _jf_became(runner, running, alive):
                    break
            else:
                return False
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _tipi_ok(r: subprocess.CompletedProcess) -> bool:
    out = f"{r.stdout or ''}{r.stderr or ''}"
    return r.returncode == 0 and not re.search(r"✗|Failed|Error:", out)


def _jf_became(runner: Runner, running: bool, alive=lambda: None, tries: int = 30) -> bool:
    """Runtipi выполняет команду в фоне (остановка — секунды, запуск — до минуты): ждём, пока контейнер придёт к цели."""
    for _ in range(tries):
        jf = jellyfin(runner)
        if bool(jf and jf["running"]) == running:
            return True
        time.sleep(3)
        alive()
    return False


# ---------------------------------------------------------------- фоновые задачи

class Job:
    """Ход фоновой задачи для окна: RUN/<name>.json (без секретов, открыт на чтение)."""

    def __init__(self, name: str, kind: str = "", steps: list[str] | None = None, **extra):
        self.path = ensure_run() / f"{name}.json"
        self.data = {"kind": kind, "state": "running", "started": time.time(), "id": secrets.token_hex(4),
                     "steps": [{"id": s, "status": "wait"} for s in steps or []], **extra}
        self.save()

    def save(self):
        write_json(self.path, self.data, 0o644)

    def step(self, sid: str, status: str, **extra):
        for s in self.data["steps"]:
            if s["id"] == sid:
                s.update(status=status, **extra)
        self.save()

    def end(self, state: str, error: dict | None = None, **extra):
        self.data.update(state=state, finished=time.time(), **extra)
        if error:
            self.data["error"] = error
        self.save()


def start_job(command: str, params: dict, kind: str, steps: list[str]) -> None:
    with Lock("job"):
        j = read_json(RUN / "job.json") or {}
        if j.get("state") == "running" and time.time() - j.get("beat", j.get("started", 0)) < 120:
            raise StoreError("busy")
        Job("job", kind, steps, lib=params.get("lib"))
    spawn(command, params)


def spawn(command: str, params: dict, unit: str | None = None) -> None:
    """Долгая операция отдельно от вызывающего: своя служба systemd (переживает закрытие окна)."""
    f = ensure_run() / f"params.{secrets.token_hex(6)}.json"
    write_json(f, {"command": command, "params": params})
    me = [sys.executable, "-I", str(Path(__file__).resolve()), "_worker", "--params", str(f)]
    if shutil.which("systemd-run") and Path("/run/systemd/system").is_dir():
        r = subprocess.run(["systemd-run", "--collect", "--quiet", "--no-block",
                            f"--unit={unit or 'slimhub-storage-' + command.strip('_') + '-' + secrets.token_hex(3)}", *me],
                           capture_output=True)
        if r.returncode == 0:
            return
    subprocess.Popen(me, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def still_wanted(lid: str) -> dict:
    """Медиатека, которую добавляем. Пользователь нажал «Отменить» (она удалена из настроек) — _Cancelled."""
    lib = next((x for x in load()["libs"] if x["id"] == lid), None)
    if not lib:
        raise _Cancelled()
    return lib


def run_libadd(params: dict, runner: Runner, wait_manual: float = 30 * 60) -> None:
    """Подключить медиатеку и убедиться, что Jellyfin её видит (при первой медиатеке — перезапуск Jellyfin)."""
    job = Job.__new__(Job)
    job.path, job.data = RUN / "job.json", read_json(RUN / "job.json") or {"steps": [], "state": "running"}
    beat = lambda: (job.data.__setitem__("beat", time.time()), job.save())  # noqa: E731
    try:
        job.step("mount", "run")
        with Lock("storage"):
            cfg = load()
            lib = still_wanted(params["lib"])
            mount_lib(lib, cfg, runner)
        deadline = time.time() + MOUNT_WAIT
        while time.time() < deadline and lib_state(lib)["state"] not in ("ok", "login", "offline", "error"):
            time.sleep(1)
            still_wanted(lib["id"])
            beat()
        st = lib_state(lib)
        if st["state"] != "ok":
            job.step("mount", "error", code=st.get("code") or "mount_failed")
            raise StoreError(st.get("code") or "mount_failed")
        job.step("mount", "ok")
        publish(cfg)
        job.step("jellyfin", "run")
        jf = jellyfin(runner)
        if not jf:
            raise StoreError("no_jellyfin")
        if not has_volume(jf):
            if write_override(jf["store"]) == "custom":
                raise StoreError("jellyfin_custom")
            job.step("jellyfin", "run", restart=True)
            if not restart_jellyfin(jf["store"], runner, lambda: (still_wanted(lib["id"]), beat())):
                job.step("jellyfin", "run", restart=True, manual=True)     # перезапустить в Runtipi вручную
            still_wanted(lib["id"])
            deadline = time.time() + wait_manual
            while time.time() < deadline:
                jf = jellyfin(runner)
                if jf and jf["running"] and has_volume(jf):
                    break
                time.sleep(3)
                still_wanted(lib["id"])
                beat()
            else:
                raise StoreError("jellyfin_restart")
        job.step("jellyfin", "ok")
        job.end("done", lib=lib["id"], path=f"{CONTAINER_ROOT}/{lib['id']}")
    except _Cancelled:
        job.end("cancelled")
    except StoreError as e:
        for s in job.data["steps"]:
            if s["status"] == "run":
                s.update(status="error", code=e.code)
        job.end("error", e.as_dict())
    except Exception as e:  # noqa: BLE001 — задача в фоне: окно должно увидеть ошибку, а не вечный ход
        job.end("error", {"ok": False, "error": "internal", "output": str(e)[:200]})


# ---------------------------------------------------------------- копирование в основную медиатеку

def host_path(container_path: str, runner: Runner) -> Path:
    """Папка основной медиатеки Jellyfin на сервере: по томам контейнера; только внутри медиатеки Runtipi."""
    cp = check_rel(container_path, allow_empty=False)
    jf = jellyfin(runner)
    best = None
    for m in (jf or {}).get("mounts") or []:
        dst, src = str(m.get("Destination") or "").strip("/"), str(m.get("Source") or "")
        if dst and (cp == dst or cp.startswith(dst + "/")) and (best is None or len(dst) > len(best[0])):
            best = (dst, src)
    if best is None:                                         # Runtipi: /media/data ↔ /opt/runtipi/media/data
        if not cp.startswith("media/data"):
            raise StoreError("copy_target")
        host = media_dir() / cp[len("media/"):]
    else:
        host = Path(best[1]) / cp[len(best[0]):].lstrip("/")
    real, base = os.path.realpath(host), os.path.realpath(media_dir() / "data")
    if not (real == base or real.startswith(base + os.sep)) or not os.path.isdir(real):
        raise StoreError("copy_target")
    return Path(real)


def _begin_copy(kind: str, **extra) -> None:
    """Место для хода копирования (copy.json): одновременно идёт одно."""
    with Lock("copy"):
        j = read_json(RUN / "copy.json") or {}
        if j.get("state") == "running" and time.time() - j.get("beat", j.get("started", 0)) < 120:
            raise StoreError("busy")
        (RUN / "copy.cancel").unlink(missing_ok=True)
        Job("copy", kind, [], done=0, total=None, **extra)


def cmd_copy(req: dict, runner: Runner) -> dict:
    """{lib, rel, kind: movie|series, dest (папка основной медиатеки в контейнере), title, item, target}."""
    cfg = load()
    lib = lib_of(cfg, req.get("lib"))
    rel = check_rel(req.get("rel"), allow_empty=False)
    kind = req.get("kind")
    if kind not in ("movie", "series"):
        raise StoreError("bad_request")
    dest = host_path(str(req.get("dest") or ""), runner)
    extra = {k: str(req.get(k) or "")[:200] for k in ("title", "item", "target")}
    _begin_copy("copy", lib=lib["id"], rel=rel, dest=str(dest), **extra)
    spawn("_copy", {"lib": lib["id"], "rel": rel, "kind": kind, "dest": str(dest), **extra})
    return {"ok": True, "started": True}


def cmd_copy_cancel(req: dict, runner: Runner) -> dict:
    j = read_json(RUN / "copy.json") or {}
    if j.get("state") != "running":
        return {"ok": True, "running": False}
    ensure_run()
    (RUN / "copy.cancel").write_text("1")
    return {"ok": True, "running": True}


def cmd_conflicts(req: dict, runner: Runner) -> dict:
    """Нерешённые совпадения для окна: откуда, куда и обе стороны каждого файла."""
    cfg = load()
    names = {s["id"]: s["name"] for s in storages(cfg)}
    libs = {x["id"]: names.get(x["storage"], "") for x in cfg["libs"]}
    return {"ok": True, "batches": [{"id": b["id"], "ts": b["ts"], "title": b.get("title") or b["name"], "from": libs.get(b["lib"], ""),
                                     "to": b["name"], "items": b["items"]} for b in pending().batches()]}


def cmd_resolve(req: dict, runner: Runner) -> dict:
    """Решение пользователя: {picks: [{id, all, choices}]}. «Не заменять» действует сразу, остальное копируется в фоне."""
    store = pending()
    try:
        todo = conflicts.picked(store, req.get("picks"))
    except ValueError:
        raise StoreError("bad_request")
    if any(c != "keep" for _, rows in todo for _, c in rows):
        _begin_copy("resolve", title=", ".join(dict.fromkeys(b.get("title") or b["name"] for b, _ in todo))[:200],
                    target=next((b["target"] for b, _ in todo if b.get("target")), ""))
    later = []
    for batch, rows in todo:
        store.settle(batch["id"], [x["n"] for x, c in rows if c == "keep"])
        rest = {str(x["n"]): c for x, c in rows if c != "keep"}
        if rest:
            later.append({"id": batch["id"], "choices": rest})
    publish()
    if later:
        spawn("_resolve", {"picks": later})
    return {"ok": True, "started": bool(later)}


def lib_base(lib: dict, cfg: dict, runner: Runner) -> str:
    """Папка медиатеки в хранилище для rclone: «cloud:…» или путь на диске."""
    if cloud.is_cloud(lib["storage"]):
        info = cloud.cloud_info(lib["storage"])
        if not info:
            raise StoreError("cloud_login")
        return "cloud:" + "/".join(x for x in (info.get("root") or "", lib["folder"]) if x)
    disk = disk_of(cfg, lib["storage"])
    if not disk:
        raise StoreError("storage_missing")
    with Lock("storage"):
        root = mount_disk(disk, runner)
    return str(safe_join(root, lib["folder"]))


VIDEO = {"mkv", "mp4", "m4v", "avi", "mov", "wmv", "ts", "m2ts", "mts", "mpg", "mpeg", "webm", "flv", "divx", "ogv", "vob", "iso",
         "3gp", "asf", "strm"}
# Папки внутри папки фильма, которые не бывают отдельным фильмом (названия — как у Jellyfin)
EXTRAS = {"behind the scenes", "deleted scenes", "interviews", "scenes", "samples", "sample", "shorts", "featurettes", "clips", "other",
          "extras", "trailers", "theme-music", "backdrops", "bdmv", "video_ts", "audio_ts", "certificate", "subs", "subtitles"}
EXTRA_END = re.compile(r"[-. _](?:trailer|sample|behindthescenes|deleted|deletedscene|featurette|interview|scene|short|clip|other|extra)\d*$", re.I)
PART_END = re.compile(r"[-. _]+(?:cd|dvd|disc|disk|part|pt)[-. _]*(?:\d+|[a-d])$", re.I)
IMAGE = r"-(?:poster|fanart|backdrop|banner|logo|thumb|landscape|clearart|disc)\d*\."


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0]


def _is_video(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1].lower() in VIDEO


def own_folder(rels: list[str], main: str, folder: str) -> bool:
    """В папке folder только этот фильм (его версии, части и дополнения) или она общая: «Боевики» с десятком фильмов."""
    own, top = _stem(main).casefold(), folder.casefold()
    version = re.compile(re.escape(top) + r"\s*(?:$|[-\[(.])")       # «Фильм (1999) - 4K»: правило версий Jellyfin
    for rel in rels:
        parts = rel.split("/")
        if rel == main or not _is_video(parts[-1]):
            continue
        if len(parts) > 1:
            if parts[0].casefold() in EXTRAS or PART_END.search(" " + parts[0]):
                continue
            return False
        s = _stem(rel).casefold()
        if EXTRA_END.search(s) or (version.match(s) and version.match(own)) \
                or (PART_END.search(s) and PART_END.sub("", s) == PART_END.sub("", own)):
            continue
        return False
    return True


def companions(rels: list[str], main: str) -> list[str]:
    """Файлы одного фильма из общей папки: он сам, его части, субтитры, описание, картинки и трейлер. Файл принадлежит
    фильму с самым длинным подходящим именем: «Матрица.Перезагрузка.srt» — не к «Матрица.mkv»."""
    films = [_stem(r) for r in rels if "/" not in r and _is_video(r) and not EXTRA_END.search(_stem(r))]
    own = {s for s in films if s == _stem(main) or (PART_END.search(s) and PART_END.search(_stem(main))
                                                   and PART_END.sub("", s) == PART_END.sub("", _stem(main)))} | {_stem(main)}

    def film_of(name: str) -> str | None:
        fits = [s for s in {*films, *own} if name.startswith(s + ".") or re.match(re.escape(s) + IMAGE, name)
                or (EXTRA_END.search(_stem(name)) and EXTRA_END.sub("", _stem(name)) == s)]
        return max(fits, key=len, default=None)
    return [r for r in rels if "/" not in r and film_of(r) in own]


def copy_plan(rel: str, kind: str, base: str, runner: Runner, env: dict) -> tuple[str, str, list[dict]]:
    """(папка внутри медиатеки, имя папки на сервере, файлы). Сериал, фильм-папка (DVD, Blu-ray) и фильм в своей папке копируются
    папкой; фильм в общей папке или в корне — только его файлы, в новую папку с именем фильма."""
    parts = rel.split("/")
    parent, main = "/".join(parts[:-1]), parts[-1]
    if kind == "series" or is_folder(join_path(base, rel), runner, env):
        return rel, main, source_files(join_path(base, rel), True, runner, env)
    files = source_files(join_path(base, parent), bool(parent), runner, env)
    rels = [x["rel"] for x in files]
    if parent and own_folder(rels, main, parts[-2]):
        return parent, parts[-2], files
    keep = set(companions(rels, main))
    return parent, _stem(main), [x for x in files if x["rel"] in keep]


def join_path(base: str, rel: str) -> str:
    """Путь для rclone: «cloud:» + папка или папка диска + подпапка."""
    if not rel:
        return base
    return base + rel if base.endswith((":", "/")) else base + "/" + rel


def _mtime(text) -> float:
    try:
        return dt.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", str(text)).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def is_folder(src: str, runner: Runner, env: dict) -> bool:
    r = runner.run(["rclone", "lsjson", "--stat", "--no-mimetype", src], check=False, timeout=120, env=env)
    try:
        return r.returncode == 0 and bool((json.loads(r.stdout or "null") or {}).get("IsDir"))
    except (ValueError, AttributeError):
        return False


def source_files(src: str, deep: bool, runner: Runner, env: dict) -> list[dict]:
    """Файлы источника: [{rel, size, mtime}]. deep — вместе с вложенными папками."""
    r = runner.run(["rclone", "lsjson", "--files-only", "--no-mimetype", *(["-R"] if deep else ["--max-depth", "1"]), src],
                   check=False, timeout=600, env=env)
    if r.returncode != 0:
        raise StoreError(cloud.classify(r.stderr or "") or "copy_failed", output=(r.stderr or "").strip()[-200:])
    try:
        rows = json.loads(r.stdout or "[]") or []
    except ValueError:
        raise StoreError("copy_failed", output="lsjson")
    return [{"rel": x["Path"], "size": max(0, int(x.get("Size") or 0)), "mtime": _mtime(x.get("ModTime"))} for x in rows]


class Into:
    """Папка медиатеки, подключённая для записи от root в /run/slimhub-storage/copy без перехода по ссылкам.

    В медиатеку пишут и контейнеры: ссылка с именем фильма увела бы запись root в любое место сервера. Поэтому папка
    открывается по частям без ссылок и подключается с nosymfollow: ядро не пройдёт по ссылке, даже подложенной позже."""

    def __init__(self, dest: str, runner: Runner):
        self.dest, self.runner, self.point = Path(dest), runner, RUN / "copy"

    def __enter__(self) -> Path:
        base = Path(os.path.realpath(media_dir() / "data"))
        if self.dest != base and base not in self.dest.parents:
            raise StoreError("copy_target")
        ensure_run()
        if mount_flags(self.point) is not None:               # осталось от прерванного копирования
            self.close()
        self.point.mkdir(mode=0o700, exist_ok=True)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", flags)
        try:
            for part in self.dest.parts[1:]:
                try:
                    nxt = os.open(part, flags, dir_fd=fd)
                except OSError:
                    raise StoreError("copy_target")
                os.close(fd)
                fd = nxt
            r = self.runner.run(["mount", "-o", "bind,nosymfollow,nosuid,nodev,noexec", f"/proc/{os.getpid()}/fd/{fd}", str(self.point)],
                                check=False, timeout=60)
        finally:
            os.close(fd)
        # старое ядро могло молча пропустить параметр: проверяем, что получилось
        if r.returncode != 0 or "nosymfollow" not in (mount_flags(self.point) or ()):
            if r.returncode == 0:
                self.close()
            _rmdir(self.point)
            raise StoreError("mount_failed", output=(r.stderr or "nosymfollow").strip()[-200:])
        return self.point

    def __exit__(self, *a):
        self.close()

    def close(self) -> None:
        self.runner.run(["umount", "-l", str(self.point)], check=False, timeout=60)
        _rmdir(self.point)


def mount_flags(point: Path) -> list[str] | None:
    """Параметры подключения в этой точке или None. ismount здесь не годится: подключение папки той же файловой системы
    он не замечает."""
    try:
        rows = [x.split(" ") for x in Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return None
    return next((f[5].split(",") for f in reversed(rows) if len(f) > 5 and f[4] == str(point)), None)


def look(path: Path) -> dict | None:
    try:
        return conflicts.look(path)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise StoreError("unsafe_link")
        raise


def give_owner(top: Path, rels: list[str]) -> None:
    """Скопированное принадлежит владельцу медиатеки. Чужие файлы в той же папке не трогаются."""
    uid, gid = owner()
    seen = set()
    for rel in rels:
        for p in [top / rel, *(top / d for d in Path(rel).parents)]:
            if p in seen:
                continue
            seen.add(p)
            try:
                if os.lstat(p).st_uid != uid and (p == top / rel or os.lstat(p).st_uid == os.geteuid()):
                    os.lchown(p, uid, gid)
            except OSError:
                pass


def rclone_copy(cmd: list[str], env: dict, job: "Job", base: int = 0) -> None:
    """Одна команда копирования с ходом (base — сделано до неё) и отменой. Ошибка — StoreError."""
    p = subprocess.Popen([*cmd, "--use-json-log", "--stats", "2s", "--stats-log-level", "NOTICE", "--log-level", "NOTICE",
                          "--contimeout", "15s", "--timeout", "60s", "--retries", "3"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, env={**os.environ, **env})
    errs: list[str] = []

    def pump():
        for s in p.stderr:
            try:
                m = json.loads(s)
            except ValueError:
                errs.append(s)
                continue
            st = m.get("stats") if isinstance(m, dict) else None
            if isinstance(st, dict):
                job.data.update(done=base + int(st.get("bytes") or 0), speed=st.get("speed"), eta=st.get("eta"), beat=time.time())
                job.save()
            elif isinstance(m, dict) and m.get("level") in ("error", "critical"):
                errs.append(str(m.get("msg") or ""))
    t = threading.Thread(target=pump, daemon=True)
    t.start()
    cancelled = False
    while p.poll() is None:
        time.sleep(0.5)
        if (RUN / "copy.cancel").exists():
            cancelled = True
            p.terminate()
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
        job.data["beat"] = time.time()
    t.join(5)
    p.stderr.close()
    if cancelled:
        raise _Cancelled()
    if p.returncode != 0:
        text = "".join(errs)
        raise StoreError(cloud.classify(text) or "copy_failed", output=text.strip()[-300:])


def room(where: Path, need: int) -> None:
    free = free_bytes(where)
    if need and free is not None and need + RESERVE > free:
        raise StoreError("no_space", need=need, free=free)


def _source(lib: dict):
    """Облако (вход и посредник токена на время копирования) или диск."""
    return cloud.Remote(lib["storage"]) if cloud.is_cloud(lib["storage"]) else _Null()


def _copy_job() -> "Job":
    job = Job.__new__(Job)
    job.path, job.data = RUN / "copy.json", read_json(RUN / "copy.json") or {"state": "running"}
    return job


def _run_job(job: "Job", body) -> None:
    """Итог фоновой задачи попадает в copy.json при любом исходе: окно не должно видеть вечный ход."""
    os.umask(0o022)
    try:
        body()
    except _Cancelled:
        job.end("cancelled")
    except StoreError as e:
        job.end("error", e.as_dict())
    except Exception as e:  # noqa: BLE001
        job.end("error", {"ok": False, "error": "internal", "output": str(e)[:200]})
    finally:
        (RUN / "copy.cancel").unlink(missing_ok=True)
        (RUN / "copy.files").unlink(missing_ok=True)
        publish()


def run_copy(params: dict, runner: Runner) -> None:
    """Имеющиеся на сервере файлы не перезаписываются: такой же файл пропускается, другой с тем же именем ждёт решения."""
    job = _copy_job()

    def body():
        cfg = load()
        lib = lib_of(cfg, params["lib"])
        base = lib_base(lib, cfg, runner)
        with _source(lib) as r, Into(params["dest"], runner) as point:
            env = {"LC_ALL": "C", **(r.env if isinstance(r, cloud.Remote) else {})}
            folder, name, files = copy_plan(params["rel"], params["kind"], base, runner, env)
            name = cloud.clean(name, 255).replace("/", " ")
            src, target = join_path(base, folder), point / name
            if os.path.islink(target):
                raise StoreError("unsafe_link")
            odd = [x for x in files if re.search(r"[\x00-\x1f]", x["rel"])]        # такие имена список rclone не передаёт
            fresh, clash, skipped = [], [], 0
            for x in files:
                old = look(target / x["rel"]) if x not in odd else None
                new = {"size": x["size"], "mtime": x["mtime"]}
                if x in odd:
                    continue
                if old is None:
                    fresh.append(x)
                elif conflicts.same(new, old):
                    skipped += 1
                else:
                    clash.append({"rel": x["rel"], "new": new, "old": old})
            if not files or len(odd) == len(files):
                raise StoreError("copy_failed", output=src.split(":", 1)[-1])
            total = sum(x["size"] for x in fresh)
            room(point, total)
            job.data.update(total=total, name=name, skipped=skipped, failed=len(odd))
            job.save()
            created = not target.exists()
            if fresh:
                listing = RUN / "copy.files"
                listing.write_text("\n".join(x["rel"] for x in fresh) + "\n", encoding="utf-8")
                target.mkdir(exist_ok=True)
                try:
                    rclone_copy(["rclone", "copy", src, str(target), "--files-from-raw", str(listing)], env, job)
                except (_Cancelled, StoreError):
                    if created:
                        shutil.rmtree(target, ignore_errors=True)
                    else:                                      # папка была: убираем только недокопированное
                        for x in fresh:
                            got = look(target / x["rel"])
                            if got and got["size"] != x["size"]:
                                (target / x["rel"]).unlink(missing_ok=True)
                        give_owner(target, [x["rel"] for x in fresh])
                    raise
                give_owner(target, [x["rel"] for x in fresh])
            if clash:
                pending().add({"lib": lib["id"], "folder": folder, "dest": params["dest"], "name": name,
                               "title": params.get("title") or name, "target": params.get("target") or ""}, clash)
        job.end("done", done=total, target_dir=str(Path(params["dest"]) / name), conflicts=len(clash))
    _run_job(job, body)


def run_resolve(params: dict, runner: Runner) -> None:
    """Файлы, для которых пользователь выбрал «Заменить» или «Оставить оба». Имеющийся файл заменяется только целиком
    скопированным: обрыв на середине его не испортит. Решённое уходит из списка сразу, по одному."""
    job, store = _copy_job(), pending()

    def body():
        cfg, todo = load(), conflicts.picked(store, params["picks"])
        job.data["total"] = sum(x["new"]["size"] for _, rows in todo for x, _ in rows)
        job.save()
        done, names = 0, 0
        for batch, rows in todo:
            lib = lib_of(cfg, batch["lib"])
            src = join_path(lib_base(lib, cfg, runner), batch["folder"])
            with _source(lib) as r, Into(batch["dest"], runner) as point:
                env = {"LC_ALL": "C", **(r.env if isinstance(r, cloud.Remote) else {})}
                target = point / batch["name"]
                for x, choice in rows:
                    dst = target / x["rel"]
                    room(point, x["new"]["size"])
                    part = dst.with_name("." + secrets.token_hex(8) + PART)
                    try:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        rclone_copy(["rclone", "copyto", join_path(src, x["rel"]), str(part)], env, job, done)
                        if choice == "both" and look(dst):
                            dst = conflicts.free_name(dst)
                        elif (look(dst) or {}).get("dir"):
                            continue                           # тем временем на этом месте появилась папка: решать заново
                        os.replace(part, dst)
                    finally:
                        part.unlink(missing_ok=True)
                    store.settle(batch["id"], [x["n"]])
                    done, names = done + x["new"]["size"], names + 1
                    job.data.update(done=done)
                    give_owner(target, [str(dst.relative_to(target))])
        job.end("done", done=done, files=names, conflicts=store.count())
    _run_job(job, body)


class _Cancelled(Exception):
    pass


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def worker(command: str, params: dict, runner: Runner | None = None) -> None:
    runner = runner or Runner()
    if command == "_libadd":
        run_libadd(params, runner)
    elif command == "_copy":
        run_copy(params, runner)
    elif command == "_resolve":
        run_resolve(params, runner)


# ---------------------------------------------------------------- сводка для окна

def cmd_scan(req: dict, runner: Runner) -> dict:
    cfg = load()
    users = backup_users()
    libs = publish(cfg)["libs"]
    out = []
    for s in storages(cfg):
        mine = [x["id"] for x in libs if x["storage"] == s["id"]]
        item = {**s, "backup": s["id"] in users, "libs": mine}
        if s["cloud"]:
            chk = s.get("check") or {}
            stale = chk.get("state") == "login" and s.get("login_ts", 0) > chk.get("ts", 0)
            item["state"] = "unknown" if not chk or stale else chk["state"]
            if any(x["state"] == "login" for x in libs if x["storage"] == s["id"]):
                item["state"] = "login"
        else:
            item["state"] = "ok" if os.path.ismount(disk_dir(s["uuid"])) else "offline"
            item["free"] = free_bytes(disk_dir(s["uuid"])) if item["state"] == "ok" else None
        item.pop("check", None)
        out.append(item)
    known = {d["uuid"] for d in cfg["disks"]}
    new = [{k: n[k] for k in ("uuid", "name", "fstype", "size", "usb", "device")} for n in disk_nodes(runner)
           if n["uuid"] not in known and not n["backup"] and not n["backup_dest"]]
    return {"ok": True, "storages": out, "libs": libs, "disks": new, "cloud": cloud.cloud_state(runner),
            "cache": cache_info(cfg), "jellyfin": jellyfin_info(runner), "job": read_json(RUN / "job.json"),
            "copy": read_json(RUN / "copy.json")}


# ---------------------------------------------------------------- вход

def _cloud(fn):
    def run(req: dict, runner: Runner) -> dict:
        out = fn(req, runner)
        publish()
        return out
    return run


COMMANDS = {"scan": cmd_scan, "check": cmd_check, "cloud-keys": _cloud(cloud.cmd_cloud_keys),
            "cloud-start": cloud.cmd_cloud_start, "cloud-poll": _cloud(cloud.cmd_cloud_poll),
            "cloud-form": _cloud(cloud.cmd_cloud_form), "disk-add": cmd_disk_add, "rename": cmd_rename,
            "remove": cmd_remove, "browse": cmd_browse, "cache": cmd_cache, "lib-add": cmd_lib_add,
            "lib-set": cmd_lib_set, "lib-remove": cmd_lib_remove, "lib-retry": cmd_lib_retry, "import": cmd_import, "ensure": cmd_ensure, "copy": cmd_copy,
            "copy-cancel": cmd_copy_cancel, "conflicts": cmd_conflicts, "resolve": cmd_resolve, "boot": cmd_boot, "tick": cmd_tick}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-storage")
    p.add_argument("command", choices=[*COMMANDS, "_worker", "_mount"])
    p.add_argument("arg", nargs="?")
    p.add_argument("--params")
    args = p.parse_args(argv)
    os.umask(0o077)
    try:
        if os.geteuid() != 0 and not os.environ.get("SLIMHUB_STORAGE_ALLOW_USER"):
            raise StoreError("need_root")
        try:
            cloud.migrate()
        except OSError:
            pass
        if args.command == "_mount":
            return run_mount(str(args.arg or ""))
        if args.command == "_worker":
            f = Path(args.params or "")
            if f.parent != RUN:
                raise StoreError("bad_request")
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
            raise StoreError("bad_request")
        out = COMMANDS[args.command](req, Runner())
    except StoreError as e:
        out = e.as_dict()
    except (ValueError, OSError) as e:
        out = {"ok": False, "error": "internal", "output": str(e)[:200]}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
