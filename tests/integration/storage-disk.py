#!/usr/bin/env python3
"""«Хранилища» на настоящих подключениях: диск (loop-файл с ext4), папка медиатеки, проверки по таймеру, диск, вставленный
заново, копирование на сервер, подложенная ссылка и обрыв связи с облаком (rclone serve webdav вместо облака).

    sudo python3 tests/integration/storage-disk.py

Нужны root, rclone и fuse3. Всё лежит во временном каталоге; настройки сервера, Docker и systemd не трогаются:
службу rclone mount сценарий запускает сам, вместо systemd-run."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if os.geteuid() != 0 or not shutil.which("rclone"):
    sys.exit("нужны root и rclone")
T = Path(tempfile.mkdtemp(prefix="slimhub-storage-"))
for k, d in (("RUN", "run"), ("STATE", "state"), ("TIPI", "tipi"), ("ETC", "etc"), ("BACKUP_CONFIG", "backup.json")):
    os.environ["SLIMHUB_STORAGE_" + k] = str(T / d)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from slimhub import cloudstore as c, storagectl as s  # noqa: E402

procs, loops = {}, []


def sh(*cmd):
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True)


def attach():
    dev = sh("losetup", "-f", "--show", T / "d.img").stdout.strip()
    loops.append(dev)
    return dev


class Runner(s.Runner):
    """Настоящие команды; подменены только udev (сведения о loop-диске), systemd и Docker."""

    def run(self, cmd, **k):
        if cmd[0] == "docker":
            out = "id|jf|jellyfin:migrated|running\n" if cmd[1] == "ps" else json.dumps([{"Source": str(T / "tipi/media/data"), "Destination": "/media/data"}])
            return subprocess.CompletedProcess(cmd, 0, out, "")
        if cmd[0] == "systemd-run":
            unit = next(x.split("=", 1)[1] for x in cmd if x.startswith("--unit="))
            procs[unit] = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {sys.path[0]!r})\n"
                                            f"from slimhub import storagectl as s\nraise SystemExit(s.run_mount({cmd[-1]!r}))"])
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[0] == "systemctl":
            p = procs.get(cmd[-1])
            alive = p is not None and p.poll() is None
            if cmd[1] == "stop" and alive:
                p.send_signal(signal.SIGTERM)
                p.wait(30)
            return subprocess.CompletedProcess(cmd, 0 if cmd[1] != "is-active" or alive else 3, "", "")
        r = super().run(cmd, **k)
        if cmd[0] == "lsblk":
            data = json.loads(r.stdout)
            data["blockdevices"] = [{**x, "type": "disk", "fstype": "ext4", "uuid": uuid} for x in data["blockdevices"] if x["path"] == loops[-1]]
            r.stdout = json.dumps(data)
        return r


def check(name, ok, extra=""):
    print(("ok    " if ok else "ОШИБКА") + " " + name, extra if not ok else "")
    if not ok:
        failed.append(name)


def states():
    return [x["state"] for x in s.cmd_tick({}, r)["libs"]]


def copy(rel, lib="lib-00000001"):
    s.cmd_copy({"lib": lib, "rel": rel, "kind": "movie", "dest": "/media/data/movies"}, r)
    return json.loads((s.RUN / "copy.json").read_text())


failed: list[str] = []
r = Runner()
s.spawn = lambda command, params, unit=None: s.worker(command, params, r)
s.PROBE_OK, s.PROBE_PAUSE = 0, 1
try:
    movies = T / "tipi/media/data/movies"
    movies.mkdir(parents=True)
    os.chown(T / "tipi/media", 1000, 1000)
    (T / "src/films/Matrix").mkdir(parents=True)
    (T / "src/films/Matrix/Matrix.mkv").write_text("from disk")
    (T / "src/films/Matrix/Matrix.srt").write_text("subtitles")
    sh("truncate", "-s", "60M", T / "d.img")
    sh("mkfs.ext4", "-q", "-F", "-d", T / "src", T / "d.img")
    uuid = sh("blkid", "-s", "UUID", "-o", "value", T / "d.img").stdout.strip()
    attach()
    s.cmd_disk_add({"uuid": uuid}, r)
    cfg = s.load()
    cfg["libs"] = [{"id": "lib-00000001", "storage": "disk-" + uuid, "folder": "films", "kind": "movies", "name": "A"}]
    s.save(cfg)
    lib = s.RUN / "lib/lib-00000001"
    check("медиатека на диске не отключается от проверки к проверке", [states() for _ in range(4)] == [["ok"]] * 4)
    check("папка медиатеки читается", os.listdir(lib) == ["Matrix"])
    check("запись на диск закрыта", sh("touch", lib / "x").returncode != 0)

    attach()                                                  # вынули и вставили между проверками: другое устройство, тот же диск
    check("диск, вставленный заново, подключается", states() == ["ok"] and os.listdir(lib) == ["Matrix"])
    check("папка ведёт на новое устройство", os.stat(lib).st_dev == os.stat(loops[-1]).st_rdev)
    check("и остаётся подключённой", states() == ["ok"])

    j = copy("Matrix/Matrix.mkv")
    got = movies / "Matrix/Matrix.mkv"
    check("фильм скопирован и принадлежит владельцу медиатеки", j["state"] == "done" and got.read_text() == "from disk" and got.stat().st_uid == 1000
          and got.parent.stat().st_uid == 1000, j)
    check("точка копирования убрана", not (s.RUN / "copy").exists())
    check("повторное копирование ничего не спрашивает", copy("Matrix/Matrix.mkv")["conflicts"] == 0)
    got.write_text("on the server")
    j = copy("Matrix/Matrix.mkv")
    check("другой файл с тем же именем не тронут", j["conflicts"] == 1 and got.read_text() == "on the server", j)
    b = s.cmd_conflicts({}, r)["batches"][0]
    s.cmd_resolve({"picks": [{"id": b["id"], "all": "both"}]}, r)
    two = movies / "Matrix/Matrix (2).mkv"
    check("оставить оба", got.read_text() == "on the server" and two.read_text() == "from disk" and two.stat().st_uid == 1000)

    shutil.rmtree(movies / "Matrix")
    (T / "victim").mkdir()
    os.symlink(T / "victim", movies / "Matrix")
    j = copy("Matrix/Matrix.mkv")
    check("по ссылке вместо папки фильма не копируем", j["state"] == "error" and not os.listdir(T / "victim"), j)
    os.unlink(movies / "Matrix")
    with s.Into(str(movies), r) as point:                     # ссылка появилась уже во время копирования
        os.symlink(T / "victim", movies / "Later")
        x = sh("rclone", "copy", T / "src/films/Matrix", point / "Later")
        check("ссылка, подложенная во время копирования, не работает", x.returncode != 0 and not os.listdir(T / "victim"))

    port = "18089"
    server = lambda: subprocess.Popen(["rclone", "serve", "webdav", str(T / "src"), "--addr", "127.0.0.1:" + port], stderr=subprocess.DEVNULL)
    dav = server()
    time.sleep(2)
    c.save_cloud("cloud-0123abcd", {"type": "webdav", "url": f"http://127.0.0.1:{port}", "vendor": "other"},
                 {"kind": "webdav", "name": "dav", "path": "", "root": "", "login_ts": time.time()})
    cfg = s.load()
    cfg["libs"].append({"id": "lib-00000002", "storage": "cloud-0123abcd", "folder": "films", "kind": "movies", "name": "B"})
    s.save(cfg)
    states()
    cloud = s.RUN / "lib/lib-00000002"
    for _ in range(20):
        if os.path.ismount(cloud):
            break
        time.sleep(0.5)
    check("облако подключено", states() == ["ok", "ok"] and os.listdir(cloud) == ["Matrix"])
    dav.terminate()
    dav.wait()
    check("обрыв связи: медиатека недоступна, папки нет, диск работает", states() == ["ok", "offline"] and not cloud.exists())
    dav = server()
    time.sleep(2)
    states()
    for _ in range(20):
        if os.path.ismount(cloud):
            break
        time.sleep(0.5)
    check("связь вернулась: подключено само", states() == ["ok", "ok"] and os.listdir(cloud) == ["Matrix"])
    dav.terminate()
finally:
    for p in procs.values():
        if p.poll() is None:
            p.terminate()
            p.wait(30)
    rows = [x.split(" ")[4] for x in Path("/proc/self/mountinfo").read_text().splitlines()]
    for m in sorted((x for x in rows if x.startswith(str(T))), key=len, reverse=True):
        sh("umount", "-l", m)
    for dev in loops:
        sh("losetup", "-d", dev)
    shutil.rmtree(T, ignore_errors=True)
print("не прошло: " + ", ".join(failed) if failed else "всё прошло")
sys.exit(bool(failed))
