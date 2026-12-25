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
from slimhub import conflicts, storages  # noqa: E402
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
        self.cli_out = ""
        self.cli_env = []
        self.cli_local_only = False
        self.jf_running = True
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
            if cmd[1] == "-o" and "bind" in cmd[2]:       # папка медиатеки для копирования: /proc/<pid>/fd/<n>
                self.case.assertIn("nosymfollow", cmd[2])
                os.rmdir(target)
                os.symlink(os.readlink(src), target)
            elif cmd[1] == "--bind":
                self.case.binds[target] = src
                for d in self.disks:                      # lsblk видит и подключения папок диска
                    for ch in d.get("children") or []:
                        if self.case.point.as_posix() in (ch.get("mountpoints") or []):
                            ch["mountpoints"] = [*ch["mountpoints"], target]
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
            for d in self.disks:
                for ch in d.get("children") or []:
                    ch["mountpoints"] = [m for m in ch.get("mountpoints") or [] if m != cmd[-1]] or [None]
            if os.path.islink(cmd[-1]):
                os.unlink(cmd[-1])
        elif cmd[:2] == ["docker", "ps"]:
            out = f"c0ffee|jellyfin_migrated-jellyfin-1|jellyfin:migrated|{'running' if self.jf_running else 'exited'}\n"
        elif cmd[:2] == ["docker", "inspect"]:
            out = json.dumps(self.jf_mounts)
        elif cmd[0].endswith("runtipi-cli"):
            env = Path(cmd[0]).parent / ".env"                # CLI берёт адрес API из .env рядом с собой
            self.cli_env.append(env.read_text() if env.is_file() else None)
            rc, out = self.cli_rc, self.cli_out
            works = rc == 0 and not out
            if self.cli_local_only:                       # как runtipi-cli 4.12 при отключённом кабеле
                if "INTERNAL_IP=127.0.0.1" in (self.cli_env[-1] or ""):
                    works, rc, out = True, 1, "dial tcp 127.0.0.1:5672: connect: connection refused\n"
                else:
                    works, rc, out = False, 0, "✗ Failed\nError: dial tcp 192.168.1.110:80: connect: no route to host\n"
            if works and cmd[2] == "stop":
                self.jf_running = False
            if works and cmd[2] == "start":
                self.jf_running = True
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
        self.cloud_code = None                      # ответ облака на проверку связи
        for k, v in (("MOUNT_WAIT", 0), ("mount_flags", lambda p: ["rw", "nosymfollow"] if os.path.islink(p) else None), ("probe_cloud", lambda cid, r: self.cloud_code)):
            p = mock.patch.object(s, k, v)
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

    def test_runtipi_cli_error_with_exit_code_zero_is_a_failure(self):
        """runtipi-cli 4.x печатает «✗ Failed…» и выходит с 0: это не успех, окно просит перезапустить вручную."""
        self.r.cli_out = "✗ Failed to stop app jellyfin:migrated. See logs/error.log for more details.\n"
        orig = s.run_libadd
        with mock.patch.object(s.time, "sleep", lambda x: None), \
                mock.patch.object(s, "run_libadd", lambda p, r: orig(p, r, wait_manual=0.01)):
            self.add_lib()
        j = self.job()
        self.assertEqual(j["error"]["error"], "jellyfin_restart")
        self.assertTrue(j["steps"][1].get("manual"))

    def test_runtipi_cli_goes_to_api_on_localhost(self):
        """INTERNAL_IP в .env Runtipi недоступен (кабель отключён): CLI запускается из копии с INTERNAL_IP=127.0.0.1."""
        (self.tipi / ".env").write_text("JWT_SECRET=x\nINTERNAL_IP=192.168.1.110\nNGINX_PORT=80\n")
        self.r.cli_local_only = True
        with mock.patch.object(s.time, "sleep", lambda x: None):
            self.add_lib()
        self.assertTrue(self.r.jf_running)
        self.assertFalse(self.job()["steps"][1].get("manual"))
        self.assertEqual(self.job()["state"], "done")
        self.assertTrue(self.r.cli_env)
        self.assertTrue(all(e and "INTERNAL_IP=127.0.0.1" in e and "JWT_SECRET=x" in e for e in self.r.cli_env))
        self.assertIn("INTERNAL_IP=192.168.1.110", (self.tipi / ".env").read_text())     # настоящий .env не тронут
        self.assertFalse([p for p in Path(tempfile.gettempdir()).glob("slimhub-tipi-*") if p.is_dir()])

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

    def test_library_on_disk_stays_connected(self):
        """lsblk показывает и папку медиатеки: это не чужое подключение, диск не отключается при каждой второй проверке."""
        lib = self.add_lib()["id"]
        n = len(self.r.calls)
        for _ in range(3):
            pub = s.cmd_tick({}, self.r)
            self.assertEqual([x["state"] for x in pub["libs"]], ["ok"])
            self.assertIn(str(s.RUN / "lib" / lib), self.mounted)
        self.assertEqual([x for x in self.r.calls[n:] if x[0] in ("mount", "umount")], [])

    def test_disk_inserted_again_between_checks(self):
        lib = self.add_lib()["id"]
        ch = self.r.disks[0]["children"][0]
        ch.update(path="/dev/sdy1", mountpoints=[None])                   # то же UUID, другое устройство, точки остались прежние
        n = len(self.r.calls)
        self.assertEqual([x["state"] for x in s.cmd_tick({}, self.r)["libs"]], ["ok"])
        self.assertIn("/dev/sdy1", next(x for x in self.r.calls[n:] if x[0] == "mount" and x[1] == "-t"))
        self.assertIn(str(s.RUN / "lib" / lib), [x[-1] for x in self.r.calls[n:] if x[:2] == ["mount", "--bind"]])

    def test_backup_disk_is_not_a_storage(self):
        c.write_json(s.BACKUP_CONFIG, {"dests": [{"id": "fs-AAAA-BBBB"}]})
        self.assertEqual(s.cmd_scan({}, self.r)["disks"], [])
        with self.assertRaises(s.StoreError) as e:
            self.add_disk()
        self.assertEqual(e.exception.code, "disk_backup")

    def test_adding_can_be_cancelled_while_waiting_for_jellyfin(self):
        self.r.cli_rc = 1                                     # автоматически Jellyfin не перезапустился: ждём пользователя
        s.cmd_disk_add({"uuid": "AAAA-BBBB"}, self.r)
        waits = []

        def sleep(sec):
            waits.append(sec)
            self.assertLess(len(waits), 5, "отмена не замечена")
            if len(waits) == 2:
                s.cmd_lib_remove({"id": s.load()["libs"][0]["id"]}, self.r)
        with mock.patch.object(s.time, "sleep", sleep):
            s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Кино"}, self.r)
        self.assertEqual((self.job()["state"], s.load()["libs"]), ("cancelled", []))

    def test_storages_move_to_a_new_server_without_logins(self):
        """Список из резервной копии: диски и медиатеки возвращаются, облако просит войти снова."""
        c.save_cloud("cloud-0000000a", {"type": "webdav", "pass": "SECRET"}, {"kind": "webdav", "name": "nas", "path": "p", "root": "", "login_ts": 1})
        c.save_cloud("cloud-0000000b", {"type": "onedrive", "token": "SECRET"}, {"kind": "onedrive", "name": "OneDrive", "path": "q", "root": "", "login_ts": 1})
        s.cmd_disk_add({"uuid": "AAAA-BBBB"}, self.r)
        disk = s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Диск"}, self.r)["id"]
        s.cmd_lib_set({"id": disk, "jf": "0" * 32}, self.r)
        with mock.patch.object(s, "probe_clouds", lambda cfg, r: {}):
            one = s._new_lib({"storage": "cloud-0000000b", "folder": "Кино", "kind": "movies", "name": "Облако"})["id"]
            nas = s._new_lib({"storage": "cloud-0000000a", "folder": "", "kind": "tvshows", "name": "NAS"})["id"]
        s.publish()
        text = s.list_file().read_text(encoding="utf-8")
        self.assertNotIn("SECRET", text)
        self.assertEqual(s.list_file().stat().st_mode & 0o777, 0o600)
        # новый сервер: вошли в OneDrive (из него и восстановили), остального нет
        shutil.rmtree(self.tmp / "etc")
        shutil.rmtree(self.tmp / "run")
        c.save_cloud("cloud-0000000c", {"type": "onedrive"}, {"kind": "onedrive", "name": "OneDrive", "path": "q", "root": "", "login_ts": 1})
        req = {"list": json.loads(text), "dest": "cloud-0000000c"}
        self.assertEqual(s.cmd_import(req, self.r)["added"], 5)
        cfg = s.load()
        self.assertEqual({x["id"]: (x["storage"], x["jf"]) for x in cfg["libs"]},
                         {disk: ("disk-AAAA-BBBB", None), one: ("cloud-0000000c", None), nas: ("cloud-0000000a", None)})
        states = {x["id"]: x["state"] for x in s.cmd_scan({}, self.r)["storages"]}
        self.assertEqual(states["cloud-0000000a"], "login")
        self.assertNotIn("cloud-0000000b", states)
        self.assertEqual([x["id"] for x in c.list_clouds()], ["cloud-0000000c"])         # копиям облако без входа не предлагается
        self.assertEqual(s.lib_state(s.lib_of(cfg, nas))["state"], "login")
        self.assertEqual(s.cmd_import(req, self.r)["added"], 0)                           # второй раз ничего не меняет

    def test_import_checks_the_list(self):
        for bad in ({"disks": [{"uuid": "../x"}]}, {"clouds": [{"id": "../../x", "kind": "webdav", "name": "a"}]},
                    {"libs": [{"id": "../x", "storage": "disk-1", "kind": "movies", "name": "a"}]}):
            self.assertEqual(s.cmd_import({"list": bad}, self.r)["added"], 0)

    def test_busy_leaves_no_library_behind(self):
        self.add_disk()
        c.write_json(s.RUN / "job.json", {"state": "running", "started": time.time()})
        req = {"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Кино"}
        with self.assertRaises(s.StoreError) as e:
            s.cmd_lib_add(req, self.r)
        self.assertEqual((e.exception.code, s.load()["libs"]), ("busy", []))
        (s.RUN / "job.json").unlink()
        s.cmd_lib_add(req, self.r)

    def test_library_removed_during_a_check_does_not_come_back(self):
        lib = self.add_lib()["id"]
        with mock.patch.object(s, "probe_clouds", lambda cfg, r: s.cmd_lib_remove({"id": lib}, r) and {}):
            s.cmd_tick({}, self.r)
        self.assertNotIn(str(s.RUN / "lib" / lib), self.mounted)

    def test_failed_library_does_not_remove_the_main_one(self):
        """У неподключившейся медиатеки нет идентификатора Jellyfin, а называется она так же, как основная."""
        calls, folders = [], [{"Name": "Фильмы", "ItemId": "m" * 32, "Locations": ["/media/data/movies"]}]
        client = mock.Mock(get=lambda *a, **k: folders, call=lambda *a, **k: calls.append(a))
        with mock.patch.object(storages, "jf_client", lambda *a: client), \
                mock.patch.object(storages, "sudo", lambda cfg, a, d=None, timeout=0: s.COMMANDS[a](d or {}, self.r)):
            lid = self.add_lib(name="Фильмы")["id"]
            self.assertTrue(storages.call({}, "lib-remove", {"id": lid})["ok"])
            self.assertEqual(calls, [])
            lid = s.cmd_lib_add({"storage": "disk-AAAA-BBBB", "folder": "Фильмы", "kind": "movies", "name": "Фильмы"}, self.r)["id"]
            folders.append({"Name": "Фильмы2", "ItemId": "s" * 32, "Locations": [f"/media/storage/{lid}"]})     # Jellyfin переименовал
            storages.call({}, "remove", {"id": "disk-AAAA-BBBB"})
            self.assertEqual([x[2]["name"] for x in calls], ["Фильмы2"])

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

    def test_lost_connection_makes_the_library_unavailable(self):
        """rclone mount при обрыве связи не завершается: папку убирает помощник, кэш и запись остаются."""
        cid = self.cloud()
        lid = s.cmd_lib_add({"storage": cid, "folder": "", "kind": "movies", "name": "A"}, self.r)["id"]
        target = s.RUN / "lib" / lid
        target.mkdir(parents=True, exist_ok=True)
        self.mounted.add(str(target))
        cache = s.STATE / "cache" / lid
        cache.mkdir(parents=True)
        self.assertEqual(s.cmd_tick({}, self.r)["libs"][0]["state"], "ok")
        self.cloud_code = "cloud_offline"
        self.assertEqual(s.cmd_tick({}, self.r)["libs"][0]["state"], "ok")          # только что отвечало: не спрашиваем
        with mock.patch.object(s, "PROBE_OK", 0):
            pub = s.cmd_tick({}, self.r)["libs"][0]
            self.assertEqual((pub["state"], pub["code"]), ("offline", "cloud_offline"))
            self.assertNotIn(str(target), self.mounted)
            self.assertIn(["systemctl", "stop", f"slimhub-storage-{lid}.service"], self.r.calls)
            self.assertTrue(cache.is_dir())
            self.cloud_code, n = None, len(self.r.calls)
            s.cmd_tick({}, self.r)                                                  # связь вернулась
            self.assertTrue(any(x[0] == "systemd-run" for x in self.r.calls[n:]))

    def test_cache_moves_without_leaving_the_old_one(self):
        cid = self.cloud()
        lid = s.cmd_lib_add({"storage": cid, "folder": "a", "kind": "movies", "name": "A"}, self.r)["id"]
        old = s.STATE / "cache" / lid
        old.mkdir(parents=True)
        s.cmd_cache({"place": "system", "gb": 10}, self.r)
        self.assertTrue(old.is_dir())
        s.cmd_cache({"place": "media", "gb": 10}, self.r)
        self.assertFalse(old.exists())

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
        self.assertEqual(s.lib_base(s.lib_of(s.load(), lid), s.load(), self.r), str(self.disk / "Фильмы"))
        for bad in ("../x.mkv", ""):
            with self.assertRaises(s.StoreError):
                s.cmd_copy({"lib": lid, "rel": bad, "kind": "movie", "dest": "/media/data/movies"}, self.r)

    def test_shared_folder_is_told_from_the_folder_of_one_movie(self):
        for rels, main, folder, own in (
                (["Matrix.mkv", "Matrix.srt", "poster.jpg", "Subs/ru.srt"], "Matrix.mkv", "Matrix (1999)", True),
                (["Дюна (2021) - 4K.mkv", "Дюна (2021) - 1080p.mkv"], "Дюна (2021) - 4K.mkv", "Дюна (2021)", True),
                (["Дюна cd1.avi", "Дюна cd2.avi"], "Дюна cd1.avi", "Кино", True),
                (["Дюна.mkv", "Дюна-trailer.mp4", "extras/Съёмки.mkv"], "Дюна.mkv", "Дюна", True),
                (["Чужой.mkv", "Чужие.mkv"], "Чужой.mkv", "Боевики", False),
                (["Матрица.mkv", "Матрица 2.mkv"], "Матрица.mkv", "Матрица", False),
                (["Чужой.mkv", "Дюна (2021)/Дюна.mkv"], "Чужой.mkv", "Боевики", False)):
            with self.subTest(rels):
                self.assertEqual(s.own_folder(rels, main, folder), own)

    def test_files_of_one_movie(self):
        rels = ["Матрица.mkv", "Матрица.ru.srt", "Матрица.nfo", "Матрица-poster.jpg", "Матрица-trailer.mp4", "Матрица.Перезагрузка.mkv",
                "Матрица.Перезагрузка.srt", "Матрица 2.mkv", "folder.jpg", "Дюна cd1.avi", "Дюна cd2.avi", "Дюна cd2.srt", "Дюна cd1/x.srt"]
        self.assertEqual(s.companions(rels, "Матрица.mkv"), rels[:5])
        self.assertEqual(s.companions(rels, "Матрица.Перезагрузка.mkv"), rels[5:7])
        self.assertEqual(s.companions(rels, "Дюна cd1.avi"), rels[9:12])

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_only_the_chosen_movie_leaves_a_shared_folder(self):
        box = self.disk / "Фильмы" / "Боевики"
        (box / "Диск" / "BDMV").mkdir(parents=True)
        for n in ("A.mkv", "A.srt", "B.mkv", "Диск/BDMV/index.bdmv"):
            (box / n).write_text(n)
        lid = self.lib()
        out = self.tipi / "media" / "data" / "movies"
        self.assertEqual(self.copy(lid, "Боевики/A.mkv")["state"], "done")
        self.assertEqual(sorted(p.name for p in (out / "A").iterdir()), ["A.mkv", "A.srt"])
        self.assertEqual(self.copy(lid, "Боевики/Диск")["state"], "done")              # фильм-папка (Blu-ray)
        self.assertEqual([str(p.relative_to(out)) for p in out.rglob("*") if p.is_file() and "Диск" in str(p)], ["Диск/BDMV/index.bdmv"])
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["A", "Диск"])

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_copy_with_rclone(self):
        lid = self.lib()
        with mock.patch.object(s, "owner", lambda: (os.getuid(), os.getgid())):
            s.cmd_copy({"lib": lid, "rel": "Alien.mkv", "kind": "movie", "dest": "/media/data/movies", "title": "Alien"}, self.r)
        j = self.job("copy")
        self.assertEqual(j["state"], "done", j)
        out = self.tipi / "media" / "data" / "movies" / "Alien"
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["Alien.mkv", "Alien.ru.srt"])     # без Aliens.mkv

    def copy(self, lid, rel):
        with mock.patch.object(s, "owner", lambda: (os.getuid(), os.getgid())):
            s.cmd_copy({"lib": lid, "rel": rel, "kind": "movie", "dest": "/media/data/movies", "title": "Matrix"}, self.r)
        return self.job("copy")

    def resolve(self, **pick):
        with mock.patch.object(s, "owner", lambda: (os.getuid(), os.getgid())):
            b = s.cmd_conflicts({}, self.r)["batches"][0]
            r = s.cmd_resolve({"picks": [{"id": b["id"], **pick}]}, self.r)
        return r, self.job("copy")

    def clash(self):
        """На сервере уже есть другой Matrix.mkv, а субтитров нет."""
        self.put = self.tipi / "media" / "data" / "movies" / "Matrix (1999)"
        self.put.mkdir()
        (self.put / "Matrix.mkv").write_text("server version")
        (self.disk / "Фильмы" / "Matrix (1999)" / "Matrix.srt").write_text("sub")
        return self.copy(self.lib(), "Matrix (1999)/Matrix.mkv")

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_other_file_with_the_same_name_waits_for_the_user(self):
        j = self.clash()
        self.assertEqual((j["state"], j["conflicts"]), ("done", 1), j)
        self.assertEqual((self.put / "Matrix.mkv").read_text(), "server version")
        self.assertEqual((self.put / "Matrix.srt").read_text(), "sub")
        self.assertEqual(json.loads((s.RUN / "public.json").read_text())["conflicts"], 1)
        with mock.patch.object(storages, "RUN", s.RUN):
            self.assertEqual(storages.hint()["conflicts"], 1)
        b, = s.cmd_conflicts({}, self.r)["batches"]
        self.assertEqual([(x["rel"], x["old"]["size"], x["new"]["size"]) for x in b["items"]], [("Matrix.mkv", 14, 1)])
        self.assertEqual((b["from"], b["to"], b["title"]), ("FILMS", "Matrix (1999)", "Matrix"))

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_user_replaces(self):
        self.clash()
        r, j = self.resolve(all="replace")
        self.assertEqual((r["started"], j["state"], j["kind"]), (True, "done", "resolve"), j)
        self.assertEqual((self.put / "Matrix.mkv").read_text(), "m")
        self.assertEqual(s.pending().count(), 0)
        self.assertEqual(sorted(p.name for p in self.put.iterdir()), ["Matrix.mkv", "Matrix.srt"])     # временных файлов нет
        self.assertEqual(self.copy(s.load()["libs"][0]["id"], "Matrix (1999)/Matrix.mkv")["conflicts"], 0)      # тот же файл: не спрашиваем

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_user_keeps_both_or_the_old_one(self):
        self.clash()
        _, j = self.resolve(choices={"0": "both"})
        self.assertEqual(j["state"], "done", j)
        self.assertEqual({p.name: p.read_text() for p in self.put.iterdir()},
                         {"Matrix.mkv": "server version", "Matrix (2).mkv": "m", "Matrix.srt": "sub"})
        self.copy(s.load()["libs"][0]["id"], "Matrix (1999)/Matrix.mkv")
        s.cmd_remove({"id": "disk-AAAA-BBBB"}, self.r)              # хранилища уже нет: отказаться от замены всё равно можно
        self.assertEqual(self.resolve(all="keep")[0], {"ok": True, "started": False})
        self.assertEqual(((self.put / "Matrix.mkv").read_text(), s.pending().count()), ("server version", 0))

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_failed_replacement_keeps_the_old_file_and_the_question(self):
        self.clash()
        (self.disk / "Фильмы" / "Matrix (1999)" / "Matrix.mkv").unlink()
        _, j = self.resolve(all="replace")
        self.assertEqual(j["state"], "error")
        self.assertEqual(((self.put / "Matrix.mkv").read_text(), s.pending().count()), ("server version", 1))

    @unittest.skipUnless(shutil.which("rclone"), "нужен rclone")
    def test_link_with_the_name_of_the_movie_is_refused(self):
        lid, victim = self.lib(), self.tmp / "victim"
        victim.mkdir()
        os.symlink(victim, self.tipi / "media" / "data" / "movies" / "Matrix (1999)")
        j = self.copy(lid, "Matrix (1999)/Matrix.mkv")
        self.assertEqual((j["state"], j["error"]["error"]), ("error", "unsafe_link"))
        self.assertEqual(list(victim.iterdir()), [])


