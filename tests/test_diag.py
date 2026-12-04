"""DIAG: тесты диагностики отрисовки (вырезать вместе с slimhub/diag.py). Запуск: python3 -m unittest discover -s tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import APP_ID, diag  # noqa: E402


def ppm(w, h, rgb, comment=False):
    head = b"P6\n" + (b"# grim\n" if comment else b"") + f"{w} {h}\n255\n".encode()
    return head + bytes(rgb) * (w * h)


class ImageTest(unittest.TestCase):
    def test_parse_ppm(self):
        w, h, px = diag.parse_ppm(ppm(4, 3, (10, 20, 30)))
        self.assertEqual((w, h, len(px)), (4, 3, 36))

    def test_parse_ppm_with_comment(self):
        w, h, _ = diag.parse_ppm(ppm(2, 2, (0, 0, 0), comment=True))
        self.assertEqual((w, h), (2, 2))

    def test_parse_ppm_rejects_short_and_wrong(self):
        with self.assertRaises(ValueError):
            diag.parse_ppm(b"P6\n4 4\n255\n" + b"\x00" * 10)
        with self.assertRaises(ValueError):
            diag.parse_ppm(b"P5\n1 1\n255\n\x00")

    def test_mean_luma_rgb_and_rgba(self):
        w, h, px = diag.parse_ppm(ppm(8, 8, (30, 60, 90)))
        self.assertAlmostEqual(diag.mean_luma(px, w, h, w * 3, 3, step=1), 60.0)
        rgba = bytes((100, 100, 100, 255)) * 16
        self.assertAlmostEqual(diag.mean_luma(rgba, 4, 4, 16, 4, step=2), 100.0)

    def test_dark_ratio_matches_bug(self):
        # Тот самый баг: всё умножено на ~0,037 — отношение экран/страница далеко ниже порога 0,35
        page = diag.mean_luma(bytes((120, 40, 40)) * 64, 8, 8, 24, 3, step=1)
        screen = diag.mean_luma(bytes((4, 1, 1)) * 64, 8, 8, 24, 3, step=1)
        self.assertLess(screen / page, 0.05)


class TimelineTest(unittest.TestCase):
    def test_event_and_tail(self):
        with tempfile.TemporaryDirectory() as d:
            tl = diag.Timeline(Path(d) / "timeline.log")
            tl.event("start", pid=1)
            tl.event("gtk.window", prop="suspended", value=True)
            rows = [json.loads(x) for x in tl.tail()]
            self.assertEqual([r["kind"] for r in rows], ["start", "gtk.window"])
            self.assertIn("t", rows[0])

    def test_rotation_keeps_limited_files(self):
        with tempfile.TemporaryDirectory() as d:
            tl = diag.Timeline(Path(d) / "timeline.log", max_bytes=300, keep=2)
            for i in range(60):
                tl.event("x", i=i, pad="a" * 40)
            names = sorted(p.name for p in Path(d).iterdir())
            self.assertEqual(names, ["timeline.log", "timeline.log.1", "timeline.log.2"])
            self.assertLessEqual((Path(d) / "timeline.log").stat().st_size, 300)


class IncidentsTest(unittest.TestCase):
    def test_new_prune_resolve(self):
        with tempfile.TemporaryDirectory() as d:
            inc = diag.Incidents(Path(d), keep=3)
            made = [inc.new("dark") for _ in range(5)]
            self.assertEqual(len([p for p in Path(d).iterdir() if p.is_dir()]), 3)
            self.assertEqual(inc.resolve(made[-1].name), made[-1])
            self.assertIsNone(inc.resolve("../../etc"))      # имя из JS не выводит за пределы папки
            self.assertIsNone(inc.resolve("нет-такой"))

    def test_reason_is_sanitized(self):
        with tempfile.TemporaryDirectory() as d:
            p = diag.Incidents(Path(d)).new("../F9 ручной")
            self.assertEqual(p.parent, Path(d))
            self.assertNotIn("/", p.name.split("-", 2)[-1])


class SwayTest(unittest.TestCase):
    def tree(self, *wins):
        return {"type": "root", "nodes": [{"type": "workspace", "name": "1", "nodes": list(wins), "floating_nodes": []}]}

    def win(self, app_id, visible=True):
        return {"type": "con", "pid": 5, "app_id": app_id, "visible": visible, "nodes": [], "floating_nodes": []}

    def test_only_launcher_visible(self):
        self.assertTrue(diag.launcher_alone_visible(self.tree(self.win(APP_ID), self.win("firefox", False)), APP_ID))

    def test_other_window_visible(self):
        self.assertFalse(diag.launcher_alone_visible(self.tree(self.win(APP_ID), self.win("chrome-x")), APP_ID))
        self.assertFalse(diag.launcher_alone_visible(self.tree(self.win("chrome-x")), APP_ID))
        self.assertFalse(diag.launcher_alone_visible(self.tree(), APP_ID))

    def test_event_summary_filters_noise(self):
        self.assertIsNone(diag.sway_event_summary({"change": "title", "container": {"app_id": "chrome"}}))
        s = diag.sway_event_summary({"change": "focus", "container": {"app_id": APP_ID, "visible": True, "fullscreen_mode": 1}})
        self.assertEqual((s["change"], s["app_id"], s["fullscreen"]), ("focus", APP_ID, 1))
        s = diag.sway_event_summary({"change": "focus", "current": {"name": "4"}, "old": {"name": "1"}})
        self.assertEqual((s["ws"], s["old"]), ("4", "1"))

    def test_log_filter(self):
        self.assertTrue(diag.interesting_log_line("00:00:49 [ERROR] [sway/desktop/output.c:300] Page-flip failed"))
        self.assertFalse(diag.interesting_log_line("00:00:01 [INFO] [sway] Loading config"))


if __name__ == "__main__":
    unittest.main()
