#!/usr/bin/env python3
"""slimhub-files — USB-диски и файлы для лаунчера Slimhub (окно «Файлы»).

Один файл служит двум целям, как sharesctl.py:

  · лаунчер (обычный пользователь) импортирует его: ищет USB-диски, показывает папки, проверяет пути;
  · тот же файл в /usr/local/lib/slimhub-files/ (root:root) запускается через sudo как
    /usr/local/sbin/slimhub-files и выполняет всё, что требует прав root. Параметры — JSON через stdin:

        slimhub-files probe | open | close | eject {id}
        slimhub-files copy | move | delete | rename | cancel | resolve

Правила:
  · USB-диск подключается только для чтения, в /run/slimhub-files/mnt; журнал файловой системы не проигрывается —
    на диске ничего не меняется;
  · всё с USB копируется только в «Загрузки», в папку с названием диска, с той же структурой папок, что на диске;
    одноимённые папки объединяются; файл, который там уже есть, пропускается, а другой файл с тем же именем не
    перезаписывается: он попадает в список совпадающих (conflicts.py), и что с ним делать, решает пользователь (resolve);
  · с файлами помощник работает от владельца медиатеки, а не от root: права на диске остаются обычными;
  · диски с резервной копией Slimhub, системный диск и диски, подключённые самой системой (fstab), не трогаются;
  · фото Immich и папки резервных копий изменить нельзя; ссылки (symlink) не открываются и не копируются.

Только стандартная библиотека Python.
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

try:
    from slimhub import conflicts, sharesctl as shr                # лаунчер и тесты
except ImportError:                                                # помощник: python3 -I, файлы лежат рядом (каталог root)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import conflicts
    import sharesctl as shr

RUN_DIR = Path(os.environ.get("SLIMHUB_FILES_RUN") or "/run/slimhub-files")
STATE_DIR = Path(os.environ.get("SLIMHUB_FILES_STATE") or "/var/lib/slimhub-files")     # совпадающие файлы ждут решения и после перезагрузки
BACKUP_RUN = "/run/slimhub-backup"          # сюда диск на время подключает помощник резервных копий
STORAGE_RUN = "/run/slimhub-storage"        # здесь постоянно подключены диски «Хранилищ» (только для чтения)
BACKUP_NAME = shr.BACKUP_NAME
# Файловая система → способы подключения по очереди. noload/norecovery: журнал не проигрывается, диск не меняется.
# Последний способ — без необязательных параметров, на случай другой версии ядра.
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
EFI_PART = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
ID_RE = re.compile(r"^fs-[A-Za-z0-9-]{1,64}$")
# Служебное на дисках: не показывается и не копируется
JUNK = {"system volume information", "$recycle.bin", "recycler", "lost+found", ".trashes", ".spotlight-v100", ".fseventsd",
        ".temporaryitems", ".ds_store", "thumbs.db", "desktop.ini", BACKUP_NAME}
PART = ".slimhub-part"
CHUNK = 4 * 1024 * 1024
RESERVE, RESERVE_SYSTEM = 10 ** 9, 5 * 10 ** 9      # столько места остаётся свободным (на системном диске больше)
PLACES = ("downloads", "media")
EXTRA_DIR, EXTRA_RE = Path("/srv"), re.compile(r"^raid\d{1,2}$")       # дополнительные массивы: их создаёт мастер RAID (raidctl.py)

FileError = shr.ShareError


# ---------------------------------------------------------------- USB-диски

def usb_present(sys_block: str = "/sys/block") -> bool:
    """Есть ли вообще накопитель USB: дешёвая проверка перед lsblk."""
    try:
        return any("/usb" in os.path.realpath(os.path.join(sys_block, n)) for n in os.listdir(sys_block))
    except OSError:
        return False


def lsblk() -> list[dict]:
    try:
        r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,VENDOR,MODEL,TRAN,FSTYPE,UUID,LABEL,PARTTYPE,MOUNTPOINTS"],
                           capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout or "{}").get("blockdevices") or []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def disk_name(label, vendor, model) -> str:
    """Название диска: метка тома, иначе модель. Оно же — имя папки в «Загрузках»."""
    name = (label or "").strip() or " ".join(x for x in ((vendor or "").strip(), (model or "").strip()) if x) or "USB"
    name = re.sub(r'[\\/:*?"<>|%\x00-\x1f\x7f]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")[:60].strip(" .") or "USB"
    return name + "_" if name.lower() in JUNK else name


def _tree(node: dict):
    yield node
    for ch in node.get("children") or []:
        yield from _tree(ch)


def _mounts(node: dict) -> list[str]:
    return [m for m in node.get("mountpoints") or [] if m]


def _ours(mount: str) -> bool:
    return mount.startswith(str(RUN_DIR) + "/")


def candidates(tree: list[dict]) -> list[dict]:
    """Разделы на USB-дисках, которые можно показать. busy — раздел сейчас занят резервным копированием;
    storage — диск «Хранилищ»: уже подключён помощником хранилищ, окно «Файлы» открывает ту же точку."""
    out, seen = [], set()
    for disk in tree:
        if disk.get("tran") != "usb":
            continue
        nodes = list(_tree(disk))
        mounts = [m for n in nodes for m in _mounts(n)]
        if any(m in ("/", "[SWAP]") or m.startswith("/boot") for m in mounts):
            continue                                                # сервер загружен с этого диска
        for n in nodes:
            uuid, fs = str(n.get("uuid") or ""), n.get("fstype")
            did = "fs-" + uuid
            if fs not in MOUNTS or not ID_RE.match(did) or did in seen or str(n.get("parttype") or "").lower() == EFI_PART:
                continue
            foreign = [m for m in _mounts(n) if not _ours(m)]
            other = [m for m in foreign if not m.startswith(STORAGE_RUN + "/")]
            busy = bool(other) and all(m.startswith(BACKUP_RUN + "/") for m in other)
            if other and not busy:
                continue                                            # подключён системой (fstab): это уже часть сервера
            storage = next((m for m in foreign if m.startswith(STORAGE_RUN + "/disk/")), None)
            seen.add(did)
            out.append({"id": did, "name": disk_name(n.get("label"), disk.get("vendor"), disk.get("model")), "fstype": fs,
                        "size": int(n.get("size") or 0), "dev": n.get("path"), "disk": disk.get("name"), "busy": busy,
                        "storage": storage})
    return out


def find_disk(did) -> dict:
    if not isinstance(did, str) or not ID_RE.match(did):
        raise FileError("bad_args")
    d = next((c for c in candidates(lsblk()) if c["id"] == did), None)
    if not d:
        raise FileError("disk_gone")
    return d


def mount_dir(did: str) -> Path:
    if not isinstance(did, str) or not ID_RE.match(did):
        raise FileError("bad_args")
    return RUN_DIR / "mnt" / did


def mounted_ids() -> list[str]:
    try:
        return [n for n in os.listdir(RUN_DIR / "mnt") if ID_RE.match(n) and os.path.ismount(RUN_DIR / "mnt" / n)]
    except OSError:
        return []


# ---------------------------------------------------------------- места и пути

def media_root() -> Path:
    return Path(os.path.realpath(shr.MEDIA))


def immich_dir() -> Path:
    return media_root() / "data" / "images" / "immich"


def downloads_dir() -> Path:
    """«Загрузки» — та же папка, что и в сетевых папках."""
    return media_root() / "torrents" / "complete"


def is_extra(place) -> bool:
    return isinstance(place, str) and bool(EXTRA_RE.match(place))


def extra_places() -> list[str]:
    """Подключённые дополнительные массивы."""
    return sorted(m.name for m in shr._fstab_mounts() if m.parent == EXTRA_DIR and is_extra(m.name) and os.path.ismount(m))


def place_dir(place) -> Path:
    if is_extra(place):
        if not os.path.ismount(EXTRA_DIR / place):
            raise FileError("media_offline")
        return EXTRA_DIR / place
    if place == "downloads":
        return downloads_dir()
    if place == "media":
        return media_root() / "data"
    base = mount_dir(place)
    if not os.path.ismount(base):
        raise FileError("disk_gone")
    return base


def check_name(name) -> str:
    if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\0" in name:
        raise FileError("bad_args")
    return name


def check_parts(path) -> list[str]:
    if not isinstance(path, list) or len(path) > 64:
        raise FileError("bad_args")
    return [check_name(p) for p in path]


def resolve(place, path) -> Path:
    """Папка внутри места. Ссылки на любом шаге запрещены: выйти за пределы места нельзя."""
    base = Path(os.path.realpath(place_dir(place)))
    target = base.joinpath(*check_parts(path))
    if os.path.realpath(target) != str(target):
        raise FileError("path_missing", path=target.name)
    if any(is_junk(p) for p in target.relative_to(base).parts):
        raise FileError("path_missing", path=target.name)
    return target


def is_junk(name: str) -> bool:
    return name.lower() in JUNK or name.endswith(PART) or name.startswith("._")


def is_usb(place) -> bool:
    return place not in PLACES and not is_extra(place)


def read_only(place, folder: Path) -> bool:
    """В этой папке ничего нельзя менять: USB, фото Immich, папки над ними, резервные копии."""
    return is_usb(place) or shr._inside(folder, immich_dir()) or folder in immich_dir().parents or BACKUP_NAME in folder.parts


def locked_item(place, item: Path) -> bool:
    """Сам объект нельзя удалить, переместить или переименовать: корневые папки медиатеки ждут Jellyfin и Runtipi."""
    return read_only(place, item) or (place == "media" and item.parent == media_root() / "data")


# ---------------------------------------------------------------- просмотр (без root)

KINDS = {
    "video": "mp4 m4v mkv mov avi webm ts m2ts mts mpg mpeg wmv flv vob 3gp ogv",
    "photo": "jpg jpeg jpe png webp gif bmp",
    "music": "mp3 flac m4a aac ogg oga opus wav wma aif aiff ape",
    "no": "heic heif tif tiff cr2 cr3 nef arw dng raf rw2 orf",          # фото, которые телевизор пока не показывает
}
EXT = {e: k for k, v in KINDS.items() for e in v.split()}


def kind_of(name: str) -> str:
    return EXT.get(name.rsplit(".", 1)[-1].lower() if "." in name else "", "other")


def _entries(path: Path):
    """Файлы и папки без ссылок, устройств и служебного."""
    with os.scandir(path) as it:
        for e in it:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_junk(e.name) or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                continue
            yield e, st


def listdir(place, path) -> dict:
    folder = resolve(place, path)
    if place == "downloads" and not path and not folder.exists():
        return {"ok": True, "items": [], "ro": False}
    items = []
    for e, st in _entries(folder):
        if e.name.startswith("."):
            continue
        d = stat.S_ISDIR(st.st_mode)
        items.append({"name": e.name, "dir": d, "size": 0 if d else st.st_size, "mtime": int(st.st_mtime),
                      "kind": "dir" if d else kind_of(e.name), "lock": locked_item(place, Path(e.path))})
    items.sort(key=lambda i: (not i["dir"], [int(x) if x.isdecimal() else x for x in re.split(r"(\d+)", i["name"].casefold())]))
    return {"ok": True, "items": items, "ro": read_only(place, folder)}


def folder_info(place, path, limit: float = 4.0) -> dict:
    """Сколько в папке файлов по видам и сколько они занимают. more — за отведённое время посчитано не всё."""
    todo, end = [resolve(place, path)], time.monotonic() + limit
    out = {"ok": True, "size": 0, "files": 0, "kinds": {}, "more": False}
    while todo:
        if time.monotonic() > end:
            out["more"] = True
            break
        try:
            for e, st in _entries(todo.pop()):
                if stat.S_ISDIR(st.st_mode):
                    todo.append(Path(e.path))
                else:
                    k = kind_of(e.name)
                    out["size"] += st.st_size
                    out["files"] += 1
                    out["kinds"][k] = out["kinds"].get(k, 0) + 1
        except OSError:
            continue
    return out


def _existing(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def space(path: Path) -> tuple[int, int]:
    s = os.statvfs(_existing(path))
    return s.f_bavail * s.f_frsize, s.f_blocks * s.f_frsize


# ---------------------------------------------------------------- ход операции

def job_file() -> Path:
    return RUN_DIR / "job" / "job.json"


def read_job() -> dict | None:
    try:
        return json.loads(job_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pending() -> conflicts.Store:
    """Совпадающие файлы, о которых пользователь ещё не решил. Читает и лаунчер."""
    return conflicts.Store(STATE_DIR / "conflicts.json", 0o644)


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, kind: str, **data):
        self.data = {"id": int(time.time() * 1000), "kind": kind, "state": "running", "phase": "scan", "done": 0, "total": 0, "files": 0,
                     "filesTotal": 0, "skipped": 0, "failed": 0, "error": None, **data}
        self.last = 0.0
        self.clash: list[tuple[Path, dict, dict]] = []      # (файл на сервере, новый, имеющийся)
        self.save()

    def save(self):
        tmp = job_file().with_name("job.tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        os.replace(tmp, job_file())
        self.last = time.monotonic()

    def tick(self, force: bool = False):
        if (RUN_DIR / "cancel").exists():
            raise Cancelled
        if force or time.monotonic() - self.last > 0.5:
            self.save()

    def end(self, state: str, error: dict | None = None):
        self.data.update(state=state, error=error)
        self.save()


# ---------------------------------------------------------------- копирование (от владельца медиатеки)

def walk(items: list[tuple[Path, Path]], job: Job):
    """(источник, назначение, stat, это папка) в порядке обхода; нечитаемое считается в failed."""
    todo = list(reversed(items))
    while todo:
        src, dst = todo.pop()
        job.tick()
        try:
            st = os.lstat(src)
            if stat.S_ISDIR(st.st_mode):
                sub = sorted((Path(e.path) for e, _ in _entries(src)), reverse=True)
            elif not stat.S_ISREG(st.st_mode):
                continue
        except OSError as e:
            yield src, dst, None, e
            continue
        yield src, dst, st, stat.S_ISDIR(st.st_mode)
        if stat.S_ISDIR(st.st_mode):
            todo += [(s, dst / s.name) for s in sub]


def meet(dst: Path, st: os.stat_result, job: Job, move: bool = False) -> None:
    """На месте файла уже что-то есть. Тот же файл — пропустить, другой — решит пользователь. При перемещении
    спрашиваем и о таком же: от ответа зависит, останется ли исходный."""
    old = conflicts.look(dst)
    new = {"size": st.st_size, "mtime": st.st_mtime}
    if old is None or (not move and conflicts.same(new, old)):
        job.data["skipped"] += 1
    else:
        job.clash.append((dst, new, old))


def copy_file(src: Path, dst: Path, st: os.stat_result, job: Job, replace: bool = False) -> None:
    """Через временное имя рядом: оборванный файл не выглядит готовым. Имеющийся файл перезаписывается только с replace —
    когда так решил пользователь."""
    part = dst.with_name(dst.name[:150] + "." + str(os.getpid()) + PART) if len(dst.name.encode()) > 220 \
        else dst.with_name(dst.name + PART)
    before = job.data["done"]
    try:
        with open(os.open(src, os.O_RDONLY | os.O_NOFOLLOW), "rb", buffering=0) as fi, \
                open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o664), "wb", buffering=0) as fo:
            while True:
                buf = fi.read(CHUNK)
                if not buf:
                    break
                view = memoryview(buf)
                while view:
                    view = view[fo.write(view):]
                job.data["done"] += len(buf)
                job.tick()
            os.fsync(fo.fileno())
        os.utime(part, ns=(st.st_atime_ns, max(st.st_mtime_ns, 0)))
        if replace:
            os.replace(part, dst)
            return
        try:
            os.link(part, dst)              # link, а не rename: появившийся тем временем файл останется целым
        except OSError as e:
            if e.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK) or os.path.lexists(dst):
                raise
            os.rename(part, dst)            # файловая система без жёстких ссылок
    except BaseException:
        job.data["done"] = before
        raise
    finally:
        try:
            os.unlink(part)
        except OSError:
            pass


def room(dest_root: Path, total: int) -> None:
    free, size = space(dest_root)
    system = os.stat(_existing(dest_root)).st_dev == os.stat("/").st_dev
    reserve = min(RESERVE_SYSTEM if system else RESERVE, size // 20)
    if total + reserve > free:
        raise FileError("no_space", need=total, free=max(0, free - reserve))


def copy_tree(items: list[tuple[Path, Path]], job: Job, alive=lambda: True) -> None:
    dest_root = items[0][1].parent
    total = files = 0
    for _src, dst, st, is_dir in walk(items, job):
        if st is not None and not is_dir and not os.path.lexists(dst):
            total += st.st_size
            files += 1
    if files:                                   # всё уже на месте: место не нужно
        room(dest_root, total)
    job.data.update(phase="copy", total=total, filesTotal=files)
    job.tick(True)
    dest_root.mkdir(mode=0o775, parents=True, exist_ok=True)
    for src, dst, st, is_dir in walk(items, job):
        if st is None:
            _failed(is_dir, job, alive)
            continue
        try:
            if is_dir:
                if not dst.is_dir() or dst.is_symlink():
                    os.mkdir(dst, 0o775)
            elif os.path.lexists(dst):
                meet(dst, st, job)
            else:
                copy_file(src, dst, st, job)
                job.data["files"] += 1
        except FileExistsError:                 # файл на месте папки или появился только что
            if is_dir:
                job.data["failed"] += 1
            else:
                meet(dst, st, job)
        except OSError as e:
            _failed(e, job, alive)


def _failed(e: OSError, job: Job, alive) -> None:
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        raise FileError("no_space", need=max(0, job.data["total"] - job.data["done"]), free=0)
    if not alive():
        raise FileError("disk_gone")
    job.data["failed"] += 1


def remove(path: Path, job: Job) -> None:
    def bad(_f, _p, _e):
        job.data["failed"] += 1

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, onerror=bad)
    else:
        try:
            os.unlink(path)
        except OSError:
            job.data["failed"] += 1


def move_items(items: list[tuple[Path, Path]], job: Job) -> None:
    far = []
    todo = list(reversed(items))
    while todo:
        src, dst = todo.pop()
        job.tick()
        try:
            st = os.lstat(src)
            if not os.path.lexists(dst):
                os.rename(src, dst)
                job.data["files"] += 1
            elif stat.S_ISDIR(st.st_mode) and dst.is_dir() and not dst.is_symlink():      # одноимённые папки объединяются
                inner = sorted((Path(e.path) for e, _ in _entries(src)), reverse=True)
                todo += [(s, dst / s.name) for s in inner]
                far.append((src, None))
            elif stat.S_ISDIR(st.st_mode):
                job.data["failed"] += 1             # на месте папки лежит файл
            else:
                meet(dst, st, job, move=True)
        except OSError as e:
            if e.errno != errno.EXDEV:
                job.data["failed"] += 1
            else:
                far.append((src, dst))
    for src, dst in reversed(far):              # изнутри наружу: сначала содержимое, потом сама папка
        if dst is None:
            _rmdir(src)                         # объединённая папка: останется, если в ней что-то ждёт решения
            continue
        before = job.data["failed"], job.data["skipped"], len(job.clash)
        copy_tree([(src, dst)], job)            # другой диск: копия и затем удаление, только если скопировано всё
        if (job.data["failed"], job.data["skipped"], len(job.clash)) == before:
            remove(src, job)


# ---------------------------------------------------------------- план операции: проверки до ответа лаунчеру

def _names(value) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > 20000:
        raise FileError("bad_args")
    return [check_name(n) for n in value]


def _online(path: Path) -> None:
    """RAID записан в fstab, но не подключён: файлы легли бы на системный диск."""
    for m in shr._fstab_mounts():
        if shr._inside(path, m) and not os.path.ismount(m):
            raise FileError("media_offline")


def plan(cmd: str, data: dict) -> dict:
    place, path = data.get("place"), check_parts(data.get("path"))
    usb = is_usb(place)
    folder = resolve(place, path)
    if data.get("names") is None and cmd == "copy":                 # папка или диск целиком, вместе со скрытыми файлами
        try:
            names = [e.name for e, _ in _entries(folder)]
        except OSError as e:
            raise FileError("os_error", strerror=e.strerror or str(e))
        if not names:
            raise FileError("empty")
    else:
        names = _names(data.get("names"))
    src = [folder / n for n in names]
    if any(is_junk(s.name) or not os.path.lexists(s) for s in src):
        raise FileError("path_missing", path=names[0])
    if cmd in ("move", "delete") and (read_only(place, folder) or any(locked_item(place, s) for s in src)):
        raise FileError("read_only")
    if cmd == "delete":
        return {"kind": cmd, "src": src, "dst": None, "dest": None, "disk": None, "n": len(src)}
    if usb:
        if cmd != "copy":
            raise FileError("read_only")
        disk = find_disk(place)
        rel = [disk["name"], *path]                                 # структура папок — как на диске
        dst, dest = downloads_dir().joinpath(*rel), {"place": "downloads", "path": rel}
    else:
        disk, to = None, data.get("dest") or {}
        if not isinstance(to, dict) or is_usb(to.get("place")):
            raise FileError("bad_args")
        dst = resolve(to["place"], to.get("path"))
        if read_only(to["place"], dst) or (to["place"] == "media" and not to["path"]):
            raise FileError("read_only")
        if dst == folder or any(shr._inside(dst, s) for s in src):
            raise FileError("same_place")
        dest = {"place": to["place"], "path": to["path"]}
    _online(dst)
    if os.path.realpath(_existing(dst)) != str(_existing(dst)):
        raise FileError("path_missing", path=dst.name)
    return {"kind": cmd, "src": src, "dst": dst, "dest": dest, "disk": disk, "n": len(src), "from": {"place": place, "path": path}}


def execute(p: dict, job: Job) -> None:
    alive = (lambda: os.path.exists(p["disk"]["dev"])) if p["disk"] else (lambda: True)
    try:
        if p["kind"] == "delete":
            job.data["phase"] = "delete"
            for s in p["src"]:
                job.tick(True)
                remove(s, job)
        else:
            items = [(s, p["dst"] / s.name) for s in p["src"]]
            if p["kind"] == "copy":
                copy_tree(items, job, alive)
            else:
                move_items(items, job)
            if job.clash:
                pending().add({"kind": p["kind"], "from": p["from"], "to": p["dest"], "name": p["disk"]["name"] if p["disk"] else ""},
                              [{"rel": str(dst.relative_to(p["dst"])), "new": new, "old": old} for dst, new, old in job.clash])
                job.data["conflicts"] = len(job.clash)
        job.end("done")
    except Cancelled:
        job.end("cancelled")
    except FileError as e:
        job.end("error", e.as_dict())
    except OSError as e:
        job.end("error", {"error": "os_error", "strerror": e.strerror or str(e)})


def resolve_plan(data: dict) -> tuple[list, list]:
    """Решение пользователя о совпадающих файлах: (что оставить как есть, что скопировать). Проверки — до ответа лаунчеру."""
    try:
        todo = conflicts.picked(pending(), data.get("picks"))
    except ValueError:
        raise FileError("bad_args")
    keep = [(b, [x["n"] for x, c in rows if c == "keep"]) for b, rows in todo]
    work = [(b, [(x, c) for x, c in rows if c != "keep"]) for b, rows in todo]
    work = [(b, rows) for b, rows in work if rows]
    for b, _ in work:
        place_dir(b["from"]["place"])                               # USB-диск должен быть вставлен и подключён
        _online(resolve(b["to"]["place"], b["to"]["path"]))
    return keep, work


def resolve_run(work: list, job: Job) -> None:
    """Копирует (или переносит) файлы, для которых выбрано «Заменить» или «Оставить оба». Решённое уходит из списка сразу."""
    store = pending()
    job.data.update(phase="copy", total=sum(x["new"]["size"] for _, rows in work for x, _ in rows),
                    filesTotal=sum(len(rows) for _, rows in work))
    try:
        for b, rows in work:
            usb = is_usb(b["from"]["place"])
            for x, choice in rows:
                job.tick()
                *folder, name = check_parts(x["rel"].split("/"))
                try:
                    src = resolve(b["from"]["place"], b["from"]["path"] + folder) / name
                    where = resolve(b["to"]["place"], b["to"]["path"] + folder)
                    if read_only(b["to"]["place"], where):
                        raise FileError("read_only")
                    st, dst = os.lstat(src), where / name
                    if not stat.S_ISREG(st.st_mode):
                        raise FileError("path_missing", path=name)
                    where.mkdir(mode=0o775, parents=True, exist_ok=True)
                    if choice == "both" and os.path.lexists(dst):
                        dst = conflicts.free_name(dst)
                    elif (conflicts.look(dst) or {}).get("dir"):
                        raise FileError("exists")                   # тем временем на этом месте появилась папка
                    if b["kind"] != "move" or usb:
                        room(where, st.st_size)
                        copy_file(src, dst, st, job, replace=choice == "replace")
                    else:
                        move_file(src, dst, st, job, choice == "replace")
                        for d in list(src.parents)[:len(folder)]:   # опустевшие папки перенесённого
                            _rmdir(d)
                except FileError as e:
                    if e.code == "no_space":
                        raise
                    job.data["failed"] += 1
                    continue
                except OSError as e:
                    _failed(e, job, lambda: not usb or os.path.ismount(mount_dir(b["from"]["place"])))
                    continue
                store.settle(b["id"], [x["n"]])
                job.data["files"] += 1
        job.data["conflicts"] = store.count()
        job.end("done")
    except Cancelled:
        job.end("cancelled")
    except FileError as e:
        job.end("error", e.as_dict())
    except OSError as e:
        job.end("error", {"error": "os_error", "strerror": e.strerror or str(e)})


def move_file(src: Path, dst: Path, st: os.stat_result, job: Job, replace: bool) -> None:
    try:
        if replace:
            os.replace(src, dst)
        else:
            os.link(src, dst, follow_symlinks=False)                # не rename: появившийся тем временем файл останется целым
            os.unlink(src)
    except OSError as e:
        if e.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP):
            raise
        room(dst.parent, st.st_size)
        copy_file(src, dst, st, job, replace)
        os.unlink(src)


def rename(data: dict) -> dict:
    place = data.get("place")
    folder = resolve(place, data.get("path"))
    old, new = check_name(data.get("name")), check_name(str(data.get("to") or "").strip())
    if read_only(place, folder) or locked_item(place, folder / old):
        raise FileError("read_only")
    if new.startswith(".") or is_junk(new) or len(new.encode()) > 240 or re.search(r"[\\\x00-\x1f\x7f]", new):
        raise FileError("bad_name")
    if not os.path.lexists(folder / old):
        raise FileError("path_missing", path=old)
    if old != new and os.path.lexists(folder / new):
        raise FileError("exists")
    os.rename(folder / old, folder / new)
    return {"ok": True, "name": new}


# ---------------------------------------------------------------- подключение (root)

def _mount(disk: dict, target: Path) -> None:
    info = pwd.getpwnam(shr.media_owner())
    target.mkdir(parents=True, exist_ok=True)
    if disk.get("storage"):                     # диск «Хранилищ»: та же точка, уже только для чтения
        r = subprocess.run(["mount", "--bind", disk["storage"], str(target)], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return
        _rmdir(target)
        raise FileError("mount_failed", output=(r.stderr or r.stdout).strip()[-200:])
    err = ""
    for fstype, opts in MOUNTS[disk["fstype"]]:
        o = ",".join(x for x in ("ro,nosuid,nodev,noexec", opts.format(uid=info.pw_uid, gid=info.pw_gid)) if x)
        r = subprocess.run(["mount", "-t", fstype, "-o", o, disk["dev"], str(target)], capture_output=True, text=True, timeout=90,
                           env={**os.environ, "LC_ALL": "C.UTF-8"})
        if r.returncode == 0:
            return
        err = (r.stderr or r.stdout).strip()[-200:]
    _rmdir(target)
    raise FileError("mount_failed", output=err)


def _rmdir(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def _umount(target: Path, gone: bool = False) -> None:
    if os.path.ismount(target):
        r = subprocess.run(["umount", *(["-l"] if gone else []), str(target)], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise FileError("disk_busy")
    _rmdir(target)


def probe(data: dict) -> dict:
    """Новый диск: читается ли он, сколько на нём занято и не лежит ли там резервная копия. Диск снова отключается."""
    disk = find_disk(data.get("id"))
    if disk["busy"]:
        raise FileError("disk_busy")
    target = mount_dir(disk["id"])
    was = os.path.ismount(target)
    if not was:
        _mount(disk, target)
    try:
        s = os.statvfs(target)
        return {"ok": True, "used": (s.f_blocks - s.f_bfree) * s.f_frsize, "total": s.f_blocks * s.f_frsize,
                "backup": (target / BACKUP_NAME).is_dir()}
    finally:
        if not was:
            _umount(target)


def open_disk(data: dict) -> dict:
    disk = find_disk(data.get("id"))
    if disk["busy"]:
        raise FileError("disk_busy")
    target = mount_dir(disk["id"])
    if not os.path.ismount(target):
        _mount(disk, target)
    if (target / BACKUP_NAME).is_dir():
        _umount(target)
        raise FileError("disk_backup")
    return {"ok": True}


def close_disk(data: dict) -> dict:
    did = data.get("id")
    target = mount_dir(did)
    _umount(target, gone=not any(c["id"] == did for c in candidates(lsblk())))
    return {"ok": True}


def eject(data: dict) -> dict:
    """Отключает все наши разделы этого диска и выключает его: после этого диск можно вынимать."""
    disk = find_disk(data.get("id"))
    if disk.get("storage"):
        raise FileError("disk_storage")         # постоянное хранилище Фильмотеки: отключают в «Хранилищах»
    node = next(d for d in lsblk() if d.get("name") == disk["disk"])
    foreign = [m for n in _tree(node) for m in _mounts(n) if not _ours(m)]
    for n in _tree(node):
        did = "fs-" + str(n.get("uuid") or "")
        if ID_RE.match(did):
            _umount(mount_dir(did))
    if foreign:
        raise FileError("disk_busy")
    try:
        Path("/sys/block", os.path.basename(disk["disk"]), "device", "delete").write_text("1")
    except OSError:
        pass                                # не выключился — не страшно: он уже отключён и открывался только для чтения
    return {"ok": True}


# ---------------------------------------------------------------- запуск

class _Lock:
    """Подключение и отключение — короткий замок с ожиданием; операция с файлами — свой, без ожидания."""

    def __init__(self, name: str, wait: float = 0):
        RUN_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        (RUN_DIR / "mnt").mkdir(mode=0o755, exist_ok=True)
        self.f = open(RUN_DIR / name, "w")
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if time.monotonic() >= end:
                    raise FileError("busy")
                time.sleep(0.1)


def become_owner() -> None:
    """Дальше — без прав root: от владельца медиатеки."""
    info = pwd.getpwnam(shr.media_owner())
    job_dir = RUN_DIR / "job"
    job_dir.mkdir(mode=0o755, exist_ok=True)
    STATE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    for d in (job_dir, STATE_DIR):
        os.chown(d, info.pw_uid, info.pw_gid)
    if os.path.lexists(job_file()):             # каталог принадлежит пользователю: по подложенной ссылке владельца не меняем
        os.chown(job_file(), info.pw_uid, info.pw_gid, follow_symlinks=False)
    os.initgroups(info.pw_name, info.pw_gid)
    os.setgid(info.pw_gid)
    os.setuid(info.pw_uid)
    os.umask(0o002)
    os.chdir("/")


DISK_CMDS = {"probe": probe, "open": open_disk, "close": close_disk, "eject": eject}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-files")
    p.add_argument("cmd", choices=[*DISK_CMDS, "copy", "move", "delete", "rename", "cancel", "resolve"])
    cmd = p.parse_args(argv).cmd
    os.umask(0o022)
    try:
        if os.geteuid() != 0:
            raise FileError("need_root")
        data = json.loads(sys.stdin.read(8 * 1024 * 1024) or "{}")
        if not isinstance(data, dict):
            raise FileError("bad_args")
        if cmd in DISK_CMDS:
            _lock = _Lock("lock", wait=20)
            shr._emit(DISK_CMDS[cmd](data))
        elif cmd == "cancel":
            if RUN_DIR.is_dir():
                (RUN_DIR / "cancel").touch()
            shr._emit({"ok": True})
        else:
            _lock = _Lock("job.lock")
            (RUN_DIR / "cancel").unlink(missing_ok=True)
            if cmd in ("copy", "move"):                             # «Загрузок» может ещё не быть
                _online(downloads_dir())
                shr.make_dirs(downloads_dir(), shr.media_owner())
            become_owner()
            if cmd == "rename":
                shr._emit(rename(data))
                return 0
            if cmd == "resolve":
                keep, work = resolve_plan(data)
                job = Job(cmd, n=sum(len(rows) for _, rows in work)) if work else None
                for b, numbers in keep:
                    pending().settle(b["id"], numbers)
                shr._emit({"ok": True, "started": bool(work), "job": job.data["id"] if job else None})
                if work:
                    shr._detach_stdout()
                    resolve_run(work, job)
                return 0
            pl = plan(cmd, data)
            job = Job(cmd, dest=pl["dest"], disk=pl["disk"] and pl["disk"]["id"], n=pl["n"])
            shr._emit({"ok": True, "started": True, "job": job.data["id"]})
            shr._detach_stdout()
            execute(pl, job)
        return 0
    except FileError as e:
        shr._emit(e.as_dict())
    except ValueError:
        shr._emit({"ok": False, "error": "bad_args"})
    except subprocess.SubprocessError as e:
        shr._emit({"ok": False, "error": "mount_failed", "output": str(e)[:200]})
    except OSError as e:
        shr._emit({"ok": False, "error": "os_error", "strerror": e.strerror or str(e)})
    return 1


if __name__ == "__main__":
    sys.exit(main())