class TestPicks(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = conflicts.Store(Path(d.name) / "x" / "conflicts.json")
        f = {"size": 1, "mtime": 1}
        self.b = self.store.add({"a": 1}, [{"rel": "1", "new": f, "old": f}, {"rel": "2", "new": f, "old": {**f, "dir": True}}])

    def test_picked(self):
        pick = lambda **k: [(x["rel"], ch) for _, rows in conflicts.picked(self.store, [{"id": self.b["id"], **k}]) for x, ch in rows]
        self.assertEqual(pick(all="replace"), [("1", "replace")])           # папку файлом не заменяем
        self.assertEqual(pick(all="both", choices={"0": "keep"}), [("1", "keep"), ("2", "both")])
        self.assertEqual(pick(choices={}), [])
        for bad in ("x", [], [1], [{"id": "z", "all": "delete"}], [{"id": "z", "choices": ["keep"]}]):
            with self.assertRaises(ValueError, msg=bad):
                conflicts.picked(self.store, bad)

    def test_store(self):
        self.assertEqual(self.store.count(), 2)
        f = {"size": 5, "mtime": 9}
        self.store.add({"a": 1}, [{"rel": "1", "new": f, "old": f}])          # то же копирование ещё раз — без повторов
        self.assertEqual(self.store.count(), 2)
        self.store.settle(self.b["id"], [1])
        self.assertEqual([x["rel"] for b in self.store.batches() for x in b["items"]], ["1"])
        self.assertTrue(conflicts.same({"size": 1, "mtime": 10}, {"size": 1, "mtime": 11.9}))
        self.assertFalse(conflicts.same({"size": 1, "mtime": 10}, {"size": 1, "mtime": 13}))


class TestInstall(unittest.TestCase):
    def test_sudoers_match_client(self):
        root = Path(__file__).resolve().parents[1]
        import re
        rules = set(re.findall(r"/usr/local/sbin/slimhub-storage ([a-z-]+)", (root / "system/storage/sudoers").read_text(encoding="utf-8")))
        self.assertEqual(rules, set(storages.ACTIONS))
        self.assertLessEqual(rules, set(s.COMMANDS))
        sh = (root / "install.sh").read_text(encoding="utf-8")
        for lib in ("storage", "files"):
            self.assertIn(f"/usr/local/lib/slimhub-{lib}/conflicts.py", sh)

    def test_errors_have_texts(self):
        import re
        root = Path(__file__).resolve().parents[1] / "slimhub"
        codes = set(re.findall(r'StoreError\("([a-z_]+)"', (root / "storagectl.py").read_text(encoding="utf-8")))
        for lang in ("ru", "en", "de"):
            cat = json.loads((root / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual([x for x in codes if f"storage.err.{x}" not in cat and f"backup.err.{x}" not in cat], [], lang)


if __name__ == "__main__":
    unittest.main()
