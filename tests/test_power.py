"""Тесты подсчёта энергопотребления (power.py). Запуск: python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import power  # noqa: E402

DISKSTATS = """   8       0 sda 1200 10 9000 300 400 20 5000 100 0 500 400 0 0 0 0
   8       1 sda1 1100 10 8000 290 390 20 4900 90 0 480 380 0 0 0 0
   8      16 sdb 50 0 400 10 5 0 40 2 0 12 12 0 0 0 0
 259       0 nvme0n1 9000 0 70000 800 7000 0 60000 900 0 1500 1700 0 0 0 0
   7       0 loop0 10 0 20 1 0 0 0 0 0 1 1 0 0 0 0
"""


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class Tz(unittest.TestCase):
    def setUp(self):
        self.old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        time.tzset()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        if self.old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.old_tz
        time.tzset()
        self.tmp.cleanup()

    def fake_sys(self, energy_uj=None, max_range=1_000_000):
        sysr = self.root / "sys"
        if energy_uj is not None:
            z = sysr / "class" / "powercap" / "intel-rapl:0"
            write(z / "name", "package-0\n")
            write(z / "energy_uj", f"{energy_uj}\n")
            write(z / "max_energy_range_uj", f"{max_range}\n")
            write(sysr / "class" / "powercap" / "intel-rapl:0:0" / "name", "core\n")
        for name, rot in (("sda", 1), ("sdb", 1), ("nvme0n1", 0), ("loop0", 1)):
            write(sysr / "block" / name / "queue" / "rotational", f"{rot}\n")
        return sysr


class TestRapl(Tz):
    def test_zones_only_packages(self):
        sysr = self.fake_sys(energy_uj=0)
        self.assertEqual([z.name for z in power.rapl_zones(sysr)], ["intel-rapl:0"])

    def test_watts_and_wraparound(self):
        sysr = self.fake_sys(energy_uj=900_000)
        m = power.RaplMeter(sysr)
        self.assertTrue(m.readable)
        self.assertIsNone(m.watts(now=100.0))          # первый замер
        write(sysr / "class" / "powercap" / "intel-rapl:0" / "energy_uj", "100000\n")   # переполнение
        self.assertAlmostEqual(m.watts(now=102.0), 0.1)  # (1_000_000 − 900_000 + 100_000) мкДж / 2 с

    def test_no_access(self):
        m = power.RaplMeter(self.fake_sys())
        self.assertFalse(m.zones)
        self.assertIsNone(m.watts(now=1.0))


class TestDisks(Tz):
    def test_parse_diskstats(self):
        d = power.parse_diskstats(DISKSTATS)
        self.assertEqual(d["sda"], 1600)
        self.assertEqual(d["sdb"], 55)

    def test_rotational(self):
        self.assertEqual(power.rotational_disks(self.fake_sys()), ["sda", "sdb"])

    def test_states(self):
        proc = self.root / "proc"
        write(proc / "diskstats", DISKSTATS)
        a = power.DiskActivity(["sda", "sdb"], standby_after_s=600, proc=proc)
        self.assertEqual(a.states(now=0), ["idle", "idle"])
        write(proc / "diskstats", DISKSTATS.replace(" sda 1200 ", " sda 1201 "))
        self.assertEqual(a.states(now=3), ["active", "idle"])
        self.assertEqual(a.states(now=700), ["standby", "standby"])


class TestModel(Tz):
    def test_parts_sum_to_total(self):
        cfg = dict(power.DEFAULTS)
        p = power.model_watts(cfg, 5.0, ["idle", "active"])
        dc = 5.0 + 0.55 + 1.5 + 6.5
        self.assertAlmostEqual(p["total"], dc / 0.87)
        self.assertAlmostEqual(p["cpu"] + p["disks"] + p["base"] + p["loss"], p["total"])

    def test_calibration(self):
        cfg = dict(power.DEFAULTS, scale=1.1, offset_w=2.0)
        p = power.model_watts(cfg, 5.0, [])
        raw = (5.0 + 6.5) / 0.87
        self.assertAlmostEqual(p["total"], raw * 1.1 + 2.0)
        self.assertAlmostEqual(p["cpu"] + p["disks"] + p["base"] + p["loss"], p["total"])

    def test_cpu_estimate(self):
        cfg = dict(power.DEFAULTS)
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 0), 2.5)
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 100), 35.0)
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 250), 35.0)


class TestLog(Tz):
    def test_split_by_hour_and_day(self):
        lg = power.EnergyLog()
        t0 = time.mktime((2026, 12, 8, 23, 30, 0, 0, 0, -1))
        lg.add(t0, t0 + 3600, 20.0)               # 23:30–00:30, 20 Вт → по 10 Вт·ч в два дня
        self.assertAlmostEqual(lg.days["2026-12-08"], 10.0)
        self.assertAlmostEqual(lg.days["2026-12-09"], 10.0)
        self.assertEqual(lg.since, "2026-12-08")
        hours = lg.last_hours(t0 + 3600, 3)
        self.assertEqual(hours, [None, 20.0, 20.0])
        self.assertAlmostEqual(lg.avg_watts(t0 + 3600), 20.0)
        self.assertAlmostEqual(lg.month_wh(t0 + 3600), 20.0)

    def test_prev_month_and_trim(self):
        lg = power.EnergyLog({"days": {"2026-11-30": 300.0, "2025-01-01": 5.0}, "hours": {"2026-12-01T00": [1, 2]}})
        now = time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
        self.assertAlmostEqual(lg.prev_month_wh(now), 300.0)
        lg.trim(now)
        self.assertNotIn("2025-01-01", lg.days)
        self.assertNotIn("2026-12-01T00", lg.hours)

    def test_avg_needs_ten_minutes(self):
        lg = power.EnergyLog()
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        lg.add(t0, t0 + 60, 30.0)
        self.assertIsNone(lg.avg_watts(t0 + 60))


class TestMeter(Tz):
    def test_sample_accumulates_and_persists(self):
        sysr = self.fake_sys(energy_uj=0)
        proc = self.root / "proc"
        write(proc / "diskstats", DISKSTATS)
        path = self.root / "state" / "energy.json"
        m = power.EnergyMeter({}, path, sys_root=sysr, proc=proc)
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        r = m.sample(10, now=t0, mono=0.0)
        self.assertEqual(r["source"], "model")    # RAPL: первый замер ещё без разницы
        self.assertEqual(r["disks"], 2)
        write(sysr / "class" / "powercap" / "intel-rapl:0" / "energy_uj", "15000000\n")  # 15 Дж за 3 с = 5 Вт
        r = m.sample(10, now=t0 + 3, mono=3.0)
        self.assertEqual(r["source"], "rapl")
        self.assertAlmostEqual(r["parts"]["cpu"], 5.0 / 1.0, places=1)
        self.assertGreater(r["todayKwh"], 0)
        self.assertEqual(len(r["hours"]), 24)
        m.save()
        data = json.loads(path.read_text())
        self.assertEqual(data["since"], "2026-12-09")
        m2 = power.EnergyMeter({}, path, sys_root=sysr, proc=proc)
        self.assertAlmostEqual(m2.log.days["2026-12-09"], m.log.days["2026-12-09"])

    def test_gap_not_counted(self):
        m = power.EnergyMeter({"disks": []}, self.root / "e.json", sys_root=self.fake_sys(), proc=self.root / "proc")
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        m.sample(0, now=t0, mono=0.0)
        r = m.sample(0, now=t0 + 3600, mono=3600.0)   # лаунчер спал час — не считаем
        self.assertEqual(r["todayKwh"], 0)
        self.assertEqual(r["source"], "model")

    def test_broken_state_file(self):
        path = self.root / "energy.json"
        path.write_text("{oops")
        m = power.EnergyMeter({"disks": []}, path, sys_root=self.fake_sys(), proc=self.root / "proc")
        self.assertEqual(m.log.days, {})


if __name__ == "__main__":
    unittest.main()
