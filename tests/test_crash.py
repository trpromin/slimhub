"""Сбой питания, выключение сервера и поломка диска посреди копии и восстановления (slimhub/backupctl.py).

«Сбой питания» — дочерний процесс, который обрывается через os._exit в нужном месте: блоки finally не выполняются, на диске
остаётся ровно то, что успело записаться. Затем проверяется, что сделает расписание после включения."""
import datetime as dt
import errno
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import backupctl as b  # noqa: E402
from tests import test_backupcloud as clouds  # noqa: E402
from tests.test_backupctl import Case, FakeRunner, put  # noqa: E402

USB = "fs-aaaa-bbbb"
NO_DOCKER = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"


class DockerRunner(FakeRunner):
    """docker start отвечает так, как задал тест: {контейнер: сообщение об ошибке}."""

    def __init__(self, usb, **kw):
        super().__init__(usb, **kw)
        self.broken = {}

    def run(self, cmd, check=True, timeout=600, input=None, env=None):
        r = super().run(cmd, check=check, timeout=timeout, input=input, env=env)
        why = self.broken.get(cmd[-1], self.broken.get("*")) if cmd[:2] == ["docker", "start"] else None
        return subprocess.CompletedProcess(cmd, 1, "", why) if why else r

    def started(self):
        out = [c[-1] for c in self.calls if c[:2] == ["docker", "start"]]
        self.calls.clear()
        return out


def power_loss(fn) -> int:
    """Выполнить fn в дочернем процессе; код выхода 99 — оборвался там, где задумано."""
    pid = os.fork()
    if not pid:
        try:
            fn()
        except BaseException:  # noqa: BLE001
            os._exit(1)
        os._exit(0)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


@unittest.skipUnless(hasattr(os, "fork"), "нужен Linux")
class TestAppsComeBack(Case):
    def runner(self):
        return DockerRunner(self.usb, containers=("db|immich-db|true|/x", "app|immich|true|/x"))

    def test_docker_was_down_apps_start_later(self):
        r = self.runner()
        b.stop_apps(r)
        r.broken = {"*": NO_DOCKER}
        r.calls.clear()
        self.assertEqual(b.start_apps(r), ["db", "app"])
        self.assertEqual(r.started(), ["db"])                    # Docker не отвечает: остальные не перебираем
        for _ in range(b.START_TRIES * 2):
            b.recover(r)                                         # выключенный Docker попытки не расходует
        r.broken = {}
        r.calls.clear()
        b.recover(r)
        self.assertEqual(r.started(), ["db", "app"])
        b.recover(r)
        self.assertEqual(r.started(), [])

    def test_one_broken_app_does_not_hold_others_and_is_given_up(self):
        r = self.runner()
        b.stop_apps(r)
        r.broken = {"app": "Error response from daemon: port is already allocated"}
        r.calls.clear()
        b.recover(r)
        self.assertEqual(r.started(), ["db", "app"])
        n = 1
        while b._stopped()["containers"]:
            b.recover(r)
            n += 1
        self.assertEqual(n, b.START_TRIES)

    def test_removed_app_is_forgotten_and_unstarted_survive_the_next_copy(self):
        r = self.runner()
        b.stop_apps(r)
        r.broken = {"db": "Error response from daemon: No such container: db", "app": "port is already allocated"}
        self.assertEqual(b.start_apps(r), ["app"])
        r.containers = ["db2|other-db|true|/x"]
        b.stop_apps(r)
        self.assertEqual(b._stopped()["containers"], ["app", "db2"])


