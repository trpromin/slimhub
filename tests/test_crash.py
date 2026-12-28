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
from slimhub.backuplib import core, targets, engine, services, planning, jobs, report, copying, recovery  # noqa: E402
from tests.test_backupctl import owner  # noqa: E402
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
        services.stop_apps(r)
        r.broken = {"*": NO_DOCKER}
        r.calls.clear()
        self.assertEqual(services.start_apps(r), ["db", "app"])
        self.assertEqual(r.started(), ["db"])                    # Docker не отвечает: остальные не перебираем
        for _ in range(core.START_TRIES * 2):
            copying.recover(r)                                         # выключенный Docker попытки не расходует
        r.broken = {}
        r.calls.clear()
        copying.recover(r)
        self.assertEqual(r.started(), ["db", "app"])
        copying.recover(r)
        self.assertEqual(r.started(), [])

    def test_one_broken_app_does_not_hold_others_and_is_given_up(self):
        r = self.runner()
        services.stop_apps(r)
        r.broken = {"app": "Error response from daemon: port is already allocated"}
        r.calls.clear()
        copying.recover(r)
        self.assertEqual(r.started(), ["db", "app"])
        n = 1
        while services._stopped()["containers"]:
            copying.recover(r)
            n += 1
        self.assertEqual(n, core.START_TRIES)

    def test_removed_app_is_forgotten_and_unstarted_survive_the_next_copy(self):
        r = self.runner()
        services.stop_apps(r)
        r.broken = {"db": "Error response from daemon: No such container: db", "app": "port is already allocated"}
        self.assertEqual(services.start_apps(r), ["app"])
        r.containers = ["db2|other-db|true|/x"]
        services.stop_apps(r)
        self.assertEqual(services._stopped()["containers"], ["app", "db2"])


@unittest.skipUnless(shutil.which("restic") and hasattr(os, "fork"), "нет restic")
class TestDiskTrouble(Case):
    def tick(self, r):
        with mock.patch.object(planning, "busy", lambda _r: None):
            return b.cmd_tick({}, r)

    def test_broken_disk_does_not_stop_apps_every_five_minutes(self):
        self.fill()
        _, r = self.configure({"sys": "daily"})
        with mock.patch.object(targets, "repo_path", side_effect=OSError(errno.EIO, "Input/output error")):
            for _ in range(4):
                self.tick(r)
        self.assertEqual(len([c for c in r.calls if c[:2] == ["docker", "stop"]]), 1)
        self.assertEqual(report.load_status()["dests"][USB]["error"]["code"], "dest_io")
        self.assertEqual(self.job()["state"], "error")

    def test_docker_that_does_not_stop_is_not_asked_every_five_minutes(self):
        self.fill()
        _, r = self.configure({"sys": "daily"})
        with mock.patch.object(services, "stop_apps", side_effect=core.BackupError("command_timeout", command="docker")) as stop:
            for _ in range(3):
                try:
                    self.tick(r)
                except core.BackupError:
                    pass
        self.assertEqual(stop.call_count, 1)
        self.assertEqual(report.load_status()["dests"][USB]["error"]["code"], "command_timeout")

    def backup_with_errors(self, r, bad: list, seen=lambda s: s):
        """restic настоящий, а «не прочиталось» (код 3) добавлено к его ответу."""
        orig = engine.Restic.__call__

        def call(me, *args, **kw):
            res = orig(me, *args, **kw)
            if args[0] != "backup":
                return res
            rows = "".join('{"message_type":"error","error":{},"during":"archival","item":%s}\n' % b.json.dumps(str(p)) for p in bad)
            return subprocess.CompletedProcess(args, 3, seen(res.stdout), rows)
        with mock.patch.object(engine.Restic, "__call__", call):
            return copying.run_backup(core.load_config(), [(USB, "photo")], r)

    def snaps(self, r):
        with targets.Place(USB, r) as p:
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
        with mock.patch.object(core, "open", bad_open, create=True):
            res = self.backup_with_errors(r, [images / "a.jpg"])
        self.assertEqual((res["errors"], res["done"]), ({USB: "read_error"}, []))
        self.assertEqual(report.load_status()["dests"][USB]["error"]["item"], str(images / "a.jpg"))
        self.assertEqual(len(self.snaps(r)), 2)                                  # один файл из многих: снимок пригодится

    def test_copy_of_a_lost_disk_is_removed(self):
        self.fill()
        _, r = self.configure({"photo": "daily"})
        copying.run_backup(core.load_config(), [(USB, "photo")], r)
        good = [s["id"] for s in self.snaps(r)]
        with mock.patch.object(core, "unreadable", lambda paths: paths[0]):
            self.backup_with_errors(r, ["/x"], lambda out: out.replace('"total_bytes_processed":7', '"total_bytes_processed":1'))
        self.assertEqual([s["id"] for s in self.snaps(r)], good)

    def test_group_without_folders_waits_for_its_day(self):
        self.fill()
        _, r = self.configure({"music": "weekly"})
        self.assertEqual(self.tick(r)["ran"], [[USB, "music"]])
        self.assertEqual(self.tick(r)["skipped"], "not_due")
        self.assertNotIn("music", report.load_status()["dests"][USB]["last"])

    def test_killed_background_does_not_look_running_forever(self):
        _, r = self.configure({"sys": "daily"})
        report.save_status({"dests": {USB: {"last": {"sys": time.time()}}}})
        j = jobs.Job("backup", ["check"], [{"id": "files:photo:x"}])
        j.background({})
        j.step("files:photo:x")
        self.tick(r)
        self.assertEqual((self.job()["state"], self.job()["bgActive"], self.job()["error"]["error"]), ("error", False, "interrupted"))

    def test_window_changes_survive_a_running_copy(self):
        self.fill()
        _, r = self.configure({"photo": "daily"})
        orig = engine.Restic.backup

        def backup(me, *a, **k):
            b.new_schedule()                                     # пользователь меняет расписание, пока идёт копия
            return orig(me, *a, **k)
        with mock.patch.object(engine.Restic, "backup", backup):
            copying.run_backup(core.load_config(), [(USB, "photo")], r)
        self.assertGreater(report.load_status().get("since", 0), 0)


