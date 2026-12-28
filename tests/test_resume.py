"""Продолжение копий и восстановления после обрыва сети, перезагрузки и выключения (slimhub/backupctl.py).

Облако — настоящий rclone serve webdav, restic настоящий."""
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import backupctl as b  # noqa: E402
from slimhub.backuplib import core, targets, services, planning, report, copying, recovery  # noqa: E402
from tests.test_backupctl import owner  # noqa: E402
from tests import test_backupcloud as clouds  # noqa: E402
from tests.test_backupctl import FakeRunner, put  # noqa: E402
from tests.test_crash import USB, power_loss  # noqa: E402


class RestoreWaitsForUser(unittest.TestCase):
    """Ошибки, которые повтор не исправит, не запускают восстановление заново."""

    def test_no_automatic_retry(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(core, "STATE", Path(tmp)), mock.patch.object(core, "RUN", Path(tmp)), \
             mock.patch.object(recovery, "run_restore") as run, mock.patch.object(planning, "busy", lambda _r: None), \
             mock.patch.object(planning, "online", lambda _d: True), mock.patch.object(targets, "is_cloud", lambda _d: True), \
             mock.patch.object(services, "_stopped", lambda: {}), mock.patch.object(planning, "boot_time", lambda: 0.0):
            for code in core.NEED_USER:
                for sys_done, age in ((False, 3600), (True, 3600), (True, 3 * 86400)):
                    before = time.time() - core.SLOW_GAP * 2
                    core.write_json(recovery.resume_file(), {"req": {"dest": "cloud-x"}, "started": time.time() - age,
                                                   "sys_done": sys_done, "tried": before,
                                                   "error": {"code": code, "ts": before}})
                    res = recovery.tick_restore(None)
                    run.assert_not_called()
                    # первые сутки копии по расписанию по-прежнему ждут конца восстановления
                    self.assertEqual(res, {"ok": True, "skipped": "restore"} if age < 86400 else None, code)


class Resume(clouds.TestWithWebdav):
    def setUp(self):
        super().setUp()
        self.net = True
        self.told = []
        self.passed = 0
        for name, fake in (("online", lambda did: self.net), ("busy", lambda _r: None),
                           ("notify", lambda cfg, event, text, runner: event in ("error", "nospace") and self.told.append((event, text))),
                           ("boot_time", lambda: 0.0)):
            p = mock.patch.object(owner(name), name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.noon = dt.datetime.now().replace(hour=12, minute=0)

    def pub(self, cid):
        return next(d for d in core.read_json(core.RUN / "public.json")["dests"] if d["id"] == cid)

    def tick(self, after=0):
        """Расписание ещё через after секунд: время в тесте только копится."""
        real, self.passed = time.time, self.passed + after
        with mock.patch.object(b.time, "time", lambda: real() + self.passed):
            return b.cmd_tick({}, self.r, self.noon)

    def old_copy(self, cid, groups):
        st = report.load_status()
        st["dests"][cid] = {"last": {g: time.time() - 40 * 86400 for g in groups}}
        st["since"] = 1
        report.save_status(st)

    def run_all(self):
        return copying.run_backup(core.load_config(), planning.all_pairs(core.load_config()), self.r)

    def test_no_network_is_silent_and_goes_on_when_it_returns(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        self.old_copy(cid, ["photo"])
        self.stop()
        self.net = False
        res = self.run_all()
        self.assertEqual(set(res["errors"].values()), {"no_network"}, res)
        d = self.pub(cid)
        self.assertEqual((d["state"], d["going"], self.told), ("wait", ["photo"], []))
        self.assertEqual(self.tick(3600)["skipped"], "waiting")          # сети нет: операция даже не запускается
        self.serve()
        self.net = True
        self.assertEqual(self.tick(60)["ran"], [[cid, "photo"]])
        d = self.pub(cid)
        self.assertEqual((d["state"], d["going"], d["error"], self.told), (None, [], None, []))
        self.assertIn("photo", {x["item"] for x in self.snaps(cid)})

    def test_silent_cloud_is_reported_after_three_tries_five_minutes_apart(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        self.old_copy(cid, ["photo"])
        self.stop()                                                       # сеть есть, облако не отвечает
        self.run_all()
        self.assertEqual((self.pub(cid)["state"], self.told), ("retry", []))
        self.assertEqual(self.tick(60)["skipped"], "waiting")             # пяти минут не прошло
        self.assertIn("ran", self.tick(330))
        self.assertEqual((self.pub(cid)["state"], self.told), ("retry", []))
        self.assertIn("ran", self.tick(330))
        self.assertEqual(self.pub(cid)["state"], "stuck")
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.tick(330)["skipped"], "waiting")            # дальше — раз в полчаса
        self.assertIn("ran", self.tick(31 * 60))
        self.assertEqual(len(self.told), 1)                               # второй раз не сообщаем
        self.serve()
        self.assertIn("ran", self.tick(31 * 60))
        d = self.pub(cid)
        self.assertEqual((d["state"], d["error"], d["going"]), (None, None, []))

    def test_button_does_not_wait_for_the_pause(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        self.old_copy(cid, ["photo"])
        self.stop()
        self.run_all()
        self.serve()
        with self.foreground(self.r):
            self.assertTrue(b.cmd_run({"resume": True}, self.r)["ok"])
        self.assertEqual((self.pub(cid)["state"], self.pub(cid)["going"]), (None, []))

    def test_sys_upload_goes_on_after_restart_without_stopping_apps(self):
        cid, _ = self.cloud_only({"sys": "daily"})
        self.old_copy(cid, ["sys"])
        watch = self.r.watch

        def dies(cmd, **kw):
            if "copy" in cmd and any("restic" in x for x in cmd):         # копия программ на диске готова, отправка нет
                os._exit(99)
            return watch(cmd, **kw)
        self.r.watch = dies
        self.assertEqual(power_loss(self.run_all), 99)
        del self.r.watch
        shutil.rmtree(core.RUN)
        st = report.load_status()
        self.assertEqual(st["dests"][cid]["going"], ["sys"])
        st["dests"][core.STAGE]["last"]["sys"] -= 3 * 86400                  # локальной копии уже три дня
        st["dests"][cid]["last"]["sys"] = time.time() - 4 * 86400
        report.save_status(st)
        self.r.calls.clear()
        self.assertEqual(self.tick()["ran"], [[cid, "sys"]])
        self.assertEqual(self.stops(), [])
        self.assertEqual((self.pub(cid)["state"], self.pub(cid)["going"]), (None, []))
        self.assertIn("slim", {x["item"] for x in self.snaps(cid)})

    def test_usb_disk_that_was_pulled_is_waited_for(self):
        self.fill()
        b.cmd_keygen({}, self.r)
        b.cmd_setup({"dests": [{"id": USB, "freq": {"photo": "weekly"}}], "user_uid": None, "language": "ru"}, self.r)
        self.old_copy(USB, ["photo"])
        real = targets.all_dests
        with mock.patch.object(targets, "all_dests", lambda r: [c for c in real(r) if c["id"] != USB]):
            self.assertEqual(self.tick()["skipped"], "waiting")
            self.assertEqual((self.pub(USB)["state"], self.told), ("wait", []))
            self.tick(25 * 3600)
            self.assertEqual(len(self.told), 1)                           # не подключён сутки: напоминаем
        self.assertEqual(self.tick()["ran"], [[USB, "photo"]])
        self.assertEqual((self.pub(USB)["state"], self.pub(USB)["going"]), (None, []))

    # ---------- восстановление

    def copied(self):
        cid, _ = self.cloud_only({"photo": "weekly"})
        for i in range(6):
            put(self.tipi / "media" / "data" / "images" / "sub [1]" / f"{i}*.bin", os.urandom(3000).hex())
        self.run_all()
        with targets.Place(cid, self.r) as p:
            run = max(s["run"] for s in p.restic().snapshots())
        shutil.rmtree(self.tipi / "media" / "data" / "images")
        return cid, run

    def images(self):
        top = self.tipi / "media" / "data" / "images"
        return sorted(str(p.relative_to(top)) for p in top.rglob("*") if p.is_file())

    WANT = ["a.jpg"] + [f"sub [1]/{i}*.bin" for i in range(6)]

    def restore(self, cid, run):
        with self.foreground(self.r):
            return b.cmd_restore({"dest": cid, "run": run, "mode": "pick", "items": ["photo"], "user_uid": None}, self.r)

    def test_restore_goes_on_and_keeps_what_was_downloaded(self):
        cid, run = self.copied()
        stage = targets.media_dir() / core.RESTORE_DIR

        def cut():
            merge = recovery.merge_into

            def dies(src, *a, **kw):                                      # всё скачано, одного файла «не хватает»
                (src / "sub [1]" / "3*.bin").unlink()
                (src / "sub [1]" / "4*.bin").write_text("half")
                os._exit(99)
            with mock.patch.object(recovery, "merge_into", dies):
                self.restore(cid, run)
        self.assertEqual(power_loss(cut), 99)
        shutil.rmtree(core.RUN)
        kept = next(stage.rglob("0*.bin"))
        inode = kept.stat().st_ino
        copying.recover(self.r)
        self.assertEqual(recovery.restore_info()["state"], "wait")
        calls = []
        watch = self.r.watch
        self.r.watch = lambda cmd, **kw: (calls.append(cmd), watch(cmd, **kw))[1]
        self.assertTrue(self.tick()["restore"])
        del self.r.watch
        restores = [c for c in calls if "restore" in c]
        self.assertEqual(sorted(c[i + 1].rsplit("/", 1)[1] for c in restores for i, x in enumerate(c) if x == "--include"),
                         ["3\\*.bin", "4\\*.bin"])
        self.assertEqual(self.images(), self.WANT)
        self.assertEqual((self.tipi / "media" / "data" / "images" / "sub [1]" / "0*.bin").stat().st_ino, inode)
        self.assertEqual((recovery.restore_info(), stage.exists(), recovery.resume_key().exists()), (None, False, False))

    def test_apps_are_not_replaced_twice_when_media_is_resumed(self):
        cid, _ = self.cloud_only({"sys": "daily", "photo": "weekly"})
        self.run_all()
        with targets.Place(cid, self.r) as p:
            run = max(s["run"] for s in p.restic().snapshots())
        shutil.rmtree(self.tipi / "media" / "data" / "images")
        db = self.tipi / "app-data" / "migrated" / "immich" / "data" / "db" / "base"
        put(db, "db-v2")

        def cut():
            with mock.patch.object(recovery, "merge_into", lambda *a: os._exit(99)):   # программы уже на месте, фото нет
                with self.foreground(self.r):
                    b.cmd_restore({"dest": cid, "run": run, "mode": "full", "items": [], "user_uid": None}, self.r)
        self.assertEqual(power_loss(cut), 99)
        shutil.rmtree(core.RUN)
        self.assertEqual(db.read_text(), "db-v1")
        put(db, "db-v3")                                                  # программы после перезагрузки уже работали
        copying.recover(self.r)
        self.r.calls.clear()
        self.assertTrue(self.tick()["restore"])
        self.assertEqual((self.stops(), db.read_text()), ([], "db-v3"))
        self.assertEqual((self.images(), recovery.restore_info()), (["a.jpg"], None))

    def test_restore_waits_for_the_network(self):
        cid, run = self.copied()
        self.stop()
        self.net = False
        with self.assertRaises(core.BackupError) as e:
            self.restore(cid, run)
        self.assertEqual(e.exception.code, "no_network")
        self.assertEqual((recovery.restore_info()["state"], self.told), ("wait", []))
        self.assertEqual(self.tick(600)["skipped"], "restore")            # копии по расписанию не мешают
        self.serve()
        self.net = True
        self.assertTrue(self.tick(600)["restore"])
        self.assertEqual((self.images(), recovery.restore_info()), (self.WANT, None))

    def test_restore_can_be_cancelled(self):
        cid, run = self.copied()
        self.stop()
        self.net = False
        with self.assertRaises(core.BackupError):
            self.restore(cid, run)
        b.cmd_run({"cancel_restore": True}, self.r)
        self.assertIsNone(recovery.restore_info())
        self.assertFalse(recovery.resume_key().exists())


# унаследованные проверки входа и отправки идут в своём файле
for _n in [n for n in dir(clouds.TestWithWebdav) if n.startswith("test_")]:
    setattr(Resume, _n, None)


if __name__ == "__main__":
    unittest.main()
