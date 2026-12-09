"""Тесты подсчёта энергопотребления (power.py). Запуск: python3 -m unittest discover -s tests"""
import json
import subprocess
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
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
        disks = (("sda", 1, "TOSHIBA MQ01ABD100", 0), ("sdb", 1, "ST4000VN008-2DR1", 0), ("sdc", 0, "Samsung SSD 860", 0),
                 ("sdd", 1, "Mystery HDD", 0), ("sde", 0, "USB stick", 1), ("nvme0n1", 0, "KINGSTON SNV2S", 0), ("loop0", 1, "", 0))
        for name, rot, model, rem in disks:
            write(sysr / "block" / name / "queue" / "rotational", f"{rot}\n")
            write(sysr / "block" / name / "removable", f"{rem}\n")
            write(sysr / "block" / name / "size", "1953525168\n")
            write(sysr / "block" / name / "device" / "model", f"{model}\n")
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

    def test_disk_info_kinds(self):
        info = {d["name"]: d for d in power.disk_info(self.fake_sys())}
        self.assertEqual({n: d["kind"] for n, d in info.items()},
                         {"sda": "hdd25", "sdb": "hdd35", "sdc": "ssd", "sdd": "hdd", "nvme0n1": "nvme"})
        self.assertNotIn("sde", info)         # съёмный
        self.assertNotIn("loop0", info)
        self.assertEqual(info["sda"]["size_gb"], 1000)

    def test_override(self):
        info = {d["name"]: d["kind"] for d in power.disk_info(self.fake_sys(), {"sdd": "hdd35", "sda": "bogus"})}
        self.assertEqual(info["sdd"], "hdd35")
        self.assertEqual(info["sda"], "hdd25")   # неизвестное значение игнорируется

    def test_form_from_model(self):
        for m, k in (("TOSHIBA MQ01ABD100", "hdd25"), ("WDC WD10SPZX-24Z10", "hdd25"), ("WDC WD40EFRX-68N32N0", "hdd35"),
                     ("ST1000LM048-2E7172", "hdd25"), ("ST2000DM008-2FR102", "hdd35"), ("HGST HTS541010A9E680", "hdd25"),
                     ("Unknown 123", None), ("", None)):
            self.assertEqual(power.form_from_model(m), k, m)

    def test_disk_watts(self):
        cfg = power._merge(power.DEFAULTS, {})
        self.assertEqual(power.disk_watts(cfg, "hdd25", "active"), 1.7)
        self.assertEqual(power.disk_watts(cfg, "nvme", "idle"), 0.5)
        self.assertAlmostEqual(power.disk_watts(cfg, "hdd", "idle"), (0.6 + 4.5) / 2)    # среднее
        self.assertEqual(power.disk_watts(cfg, "ssd", "standby"), 0.3)

    def test_io_ticks_and_busy_power(self):
        self.assertEqual(power.parse_io_ticks(DISKSTATS)["sda"], 500)
        self.assertNotIn("sda", power.parse_io_ticks("8 0 sda 1 2 3"))                 # короткая строка
        cfg = power._merge(power.DEFAULTS, {})
        self.assertAlmostEqual(power.disk_watts(cfg, "hdd25", "active", 0.5), 1.15)     # между 0,6 и 1,7
        self.assertAlmostEqual(power.disk_watts(cfg, "hdd25", "active", 1.0), 1.7)
        self.assertAlmostEqual(power.disk_watts(cfg, "hdd25", "active", 3.0), 1.7)           # доля ограничена
        self.assertEqual(power.disk_watts(cfg, "hdd25", "active", None), 1.7)           # нет данных — «работа»
        self.assertEqual(power.disk_watts(cfg, "hdd25", "idle", 0.9), 0.6)              # busy учитывается только при active
        proc = self.root / "proc"
        write(proc / "diskstats", DISKSTATS)
        a = power.DiskActivity(["sda"], standby_after_s=0, proc=proc)
        a.states(now=0.0)
        self.assertEqual(a.busy, {})                                                    # первый замер без разницы
        write(proc / "diskstats", DISKSTATS.replace(" sda 1200 10 9000 300 400 20 5000 100 0 500 ", " sda 1201 10 9000 300 400 20 5000 100 0 2000 "))
        a.states(now=3.0)                                                               # +1500 мс из 3000
        self.assertAlmostEqual(a.busy["sda"], 0.5)

    def test_states(self):
        proc = self.root / "proc"
        write(proc / "diskstats", DISKSTATS)
        a = power.DiskActivity(["sda", "sdb"], standby_after_s=600, proc=proc)
        self.assertEqual(a.states(now=0), ["idle", "idle"])
        write(proc / "diskstats", DISKSTATS.replace(" sda 1200 ", " sda 1201 "))
        self.assertEqual(a.states(now=3), ["active", "idle"])
        self.assertEqual(a.states(now=700), ["standby", "standby"])