@unittest.skipUnless(shutil.which("restic") and hasattr(os, "fork"), "нет restic")
class TestRestoreCrash(Case):
    def setUp(self):
        super().setUp()
        self.fill()
        _, self.r = self.configure({"sys": "daily"})
        copying.run_backup(core.load_config(), [(USB, "sys")], self.r)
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
        seen, move = [0], recovery._move

        def broken(src, dst):
            seen[0] += 1
            if seen[0] == n:
                how()
            return move(src, dst)
        return mock.patch.object(recovery, "_move", broken)

    def test_power_loss_at_any_step_brings_the_old_state_back(self):
        points = 0
        for n in range(1, 40):
            with self.crash_at(n, lambda: os._exit(99)):
                code = power_loss(self.restore)
            if code == 0:
                break
            self.assertEqual(code, 99)
            points += 1
            shutil.rmtree(core.RUN)                                 # /run после перезагрузки пуст
            self.r.calls.clear()
            copying.recover(self.r)
            self.check("v2")
            self.assertIn(["docker", "start", "app1"], self.r.calls)
            self.assertEqual((self.job()["kind"], self.job()["error"]["error"]), ("restore", "interrupted"))
            self.assertFalse(recovery.journal_file().exists())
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
        self.assertFalse(recovery.journal_file().exists())
        self.restore()
        self.check("v1")

    def test_apps_wait_until_the_old_state_is_back(self):
        with self.crash_at(4, lambda: os._exit(99)):
            self.assertEqual(power_loss(self.restore), 99)
        self.r.calls.clear()
        with mock.patch.object(recovery, "_remove", side_effect=OSError(errno.EROFS, "Read-only file system")):
            copying.recover(self.r)
            self.assertNotIn(["docker", "start", "app1"], self.r.calls)
        copying.recover(self.r)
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
            recovery._move(src, self.tmp / "c" / "b")
        self.assertEqual((self.tmp / "c" / "b" / "l").read_text(), "1")
        self.assertEqual(sorted(p.name for p in (self.tmp / "c").iterdir()), ["b"])
        self.assertFalse(src.exists() or (self.tmp / "a.slimhub-old").exists() or dst.exists())


