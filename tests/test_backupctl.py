"""Помощник slimhub-backup: расписание, правила и копия → восстановление настоящим restic (диски, Docker, nft и VPN подменены)."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import backupctl as b  # noqa: E402
from slimhub.backuplib import core, targets, content, engine, services, planning, jobs, report, copying, recovery  # noqa: E402


def owner(name: str):
    """Модуль помощника, где определено имя: подменять его надо там."""
    return next(m for m in (core, targets, content, engine, services, planning, jobs, report, copying, recovery) if name in vars(m))


class FakeRunner(core.Runner):
    """restic настоящий; lsblk, docker, nft, ip, pgrep — записываются и отвечают из теста."""

    def __init__(self, usb: Path, containers=("app1|immich_migrated-immich-db-1|true|/x",)):
        self.calls = []
        self.usb = usb
        self.containers = list(containers)
        self.nft = []

    def run(self, cmd, check=True, timeout=600, input=None, env=None):
        if cmd[0] == "restic":
            return super().run(cmd, check=check, timeout=timeout, input=input, env=env)
        self.calls.append(cmd)
        out, rc = "", 0
        if cmd[0] == "lsblk":
            out = json.dumps({"blockdevices": [{"name": "sdz", "type": "disk", "tran": "usb", "model": "Stick", "children": [
                {"name": "sdz1", "path": "/dev/sdz1", "type": "part", "size": 10 ** 9, "fstype": "ext4", "uuid": "aaaa-bbbb",
                 "label": "BACKUP", "mountpoints": [str(self.usb)]}]}]})
        elif cmd[:2] == ["docker", "ps"]:
            out = "\n".join(self.containers) + "\n"
        elif cmd[0] == "nft":
            self.nft.append(input or " ".join(cmd))
        elif cmd[0] == "pgrep":
            rc = 1
        elif cmd[0] == "ip":
            out = "[]"
        return subprocess.CompletedProcess(cmd, rc, out, "")


class TipiRunner(FakeRunner):
    """Ещё и runtipi-cli с проверкой «служба работает»: ответы задаёт тест."""
    running = True            # что ответит docker ps --filter name=^runtipi$
    cli_rc = 0                # код возврата runtipi-cli restart

    def run(self, cmd, check=True, timeout=600, input=None, env=None):
        r = super().run(cmd, check=check, timeout=timeout, input=input, env=env)
        if cmd[:2] == ["docker", "ps"] and "--filter" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "runtipi\n" if self.running else "", "")
        if cmd[-1:] == ["restart"]:
            return subprocess.CompletedProcess(cmd, self.cli_rc, "", "")
        return r


def put(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slimhub-bk-"))
        t = self.tmp
        self.tipi, self.usb = t / "runtipi", t / "usb"
        self.usb.mkdir()
        patches = {"FSTAB": t / "fstab", "ETC": t / "etc", "STATE": t / "state", "RUN": t / "run", "TIPI": self.tipi,
                   "SLIMHUB_CONFIG": t / "slimhub" / "config.json"}
        for k, v in patches.items():
            p = mock.patch.object(owner(k), k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(b.cloud, "ETC", t / "storage")              # входы в облака — у «Хранилищ»
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(b.shutil, "which", lambda n: "/usr/bin/" + n)
        p.start()
        self.addCleanup(p.stop)
        self.vpn = {"state": "disconnected"}
        p = mock.patch.object(services, "vpn_request", lambda body=None: dict(self.vpn))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, t, True)

    def fill(self):
        put(self.tipi / ".env", "SECRET=1")
        put(self.tipi / "app-data" / "migrated" / "immich" / "data" / "db" / "base", "db-v1")
        put(self.tipi / "app-data" / "migrated" / "jellyfin" / "data" / "cfg", "jf-v1")
        put(self.tipi / "media" / "data" / "images" / "a.jpg", "photo-a")
        put(self.tipi / "media" / "data" / "movies" / "m.mkv", "movie")
        put(self.tipi / "media" / "torrents" / "file", "rest")

    def configure(self, freq=None, runner=None):
        runner = runner or FakeRunner(self.usb)
        key = b.cmd_keygen({}, runner)["key"]
        b.cmd_setup({"dests": [{"id": "fs-aaaa-bbbb", "freq": freq or {"sys": "daily", "photo": "weekly", "film": "off", "rest": "monthly"}}],
                     "show_key": True, "user_uid": None, "language": "de"}, runner)
        return key, runner

    def foreground(self, runner):
        """Долгая операция — сразу, в этом же процессе, с подменёнными дисками."""
        return mock.patch.object(b, "_spawn", lambda command, params: b.worker(command, params, runner))

    def job(self):
        return json.loads((core.RUN / "job.json").read_text())


class TestRules(Case):
    def test_key_is_six_words_and_typed_input_is_normalized(self):
        k = core.new_key()
        self.assertEqual(len(k.split("-")), 6)
        self.assertEqual(core.normalize_key("  Lake  ORBIT,cat "), "lake-orbit-cat")

    SCH = {"time": "21:30", "wday": 0, "mday": 15}

    def at(self, *a):
        return dt.datetime(*a)

    def test_slots(self):
        now = self.at(2026, 12, 23, 21, 29)                         # среда
        self.assertEqual(planning.last_slot("daily", now, self.SCH), self.at(2026, 12, 22, 21, 30))
        self.assertEqual(planning.last_slot("daily", self.at(2026, 12, 23, 21, 30), self.SCH), self.at(2026, 12, 23, 21, 30))
        self.assertEqual(planning.last_slot("weekly", now, self.SCH), self.at(2026, 12, 21, 21, 30))
        self.assertEqual(planning.last_slot("monthly", self.at(2027, 1, 3), self.SCH), self.at(2026, 12, 15, 21, 30))
        cfg = {"dests": [{"id": "x", "freq": {"sys": "weekly", "photo": "monthly", "film": "off"}}], "schedule": self.SCH}
        self.assertEqual(planning.next_slot(cfg, now), self.at(2026, 12, 28, 21, 30).timestamp())

    def plan(self, now, last, boot, freq="daily", **dest):
        cfg = {"dests": [{"id": "x", "freq": {"sys": freq}}], "schedule": self.SCH}
        st = {"dests": {"x": {"last": {"sys": last.timestamp()} if last else {}, **dest}}, "since": 1}
        with mock.patch.object(planning, "boot_time", lambda: boot.timestamp()):
            due, missed = planning.plan(cfg, st, now)
        return bool(due), bool(missed)

    def test_plan(self):
        at, yesterday, long_ago = self.at, self.at(2026, 12, 22, 21, 40), self.at(2026, 12, 1)
        self.assertEqual(self.plan(at(2026, 12, 23, 21, 0), yesterday, long_ago), (False, False))
        self.assertEqual(self.plan(at(2026, 12, 23, 21, 31), yesterday, long_ago), (True, False))
        self.assertEqual(self.plan(at(2026, 12, 24, 3, 0), yesterday, long_ago), (True, False))              # отложена фильмом
        self.assertEqual(self.plan(at(2026, 12, 23, 21, 55), yesterday, at(2026, 12, 23, 21, 50)), (True, False))   # включён чуть позже
        self.assertEqual(self.plan(at(2026, 12, 24, 9, 0), yesterday, at(2026, 12, 24, 8, 0)), (False, True))      # был выключен
        self.assertEqual(self.plan(at(2026, 12, 24, 21, 30), yesterday, at(2026, 12, 24, 8, 0)), (True, False))    # следующий срок
        self.assertEqual(self.plan(at(2026, 12, 24, 9, 0), None, at(2026, 12, 24, 8, 0)), (True, False))           # самая первая
        err = {"error": {"code": "cloud_offline"}}
        self.assertEqual(self.plan(at(2026, 12, 23, 23, 0), yesterday, long_ago, **err), (True, False))
        self.assertEqual(self.plan(at(2026, 12, 24, 9, 0), yesterday, long_ago, **err), (False, False))            # днём не повторяем
        self.assertEqual(self.plan(at(2026, 12, 23, 22, 0), at(2026, 12, 20), long_ago, "weekly", **err), (True, False))
        self.assertEqual(self.plan(at(2026, 12, 23, 22, 0), yesterday, long_ago, "off"), (False, False))

    def test_one_monthly_keeps_previous_month(self):
        args = engine.forget_args({"daily": 3, "weekly": 4, "monthly": 1})
        self.assertEqual(args, ["--keep-last", "1", "--keep-daily", "3", "--keep-weekly", "4", "--keep-monthly", "2"])

    def test_only_raid_and_usb_are_destinations(self):
        nodes = [{"name": "sda2", "type": "part", "fstype": "ext4", "uuid": "sys", "mountpoints": ["/"], "tran": "usb"},
                 {"name": "sdb1", "type": "part", "fstype": "ext4", "uuid": "sata", "mountpoints": [], "tran": "sata"},
                 {"name": "md0", "type": "raid1", "fstype": "ext4", "uuid": "md", "mountpoints": [str(self.tipi / "media")]},
                 {"name": "sdc1", "type": "part", "fstype": "ntfs", "uuid": "1A2B", "mountpoints": [None], "tran": "usb"}]
        self.assertEqual([(c["uuid"], c["kind"]) for c in targets.candidates(nodes)], [("md", "raid"), ("1A2B", "usb")])

    def test_copy_goes_to_the_filesystem_root_not_to_a_bind_mounted_subfolder(self):
        media, films = str(self.tipi / "media"), str(self.tipi / "media" / "data" / "movies")
        node = {"name": "md0", "type": "raid1", "fstype": "ext4", "uuid": "md", "mountpoints": [films, media]}
        with mock.patch.object(targets, "mount_roots", return_value={media: "/", films: "/sftpgo/files/films"}):
            c = targets.candidates([node])[0]
        self.assertEqual((c["kind"], c["mount"]), ("raid", media))
        # смонтирована только подпапка: копию не кладём в неё, ФС подключится целиком во временную папку
        with mock.patch.object(targets, "mount_roots", return_value={films: "/sftpgo/files/films"}):
            self.assertIsNone(targets.candidates([{**node, "mountpoints": [films]}])[0]["mount"])

    def test_mount_roots_reads_mountinfo(self):
        p = self.tmp / "mountinfo"
        p.write_text("36 35 9:0 / /opt/runtipi/media rw,relatime shared:1 - ext4 /dev/md0 rw\n"
                     "37 35 9:0 /sftpgo/files/films /opt/runtipi/media/data/my\\040movies rw - ext4 /dev/md0 rw\n", encoding="utf-8")
        with mock.patch.object(targets, "MOUNTINFO", p):
            self.assertEqual(targets.mount_roots(), {"/opt/runtipi/media": "/",
                                               "/opt/runtipi/media/data/my movies": "/sftpgo/files/films"})
        with mock.patch.object(targets, "MOUNTINFO", self.tmp / "nope"):
            self.assertEqual(targets.mount_roots(), {})

    def test_raid_of_the_media_keeps_settings_only(self):
        c = [{"id": "fs-1", "kind": "raid", "name": "md0"}]
        e = b._dest_entry({"id": "fs-1", "freq": {"sys": "daily", "photo": "daily"}}, c)
        self.assertEqual(e["freq"]["photo"], "off")
        with self.assertRaises(core.BackupError):
            b._dest_entry({"id": "fs-1", "freq": {"photo": "daily"}}, c)

    def test_cloud_limits_up_and_down(self):
        self.assertEqual(core.norm_limit(4096), {"up": 20, "down": 0})             # прежний формат: КиБ/с (≈33 Мбит/с) на отправку
        self.assertEqual(core.NET_LIMITS, (0, 2, 5, 10, 20, 50))
        self.assertEqual(core.norm_limit({"up": 1, "down": 0}), {"up": 2, "down": 0})    # прежнее «1 МБ/с» — не вариант, но и не «без ограничения»
        self.assertEqual(core.norm_limit({"up": 100, "down": -5}), {"up": 0, "down": 0})
        self.assertEqual(core.norm_limit({}), {"up": 0, "down": 0})                      # по умолчанию ограничения нет
        self.assertEqual(core.norm_limit(0), {"up": 0, "down": 0})
        self.assertEqual(core.norm_limit({"up": 10, "down": 3}), {"up": 10, "down": 0})   # 3 Мбит/с нет среди вариантов
        self.assertEqual(core.bwlimit({"up": 10, "down": 0}), "1250000B:off")           # 10 Мбит/с = 1 250 000 байт/с
        self.assertEqual(core.bwlimit({"up": 0, "down": 50}), "off:6250000B")
        with self.assertRaises(core.BackupError):
            b.cmd_limit({"up": 7}, FakeRunner(self.usb))
        with self.assertRaises(core.BackupError):
            b.cmd_limit({"up": True}, FakeRunner(self.usb))
        # без настроенных копий тоже: оно нужно восстановлению на новой установке
        out = b.cmd_limit({"up": 2, "down": 20}, FakeRunner(self.usb))
        self.assertEqual((out["limit"], out["applied"]), ({"up": 2, "down": 20}, False))    # отправки сейчас нет
        self.assertEqual(core.load_limit(), {"up": 2, "down": 20})

    def test_limit_reaches_a_running_job(self):
        jobs.Job("restore", ["check"])
        b.cmd_limit({"up": 0, "down": 5}, FakeRunner(self.usb))
        self.assertEqual(self.job()["limit"], {"up": 0, "down": 5})

    def test_job_keeps_the_limit_set_on_the_fly(self):
        """Идущая операция пишет job.json каждые пару секунд: она не должна затирать новое ограничение старым снимком."""
        job = jobs.Job("backup", ["check"], limit={"up": 5, "down": 0})
        self.assertEqual(self.job()["limit"], {"up": 5, "down": 0})
        b.cmd_limit({"up": 2, "down": 0}, FakeRunner(self.usb))
        job.save()
        self.assertEqual(self.job()["limit"], {"up": 2, "down": 0})

    def test_current_limit_prefers_the_saved_file(self):
        self.assertEqual(core.current_limit({"up": 5, "down": 0}), {"up": 5, "down": 0})      # файла ещё нет
        core.save_limit({"up": 2, "down": 0})
        self.assertEqual(core.current_limit({"up": 5, "down": 0}), {"up": 2, "down": 0})

    def test_keep_of_older_versions_moves_to_the_nearest_choice(self):
        core.write_json(core.ETC / "config.json", {"dests": [], "keep": {"daily": 14, "weekly": 12, "monthly": 12}})
        keep = core.load_config()["keep"]
        self.assertEqual((keep["daily"], keep["weekly"], keep["monthly"]), (16, 8, 6))
        core.write_json(core.ETC / "config.json", {"dests": []})
        self.assertEqual(core.load_config()["keep"], {"daily": 7, "weekly": 4, "monthly": 2, "test": True})

    def test_music_is_its_own_group(self):
        media = targets.media_dir()
        self.assertEqual(content.item_paths("music", None)[0], [media / "data" / "music"])
        self.assertIn(media / "data" / "music", content.item_paths("rest", None)[1])
        self.assertIn(media / core.RESTORE_DIR, content.item_paths("rest", None)[1])

    def test_job_has_a_foreground_and_a_background(self):
        job = jobs.Job("backup", ["check", {"id": "copy", "unit": "B", "total": 100, "est": 5}],
                    [{"id": "files:photo:x", "group": "photo", "unit": "B", "total": 1000}, "keep"])
        job.step("check")
        job.step("copy")
        job.progress("copy", 40)
        self.assertEqual(job.find("copy")["done"], 40)
        job.background()
        j = self.job()
        self.assertEqual((j["state"], j["bgActive"]), ("done", True))       # окно можно закрыть, фон идёт
        self.assertEqual([s["status"] for s in j["steps"]], ["ok", "ok"])
        job.step("files:photo:x")
        job.step("keep")
        self.assertEqual([s["status"] for s in self.job()["bg"]], ["ok", "run"])
        self.assertEqual(self.job()["steps"][1]["status"], "ok")            # шаги первой части не трогаются
        job.finish({})
        self.assertFalse(self.job()["bgActive"])

    def test_merge_replaces_files_and_keeps_others(self):
        media = targets.media_dir()
        put(media / "data" / "images" / "old.jpg", "old")
        put(media / "data" / "images" / "a.jpg", "damaged")
        src = self.tmp / "stage" / "images"
        put(src / "a.jpg", "photo-a")
        put(src / "new" / "b.jpg", "photo-b")
        recovery.merge_into(src, media / "data" / "images", media)
        self.assertEqual((media / "data" / "images" / "a.jpg").read_text(), "photo-a")
        self.assertEqual((media / "data" / "images" / "new" / "b.jpg").read_text(), "photo-b")
        self.assertEqual((media / "data" / "images" / "old.jpg").read_text(), "old")     # чего нет в копии — остаётся

    def test_merge_does_not_follow_a_planted_link(self):
        media, outside = targets.media_dir(), self.tmp / "outside"
        outside.mkdir()
        (media / "data").mkdir(parents=True)
        (media / "data" / "images").symlink_to(outside)              # программа подложила ссылку наружу
        src = self.tmp / "stage" / "images"
        put(src / "a.jpg", "photo-a")
        with self.assertRaises(core.BackupError) as e:
            recovery.merge_into(src, media / "data" / "images", media)
        self.assertEqual(e.exception.code, "unsafe_link")
        self.assertEqual(list(outside.iterdir()), [])
        put(media / "data" / "movies" / "x" / "keep", "k")
        (media / "data" / "movies" / "y").symlink_to(outside)
        src2 = self.tmp / "stage" / "movies"
        put(src2 / "y" / "m.mkv", "movie")                            # каталог в копии, на его месте ссылка
        recovery.merge_into(src2, media / "data" / "movies", media)
        self.assertTrue((media / "data" / "movies" / "y").is_dir() and not (media / "data" / "movies" / "y").is_symlink())
        self.assertEqual(list(outside.iterdir()), [])

    def test_block_allows_lan_and_vpn_only(self):
        rules = services.block_rules(["system.slice/slimhub-vpn.service"], ["100.64.1.0/24"], [])
        self.assertIn('socket cgroupv2 level 2 "system.slice/slimhub-vpn.service" accept', rules)
        self.assertIn("192.168.0.0/16", rules)
        self.assertIn("100.64.1.0/24", rules)
        self.assertEqual(rules.count("counter reject"), 2)

    def test_bad_items_are_rejected(self):
        for item in ("app:../x", "app:a/..", "etc", "app:a/b/c"):
            with self.assertRaises(core.BackupError):
                content.item_paths(item, None)

    def test_typed_wrong_values_are_rejected(self):
        with self.assertRaises(core.BackupError):
            b.cmd_restore({"dest": "x", "run": "1", "mode": "full"}, FakeRunner(self.usb))
        with self.assertRaises(core.BackupError):
            b.cmd_restore({"dest": "x", "run": 1, "mode": "pick", "items": ["../etc"]}, FakeRunner(self.usb))


class TestRequireOnline(Case):
    def test_only_missing_mounts_that_matter(self):
        m = Path("/srv/x/media")
        targets.FSTAB.write_text("UUID=1 /srv/x/media ext4 defaults 0 2\nUUID=2 /srv/usb ext4 noauto 0 0\nUUID=3 none swap sw 0 0\n#UUID=4 /srv/old ext4 defaults 0 0\n")
        for paths, excl, ok in (([m / "data"], [], False), ([m.parent], [m], True), ([m.parent], [], False),
                                ([Path("/srv/usb/a")], [], True), ([Path("/srv/old")], [], True), ([Path("/srv/x/app")], [], True)):
            with self.subTest(paths=paths, excl=excl), mock.patch.object(targets, "mount_roots", lambda: {"/": "/"}):
                if ok:
                    targets.require_online(paths, excl)
                else:
                    with self.assertRaises(core.BackupError):
                        targets.require_online(paths, excl)


class TestNotifyState(Case):
    """Статус «Уведомления» в настройках и журнал отправленных."""

    def test_state(self):
        self.assertEqual(services.notify_state(None), "none")
        self.assertEqual(services.notify_state({"notify": {"url": None}}), "none")
        self.assertEqual(services.notify_state({"notify": {"url": None, "ever": True}}), "off")
        self.assertEqual(services.notify_state({"notify": {"url": "https://ntfy.sh/slimhub-x", "ever": True}}), "on")

    def test_log_records_sent_and_failed(self):
        cfg = {"notify": {"url": "https://ntfy.sh/slimhub-abc123", "events": {"error": True}}}
        r = FakeRunner(self.usb)
        with mock.patch.object(urllib.request, "urlopen", lambda *a, **k: mock.MagicMock()):
            services.notify(cfg, "error", "Копия не удалась: x", r)
        with mock.patch.object(urllib.request, "urlopen", side_effect=OSError("offline")):
            services.notify(cfg, "error", "Копия не удалась: y", r)
        services.notify(cfg, "success", "не включено — в журнал не попадает", r)
        log = services.notify_log()
        self.assertEqual([(x["text"], x["sent"]) for x in log], [("Копия не удалась: x", True), ("Копия не удалась: y", False)])

    def test_log_is_trimmed(self):
        for i in range(services.NOTIFY_LOG_KEEP + 5):
            services._log_notify("error", str(i), True)
        log = services.notify_log()
        self.assertEqual(len(log), services.NOTIFY_LOG_KEEP)
        self.assertEqual(log[-1]["text"], str(services.NOTIFY_LOG_KEEP + 4))


@unittest.skipUnless(shutil.which("restic"), "нет restic")
class TestWithRestic(Case):
    def test_unmounted_media_is_an_error_not_an_empty_copy(self):
        """RAID не поднялся: под точкой подключения почти пусто. Копия медиатеки не делается, настройки копируются."""
        self.fill()
        _, r = self.configure()
        cfg = core.load_config()
        media = self.tipi / "media"
        targets.FSTAB.write_text(f"UUID=root / ext4 defaults 0 1\nUUID=1 {media} ext4 defaults,nofail 0 2\n")
        copying.run_backup(cfg, planning.all_pairs(cfg), r)
        st = report.load_status()["dests"]["fs-aaaa-bbbb"]
        self.assertEqual((sorted(st["last"]), st["error"]["code"]), (["sys"], "media_offline"))
        self.assertEqual(core.read_json(core.RUN / "job.json")["state"], "error")
        with targets.Place("fs-aaaa-bbbb", r) as place:
            self.assertEqual({content.item_group(s["item"]) for s in place.restic().snapshots()}, {"sys"})
        with mock.patch.object(targets, "mount_roots", lambda: {str(media): "/"}):               # массив подключили
            copying.run_backup(cfg, planning.all_pairs(cfg), r)
        st = report.load_status()["dests"]["fs-aaaa-bbbb"]
        self.assertEqual((sorted(st["last"]), st.get("error")), (["photo", "rest", "sys"], None))

    def test_second_array_is_a_group_of_its_own(self):
        """Файлы второго массива не попадают в «Остальные файлы», восстанавливаются на него же; без массива — не на системный диск."""
        self.fill()
        srv = self.tmp / "srv"
        put(srv / "raid2" / "movies" / "x.mkv", "extra-1")
        put(srv / "raid2" / "slimhub-backup" / "config", "repo")
        put(self.tipi / "media" / "data" / "raid2" / "movies" / "x.mkv", "extra-1")          # он же, показанный в медиатеке
        targets.FSTAB.write_text(f"UUID=u2 {srv}/raid2 ext4 defaults,nofail 0 2\n{srv}/raid2 {self.tipi}/media/data/raid2 none bind,nofail 0 0\n")
        for k, v in (("EXTRA_DIR", srv), ("mount_roots", lambda: {f"{srv}/raid2": "/", f"{self.tipi}/media/data/raid2": "/"})):
            p = mock.patch.object(owner(k), k, v)
            p.start()
            self.addCleanup(p.stop)
        _, r = self.configure(freq={"sys": "off", "rest": "daily", "raids": "daily"})
        self.assertEqual((content.group_items("raids"), content.group_items("raids", "fs-u2")), (["raid:raid2"], []))   # сам на себя не копируется
        cfg = core.load_config()
        copying.run_backup(cfg, planning.all_pairs(cfg), r)
        with targets.Place("fs-aaaa-bbbb", r) as place:
            snaps = place.restic().snapshots()
            self.assertEqual({s["item"] for s in snaps}, {"rest", "raid:raid2"})
            ls = {s["item"]: place.restic()("ls", s["id"]).stdout for s in snaps}
        self.assertNotIn("raid2", ls["rest"])
        self.assertNotIn("slimhub-backup", ls["raid:raid2"])
        run = max(s["run"] for s in snaps)
        (srv / "raid2" / "movies" / "x.mkv").write_text("испорчено")
        put(srv / "raid2" / "tv" / "новое", "остаётся")
        with self.foreground(r):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "pick", "items": ["raid:raid2"]}, r)
        self.assertEqual((srv / "raid2" / "movies" / "x.mkv").read_text(), "extra-1")
        self.assertEqual(sorted(p.name for p in (srv / "raid2").iterdir()), ["movies", "slimhub-backup", "tv"])
        # новый сервер, второго массива нет
        targets.FSTAB.write_text("")
        shutil.rmtree(srv)
        with self.foreground(r), self.assertRaises(core.BackupError) as e:
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "pick", "items": ["raid:raid2"]}, r)
        self.assertEqual(e.exception.code, "raid_missing")
        with self.foreground(r):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "full"}, r)
        j = core.read_json(core.RUN / "job.json")
        self.assertEqual((j["state"], j["result"]["skipped"], srv.exists()), ("done", ["raid2"], False))
        self.assertEqual(planning.all_pairs(cfg), [("fs-aaaa-bbbb", "rest")])                        # группы без массивов нет

    def test_storages_travel_with_the_backup(self):
        """Список «Хранилищ» возвращается через их помощника, файл на место файла не ставится."""
        self.fill()
        _, r = self.configure()
        data = {"disks": [{"id": "disk-1", "uuid": "1", "name": "D"}], "libs": [], "clouds": []}
        put(content.storage_list(), json.dumps(data))
        put(b.cloud.ETC / "clouds" / "cloud-0000000a.conf", "pass = SECRET")
        copying.run_backup(core.load_config(), [("fs-aaaa-bbbb", "sys")], r)
        with targets.Place("fs-aaaa-bbbb", r) as place:
            run = max(s["run"] for s in place.restic().snapshots())
            names = place.restic()("ls", "latest", "--tag", "item=slim", check=False).stdout + place.restic()("ls", "latest").stdout
        self.assertNotIn("clouds", names)
        put(content.storage_list(), "{}")                              # список нового сервера
        got = []
        with self.foreground(r), mock.patch.object(content, "import_storages", lambda *a: got.append(a)):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "slim"}, r)
        self.assertEqual([(x[0], x[1]) for x in got], [(data, "fs-aaaa-bbbb")])
        self.assertEqual(content.storage_list().read_text(), "{}")

    def test_restore_does_not_write_media_under_mount_point(self):
        self.fill()
        _, r = self.configure()
        cfg = core.load_config()
        copying.run_backup(cfg, planning.all_pairs(cfg), r)
        shutil.rmtree(self.tipi / "media")
        (self.tipi / "media").mkdir()
        targets.FSTAB.write_text(f"UUID=1 {self.tipi / 'media'} ext4 defaults,nofail 0 2\n")
        with targets.Place("fs-aaaa-bbbb", r) as place:
            run = max(s["run"] for s in place.restic().snapshots())
        r.calls.clear()
        with self.foreground(r), self.assertRaises(core.BackupError):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "full"}, r)
        j = core.read_json(core.RUN / "job.json")
        self.assertEqual((j["state"], j["error"]["error"]), ("error", "media_offline"))
        self.assertEqual(list((self.tipi / "media").iterdir()), [])
        self.assertNotIn(["docker", "stop"], [c[:2] for c in r.calls])

    def test_backup_change_and_restore(self):
        self.fill()
        key, r = self.configure()
        cfg = core.load_config()
        res = copying.run_backup(cfg, planning.all_pairs(cfg), r)
        self.assertEqual(res["errors"], {})
        self.assertEqual(self.job()["state"], "done")
        self.assertIn(["docker", "stop", "-t", "60", "app1"], r.calls)
        self.assertIn(["docker", "start", "app1"], r.calls)
        self.assertEqual(r.nft, [])                                      # VPN не было — интернет не трогаем
        first = report.load_status()["dests"]["fs-aaaa-bbbb"]["last"]
        self.assertEqual(sorted(first), ["photo", "rest", "sys"])

        listing = b.cmd_open({"dest": "fs-aaaa-bbbb"}, r)
        self.assertEqual(listing["dates"][0]["items"],
                         ["slim", "app:migrated/immich", "app:migrated/jellyfin", "photo", "rest"])
        run = listing["dates"][0]["run"]

        db = self.tipi / "app-data" / "migrated" / "immich" / "data" / "db" / "base"
        jf = self.tipi / "app-data" / "migrated" / "jellyfin" / "data" / "cfg"
        db.write_text("broken")
        jf.write_text("jf-v2")
        (self.tipi / "media" / "data" / "images" / "a.jpg").write_text("damaged")

        with self.foreground(r):
            out = b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "pick",
                                 "items": ["app:migrated/immich", "photo"]}, r)
        self.assertTrue(out["ok"])
        self.assertEqual(self.job()["state"], "done", self.job())
        self.assertEqual(db.read_text(), "db-v1")
        self.assertEqual(jf.read_text(), "jf-v2")                        # не выбрано — не тронуто
        self.assertEqual((self.tipi / "media" / "data" / "images" / "a.jpg").read_text(), "photo-a")
        kept = list((self.tipi / ".slimhub-previous").rglob("base"))
        self.assertEqual([p.read_text() for p in kept], ["broken"])      # прежнее отложено
        self.assertFalse((self.tipi / ".slimhub-restore").exists())

    def test_big_files_are_copied_in_the_background(self):
        self.fill()
        put(self.tipi / "media" / "data" / "music" / "s.flac", "song")
        key, r = self.configure({"sys": "daily", "photo": "weekly", "music": "weekly"})
        copying.run_backup(core.load_config(), planning.all_pairs(core.load_config()), r)
        j = self.job()
        self.assertEqual(j["state"], "done", j)
        self.assertEqual([s["id"] for s in j["steps"]], ["check", "stop", "copy", "start"])      # без VPN — без блокировки
        self.assertEqual([(s["id"], s["status"]) for s in j["bg"]],
                         [("files:photo:fs-aaaa-bbbb", "ok"), ("files:music:fs-aaaa-bbbb", "ok"), ("keep", "ok")])
        self.assertEqual(j["bg"][0]["group"], "photo")
        self.assertFalse(j["bgActive"])
        self.assertTrue(all(s["est"] > 0 for s in j["steps"] + j["bg"]))
        self.assertIn("music", report.load_status()["dests"]["fs-aaaa-bbbb"]["last"])

    def test_media_restore_keeps_apps_running(self):
        self.fill()
        key, r = self.configure()
        copying.run_backup(core.load_config(), planning.all_pairs(core.load_config()), r)
        run = b.cmd_open({"dest": "fs-aaaa-bbbb"}, r)["dates"][0]["run"]
        (self.tipi / "media" / "data" / "images" / "a.jpg").write_text("damaged")
        r.calls.clear()
        with self.foreground(r):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "pick", "items": ["photo"]}, r)
        j = self.job()
        self.assertEqual(j["state"], "done", j)
        self.assertEqual((self.tipi / "media" / "data" / "images" / "a.jpg").read_text(), "photo-a")
        self.assertFalse([c for c in r.calls if c[:2] == ["docker", "stop"]])     # программы работают
        self.assertEqual([s["id"] for s in j["steps"]], ["check"])
        self.assertEqual([(s["id"], s["status"]) for s in j["bg"]], [("media:photo", "ok")])
        self.assertFalse((self.tipi / "media" / core.RESTORE_DIR).exists())

    def test_new_install_needs_the_key(self):
        self.fill()
        key, r = self.configure()
        cfg = core.load_config()
        copying.run_backup(cfg, planning.all_pairs(cfg), r)
        shutil.rmtree(core.ETC)
        shutil.rmtree(self.tipi)
        with self.assertRaises(core.BackupError) as e:
            b.cmd_open({"dest": "fs-aaaa-bbbb", "key": "abandon " * 6}, r)
        self.assertEqual(e.exception.code, "wrong_key")
        run = b.cmd_open({"dest": "fs-aaaa-bbbb", "key": key.replace("-", " ").upper()}, r)["dates"][0]["run"]
        with self.foreground(r):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "full", "key": key}, r)
        self.assertEqual((self.tipi / ".env").read_text(), "SECRET=1")
        self.assertEqual((self.tipi / "media" / "torrents" / "file").read_text(), "rest")
        self.assertEqual(core.key_file().read_text().strip(), key)          # копии продолжаются с тем же ключом
        self.assertTrue(core.load_config()["dests"])
        self.assertEqual(list(core.RUN.glob("key.*")), [])

    def test_outward_link_in_media_is_found(self):
        media = targets.media_dir()
        (media / "data" / "images").mkdir(parents=True, exist_ok=True)
        inside = media / "data" / "images" / "inside"
        inside.symlink_to(media / "data")
        self.assertIsNone(recovery.outward_link([media], media))
        outside = media / "data" / "images" / "outside"
        outside.symlink_to("/etc")
        self.assertEqual(recovery.outward_link([media], media), str(outside))
        self.assertEqual(recovery.outward_link([outside], media), str(outside))

    def test_block_flag_does_not_survive_a_reboot(self):
        services._set_stopped(blocked=True, boot=services.boot_id())
        self.assertTrue(services._stopped()["blocked"])
        services._set_stopped(boot="previous-boot")
        self.assertFalse(services._stopped()["blocked"])

    def test_vpn_stays_blocked_until_connected(self):
        self.fill()
        key, r = self.configure({"sys": "daily"})
        answers = iter(["connected"])
        with mock.patch.object(services, "vpn_request", lambda body=None: {"state": next(answers, "disconnected")}), \
                mock.patch.dict(os.environ, {"SLIMHUB_BACKUP_VPN_WAIT": "0.1"}):
            copying.run_backup(core.load_config(), [("fs-aaaa-bbbb", "sys")], r)
        job = self.job()
        self.assertEqual(job["state"], "done", job)                       # данные скопированы: не ошибка, а предупреждение
        self.assertIsNone(job["error"])
        self.assertEqual(job["result"]["vpn"], "failed")
        self.assertEqual(job["result"]["errors"], {})
        self.assertTrue(services._stopped()["blocked"])
        self.assertTrue(json.loads((core.RUN / "public.json").read_text())["blocked"])
        self.assertIn(["docker", "start", "app1"], r.calls)              # программы всё равно запущены
        self.vpn["state"] = "connected"
        self.assertTrue(b.cmd_vpn_retry({}, r)["connected"])
        self.assertFalse(services._stopped()["blocked"])
        self.assertEqual(self.job()["state"], "done")
        self.assertNotIn("vpn", self.job()["result"])                    # предупреждение снято

    def restore_settings(self, runner, vpn_drops=False):
        """Копия и откат настроек (slim) при включённом VPN: интернет блокируется на время отката."""
        self.fill()
        put(self.tipi / "runtipi-cli", "#!/bin/sh\n")
        key, r = self.configure({"sys": "daily"}, runner)
        copying.run_backup(core.load_config(), [("fs-aaaa-bbbb", "sys")], r)
        run = b.cmd_open({"dest": "fs-aaaa-bbbb"}, r)["dates"][0]["run"]
        self.vpn["state"] = "connected"
        self.vpn_drops = vpn_drops
        orig = r.run

        def run_(cmd, *a, **k):
            if self.vpn_drops and cmd[:2] == ["nft", "-f"]:
                self.vpn["state"] = "disconnected"           # VPN пропал сразу после блокировки
            return orig(cmd, *a, **k)
        r.run = run_
        with self.foreground(r), mock.patch.dict(os.environ, {"SLIMHUB_BACKUP_VPN_WAIT": "0.1"}):
            b.cmd_restore({"dest": "fs-aaaa-bbbb", "run": run, "mode": "pick", "items": ["slim"]}, r)
        return r

    def test_runtipi_restarts_only_after_internet_is_back(self):
        r = self.restore_settings(TipiRunner(self.usb))
        self.assertEqual(self.job()["state"], "done", self.job())
        self.assertNotIn("runtipi", self.job()["result"])
        restart = r.calls.index([str(self.tipi / "runtipi-cli"), "restart"])
        unblock = r.calls.index(["nft", "delete", "table", "inet", core.NFT_TABLE])
        self.assertLess(unblock, restart)                  # runtipi-cli скачивает образы: ему нужен интернет

    def test_runtipi_that_did_not_start_is_a_warning_not_an_error(self):
        runner = TipiRunner(self.usb)
        runner.running, runner.cli_rc = False, 1
        self.restore_settings(runner)
        job = self.job()
        self.assertEqual(job["state"], "done", job)
        self.assertIsNone(job["error"])
        self.assertEqual(job["result"]["runtipi"], "not_started")

    def test_vpn_that_did_not_connect_after_restore_is_a_warning_not_an_error(self):
        r = self.restore_settings(TipiRunner(self.usb), vpn_drops=True)
        job = self.job()
        self.assertEqual(job["state"], "done", job)                       # данные восстановлены
        self.assertIsNone(job["error"])
        self.assertEqual(job["result"]["vpn"], "failed")
        self.assertEqual(job["result"]["runtipi"], "skipped")
        self.assertNotIn([str(self.tipi / "runtipi-cli"), "restart"], r.calls)     # иначе контейнеры не создались бы заново
        self.assertTrue(services._stopped()["blocked"])                          # интернет остаётся закрытым
        self.vpn_drops = False                                            # VPN теперь подключается
        self.vpn["state"] = "connected"
        self.assertTrue(b.cmd_vpn_retry({}, r)["connected"])
        self.assertFalse(services._stopped()["blocked"])
        self.assertNotIn("vpn", self.job()["result"])
        self.assertEqual(self.job()["result"]["runtipi"], "skipped")

    def test_apps_start_again_when_copy_fails(self):
        self.fill()
        key, r = self.configure({"sys": "daily"})
        with mock.patch.object(engine.Restic, "backup", side_effect=core.BackupError("no_space")):
            copying.run_backup(core.load_config(), [("fs-aaaa-bbbb", "sys")], r)
        self.assertIn(["docker", "start", "app1"], r.calls)
        self.assertEqual(self.job()["error"]["error"], "no_space")
        self.assertNotIn("last", {k: v for k, v in report.load_status()["dests"]["fs-aaaa-bbbb"].items() if v})

    def test_tick_defers_while_a_film_is_playing(self):
        self.fill()
        key, r = self.configure()
        night = dt.datetime.now()                        # самая первая копия срока не ждёт
        with mock.patch.object(planning, "busy", lambda runner: "playback"):
            self.assertEqual(b.cmd_tick({}, r, night)["skipped"], "playback")
        self.assertEqual(report.load_status()["deferred"], "playback")
        with mock.patch.object(planning, "busy", lambda runner: None):
            self.assertIn("ran", b.cmd_tick({}, r, night))
            self.assertEqual(b.cmd_tick({}, r, night)["skipped"], "not_due")

    def test_missed_copy_warns_once_and_a_new_time_is_not_missed(self):
        self.fill()
        key, r = self.configure({"sys": "daily"})
        did, now = "fs-aaaa-bbbb", dt.datetime.now().replace(microsecond=0)
        st = report.load_status()
        st["dests"][did] = {"last": {"sys": time.time() - 3 * 86400}}
        st["since"] = 1
        report.save_status(st)
        cfg = core.load_config()
        cfg["schedule"]["time"] = (now - dt.timedelta(hours=2)).strftime("%H:%M")
        report.save_config(cfg)
        told = []
        with mock.patch.object(planning, "boot_time", lambda: time.time() - 600), mock.patch.object(services, "notify", lambda c, e, *a: told.append(e)):
            for _ in range(2):
                self.assertEqual(b.cmd_tick({}, r)["skipped"], "not_due")
            self.assertEqual(told.count("missed"), 1)
            self.assertTrue(json.loads((core.RUN / "public.json").read_text())["missed"])
            self.assertTrue(b.cmd_scan({}, r)["missed"])
            copying.run_backup(core.load_config(), [(did, "sys")], r)                       # сделали вручную — предупреждение ушло
            self.assertIsNone(json.loads((core.RUN / "public.json").read_text())["missed"])
            st = report.load_status()
            st["dests"][did]["last"]["sys"] = time.time() - 3 * 86400
            report.save_status(st)
            new = {"time": (now - dt.timedelta(hours=1)).strftime("%H:%M"), "wday": 2, "mday": 5}
            self.assertEqual(b.cmd_settings({"schedule": new}, r)["schedule"], new)
            self.assertIsNone(b.cmd_scan({}, r)["missed"])
        for bad in ({"time": "25:00", "wday": 1, "mday": 1}, {"time": "03:00", "wday": 7, "mday": 1}, {"time": "03:00", "wday": 1, "mday": 31}, "x"):
            with self.assertRaises(core.BackupError):
                b.cmd_settings({"schedule": bad}, r)

    def test_key_of_another_installation_is_not_overwritten(self):
        self.fill()
        self.configure()
        shutil.rmtree(core.ETC)
        with self.assertRaises(core.BackupError) as e:
            self.configure()
        self.assertEqual(e.exception.code, "repo_other_key")
        self.assertIsNone(core.load_config())

    def test_old_versions_prune_and_test_restore(self):
        self.fill()
        key, r = self.configure({"sys": "daily"})
        for _ in range(3):
            copying.run_backup(core.load_config(), [("fs-aaaa-bbbb", "sys")], r)
            time.sleep(1.1)
        st = report.load_status()
        st["dests"]["fs-aaaa-bbbb"].update(pruned=1, tested=1)
        copying.maintain(core.load_config(), st, "fs-aaaa-bbbb", engine.Restic(self.usb / core.REPO_DIR, r))
        self.assertGreater(st["dests"]["fs-aaaa-bbbb"]["tested"], 1)
        slim = [s for s in engine.Restic(self.usb / core.REPO_DIR, r).snapshots() if s["item"] == "slim"]
        # Из трёх копий одного дня остаются свежая и самая первая (restic держит её, пока квоты не заполнены).
        self.assertEqual(len(slim), 2)

    def test_key_can_be_hidden(self):
        key, r = self.configure()
        self.assertEqual(b.cmd_key({}, r)["key"], key)
        b.cmd_hide_key({}, r)
        with self.assertRaises(core.BackupError):
            b.cmd_key({}, r)


if __name__ == "__main__":
    unittest.main()