real_run = subprocess.run


class TestModel(Tz):
    def test_parts_include_losses(self):
        cfg = power._merge(power.DEFAULTS, {})
        p = power.model_watts(cfg, 5.0, 2.0, 3.5, 3.0)
        self.assertAlmostEqual(p["total"], 13.5 / 0.85)
        self.assertAlmostEqual(p["cpu"] + p["disks"] + p["board"] + p["memory"], p["total"])
        self.assertNotIn("loss", p)

    def test_calibration(self):
        cfg = power._merge(power.DEFAULTS, {"scale": 1.1, "offset_w": 2.0})
        p = power.model_watts(cfg, 5.0, 2.0, 3.5, 3.0)
        self.assertAlmostEqual(p["total"], 13.5 / 0.85 * 1.1 + 2.0)
        self.assertAlmostEqual(p["cpu"] + p["disks"] + p["board"] + p["memory"], p["total"])

    def test_cpu_estimate(self):
        cfg = power._merge(power.DEFAULTS, {})
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 0, 35.0), 2.5)
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 100, 35.0), 35.0)
        self.assertAlmostEqual(power.cpu_model_watts(cfg, 250, 35.0), 35.0)

    DMI = """Handle 0x0040, DMI type 17, 40 bytes
Memory Device
\tSize: 8 GB
\tType: DDR4

Handle 0x0041, DMI type 17, 40 bytes
Memory Device
\tSize: No Module Installed
\tType: Unknown

Handle 0x0042, DMI type 17, 40 bytes
Memory Device
\tSize: 8192 MB
\tType: DDR4
"""

    def test_parse_dmi(self):
        self.assertEqual(power.parse_dmi_memory(self.DMI), (2, "DDR4"))
        self.assertIsNone(power.parse_dmi_memory("Memory Device\n\tSize: No Module Installed\n"))
        self.assertIsNone(power.parse_dmi_memory(""))

    def test_detect_memory(self):
        cfg = power._merge(power.DEFAULTS, {})
        self.assertEqual(power.detect_memory(cfg), {"dimms": 2, "type": None, "detected": False})   # помощника нет — 2
        manual = power.detect_memory(power._merge(cfg, {"dimms": 4, "dimm_type": "DDR5"}))
        self.assertEqual(manual, {"dimms": 4, "type": "DDR5", "detected": True})
        self.assertEqual(power.detect_memory(power._merge(cfg, {"dimms_fallback": 1}))["dimms"], 1)
        helper = self.root / "dmi"
        write(helper, "#!/bin/sh\ncat <<'EOF'\n" + self.DMI + "EOF\n")
        helper.chmod(0o755)
        with mock.patch("subprocess.run", lambda cmd, **kw: real_run(cmd[2:], **kw)):
            got = power.detect_memory(power._merge(cfg, {"dmi_helper": str(helper)}))
        self.assertEqual(got, {"dimms": 2, "type": "DDR4", "detected": True})
        broken = self.root / "dmi2"
        write(broken, "#!/bin/sh\nexit 1\n")
        broken.chmod(0o755)
        with mock.patch("subprocess.run", lambda cmd, **kw: real_run(cmd[2:], **kw)):
            self.assertFalse(power.detect_memory(power._merge(cfg, {"dmi_helper": str(broken)}))["detected"])

    def test_board_and_dimm_follow_cpu_load(self):
        cfg = power._merge(power.DEFAULTS, {})
        self.assertAlmostEqual(power.board_watts(cfg, 0.0), 3.0)
        self.assertAlmostEqual(power.board_watts(cfg, 1.0), 5.0)
        self.assertAlmostEqual(power.board_watts(cfg, 0.5), 4.0)
        self.assertAlmostEqual(power.board_watts(cfg, 7.0), 5.0)                       # загрузка ограничена
        ddr4 = {"dimms": 2, "type": "DDR4"}
        self.assertAlmostEqual(power.dimm_watts(cfg, ddr4, 0.0), 2.0)
        self.assertAlmostEqual(power.dimm_watts(cfg, ddr4, 1.0), 5.0)
        self.assertAlmostEqual(power.dimm_watts(cfg, {"dimms": 2, "type": "DDR5"}, 0.0), 3.0)
        self.assertAlmostEqual(power.dimm_watts(cfg, {"dimms": 2, "type": None}, 1.0), 5.0)   # тип неизвестен — default
        fixed = power._merge(cfg, {"board_w": 4.0})                                    # обычное число — без зависимости от загрузки
        self.assertEqual(power.board_watts(fixed, 0.0), 4.0)
        self.assertEqual(power.board_watts(fixed, 1.0), 4.0)

    def test_cpu_max_from_pl1_then_fallback(self):
        cfg = power._merge(power.DEFAULTS, {})
        sysr = self.fake_sys(energy_uj=0)
        zones = power.rapl_zones(sysr)
        self.assertEqual(power.cpu_max_watts(cfg, zones), power.CPU_MAX_FALLBACK_W)
        write(zones[0] / "constraint_0_power_limit_uw", "35000000\n")
        self.assertEqual(power.cpu_max_watts(cfg, zones), 35.0)
        self.assertEqual(power.cpu_max_watts(power._merge(cfg, {"cpu_max_w": 20}), zones), 20.0)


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
        self.assertAlmostEqual(lg.day_wh(t0 + 3600), 20.0)

    def test_avg_day_excludes_today_and_first_day(self):
        now = time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
        days = {"2026-06-01": 100.0, "2026-06-02": 300.0, "2026-06-03": 500.0, "2026-12-09": 40.0, "2024-01-01": 9999.0}
        lg = power.EnergyLog({"since": "2026-06-01", "days": days})
        kwh, n = lg.avg_day_kwh(now)
        self.assertEqual(n, 2)                                   # без первого (неполного) дня, сегодняшнего и старше 12 месяцев
        self.assertAlmostEqual(kwh, 0.4)
        self.assertEqual(power.EnergyLog({"since": "2026-12-09", "days": {"2026-12-09": 5.0}}).avg_day_kwh(now), (None, 0))

    def test_trim(self):
        lg = power.EnergyLog({"days": {"2026-11-30": 300.0, "2025-01-01": 5.0}, "hours": {"2026-12-01T00": [1, 2]}})
        now = time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
        lg.trim(now)
        self.assertNotIn("2025-01-01", lg.days)
        self.assertNotIn("2026-12-01T00", lg.hours)

    def test_avg_needs_ten_minutes(self):
        lg = power.EnergyLog()
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        lg.add(t0, t0 + 60, 30.0)
        self.assertIsNone(lg.avg_watts(t0 + 60))