@unittest.skipUnless(shutil.which("restic") and hasattr(os, "fork"), "нет restic")
class TestDiskTrouble(Case):
    def tick(self, r):
        with mock.patch.object(b, "busy", lambda _r: None):
            return b.cmd_tick({}, r)

    def test_broken_disk_does_not_stop_apps_every_five_minutes(self):
        self.fill()
        _, r = self.configure({"sys": "daily"})
        with mock.patch.object(b, "repo_path", side_effect=OSError(errno.EIO, "Input/output error")):
            for _ in range(4):
                self.tick(r)
        self.assertEqual(len([c for c in r.calls if c[:2] == ["docker", "stop"]]), 1)
        self.assertEqual(b.load_status()["dests"][USB]["error"]["code"], "dest_io")
        self.assertEqual(self.job()["state"], "error")

    def test_docker_that_does_not_stop_is_not_asked_every_five_minutes(self):
        self.fill()
        _, r = self.configure({"sys": "daily"})
        with mock.patch.object(b, "stop_apps", side_effect=b.BackupError("command_timeout", command="docker")) as stop:
            for _ in range(3):
                try:
                    self.tick(r)
                except b.BackupError:
                    pass
        self.assertEqual(stop.call_count, 1)
        self.assertEqual(b.load_status()["dests"][USB]["error"]["code"], "command_timeout")

    def backup_with_errors(self, r, bad: list, seen=lambda s: s):
        """restic настоящий, а «не прочиталось» (код 3) добавлено к его ответу."""
        orig = b.Restic.__call__

        def call(me, *args, **kw):
            res = orig(me, *args, **kw)
            if args[0] != "backup":
                return res
            rows = "".join('{"message_type":"error","error":{},"during":"archival","item":%s}\n' % b.json.dumps(str(p)) for p in bad)
            return subprocess.CompletedProcess(args, 3, seen(res.stdout), rows)
        with mock.patch.object(b.Restic, "__call__", call):
            return b.run_backup(b.load_config(), [(USB, "photo")], r)

    def snaps(self, r):
        with b.Place(USB, r) as p:
            return p.restic().snapshots()

    def test_unreadable_file_is_an_error_but_vanished_is_not(self):
        self.fill()
        _, r = self.configure({"photo": "daily"})
        images = self.tipi / "media" / "data" / "images"
        self.assertEqual(self.backup_with_errors(r, [images / "уже удалён.jpg", images / "a.jpg"])["errors"], {})
        orig_open = open

        def bad_open(p, *a, **k):
            if str(p).endswith("a.jpg"):
                raise OSError(errno.EIO, "Input/output error")
            return orig_open(p, *a, **k)
        with mock.patch.object(b, "open", bad_open, create=True):
            res = self.backup_with_errors(r, [images / "a.jpg"])
        self.assertEqual((res["errors"], res["done"]), ({USB: "read_error"}, []))
        self.assertEqual(b.load_status()["dests"][USB]["error"]["item"], str(images / "a.jpg"))
        self.assertEqual(len(self.snaps(r)), 2)                                  # один файл из многих: снимок пригодится

    def test_copy_of_a_lost_disk_is_removed(self):
        self.fill()
        _, r = self.configure({"photo": "daily"})
        b.run_backup(b.load_config(), [(USB, "photo")], r)
        good = [s["id"] for s in self.snaps(r)]
        with mock.patch.object(b, "unreadable", lambda paths: paths[0]):
            self.backup_with_errors(r, ["/x"], lambda out: out.replace('"total_bytes_processed":7', '"total_bytes_processed":1'))
        self.assertEqual([s["id"] for s in self.snaps(r)], good)

    def test_group_without_folders_waits_for_its_day(self):
        self.fill()
        _, r = self.configure({"music": "weekly"})
        self.assertEqual(self.tick(r)["ran"], [[USB, "music"]])
        self.assertEqual(self.tick(r)["skipped"], "not_due")
        self.assertNotIn("music", b.load_status()["dests"][USB]["last"])

    def test_killed_background_does_not_look_running_forever(self):
        _, r = self.configure({"sys": "daily"})
        b.save_status({"dests": {USB: {"last": {"sys": time.time()}}}})
        j = b.Job("backup", ["check"], [{"id": "files:photo:x"}])
        j.background({})
        j.step("files:photo:x")
        self.tick(r)
        self.assertEqual((self.job()["state"], self.job()["bgActive"], self.job()["error"]["error"]), ("error", False, "interrupted"))

    def test_window_changes_survive_a_running_copy(self):
        self.fill()
        _, r = self.configure({"photo": "daily"})
        orig = b.Restic.backup

        def backup(me, *a, **k):
            b.new_schedule()                                     # пользователь меняет расписание, пока идёт копия
            return orig(me, *a, **k)
        with mock.patch.object(b.Restic, "backup", backup):
            b.run_backup(b.load_config(), [(USB, "photo")], r)
        self.assertGreater(b.load_status().get("since", 0), 0)