@unittest.skipUnless(shutil.which("restic") and hasattr(os, "fork"), "нет restic")
class TestParts(Case):
    """Большая группа копируется частями: обрыв стоит одной части, а не всей отправки."""
    MB = 1 << 20

    def setUp(self):
        super().setUp()
        self.fill()
        self.images = self.tipi / "media" / "data" / "images"
        for i in range(12):
            f = self.images / f"год {i % 3}" / f"{i}.raw"
            f.parent.mkdir(exist_ok=True)
            f.write_bytes(os.urandom(self.MB))
        for k, v in {"PART_FIRST": 2 * self.MB, "PART_MIN": 2 * self.MB, "PART_MAX": 2 * self.MB}.items():
            p = mock.patch.object(owner(k), k, v)
            p.start()
            self.addCleanup(p.stop)
        _, self.r = self.configure({"photo": "weekly"})
        self.pair = [(USB, "photo")]

    def backups(self, stop_at=0):
        """Считает команды backup; stop_at — на какой по счёту пропадает питание (она уже не начнётся)."""
        self.n, watch = 0, self.r.watch

        def count(cmd, **kw):
            self.n += "backup" in cmd
            if self.n == stop_at:
                os._exit(99)
            return watch(cmd, **kw)
        return mock.patch.object(self.r, "watch", count)

    def repo(self, fn):
        with targets.Place(USB, self.r) as p:
            return fn(p.restic())

    def test_after_power_loss_only_the_rest_is_copied(self):
        with self.backups(stop_at=4):
            self.assertEqual(power_loss(lambda: copying.run_backup(core.load_config(), self.pair, self.r)), 99)
        shutil.rmtree(core.RUN)
        self.assertEqual(self.repo(lambda x: x.snapshots()), [])                 # восстановить из частей нельзя: копия не готова
        self.assertEqual(len(self.repo(lambda x: x.parts())), 1)
        left = sum(n for _, n in self.repo(lambda x: x.left("photo", core.load_config()))[0])
        self.assertLess(left, 7 * self.MB)                                       # три части по 2 МБ уже на месте
        need = []
        place_free = targets.Place.free
        with self.backups(), mock.patch.object(targets.Place, "free", lambda me: (need.append(1), min(place_free(me), 7 * self.MB))[1]):
            res = copying.run_backup(core.load_config(), self.pair, self.r)               # свободно меньше полного объёма, но хватает
        self.assertEqual((res["errors"], bool(need)), ({}, True))
        self.assertLessEqual(self.n, 4)
        self.assertEqual(self.repo(lambda x: x.parts()), [])
        snaps = self.repo(lambda x: x.snapshots())
        self.assertEqual(len(snaps), 1)
        out = self.tmp / "out"
        self.repo(lambda x: x("restore", snaps[0]["id"], "--target", str(out)))
        r = subprocess.run(["diff", "-r", str(self.images), f"{out}{self.images}"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.repo(lambda x: x.check(1, 1))

    def test_next_copy_without_news_is_a_single_command(self):
        copying.run_backup(core.load_config(), self.pair, self.r)
        time.sleep(1.1)
        (self.images / "новое.jpg").write_bytes(b"1")
        time.sleep(1.1)
        with self.backups():
            copying.run_backup(core.load_config(), self.pair, self.r)
        self.assertEqual(self.n, 1)

    def test_progress_does_not_go_back(self):
        seen = []
        orig = jobs.Job.progress

        def progress(me, sid, done, total=None):
            seen.append(done)
            return orig(me, sid, done, total)
        with mock.patch.object(jobs.Job, "progress", progress):
            copying.run_backup(core.load_config(), self.pair, self.r)
        self.assertEqual(seen, sorted(seen))

    def test_excluded_folders_stay_out_of_parts(self):
        media = self.tipi / "media"
        for i in range(6):
            (media / f"прочее {i}").write_bytes(os.urandom(self.MB))
        seen = []

        def look(x):
            orig = engine.Restic.__call__

            def call(me, *a, **kw):
                if "--files-from-raw" in a:
                    seen.extend(Path(a[-1]).read_bytes().decode().split("\0"))
                return orig(me, *a, **kw)
            with mock.patch.object(engine.Restic, "__call__", call):
                x.init()
                x.backup("rest", int(time.time()), core.load_config())
        self.repo(look)
        self.assertTrue(seen)
        self.assertFalse([p for p in seen if p in (str(media), str(media / "data"), str(self.images)) or p.startswith(str(self.images))])

    def test_parts_of_a_group_switched_off_are_dropped(self):
        with self.backups(stop_at=3):
            power_loss(lambda: copying.run_backup(core.load_config(), self.pair, self.r))
        self.repo(lambda x: x.drop_parts({"photo"}))
        self.assertEqual(len(self.repo(lambda x: x.parts())), 1)
        self.repo(lambda x: x.drop_parts(set()))
        self.assertEqual(self.repo(lambda x: x.parts()), [])

    # --- проверка целостности

    def break_a_pack(self):
        pack = max((self.usb / core.REPO_DIR).glob("**/data/*/*"), key=lambda p: p.stat().st_size)
        good = pack.read_bytes()
        pack.chmod(0o600)
        pack.write_bytes(good[:1000] + bytes([good[1000] ^ 255]) + good[1001:])
        return pack, good

    def test_damaged_copy_is_found_kept_and_checked_again(self):
        copying.run_backup(core.load_config(), self.pair, self.r)
        self.assertEqual(report.load_status()["dests"][USB]["check"], [1, 1])
        pack, good = self.break_a_pack()
        st = report.load_status()

        def maintain(days):
            st["dests"][USB]["tested"] = time.time() - days * 86400
            if st["dests"][USB].get("bad"):
                st["dests"][USB]["bad"]["ts"] = time.time() - days * 86400
            calls = []
            orig = engine.Restic.__call__
            with mock.patch.object(engine.Restic, "__call__", lambda me, *a, **k: (calls.append(a[0]), orig(me, *a, **k))[1]):
                try:
                    self.repo(lambda x: copying.maintain(core.load_config(), st, USB, x))
                    return "", calls
                except core.BackupError as e:
                    return e.code, calls
        self.assertEqual(maintain(1), ("", ["forget"]))                          # месяц не прошёл
        code, calls = maintain(31)
        self.assertEqual((code, "check" in calls, "forget" in calls), ("repo_damaged", True, False))
        self.assertEqual(maintain(1), ("repo_damaged", []))                      # помним, но зря не перечитываем
        pack.write_bytes(good)
        code, calls = maintain(8)
        self.assertEqual((code, "bad" in st["dests"][USB]), ("", False))

    def test_lost_connection_is_not_damage(self):
        text = "Load(<data/ab>) returned error: dial tcp: i/o timeout\nFatal: repository contains errors"
        x = engine.Restic("rclone:x:y", self.r)
        x.cloud = True
        with mock.patch.object(engine.Restic, "__call__", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", text)):
            with self.assertRaises(core.BackupError) as cm:
                x.check(1, 5)
        self.assertEqual(cm.exception.code, "cloud_offline")

    def test_check_goes_round_the_whole_copy(self):
        x = engine.Restic("r", self.r)
        with mock.patch.object(engine.Restic, "snapshots", lambda me: [{"item": "photo", "run": 1, "size": 300 << 30}]):
            self.assertEqual([copying.next_check(x, None), copying.next_check(x, [11, 12]), copying.next_check(x, [12, 12])], [(1, 12), (12, 12), (1, 12)])
            x.cloud = True
            self.assertEqual(copying.next_check(x, [7, 256]), (8, 256))


class CloudCrash(clouds.TestWithWebdav):
    """Отправка в облако после сбоя продолжается сама, программы для этого не останавливаются."""

    def later(self, **kw):
        return dt.datetime.now() + dt.timedelta(**kw)

    def tick(self, now):
        with mock.patch.object(planning, "busy", lambda _r: None), mock.patch.object(planning, "boot_time", lambda: now.timestamp() - 600):
            return b.cmd_tick({}, self.r, now)

    def lost_at_photo(self, cid, pairs):
        watch = self.r.watch

        def dies(cmd, **kw):
            if any("item=photo" in x for x in cmd):
                os._exit(99)
            return watch(cmd, **kw)
        self.r.watch = dies
        self.assertEqual(power_loss(lambda: copying.run_backup(core.load_config(), pairs, self.r)), 99)
        del self.r.watch
        shutil.rmtree(core.RUN)

    def test_upload_goes_on_after_power_loss(self):
        cid, _ = self.cloud_only({"sys": "daily", "photo": "weekly", "rest": "weekly"})
        st = report.load_status()
        week = time.time() - 8 * 86400                           # прошлая копия давно, срок уже наступил
        st["dests"][cid] = {"last": {"sys": week, "photo": week, "rest": week}}
        st["since"] = 1
        report.save_status(st)
        self.lost_at_photo(cid, planning.all_pairs(core.load_config()))
        s = report.load_status()["dests"][cid]
        self.assertGreater(s["last"]["sys"], week)               # готовое не потерялось
        self.assertEqual((sorted(s["going"]), s["resume"]), (["photo", "rest"], "partial"))
        self.r.calls.clear()
        with mock.patch.object(planning, "last_slot", lambda *a: dt.datetime.now() - dt.timedelta(hours=5)):
            ran = self.tick(dt.datetime.now())
        self.assertEqual(sorted(ran["ran"]), [[cid, "photo"], [cid, "rest"]])
        self.assertEqual(self.stops(), [])
        s = report.load_status()["dests"][cid]
        self.assertEqual((s["going"], "resume" in s, "error" in s), ([], False, False))
        self.assertIn("photo", {x["item"] for x in self.snaps(cid)})

    def test_upload_goes_on_by_day_when_internet_returns(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        cfg = core.load_config()
        noon = dt.datetime.now().replace(hour=12, minute=0)
        st = {"dests": {cid: {"last": {"photo": 1}, "going": ["photo"], "error": {"code": "cloud_offline", "ts": 1}}}, "since": 2}
        with mock.patch.object(planning, "boot_time", lambda: 0.0):
            self.assertEqual(planning.plan(cfg, st, noon), ([(cid, "photo")], {}))
            for code in ("cloud_login", "no_space"):             # без пользователя не исправится: ждёт срока
                st["dests"][cid]["error"]["code"] = code
                self.assertEqual(planning.plan(cfg, st, noon)[0], [])

    def test_apps_are_not_stopped_by_day_to_go_on(self):
        cid, _ = self.cloud_only({"sys": "daily"})
        cfg, now = core.load_config(), dt.datetime.now().replace(hour=12, minute=0)
        st = {"dests": {cid: {"last": {"sys": 1}, "going": ["sys"]}, core.STAGE: {"last": {"sys": time.time() - 3600}}}, "since": 2}
        with mock.patch.object(planning, "boot_time", lambda: now.timestamp() - 60):
            self.assertEqual(planning.plan(cfg, st, now)[0], [(cid, "sys")])            # копия на диске свежая: только отправить
            st["dests"][USB] = {"last": {"sys": time.time()}}
            st["dests"][core.STAGE]["last"]["sys"] = time.time() - 30 * 3600
            self.assertEqual(planning.plan(cfg, st, now)[0], [(cid, "sys")])            # не отправленную копию шлём и старую
            st["dests"][core.STAGE]["last"]["sys"] = 0                               # локальной копии нет: программы
            self.assertEqual(planning.plan(cfg, st, now)[0], [])                         # днём ради неё не останавливаются
        with mock.patch.object(planning, "boot_time", lambda: 0.0):
            self.assertEqual(planning.plan(cfg, st, now.replace(hour=3, minute=20))[0], [(cid, "sys")])

    def test_cloud_gets_every_app_even_after_a_broken_disk_copy(self):
        cid, _ = self.cloud_only({"sys": "daily"})
        b.cmd_setup({"dests": [{"id": USB, "freq": {"sys": "daily"}}]}, self.r)
        cfg = core.load_config()
        copying.run_backup(cfg, [(USB, "sys")], self.r)
        with targets.Place(USB, self.r) as p:                          # следующая копия сорвалась после первого элемента
            p.restic().backup("slim", int(time.time()) + 1, cfg)
        time.sleep(1.1)
        copying.run_backup(cfg, [(cid, "sys")], self.r, reuse=True)
        self.assertEqual({s["item"] for s in self.snaps(cid)}, {"slim", "app:migrated/immich", "app:migrated/jellyfin"})


# унаследованные проверки входа и отправки идут в своём файле
for _n in [n for n in dir(clouds.TestWithWebdav) if n.startswith("test_")]:
    setattr(CloudCrash, _n, None)


if __name__ == "__main__":
    unittest.main()
