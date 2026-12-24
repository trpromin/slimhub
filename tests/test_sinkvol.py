"""Громкость по устройствам (slimhub/sinkvol.py): шаг 5 %, память, потолок 60 % при смене, 25 % для нового."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from slimhub import sinkvol  # noqa: E402


class Fake:
    """Один PipeWire на двоих: текущее устройство по умолчанию и громкость каждого устройства."""

    def __init__(self, vols):
        self.vols, self.default = dict(vols), None
        self.sets = []

    def sink(self):
        return self.default

    def volume(self):
        return self.vols[self.default]

    def setter(self, level, node):
        self.sets.append(level)
        self.vols[self.default] = level
        return True


class SnapTest(unittest.TestCase):
    def test_snap(self):
        self.assertEqual([sinkvol.snap(47, 1), sinkvol.snap(47, -1)], [50, 45])
        self.assertEqual([sinkvol.snap(50, 1), sinkvol.snap(50, -1)], [55, 45])
        self.assertEqual([sinkvol.snap(100, 1), sinkvol.snap(0, -1)], [100, 0])
        self.assertEqual([sinkvol.snap(98, 1), sinkvol.snap(3, -1)], [100, 0])

    def test_target(self):
        self.assertEqual(sinkvol.target_for(None), 25)
        self.assertEqual(sinkvol.target_for(80), 60)
        self.assertEqual(sinkvol.target_for(100), 60)
        self.assertEqual(sinkvol.target_for(35), 35)
        self.assertEqual(sinkvol.target_for(33), 35)      # приводится к шагу 5 %


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "v.json"
        self.pw = Fake({"hdmi": 40, "bt": 90})
        self.w = sinkvol.Watcher(self.path, self.pw.sink, self.pw.volume, self.pw.setter)

    def test_start_only_remembers(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.assertEqual(self.pw.sets, [])
        self.assertEqual(sinkvol.load(self.path), {"hdmi": 40})

    def test_user_change_is_remembered(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.pw.vols["hdmi"] = 55
        self.w.tick()
        self.assertEqual(sinkvol.load(self.path)["hdmi"], 55)

    def test_new_device_gets_25(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.pw.default = "bt"                     # у наушников стояло 90 %, но они новые
        self.w.tick()
        self.assertEqual(self.pw.sets, [25])
        self.assertEqual(self.pw.vols["bt"], 25)

    def test_known_device_comes_back_capped(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.pw.vols["hdmi"] = 80                  # на телевизоре сделали 80 %
        self.w.tick()
        self.pw.default = "bt"
        self.w.tick()                              # наушники новые: 25
        self.pw.vols["bt"] = 30
        self.w.tick()
        self.pw.default = "hdmi"
        self.w.tick()                              # вернулись: было 80, ставим не больше 60
        self.assertEqual(self.pw.sets, [25, 60])
        self.pw.default = "bt"
        self.w.tick()                              # у наушников запомнено 30
        self.assertEqual(self.pw.sets[-1], 30)

    def test_memory_survives_restart(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.pw.vols["hdmi"] = 45
        self.w.tick()
        w2 = sinkvol.Watcher(self.path, self.pw.sink, self.pw.volume, self.pw.setter)
        self.pw.default = "bt"
        w2.tick()                                  # запуск на «bt»: просто запоминаем
        self.pw.default = "hdmi"
        w2.tick()
        self.assertEqual(self.pw.vols["hdmi"], 45)

    def test_prepare_sets_before_switch(self):
        self.pw.default = "hdmi"
        self.w.tick()
        self.assertEqual(self.w.prepare("bt", "42"), 25)
        self.assertEqual(sinkvol.load(self.path)["bt"], 25)


if __name__ == "__main__":
    unittest.main()
