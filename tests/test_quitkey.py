"""Кнопка «Закрыть приложение» (slimhub/quitkey.py): привязка sway для кнопки пульта. Запуск: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from slimhub import i18n, keymap, quitkey  # noqa: E402


class QuitKeys(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(keymap.DEFAULT_KEYS["quit"], [None, "Super+q"])
        self.assertEqual(keymap.normalize({"quit": ["MediaStop", "x"]})["quit"], ["MediaStop", "Super+q"])   # Win+Q не меняется

    def test_letters_and_shared_keys_rejected(self):
        for k in ("q", "Escape", "Tab", "Delete", "Home", "AudioVolumeUp", "BrowserBack", "Super+q"):
            self.assertEqual(keymap.normalize({"quit": [k, None]})["quit"][0], None, k)
        self.assertEqual(keymap.normalize({"quit": ["F9", None]})["quit"][0], "F9")

    def test_win_q_belongs_to_quit_only(self):
        n = keymap.normalize({"mute": ["Super+q", "Super+q"]})
        self.assertEqual(n["mute"], [None, None])

    def test_keysym(self):
        self.assertEqual(quitkey.keysym("MediaStop"), "XF86AudioStop")
        self.assertEqual(quitkey.keysym("ColorF0Red"), "XF86Red")
        self.assertEqual(quitkey.keysym("F12"), "F12")
        self.assertIsNone(quitkey.keysym("F25"))
        self.assertIsNone(quitkey.keysym("q"))          # буква сломала бы набор текста
        self.assertIsNone(quitkey.keysym("Escape"))
        self.assertIsNone(quitkey.keysym("Unknown"))
        self.assertIsNone(quitkey.keysym(None))

    def test_command_protects_launcher(self):
        cmd = quitkey.bind_command("XF86Red")
        self.assertTrue(cmd.startswith("bindsym --no-repeat XF86Red [con_id=__focused__ app_id="))
        self.assertIn(r"(?!io\.github\.trpromin\.slimhub$)", cmd)   # окно лаунчера не закрывается
        self.assertTrue(cmd.endswith("kill"))


class FakeSway:
    def __init__(self):
        self.cmds = []
        self.fail_bind = False

    def run(self, cmd):
        self.cmds.append(cmd)
        return (1, "boom") if cmd.startswith("bindsym") and self.fail_bind else (0, "")


class Sync(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.tmp = tempfile.TemporaryDirectory()
        self.sway = FakeSway()
        self.patches = [mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name}),
                        mock.patch.object(quitkey, "_swaymsg", self.sway.run),
                        mock.patch.object(quitkey, "_sway_ok", lambda: True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def text(self):
        return quitkey.conf_path().read_text(encoding="utf-8")

    def test_bind_and_rebind(self):
        r = quitkey.sync({"quit": ["MediaStop", None]})
        self.assertEqual(r, {"ok": True, "key": "XF86AudioStop"})
        self.assertEqual(self.sway.cmds, [quitkey.bind_command("XF86AudioStop")])
        self.assertIn("# keysym: XF86AudioStop", self.text())
        self.assertIn("bindsym --no-repeat XF86AudioStop", self.text())
        self.sway.cmds.clear()
        self.assertTrue(quitkey.sync({"quit": ["MediaStop", None]})["ok"])      # без изменений — sway не трогаем
        self.assertEqual(self.sway.cmds, [])
        self.assertTrue(quitkey.sync({"quit": ["F9", None]})["ok"])
        self.assertEqual(self.sway.cmds, ["unbindsym XF86AudioStop", quitkey.bind_command("F9")])

    def test_clear(self):
        quitkey.sync({"quit": ["F9", None]})
        self.sway.cmds.clear()
        self.assertTrue(quitkey.sync({})["ok"])
        self.assertEqual(self.sway.cmds, ["unbindsym F9"])
        self.assertNotIn("bindsym", self.text().replace("# Создано", ""))
        self.assertIsNone(quitkey.saved_keysym())

    def test_sway_rejects(self):
        self.sway.fail_bind = True
        r = quitkey.sync({"quit": ["F9", None]})
        self.assertFalse(r["ok"])
        self.assertIn("boom", r["error"])
        self.assertIsNone(quitkey.saved_keysym())      # в файл неудачная привязка не попадает

    def test_without_sway_only_file(self):
        with mock.patch.object(quitkey, "_sway_ok", lambda: False):
            self.assertTrue(quitkey.sync({"quit": ["F9", None]})["ok"])
        self.assertEqual(self.sway.cmds, [])
        self.assertEqual(quitkey.saved_keysym(), "F9")


if __name__ == "__main__":
    unittest.main()
