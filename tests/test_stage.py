"""Размер сцены и масштаб под экран (slimhub/web/stage.js). Нужен node; без него тест пропускается.
Запуск: python3 -m unittest discover -s tests"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

STAGE_JS = Path(__file__).resolve().parent.parent / "slimhub" / "web" / "stage.js"


def size(mode, iw, ih):
    code = f"const S=require({json.dumps(str(STAGE_JS))});process.stdout.write(JSON.stringify(S.size({json.dumps(mode)},{iw},{ih})))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "нет node")
class StageSize(unittest.TestCase):
    def check_cover(self, r, iw, ih):
        # полотно целиком на экране и по одной оси без полей
        self.assertLessEqual(r["w"] * r["sc"], iw + 0.01)
        self.assertLessEqual(r["h"] * r["sc"], ih + 0.01)
        self.assertTrue(abs(r["x"]) < 0.5 or abs(r["y"]) < 0.5)

    def test_adaptive_16x9_unchanged(self):
        r = size("adaptive", 1920, 1080)
        self.assertEqual((r["w"], r["h"]), (1280, 720))
        self.assertAlmostEqual(r["sc"], 1.5)
        self.assertAlmostEqual(r["x"], 0)
        self.assertAlmostEqual(r["y"], 0)

    def test_adaptive_no_borders(self):
        for iw, ih, w, h in [(1920, 1200, 1152, 720), (2560, 1080, 1707, 720), (1024, 768, 960, 720), (1080, 1920, 960, 1707)]:
            r = size("adaptive", iw, ih)
            self.assertEqual((r["w"], r["h"]), (w, h), (iw, ih))
            self.assertLess(abs(r["x"]) + abs(r["y"]), 1, (iw, ih))

    def test_adaptive_limits(self):
        r = size("adaptive", 5120, 1440)          # 32:9 — ширина упирается в предел, поля слева и справа
        self.assertEqual((r["w"], r["h"]), (1720, 720))
        self.assertGreater(r["x"], 0)
        self.check_cover(r, 5120, 1440)

    def test_fit_keeps_old_canvas(self):
        r = size("fit", 1024, 768)
        self.assertEqual((r["w"], r["h"]), (1280, 720))
        self.assertAlmostEqual(r["sc"], 0.8)
        self.assertAlmostEqual(r["y"], 96)

    def test_fill_covers_screen(self):
        r = size("fill", 1024, 768)
        self.assertEqual((r["w"], r["h"]), (1280, 720))
        self.assertGreaterEqual(r["w"] * r["sc"], 1024)
        self.assertGreaterEqual(r["h"] * r["sc"], 768 - 0.01)

    def test_unknown_mode_is_adaptive(self):
        self.assertEqual(size("", 1920, 1200)["w"], 1152)


if __name__ == "__main__":
    unittest.main()