class TestMeter(Tz):
    def meter(self, cfg=None, energy_uj=None):
        sysr = self.fake_sys(energy_uj=energy_uj)
        proc = self.root / "proc"
        write(proc / "diskstats", DISKSTATS)
        write(proc / "meminfo", "MemTotal:       16777216 kB\n")
        return power.EnergyMeter(cfg or {}, self.root / "state" / "energy.json", sys_root=sysr, proc=proc), sysr

    def test_sample_accumulates_and_persists(self):
        m, sysr = self.meter(energy_uj=0)
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        r = m.sample(10, now=t0, mono=0.0)
        self.assertEqual(r["source"], "model")    # RAPL: первый замер ещё без разницы
        self.assertEqual(r["disks"], 5)
        self.assertEqual([d["kind"] for d in r["drives"]], ["nvme", "hdd25", "hdd35", "ssd", "hdd"])
        self.assertEqual(r["drives"][1], {"name": "sda", "kind": "hdd25", "model": "TOSHIBA MQ01ABD100", "sizeGb": 1000,
                                          "state": "idle", "busy": 0.0, "watts": 0.6})
        write(sysr / "class" / "powercap" / "intel-rapl:0" / "energy_uj", "15000000\n")  # 15 Дж за 3 с = 5 Вт
        r = m.sample(10, now=t0 + 3, mono=3.0)
        self.assertEqual(r["source"], "rapl")
        self.assertAlmostEqual(sum(r["parts"].values()), r["watts"], delta=0.1)
        self.assertNotIn("loss", r["parts"])
        self.assertGreater(r["dayKwh"], 0)
        self.assertEqual(r["memory"], {"dimms": 2, "type": None, "detected": False})
        self.assertEqual(r["forecastBasis"], "now")                              # замеров меньше 10 минут — по мощности сейчас
        self.assertAlmostEqual(r["avgDayKwh"], r["watts"] * 24 / 1000, delta=0.002)
        self.assertEqual(set(r["parts"]), {"cpu", "disks", "board", "memory"})
        self.assertEqual(len(r["hours"]), 24)
        m.save()
        data = json.loads(m.path.read_text())
        self.assertEqual(data["since"], "2026-12-09")
        m2 = power.EnergyMeter({}, m.path, sys_root=sysr, proc=self.root / "proc")
        self.assertAlmostEqual(m2.log.days["2026-12-09"], m.log.days["2026-12-09"])

    def test_disks_list_and_user_override_merge(self):
        m, _ = self.meter({"disks": ["sda"], "disk_w": {"hdd25": [1.0, 2.0, 0.5]}})
        self.assertEqual([d["name"] for d in m.info], ["sda"])
        self.assertEqual(m.cfg["disk_w"]["hdd25"], [1.0, 2.0, 0.5])
        self.assertEqual(m.cfg["disk_w"]["nvme"], power.DEFAULTS["disk_w"]["nvme"])   # остальное осталось

    def test_rescan_finds_new_disk_and_disabled_keeps_list(self):
        m, sysr = self.meter({"enabled": False})
        m.scanned_at = 0.0                       # тест ведёт своё «монотонное» время с нуля
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        self.assertEqual(len(m.sample(5, now=t0, mono=0.0)["drives"]), 5)
        write(sysr / "block" / "sdf" / "queue" / "rotational", "0\n")
        write(sysr / "block" / "sdf" / "removable", "0\n")
        write(sysr / "block" / "sdf" / "device" / "model", "New SSD\n")
        self.assertEqual(len(m.sample(5, now=t0 + 3, mono=3.0)["drives"]), 5)      # ещё не пересканировали
        r = m.sample(5, now=t0 + 40, mono=40.0)
        self.assertEqual(len(r["drives"]), 6)
        self.assertEqual(r["dayKwh"], 0)                                            # при enabled=false энергия не копится

    def test_gap_not_counted(self):
        m, _ = self.meter({"disks": []})
        t0 = time.mktime((2026, 12, 9, 10, 0, 0, 0, 0, -1))
        m.sample(0, now=t0, mono=0.0)
        r = m.sample(0, now=t0 + 3600, mono=3600.0)   # лаунчер спал час — не считаем
        self.assertEqual(r["dayKwh"], 0)
        self.assertEqual(r["forecastBasis"], "now")
        self.assertEqual(r["source"], "model")

    def test_broken_state_file(self):
        path = self.root / "energy.json"
        path.write_text("{oops")
        m = power.EnergyMeter({"disks": []}, path, sys_root=self.fake_sys(), proc=self.root / "proc")
        self.assertEqual(m.log.days, {})


if __name__ == "__main__":
    unittest.main()
