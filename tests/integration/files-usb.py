#!/usr/bin/env python3
"""Окно «Файлы»: помощник slimhub-files от root на настоящих файловых системах (loop-устройства вместо USB).

    sudo python3 tests/integration/files-usb.py [ext4 vfat exfat ntfs xfs btrfs]

Настоящие: mount, umount, lsblk, копирование без прав root. Подменено одно: loop-устройство выдаётся за диск USB.
Файловые системы без mkfs или без поддержки в ядре пропускаются. Каждый образ сверяется по хешу: диск не меняется.
"""
import hashlib
import io
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from slimhub import filesctl as f  # noqa: E402

MKFS = {"ext4": ["mkfs.ext4", "-q", "-L"], "vfat": ["mkfs.vfat", "-n"], "exfat": ["mkfs.exfat", "-L"], "ntfs": ["mkfs.ntfs", "-Q", "-F", "-L"],
        "xfs": ["mkfs.xfs", "-q", "-L"], "btrfs": ["mkfs.btrfs", "-q", "-L"]}
OWNER = next(p for p in pwd.getpwall() if 1000 <= p.pw_uid < 60000)


def sh(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def helper(cmd, **data):
    """Запуск помощника отдельным процессом: он насовсем отказывается от прав root."""
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.dup2(w, 1)
        sys.stdout = os.fdopen(1, "w")
        sys.stdin = io.StringIO(json.dumps(data))
        os._exit(f.main([cmd]))
    os.close(w)
    with os.fdopen(r) as out:
        line = out.readline()
    os.waitpid(pid, 0)
    return json.loads(line)


def check(name, ok, extra=""):
    print(("  ok   " if ok else "  FAIL ") + name, extra if not ok else "")
    check.bad += not ok


check.bad = 0


def run(fs, t: Path):
    img, seed = t / f"{fs}.img", t / "seed"
    sh("truncate", "-s", "400M", str(img))
    sh(*MKFS[fs], "USBTEST", str(img))
    seed.mkdir(exist_ok=True)
    try:
        sh("mount", "-o", "loop", str(img), str(seed))
    except subprocess.CalledProcessError as e:
        return print(f"{fs}: пропуск, не подключается: {e.stderr.strip()[-100:]}")
    (seed / "DCIM" / "Лето 2026").mkdir(parents=True)
    (seed / "DCIM" / "Лето 2026" / "фото 1.jpg").write_bytes(os.urandom(3_000_000))
    (seed / "film.mkv").write_bytes(os.urandom(30_000_000))
    (seed / "empty").mkdir()
    sh("umount", str(seed))
    before = hashlib.sha256(img.read_bytes()).hexdigest()
    loop = sh("losetup", "-f", "--show", str(img))
    try:
        uuid = sh("blkid", "-p", "-s", "UUID", "-o", "value", loop)

        def tree():
            n = json.loads(sh("lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,VENDOR,MODEL,TRAN,FSTYPE,UUID,LABEL,PARTTYPE,MOUNTPOINTS", loop))["blockdevices"][0]
            if not n.get("uuid"):                                   # нет udev (контейнер)
                n.update(uuid=uuid, label="USBTEST", fstype=fs)
            return [{**n, "tran": "usb"}]
        with mock.patch.object(f, "lsblk", tree):
            did = f.candidates(tree())[0]["id"]
            print(fs, did)
            r = helper("probe", id=did)
            check("проверка диска", r.get("ok") and not r["backup"] and r["used"] > 30e6 and not f.mounted_ids(), r)
            check("открыть", helper("open", id=did).get("ok") and f.mounted_ids() == [did])
            try:
                (f.mount_dir(did) / "x").write_text("x")
                check("только чтение", False)
            except OSError:
                check("только чтение", True)
            check("список", [i["name"] for i in f.listdir(did, [])["items"]] == ["DCIM", "empty", "film.mkv"], f.listdir(did, []))
            r = helper("copy", place=did, path=["DCIM"], names=None)
            j = f.read_job()
            down = f.downloads_dir() / "USBTEST"
            check("папка скопирована", r.get("ok") and j["state"] == "done" and (down / "DCIM/Лето 2026/фото 1.jpg").stat().st_size == 3_000_000, (r, j))
            helper("copy", place=did, path=[], names=None)
            j = f.read_job()
            check("весь диск: добавлено недостающее", (j["state"], j["files"], j["skipped"], j["failed"]) == ("done", 1, 1, 0) and (down / "empty").is_dir(), j)
            st = (down / "film.mkv").stat()
            check("владелец и права", (st.st_uid, st.st_mode & 0o777, (down / "DCIM").stat().st_uid) == (OWNER.pw_uid, 0o664, OWNER.pw_uid), oct(st.st_mode))
            check("удаление на сервере", helper("delete", place="downloads", path=[], names=["USBTEST"]).get("ok") and not down.exists())
            busy = open(f.mount_dir(did) / "film.mkv", "rb")
            check("занятый диск не извлекается", helper("eject", id=did).get("error") == "disk_busy")
            busy.close()
            check("извлечь", helper("eject", id=did).get("ok") and not f.mounted_ids())
        sh("losetup", "-d", loop)
        loop = None
        time.sleep(0.3)
        check("диск не изменился", hashlib.sha256(img.read_bytes()).hexdigest() == before)
        sh("mount", "-o", "loop", str(img), str(seed))
        (seed / "slimhub-backup").mkdir()
        sh("umount", str(seed))
        loop = sh("losetup", "-f", "--show", str(img))
        with mock.patch.object(f, "lsblk", tree):
            check("диск с копией Slimhub не открывается", helper("probe", id=did).get("backup") is True
                  and helper("open", id=did).get("error") == "disk_backup" and not f.mounted_ids())
    finally:
        for d in f.mounted_ids():
            subprocess.run(["umount", "-l", str(f.mount_dir(d))])
        if loop:
            subprocess.run(["losetup", "-d", loop])


def main():
    if os.geteuid():
        sys.exit("нужен root")
    with tempfile.TemporaryDirectory(dir="/var/tmp") as tmp:
        t = Path(os.path.realpath(tmp))
        os.chmod(t, 0o755)
        media = t / "media"
        media.mkdir()
        os.chown(media, OWNER.pw_uid, OWNER.pw_gid)
        with mock.patch.object(f.shr, "MEDIA", media), mock.patch.object(f, "RUN_DIR", t / "run"):
            for fs in sys.argv[1:] or MKFS:
                if shutil.which(MKFS[fs][0]):
                    run(fs, t)
                else:
                    print(f"{fs}: пропуск, нет {MKFS[fs][0]}")
    print("ошибок:", check.bad)
    sys.exit(bool(check.bad))


if __name__ == "__main__":
    main()