@unittest.skipUnless(shutil.which("restic") and hasattr(os, "fork"), "нет restic")
class TestRestoreCrash(Case):
    def setUp(self):
        super().setUp()
        self.fill()
        _, self.r = self.configure({"sys": "daily"})
        b.run_backup(b.load_config(), [(USB, "sys")], self.r)
        self.when = b.cmd_open({"dest": USB}, self.r)["dates"][0]["run"]
        for f, text in self.files("v2").items():
            f.write_text(text)
        (self.tipi / "VERSION").write_text("новый файл, в копии его нет")

    def files(self, v):
        apps = self.tipi / "app-data" / "migrated"
        return {self.tipi / ".env": "SECRET=" + v[1:], apps / "immich/data/db/base": "db-" + v, apps / "jellyfin/data/cfg": "jf-" + v}

    def restore(self):
        with self.foreground(self.r):
            b.cmd_restore({"dest": USB, "run": self.when, "mode": "apps"}, self.r)

    def check(self, v):
        self.assertEqual({f: f.read_text() for f in self.files(v) if f.exists()}, self.files(v))
        self.assertTrue((self.tipi / "VERSION").exists())

    def crash_at(self, n, how):
        seen, move = [0], b._move

        def broken(src, dst):
            seen[0] += 1
            if seen[0] == n:
                how()
            return move(src, dst)
        return mock.patch.object(b, "_move", broken)

    def test_power_loss_at_any_step_brings_the_old_state_back(self):
        points = 0
        for n in range(1, 40):
            with self.crash_at(n, lambda: os._exit(99)):
                code = power_loss(self.restore)
            if code == 0:
                break
            self.assertEqual(code, 99)
            points += 1
            shutil.rmtree(b.RUN)                                 # /run после перезагрузки пуст
            self.r.calls.clear()
            b.recover(self.r)
            self.check("v2")
            self.assertIn(["docker", "start", "app1"], self.r.calls)
            self.assertEqual((self.job()["kind"], self.job()["error"]["error"]), ("restore", "interrupted"))
            self.assertFalse(b.journal_file().exists())
            self.assertFalse((self.tipi / ".slimhub-restore").exists())
        self.assertGreater(points, 5)                            # оборвали на каждом шаге замены
        self.check("v1")                                         # последний проход дошёл до конца

    def test_error_in_the_middle_brings_the_old_state_back(self):
        def full():
            raise OSError(errno.ENOSPC, "No space left on device")
        with self.crash_at(4, full), self.assertRaises(OSError):
            self.restore()
        self.check("v2")
        self.assertEqual(self.job()["error"]["error"], "no_space")
        self.assertIn(["docker", "start", "app1"], self.r.calls)
        self.assertFalse(b.journal_file().exists())
        self.restore()
        self.check("v1")

    def test_apps_wait_until_the_old_state_is_back(self):
        with self.crash_at(4, lambda: os._exit(99)):
            self.assertEqual(power_loss(self.restore), 99)
        self.r.calls.clear()
        with mock.patch.object(b, "_remove", side_effect=OSError(errno.EROFS, "Read-only file system")):
            b.recover(self.r)
            self.assertNotIn(["docker", "start", "app1"], self.r.calls)
        b.recover(self.r)
        self.check("v2")
        self.assertIn(["docker", "start", "app1"], self.r.calls)

    def test_move_to_another_filesystem_is_all_or_nothing(self):
        src, dst = self.tmp / "a", self.tmp / "b"
        put(src / "x" / "f", "1")
        (src / "l").symlink_to("x/f")
        orig = os.rename

        def rename(s, d):
            if Path(s).parent == Path(d).parent:
                return orig(s, d)
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        (self.tmp / "c").mkdir()
        with mock.patch.object(b.os, "rename", rename):
            b._move(src, self.tmp / "c" / "b")
        self.assertEqual((self.tmp / "c" / "b" / "l").read_text(), "1")
        self.assertEqual(sorted(p.name for p in (self.tmp / "c").iterdir()), ["b"])
        self.assertFalse(src.exists() or (self.tmp / "a.slimhub-old").exists() or dst.exists())


