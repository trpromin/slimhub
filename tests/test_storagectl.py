"""«Хранилища»: помощник slimhub-storage (slimhub/storagectl.py) на подставных командах — диски, медиатеки, Jellyfin,
копирование в основную медиатеку и перенос входов в облака из прежних версий."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import cloudstore as c  # noqa: E402
from slimhub import storagectl as s  # noqa: E402


class FakeRunner(c.Runner):
    """lsblk, mount, umount, docker, systemctl, systemd-run и runtipi-cli — записываются и отвечают из теста."""

    def __init__(self, case):
        self.case = case
        self.calls = []
        self.disks = [{"name": "sdz", "type": "disk", "tran": "usb", "vendor": "Sam", "model": "T7", "children": [
            {"name": "sdz1", "path": "/dev/sdz1", "type": "part", "size": 10 ** 12, "fstype": "exfat", "uuid": "AAAA-BBBB",
             "label": "FILMS", "mountpoints": [None]}]},
            {"name": "sda", "type": "disk", "tran": "sata", "children": [
                {"name": "sda1", "path": "/dev/sda1", "type": "part", "fstype": "ext4", "uuid": "root-uuid", "mountpoints": ["/"]}]}]
        self.jf_mounts = [{"Source": "/opt/runtipi/media/data", "Destination": "/media/data"}]
        self.cli_rc = 0
        self.active = set()

    def run(self, cmd, check=True, timeout=600, input=None, env=None):
        if cmd[0] == "rclone":                            # настоящий rclone (копирование между папками)
            return super().run(cmd, check=check, timeout=timeout, input=input, env=env)
        self.calls.append(cmd)
        out, rc = "", 0
        if cmd[0] == "lsblk":
            out = json.dumps({"blockdevices": self.disks})
        elif cmd[0] == "mount":
            target = cmd[-1]
            src = cmd[-2]
            self.case.mounted.add(target)
            if cmd[1] == "--bind":
                self.case.binds[target] = src
            else:
                self.case.devices[target] = src
                os.rmdir(target)                          # «подключение» диска — ссылка на его папку
                os.symlink(self.case.disk, target)
                for d in self.disks:                      # lsblk видит точку подключения
                    for ch in d.get("children") or []:
                        if ch.get("path") == src:
                            ch["mountpoints"] = [target]
        elif cmd[0] == "umount":
            self.case.mounted.discard(cmd[-1])
            if os.path.islink(cmd[-1]):
                os.unlink(cmd[-1])
        elif cmd[:2] == ["docker", "ps"]:
            out = "c0ffee|jellyfin_migrated-jellyfin-1|jellyfin:migrated|running\n"
        elif cmd[:2] == ["docker", "inspect"]:
            out = json.dumps(self.jf_mounts)
        elif cmd[0].endswith("runtipi-cli"):
            rc = self.cli_rc
            if rc == 0 and cmd[2] == "start":
                self.jf_mounts = self.jf_mounts + [{"Source": str(s.RUN / "lib"), "Destination": "/media/storage", "Propagation": "rslave"}]
        elif cmd[0] == "systemctl" and cmd[1] == "is-active":
            rc = 0 if cmd[-1] in self.active else 3
        elif cmd[0] == "systemd-run":
            unit = next(x.split("=", 1)[1] for x in cmd if x.startswith("--unit="))
            self.active.add(unit)
        elif cmd[0] == "systemctl" and cmd[1] == "stop":
            self.active.discard(cmd[-1])
        return subprocess.CompletedProcess(cmd, rc, out, "")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slimhub-st-"))
        t = self.tmp
        self.addCleanup(shutil.rmtree, t, True)
        self.tipi = t / "runtipi"
        (self.tipi / "media" / "data" / "movies").mkdir(parents=True)
        (self.tipi / "runtipi-cli").write_text("")
        for mod, k, v in ((s, "RUN", t / "run"), (s, "STATE", t / "state"), (s, "TIPI", self.tipi),
                          (s, "BACKUP_CONFIG", t / "backup" / "config.json"), (c, "ETC", t / "etc")):
            p = mock.patch.object(mod, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.mounted, self.binds, self.devices = set(), {}, {}
        p = mock.patch.object(s.os.path, "ismount", lambda path: str(path) in self.mounted)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(s, "spawn", lambda command, params, unit=None: s.worker(command, params, self.r))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(s, "MOUNT_WAIT", 0)
        p.start()
        self.addCleanup(p.stop)
        self.r = FakeRunner(self)
        self.r.jf_mounts = [{"Source": str(self.tipi / "media" / "data"), "Destination": "/media/data"}]
        # «диск» — обычная папка: туда смотрит подключение, папки создаёт тест
        self.disk = t / "disk"
        (self.disk / "Фильмы" / "Matrix (1999)").mkdir(parents=True)
        (self.disk / "Фильмы" / "Matrix (1999)" / "Matrix.mkv").write_text("m")
        (self.disk / "System Volume Information").mkdir()
        (self.disk / "Фильмы" / "Alien.mkv").write_text("a")
        (self.disk / "Фильмы" / "Alien.ru.srt").write_text("s")
        (self.disk / "Фильмы" / "Aliens.mkv").write_text("x")
        self.disk = Path(os.path.realpath(self.disk))
        self.point = s.RUN / "disk" / "AAAA-BBBB"

    def add_disk(self):
        return s.cmd_disk_add({"uuid": "AAAA-BBBB"}, self.r)

    def job(self, name="job"):
        return json.loads((s.RUN / f"{name}.json").read_text())


class TestDisks(Case):
    def test_only_free_disks_are_offered(self):
        scan = s.cmd_scan({}, self.r)
        self.assertEqual([d["uuid"] for d in scan["disks"]], ["AAAA-BBBB"])          # системный диск не предлагается
        self.assertEqual(scan["disks"][0]["name"], "FILMS")
        self.assertEqual(scan["storages"], [])

    def test_disk_is_mounted_read_only_with_media_owner(self):
        r = self.add_disk()
        self.assertEqual((r["id"], r["name"]), ("disk-AAAA-BBBB", "FILMS"))
        m = next(x for x in self.r.calls if x[0] == "mount")
        self.assertIn("ro,nosuid,nodev,noexec", m[m.index("-o") + 1])
        st = s.cmd_scan({}, self.r)["storages"]
        self.assertEqual([(x["id"], x["state"]) for x in st], [("disk-AAAA-BBBB", "ok")])
        with self.assertRaises(s.StoreError) as e:
            self.add_disk()
        self.assertEqual(e.exception.code, "storage_exists")

    def test_browse_hides_service_folders_and_stays_inside(self):
        self.add_disk()
        self.assertEqual(s.cmd_browse({"id": "disk-AAAA-BBBB", "path": ""}, self.r)["dirs"], ["Фильмы"])
        self.assertEqual(s.cmd_browse({"id": "disk-AAAA-BBBB", "path": "Фильмы"}, self.r)["dirs"], ["Matrix (1999)"])
        for bad in ("../etc", "Фильмы/../../x", "нет такой"):
            with self.assertRaises(s.StoreError, msg=bad):
                s.cmd_browse({"id": "disk-AAAA-BBBB", "path": bad}, self.r)
        os.symlink(self.tmp, self.disk / "out")
        with self.assertRaises(s.StoreError):
            s.cmd_browse({"id": "disk-AAAA-BBBB", "path": "out"}, self.r)


class TestLibraries(Case):
    def add_lib(self, **kw):
        self.add_disk()
        return s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Фильмы с диска", **kw}, self.r)

    def test_first_library_restarts_jellyfin_with_the_volume(self):
        r = self.add_lib()
        lib = r["id"]
        self.assertEqual(r["path"], f"/media/storage/{lib}")
        j = self.job()
        self.assertEqual(j["state"], "done", j)
        self.assertEqual([(x["id"], x["status"]) for x in j["steps"]], [("mount", "ok"), ("jellyfin", "ok")])
        self.assertTrue(j["steps"][1].get("restart"))
        self.assertEqual(self.binds[str(s.RUN / "lib" / lib)], str(self.disk / "Фильмы"))
        uc = (self.tipi / "user-config" / "migrated" / "jellyfin" / "docker-compose.yml").read_text()
        self.assertIn("slimhub-managed", uc)
        self.assertIn("/run/slimhub-storage/lib:/media/storage:ro,rslave", uc)
        self.assertEqual([x[1:] for x in self.r.calls if x[0].endswith("runtipi-cli")],
                         [["app", "stop", "jellyfin:migrated"], ["app", "start", "jellyfin:migrated"]])
        pub = json.loads((s.RUN / "public.json").read_text())
        self.assertEqual([(x["id"], x["state"], x["storageName"]) for x in pub["libs"]], [(lib, "ok", "FILMS")])
        # вторая медиатека: том уже есть — без перезапуска
        n = len([x for x in self.r.calls if x[0].endswith("runtipi-cli")])
        s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы/Matrix (1999)", "kind": "movies", "name": "Матрица"}, self.r)
        self.assertEqual(self.job()["state"], "done")
        self.assertFalse(self.job()["steps"][1].get("restart"))
        self.assertEqual(len([x for x in self.r.calls if x[0].endswith("runtipi-cli")]), n)

    def test_own_user_config_is_not_touched(self):
        uc = self.tipi / "user-config" / "migrated" / "jellyfin" / "docker-compose.yml"
        uc.parent.mkdir(parents=True)
        uc.write_text("services:\n  jellyfin:\n    environment: [X=1]\n")
        self.add_lib()
        self.assertEqual(self.job()["error"]["error"], "jellyfin_custom")
        self.assertEqual(uc.read_text(), "services:\n  jellyfin:\n    environment: [X=1]\n")

    def test_runtipi_cli_failure_waits_for_manual_restart(self):
        self.r.cli_rc = 1
        orig = s.run_libadd
        with mock.patch.object(s.time, "sleep", lambda x: None), \
                mock.patch.object(s, "run_libadd", lambda p, r: orig(p, r, wait_manual=0.01)):
            self.add_lib()
        j = self.job()
        self.assertEqual(j["error"]["error"], "jellyfin_restart")
        self.assertTrue(j["steps"][1].get("manual"))

    def test_names_and_folders_are_checked(self):
        self.add_lib()
        for bad, code in (({"name": "фильмы С ДИСКА", "folder": "Фильмы/Matrix (1999)"}, "lib_exists"),
                          ({"name": "Другое", "folder": "Фильмы"}, "lib_same_folder"),
                          ({"name": "x" * 61, "folder": "a"}, "bad_name"),
                          ({"name": "Ок", "folder": "../a"}, "bad_path"),
                          ({"name": "Ок", "folder": "a", "kind": "music"}, "bad_request")):
            with self.assertRaises(s.StoreError, msg=bad) as e:
                s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "kind": "movies", **bad}, self.r)
            self.assertEqual(e.exception.code, code)

    def test_pulled_out_disk_makes_the_library_folder_disappear(self):
        lib = self.add_lib()["id"]
        target = str(s.RUN / "lib" / lib)
        self.assertIn(target, self.mounted)
        self.r.disks = self.r.disks[1:]                                   # диск вынули
        pub = s.cmd_ensure({}, self.r)
        self.assertEqual([(x["state"], x.get("code")) for x in pub["libs"]], [("offline", "disk_gone")])
        self.assertNotIn(target, self.mounted)
        self.assertIn(["umount", "-l", str(self.point)], self.r.calls)

    def test_remove(self):
        lib = self.add_lib()["id"]
        s.cmd_lib_set({"id": lib, "jf": "0123456789abcdef0123456789abcdef"}, self.r)
        s.BACKUP_CONFIG.parent.mkdir(parents=True)
        s.BACKUP_CONFIG.write_text(json.dumps({"dests": [{"id": "disk-AAAA-BBBB"}]}))
        with self.assertRaises(s.StoreError) as e:
            s.cmd_remove({"id": "disk-AAAA-BBBB"}, self.r)
        self.assertEqual(e.exception.code, "storage_in_backup")
        s.BACKUP_CONFIG.write_text(json.dumps({"dests": []}))
        r = s.cmd_remove({"id": "disk-AAAA-BBBB"}, self.r)
        self.assertEqual(r["removed"], [{"id": lib, "jf": "0123456789abcdef0123456789abcdef", "name": "Фильмы с диска"}])
        self.assertEqual(s.load()["libs"], [])
        self.assertNotIn(str(s.RUN / "lib" / lib), self.mounted)


class TestClouds(Case):
    def cloud(self, cid="cloud-0123abcd", kind="webdav"):
        c.save_cloud(cid, {"type": "webdav", "url": "https://x", "user": "u", "pass": "p"},
                     {"kind": kind, "name": "x", "path": "slimhub-backup", "root": "", "login_ts": time.time() - 10})
        return cid

    def test_cloud_library_runs_as_a_systemd_service(self):
        cid = self.cloud()
        lib = s.cmd_lib_add({"storage": cid, "folder": "Видео/Кино", "kind": "movies", "name": "Облако"}, self.r)["id"]
        run = next(x for x in self.r.calls if x[0] == "systemd-run")
        self.assertIn(f"--unit=slimhub-storage-{lib}.service", run)
        self.assertEqual(run[-3:], [s.HELPER, "_mount", lib])
        # rclone монтирует только чтение, с кэшем и владельцем медиатеки
        cmd = s.mount_command(s.lib_of(s.load(), lib), s.load(), c.cloud_info(cid))
        self.assertEqual(cmd[:4], ["rclone", "mount", "cloud:Видео/Кино", str(s.RUN / "lib" / lib)])
        for flag in ("--read-only", "--allow-other", "--vfs-cache-mode"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--vfs-cache-max-size") + 1], "15G")
        self.assertEqual(cmd[cmd.index("--cache-dir") + 1], str(s.STATE / "cache" / lib))
        # служба ещё не подключила облако: задача ждёт и сообщает об ошибке, а не висит
        self.assertEqual(self.job()["error"]["error"], "mount_failed")
        # уже работающую службу второй раз не запускают
        n = len([x for x in self.r.calls if x[0] == "systemd-run"])
        s.cmd_ensure({}, self.r)
        self.assertEqual(len([x for x in self.r.calls if x[0] == "systemd-run"]), n)

    def test_rejected_login_waits_for_a_new_login(self):
        cid = self.cloud()
        lib = s.cmd_lib_add({"storage": cid, "folder": "", "kind": "tvshows", "name": "Сериалы"}, self.r)["id"]
        self.r.active.clear()
        s.set_state(lib, "login", "cloud_login")
        n = len([x for x in self.r.calls if x[0] == "systemd-run"])
        s.cmd_ensure({}, self.r)
        self.assertEqual(len([x for x in self.r.calls if x[0] == "systemd-run"]), n)       # не долбим облако
        c.update_cloud(cid, login_ts=time.time() + 1)                                         # вошли снова
        s.cmd_ensure({}, self.r)
        self.assertEqual(len([x for x in self.r.calls if x[0] == "systemd-run"]), n + 1)

    def test_cache_size_is_shared_between_cloud_libraries(self):
        cid = self.cloud()
        s.cmd_cache({"place": "media", "gb": 20}, self.r)
        a = s.cmd_lib_add({"storage": cid, "folder": "a", "kind": "movies", "name": "A"}, self.r)["id"]
        s.cmd_lib_add({"storage": cid, "folder": "b", "kind": "movies", "name": "B"}, self.r)
        cfg = s.load()
        cmd = s.mount_command(s.lib_of(cfg, a), cfg, c.cloud_info(cid))
        self.assertEqual(cmd[cmd.index("--vfs-cache-max-size") + 1], "10G")
        self.assertEqual(cmd[cmd.index("--cache-dir") + 1], str(self.tipi / "media" / ".slimhub-storage-cache" / a))
        with self.assertRaises(s.StoreError):
            s.cmd_cache({"place": "media", "gb": 12}, self.r)

    def test_old_logins_move_from_the_backup_helper(self):
        old = self.tmp / "old"
        (old / "clouds").mkdir(parents=True)
        (old / "clouds" / "cloud-0123abcd.conf").write_text(f"[cloud]\ntype = sftp\nknown_hosts_file = {old}/clouds/cloud-0123abcd.hosts\n")
        (old / "clouds" / "cloud-0123abcd.json").write_text('{"kind": "sftp", "name": "nas", "path": "slimhub-backup"}')
        (old / "clouds" / "cloud-0123abcd.hosts").write_text("nas ssh-ed25519 AAAA")
        (old / "cloud-keys.json").write_text('{"yandex": {"client_id": "abcdefgh"}}')
        c.migrate(old)
        self.assertEqual([x["id"] for x in c.list_clouds()], ["cloud-0123abcd"])
        self.assertIn(f"known_hosts_file = {c.ETC}/clouds/cloud-0123abcd.hosts", c.cloud_file("cloud-0123abcd", "conf").read_text())
        self.assertEqual(c.read_json(c.ETC / "cloud-keys.json"), {"yandex": {"client_id": "abcdefgh"}})
        self.assertEqual(list((old / "clouds").glob("*")), [])
        self.assertEqual(oct(os.stat(c.cloud_file("cloud-0123abcd", "conf")).st_mode & 0o777), "0o600")
        c.migrate(old)                                                       # второй раз — ничего


class TestCopy(Case):
    def lib(self):
        s.cmd_disk_add({"uuid": "AAAA-BBBB"}, self.r)
        return s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Диск"}, self.r)["id"]

    def test_target_must_be_inside_the_server_library(self):
        self.assertEqual(s.host_path("/media/data/movies", self.r), Path(os.path.realpath(self.tipi / "media" / "data" / "movies")))
        for bad in ("/media/data/../../etc", "/etc", "/media/data/нет"):
            with self.assertRaises(s.StoreError, msg=bad):
                s.host_path(bad, self.r)

    def test_movie_in_a_folder_is_copied_with_the_folder_and_alone_with_its_subtitles(self):
        lid = self.lib()
        cfg = s.load()
        lib = s.lib_of(cfg, lid)
        src, files, name, _ = s.copy_plan(lib, "Matrix (1999)/Matrix.mkv", "movie", cfg, self.r)
        self.assertEqual((src, files, name), (str(self.disk / "Фильмы" / "Matrix (1999)"), [], "Matrix (1999)"))
        src, files, name, extra = s.copy_plan(lib, "Alien.mkv", "movie", cfg, self.r)
        self.assertEqual((src, files, name, extra), (str(self.disk / "Фильмы"), ["Alien.mkv"], "Alien", {"stem": "Alien"}))
        for bad in ("../x.mkv", ""):
            with self.assertRaises(s.StoreError):
                s.cmd_copy({"lib": lid, "rel": bad, "kind": "movie", "dest": "/media/data/movies"}, self.r)

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_copy_with_rclone(self):
        lid = self.lib()
        with mock.patch.object(s, "owner", lambda: (os.getuid(), os.getgid())):
            s.cmd_copy({"lib": lid, "rel": "Alien.mkv", "kind": "movie", "dest": "/media/data/movies", "title": "Alien"}, self.r)
        j = self.job("copy")
        self.assertEqual(j["state"], "done", j)
        out = self.tipi / "media" / "data" / "movies" / "Alien"
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["Alien.mkv", "Alien.ru.srt"])     # без Aliens.mkv


if __name__ == "__main__":
    unittest.main()
