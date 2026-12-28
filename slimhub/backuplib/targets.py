"""slimhub-backup: куда копировать: диски, RAID и облака."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
    import cloudstore as cloud

from . import core, engine


# ---------------------------------------------------------------- диски назначения

def lsblk_nodes(runner: core.Runner) -> list[dict]:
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
    return core.TIPI / "media"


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
            if len(f) > 3 and f[0].startswith("UUID=") and os.path.dirname(f[1]) == str(core.EXTRA_DIR) and core.EXTRA_RE.match(os.path.basename(f[1]))}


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
            raise core.BackupError("media_offline", mount=str(m))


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
        if fs not in core.FILESYSTEMS or str(n.get("ro")) in ("1", "True", "true"):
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

    def __init__(self, dest_id: str, runner: core.Runner, cands: list[dict] | None = None):
        self.runner = runner
        self.temp: Path | None = None
        cands = cands if cands is not None else candidates(lsblk_nodes(runner))
        self.cand = next((c for c in cands if c["id"] == dest_id), None)
        if not self.cand:
            raise core.BackupError("dest_missing")

    def __enter__(self) -> Path:
        if self.cand["mount"]:
            return Path(self.cand["mount"])
        if self.cand.get("storage"):                  # хранилище Фильмотеки: ядро держит диск только для чтения
            raise core.BackupError("dest_storage")
        for m in self.cand.get("viewed") or []:      # открыт в «Файлах» только для чтения: копия так не запишется
            if self.runner.run(["umount", m], check=False, timeout=60).returncode != 0:
                raise core.BackupError("dest_viewed")
        tmp = core.RUN / "mnt" / self.cand["uuid"]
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
    repo = mount / core.REPO_DIR
    if repo.is_symlink() or (repo.exists() and not repo.is_dir()):
        raise core.BackupError("repo_unsafe")
    return repo


# ---------------------------------------------------------------- облака
# Вход в облако делают «Хранилища» (storagectl.py); данные входа и запуск rclone — в общем модуле cloudstore.py.

is_cloud = cloud.is_cloud
cloud_file = cloud.cloud_file
list_clouds = cloud.list_clouds


class Place:
    """Место, где лежит копия: диск (подключается на время работы) или облако."""

    def __init__(self, did: str, runner: core.Runner, cands: list[dict] | None = None):
        self.id, self.runner = did, runner
        self.cloud = is_cloud(did)
        self.mounted = self.remote = self.root = None
        self.env: dict = {}
        if self.cloud:
            self.remote = cloud.Remote(did)
            self.info = self.remote.info
        elif did != core.STAGE:
            self.mounted = Mounted(did, runner, cands)

    def __enter__(self) -> "Place":
        if self.cloud:
            self.repo = "rclone:cloud:" + (self.info.get("path") or cloud.FOLDER)
            self.env = self.remote.__enter__().env
        elif self.id == core.STAGE:
            self.root = core.STATE
            self.repo = core.STATE / core.STAGE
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

    def restic(self, pw: Path | None = None, limit: dict | None = None) -> engine.Restic:
        return engine.Restic(self.repo, self.runner, pw, place=self, limit=limit if limit is not None else core.load_limit())


def all_dests(runner: core.Runner) -> list[dict]:
    return candidates(lsblk_nodes(runner)) + list_clouds()
