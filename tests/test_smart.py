"""Контроль здоровья дисков (slimhub/smart.py): разбор lsblk и smartctl, уведомления без повторов."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import smart  # noqa: E402

CFG = {**smart.DEFAULTS, "notify_url": "https://ntfy.example/x", "language": "ru"}
DISK = {"name": "sda", "path": "/dev/sda", "model": "Disk A", "serial": "S1", "size": 10 ** 12, "kind": "ssd", "role": "raid"}
MD_OK = "md0 : active raid1 sdb[1] sda[0]\n      976630464 blocks super 1.2 [2/2] [UU]\n"
MD_BAD = "md0 : active raid1 sda[0]\n      976630464 blocks super 1.2 [2/1] [U_]\n"


def ata(passed=True, temp=30, **raw):
    ids = {"realloc": 5, "pending": 197, "crc": 199}
    return {"smart_status": {"passed": passed}, "temperature": {"current": temp},
            "ata_smart_attributes": {"table": [{"id": ids[k], "raw": {"value": v}} for k, v in raw.items()]}}


class TestDisks(unittest.TestCase):
    def test_roles(self):
        tree = [
            {"name": "nvme0n1", "type": "disk", "rota": False, "children": [{"type": "part", "mountpoints": ["/"]}]},
            {"name": "sda", "type": "disk", "rota": False, "children": [{"type": "raid1", "mountpoints": ["/mnt/x"]}]},
            {"name": "sdb", "type": "disk", "rota": True, "mountpoints": [None]},
            {"name": "loop0", "type": "loop"}, {"name": "zram0", "type": "disk"},
        ]
        self.assertEqual([(d["name"], d["role"], d["kind"]) for d in smart.parse_disks(tree)],
                         [("nvme0n1", "system", "nvme"), ("sda", "raid", "ssd"), ("sdb", "other", "hdd")])

    def test_degraded(self):
        self.assertEqual(smart.degraded_arrays(MD_OK), [])
        self.assertEqual(smart.degraded_arrays(MD_BAD), ["md0"])


class TestStoppedArray(unittest.TestCase):
    TEXT = "Personalities : [raid1]\nmd0 : inactive sda[0](S)\n      9427968 blocks super 1.2\n\nunused devices: <none>\n"

    def test_stopped(self):
        self.assertEqual(smart.stopped_arrays(self.TEXT, {"a:b"}, lambda n: "a:b"), ["md0"])
        self.assertEqual(smart.stopped_arrays(self.TEXT, {"a:b"}, lambda n: "c:d"), [])                  # диск из чужого NAS
        self.assertEqual(smart.stopped_arrays(self.TEXT.replace("1.2", "external:imsm"), set(), lambda n: ""), [])
        self.assertEqual(smart.stopped_arrays("md0 : active raid1 sda[0]\n      1 blocks super 1.2 [2/1] [U_]\n", set(), lambda n: ""), [])

    def test_message_once_until_fixed(self):
        collect = lambda prev, **kw: smart.collect([], None, smart.DEFAULTS, prev, "", 1000, **kw)       # noqa: E731
        st = collect({}, stopped=["md0"], offline=True)
        lines, level, after = smart.new_messages(st, "ru")
        self.assertEqual((len(lines), level, st["level"]), (1, "crit", "crit"))
        self.assertIn("md0 не запущен", lines[0])
        st["notified"] = after
        self.assertEqual(smart.new_messages(collect(st, stopped=["md0"], offline=True), "ru")[0], [])
        fixed = collect(st)
        fixed["notified"] = smart.new_messages(fixed, "ru")[2]
        self.assertEqual(fixed["notified"], {})
        self.assertIn("Медиатека не подключена", smart.new_messages(collect(fixed, offline=True), "ru")[0][0])

    def test_media_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            f, m = Path(tmp) / "fstab", Path(tmp) / "mounts"
            f.write_text("UUID=1 /opt/runtipi/media ext4 defaults,nofail 0 2\n")
            m.write_text("/dev/vda / ext4 rw 0 0\n")
            self.assertTrue(smart.media_offline(f, m))
            m.write_text("/dev/md0 /opt/runtipi/media ext4 rw 0 0\n")
            self.assertFalse(smart.media_offline(f, m))
            f.write_text("UUID=2 /srv/raid2 ext4 defaults 0 2\n#UUID=3 /srv/raid3 ext4 defaults 0 2\nUUID=4 /srv/x ext4 defaults 0 2\n")
            self.assertEqual(smart.extras_offline(f, m), ["raid2"])
            m.write_text("/dev/md1 /srv/raid2 ext4 rw 0 0\n")
            self.assertEqual(smart.extras_offline(f, m), [])


class TestEvaluate(unittest.TestCase):
    def ev(self, data, prev=None, kind="ssd", now=1000.0):
        return smart.evaluate(data, kind, CFG, prev or {}, now)

    def test_levels(self):
        self.assertEqual(self.ev(ata())["level"], "ok")
        self.assertEqual(self.ev(ata(realloc=3))["level"], "warn")
        self.assertEqual(self.ev(ata(pending=1))["level"], "crit")
        self.assertEqual(self.ev(ata(passed=False))["level"], "crit")

    def test_temperature_hysteresis(self):
        hot = self.ev(ata(temp=70))
        self.assertEqual(hot["level"], "warn")
        self.assertEqual(self.ev(ata(temp=68), hot)["level"], "warn")
        self.assertEqual(self.ev(ata(temp=66), hot)["level"], "ok")
        self.assertEqual(self.ev(ata(temp=80))["level"], "crit")

    def test_crc_only_growth(self):
        first = self.ev(ata(crc=40))
        self.assertEqual(first["level"], "ok")
        grown = self.ev(ata(crc=41), first)
        self.assertEqual([p["code"] for p in grown["problems"]], ["crc"])
        self.assertEqual(self.ev(ata(crc=41), grown, now=1000 + smart.CRC_KEEP + 1)["level"], "ok")

    def test_nvme(self):
        log = {"critical_warning": 0, "percentage_used": 95, "media_errors": 0, "available_spare": 100,
               "available_spare_threshold": 10}
        r = self.ev({"nvme_smart_health_information_log": log}, kind="nvme")
        self.assertEqual((r["level"], r["wear"]), ("warn", 95))
        r = self.ev({"nvme_smart_health_information_log": {**log, "critical_warning": 4}}, kind="nvme")
        self.assertEqual(r["level"], "crit")


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "status.json"
        self.sent = []
        self.ok = True

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, data, mdstat=MD_OK):
        def sender(url, text, level):
            self.sent.append((text, level))
            return self.ok
        return smart.check(CFG, self.file, [DISK], lambda p: data, mdstat, sender, now=1000.0)

    def test_notifies_once_and_again_on_growth(self):
        self.run_check(ata())
        self.assertEqual(self.sent, [])
        self.run_check(ata(realloc=2))
        self.run_check(ata(realloc=2))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("переназначенные секторы: 2", self.sent[0][0])
        self.run_check(ata(realloc=5))
        self.assertEqual(len(self.sent), 2)

    def test_retry_after_failed_delivery(self):
        self.ok = False
        self.run_check(ata(pending=1))
        self.ok = True
        self.run_check(ata(pending=1))
        self.run_check(ata(pending=1))
        self.assertEqual([level for _, level in self.sent], ["crit", "crit"])

    def test_degraded_array(self):
        st = self.run_check(ata(), MD_BAD)
        self.assertEqual((st["level"], st["degraded"]), ("crit", ["md0"]))
        self.run_check(ata(), MD_BAD)
        self.assertEqual(len(self.sent), 1)

    def test_sleeping_or_silent_disk_keeps_result(self):
        self.run_check(ata(pending=1))
        for data in ({"asleep": True}, None):
            st = self.run_check(data)
            self.assertEqual(st["disks"][0]["level"], "crit")
        self.assertEqual(len(self.sent), 1)

    def test_summary(self):
        self.assertIsNone(smart.summary(self.file))
        self.run_check(ata())
        s = smart.summary(self.file, now=1000.0 + smart.STALE_AFTER + 1)
        self.assertTrue(s["stale"])
        self.assertEqual(s["disks"][0]["model"], "Disk A")
        self.assertNotIn("id", s["disks"][0])


if __name__ == "__main__":
    unittest.main()
