"""Окружение WebKitGTK (slimhub/webkitenv.py): параллельная сборка мусора JavaScriptCore выключена во всех программах
с окном WebKit, и это сделано ДО `import gi` (JSC читает переменные при первом запуске). Запуск: python3 -m unittest"""
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub import webkitenv  # noqa: E402

# программы, в которых есть WebKit.WebView
APPS = ["slimhub/app.py", "slimhub/cinema/app.py", "slimhub/photos/app.py", "slimhub/music/app.py",
        "slimhub/tv/app.py", "slimhub/webapp.py"]


class Apply(unittest.TestCase):
    def test_sets_missing(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            got = webkitenv.apply()
            self.assertEqual(os.environ["JSC_useConcurrentGC"], "0")
            self.assertEqual(got, {"JSC_useConcurrentGC": "0"})
            self.assertNotIn("GSK_RENDERER", os.environ)

    def test_render_adds_graphics(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            webkitenv.apply(render=True)
            self.assertEqual(os.environ["WEBKIT_DISABLE_DMABUF_RENDERER"], "1")
            self.assertEqual(os.environ["GSK_RENDERER"], "ngl")
            self.assertEqual(os.environ["JSC_useConcurrentGC"], "0")

    def test_own_value_wins(self):
        with mock.patch.dict(os.environ, {"JSC_useConcurrentGC": "1"}, clear=True):
            webkitenv.apply()
            self.assertEqual(os.environ["JSC_useConcurrentGC"], "1")

    def test_report(self):
        with mock.patch.dict(os.environ, {"JSC_useConcurrentGC": "0"}, clear=True):
            self.assertIn("JSC_useConcurrentGC=0", webkitenv.report())
            self.assertIn("GSK_RENDERER=-", webkitenv.report())


class Order(unittest.TestCase):
    def test_every_webkit_app_applies_before_gi(self):
        for rel in APPS:
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("WebKit.WebView", src, rel)
            call = re.search(r"^webkitenv\.apply\(", src, re.M)
            gi = re.search(r"^import gi\b", src, re.M)
            self.assertTrue(call, f"{rel}: нет webkitenv.apply()")
            self.assertLess(call.start(), gi.start(), f"{rel}: webkitenv.apply() должен идти до import gi")

    def test_music_and_tv_also_render(self):
        for rel in ("slimhub/music/app.py", "slimhub/tv/app.py"):
            self.assertIn("webkitenv.apply(render=True)", (ROOT / rel).read_text(encoding="utf-8"), rel)


if __name__ == "__main__":
    unittest.main()
