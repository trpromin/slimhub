"""Дата, время и часовой пояс (slimhub/sysclock.py). Запуск: python3 -m unittest discover -s tests

timedatectl заменён подставным systemd-timedated в памяти: он понимает те же аргументы, что передаёт
sysclock.py, и отвечает текстом и ошибками как настоящий timedatectl с LC_ALL=C.
"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import i18n, sysclock  # noqa: E402

ZONES = ["Africa/Abidjan", "America/Argentina/Buenos_Aires", "America/New_York", "Asia/Kolkata",
         "Europe/Berlin", "Europe/Moscow", "UTC"]


class FakeTimedated:
    def __init__(self):
        self.tz = "Europe/Berlin"
        self.ntp = True
        self.can_ntp = True
        self.synced = True
        self.allowed = True
        self.time = None
        self.calls = []

    def run(self, args, timeout=10):
        self.calls.append(list(args))
        a = list(args)
        if a == ["show"]:
            yn = lambda v: "yes" if v else "no"   # noqa: E731
            return 0, (f"Timezone={self.tz}\nLocalRTC=no\nCanNTP={yn(self.can_ntp)}\nNTP={yn(self.ntp)}\n"
                       f"NTPSynchronized={yn(self.synced)}\nTimeUSec=Sun 2026-12-20 12:00:00 CET\n"), ""
        if a == ["list-timezones"]:
            return 0, "\n".join(ZONES) + "\n", ""
        if not self.allowed:
            return 1, "", "Failed to set time zone: Access denied\n"
        if a[0] == "set-timezone":
            if a[1] not in ZONES:
                return 1, "", f"Failed to set time zone: Invalid or not installed time zone '{a[1]}'\n"
            self.tz = a[1]
            return 0, "", ""
        if a[0] == "set-ntp":
            if not self.can_ntp:
                return 1, "", "Failed to set ntp: NTP not supported\n"
            self.ntp = a[1] == "true"
            return 0, "", ""
        if a[0] == "set-time":
            if self.ntp:
                return 1, "", "Failed to set time: Automatic time synchronization is enabled\n"
            self.time = a[1]
            return 0, "", ""
        return 1, "", "Unknown command verb\n"


class ParseTest(unittest.TestCase):
    def test_show(self):
        p = sysclock.parse_show("Timezone=Europe/Berlin\nNTP=yes\nbroken line\n=x\n")
        self.assertEqual(p, {"Timezone": "Europe/Berlin", "NTP": "yes"})

    def test_tz_from_link(self):
        self.assertEqual(sysclock.tz_from_link("../usr/share/zoneinfo/Europe/Berlin"), "Europe/Berlin")
        self.assertEqual(sysclock.tz_from_link("/usr/share/zoneinfo/posix/Asia/Kolkata"), "Asia/Kolkata")
        self.assertEqual(sysclock.tz_from_link("/usr/share/zoneinfo/UTC"), "UTC")
        self.assertIsNone(sysclock.tz_from_link("/etc/something"))
        self.assertIsNone(sysclock.tz_from_link("/usr/share/zoneinfo/../../etc/passwd x"))

    def test_offset(self):
        winter = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
        summer = datetime(2026, 7, 15, 12, tzinfo=timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo("Europe/Berlin")
        except Exception:  # noqa: BLE001 — на Windows без пакета tzdata поясов нет
            self.skipTest("нет базы часовых поясов")
        self.assertEqual(sysclock.utc_offset("Europe/Berlin", winter), "+01:00")
        self.assertEqual(sysclock.utc_offset("Europe/Berlin", summer), "+02:00")
        self.assertEqual(sysclock.utc_offset("Asia/Kolkata", winter), "+05:30")
        self.assertEqual(sysclock.utc_offset("America/New_York", winter), "-05:00")
        self.assertEqual(sysclock.utc_offset("No/Such_Zone", winter), "")

    def test_manual(self):
        self.assertEqual(sysclock.parse_manual("2026-12-20 14:30:00"), datetime(2026, 12, 20, 14, 30))
        self.assertEqual(sysclock.parse_manual("2026-12-20 14:30"), datetime(2026, 12, 20, 14, 30))
        self.assertIsNone(sysclock.parse_manual("2026-02-30 10:00"))
        self.assertIsNone(sysclock.parse_manual("1999-01-01 10:00"))
        self.assertIsNone(sysclock.parse_manual("2026-12-20; reboot"))
        self.assertIsNone(sysclock.parse_manual(None))

    def test_classify(self):
        self.assertEqual(sysclock.classify("Failed to set time: Interactive authentication required."), "denied")
        self.assertEqual(sysclock.classify("Failed to set ntp: NTP not supported"), "no_ntp")
        self.assertEqual(sysclock.classify("whatever"), "failed")


class TimedatedTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")
        self.fake = FakeTimedated()
        self._run = sysclock._run
        sysclock._run = self.fake.run

    def tearDown(self):
        sysclock._run = self._run
        i18n.set_language("en")

    def test_state(self):
        st = sysclock.state()
        self.assertTrue(st["ok"])
        self.assertEqual(st["tz"], "Europe/Berlin")
        self.assertTrue(st["ntp"] and st["canNtp"] and st["synced"])

    def test_zones(self):
        res = sysclock.zones()
        self.assertTrue(res["ok"])
        self.assertEqual([z["id"] for z in res["zones"]], ZONES)

    def test_set_timezone(self):
        res = sysclock.set_timezone("Asia/Kolkata")
        self.assertTrue(res["ok"])
        self.assertEqual(res["tz"], "Asia/Kolkata")
        self.assertIn(["set-timezone", "Asia/Kolkata"], self.fake.calls)

    def test_set_timezone_rejects_unknown_and_junk(self):
        for bad in ("Mars/Olympus", "Europe/Berlin; rm -rf /", "", None, "../etc/passwd"):
            res = sysclock.set_timezone(bad)
            self.assertFalse(res["ok"], bad)
            self.assertEqual(res["code"], "bad_tz")
        self.assertFalse(any(c[0] == "set-timezone" for c in self.fake.calls))

    def test_manual_time_needs_ntp_off(self):
        res = sysclock.set_time("2026-12-20 14:30:00")
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "ntp_on")
        self.assertIsNone(self.fake.time)
        self.assertTrue(sysclock.set_ntp(False)["ok"])
        res = sysclock.set_time("2026-12-20 14:30")
        self.assertTrue(res["ok"])
        self.assertEqual(self.fake.time, "2026-12-20 14:30:00")

    def test_bad_time(self):
        self.fake.ntp = False
        res = sysclock.set_time("2026-13-01 10:00")
        self.assertEqual(res["code"], "bad_time")
        self.assertIsNone(self.fake.time)

    def test_no_ntp_service(self):
        self.fake.can_ntp = False
        self.fake.ntp = False
        res = sysclock.set_ntp(True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "no_ntp")

    def test_denied(self):
        self.fake.allowed = False
        res = sysclock.set_timezone("UTC")
        self.assertEqual(res["code"], "denied")
        self.assertIn("polkit", res["error"])

    def test_missing_timedatectl(self):
        def missing(args, timeout=10):
            raise sysclock.TimedatectlMissing()
        sysclock._run = missing
        st = sysclock.state()
        self.assertFalse(st["ok"])
        self.assertEqual(st["code"], "no_timedated")
        self.assertEqual(sysclock.set_ntp(True)["code"], "no_timedated")


if __name__ == "__main__":
    unittest.main()