class CloudCrash(clouds.TestWithWebdav):
    """Отправка в облако после сбоя продолжается сама, программы для этого не останавливаются."""

    def later(self, **kw):
        return dt.datetime.now() + dt.timedelta(**kw)

    def tick(self, now):
        with mock.patch.object(b, "busy", lambda _r: None), mock.patch.object(b, "boot_time", lambda: now.timestamp() - 600):
            return b.cmd_tick({}, self.r, now)

    def lost_at_photo(self, cid, pairs):
        watch = self.r.watch

        def dies(cmd, **kw):
            if any("item=photo" in x for x in cmd):
                os._exit(99)
            return watch(cmd, **kw)
        self.r.watch = dies
        self.assertEqual(power_loss(lambda: b.run_backup(b.load_config(), pairs, self.r)), 99)
        del self.r.watch
        shutil.rmtree(b.RUN)

    def test_upload_goes_on_after_power_loss(self):
        cid, _ = self.cloud_only({"sys": "daily", "photo": "weekly", "rest": "weekly"})
        st = b.load_status()
        week = time.time() - 8 * 86400                           # прошлая копия давно, срок уже наступил
        st["dests"][cid] = {"last": {"sys": week, "photo": week, "rest": week}}
        st["since"] = 1
        b.save_status(st)
        self.lost_at_photo(cid, b.all_pairs(b.load_config()))
        s = b.load_status()["dests"][cid]
        self.assertGreater(s["last"]["sys"], week)               # готовое не потерялось
        self.assertEqual((sorted(s["going"]), s["resume"]), (["photo", "rest"], "partial"))
        self.r.calls.clear()
        with mock.patch.object(b, "last_slot", lambda *a: dt.datetime.now() - dt.timedelta(hours=5)):
            ran = self.tick(dt.datetime.now())
        self.assertEqual(sorted(ran["ran"]), [[cid, "photo"], [cid, "rest"]])
        self.assertEqual(self.stops(), [])
        s = b.load_status()["dests"][cid]
        self.assertEqual((s["going"], "resume" in s, "error" in s), ([], False, False))
        self.assertIn("photo", {x["item"] for x in self.snaps(cid)})

    def test_upload_goes_on_by_day_when_internet_returns(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        cfg = b.load_config()
        noon = dt.datetime.now().replace(hour=12, minute=0)
        st = {"dests": {cid: {"last": {"photo": 1}, "going": ["photo"], "error": {"code": "cloud_offline", "ts": 1}}}, "since": 2}
        with mock.patch.object(b, "boot_time", lambda: 0.0):
            self.assertEqual(b.plan(cfg, st, noon), ([(cid, "photo")], {}))
            for code in ("cloud_login", "no_space"):             # без пользователя не исправится: ждёт срока
                st["dests"][cid]["error"]["code"] = code
                self.assertEqual(b.plan(cfg, st, noon)[0], [])

    def test_apps_are_not_stopped_by_day_to_go_on(self):
        cid, _ = self.cloud_only({"sys": "daily"})
        cfg, now = b.load_config(), dt.datetime.now().replace(hour=12, minute=0)
        st = {"dests": {cid: {"last": {"sys": 1}, "going": ["sys"]}, b.STAGE: {"last": {"sys": time.time() - 3600}}}, "since": 2}
        with mock.patch.object(b, "boot_time", lambda: now.timestamp() - 60):
            self.assertEqual(b.plan(cfg, st, now)[0], [(cid, "sys")])            # копия на диске свежая: только отправить
            st["dests"][USB] = {"last": {"sys": time.time()}}
            st["dests"][b.STAGE]["last"]["sys"] = time.time() - 30 * 3600
            self.assertEqual(b.plan(cfg, st, now, {USB})[0], [])                 # USB-диска нет в настройках копий
            self.assertEqual(b.plan(cfg, st, now)[0], [])

    def test_cloud_gets_every_app_even_after_a_broken_disk_copy(self):
        cid, _ = self.cloud_only({"sys": "daily"})
        b.cmd_setup({"dests": [{"id": USB, "freq": {"sys": "daily"}}]}, self.r)
        cfg = b.load_config()
        b.run_backup(cfg, [(USB, "sys")], self.r)
        with b.Place(USB, self.r) as p:                          # следующая копия сорвалась после первого элемента
            p.restic().backup("slim", int(time.time()) + 1, cfg)
        time.sleep(1.1)
        b.run_backup(cfg, [(cid, "sys")], self.r, reuse=True)
        self.assertEqual({s["item"] for s in self.snaps(cid)}, {"slim", "app:migrated/immich", "app:migrated/jellyfin"})


# унаследованные проверки входа и отправки идут в своём файле
for _n in [n for n in dir(clouds.TestWithWebdav) if n.startswith("test_")]:
    setattr(CloudCrash, _n, None)


if __name__ == "__main__":
    unittest.main()
