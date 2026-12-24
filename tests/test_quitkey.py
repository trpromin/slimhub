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

    def test_almost_any_remote_key(self):
        # закрывает удержание, короткое нажатие доходит до программы: «Назад», «Удалить», Esc годятся
        for k in ("Escape", "Delete", "BrowserBack", "ContextMenu", "MediaStop", "F9", "PageDown"):
            self.assertEqual(keymap.normalize({"quit": [k, None]})["quit"][0], k, k)
        # их держат, чтобы набирать, стирать и листать, или их уже держит sway
        for k in ("q", "1", " ", "Backspace", "Tab", "Home", "AudioVolumeUp", "AudioVolumeMute", "PowerOff", "Super+q"):
            self.assertEqual(keymap.normalize({"quit": [k, None]})["quit"][0], None, k)

    def test_win_q_belongs_to_quit_only(self):
        n = keymap.normalize({"mute": ["Super+q", "Super+q"]})
        self.assertEqual(n["mute"], [None, None])

    def test_keysym(self):
        self.assertEqual(quitkey.keysym("MediaStop"), "XF86AudioStop")
        self.assertEqual(quitkey.keysym("ColorF0Red"), "XF86Red")
        self.assertEqual(quitkey.keysym("F12"), "F12")
        self.assertEqual(quitkey.keysym("Escape"), "Escape")
        self.assertEqual(quitkey.keysym("BrowserBack"), "XF86Back")
        self.assertEqual(quitkey.keysym("Delete"), "Delete")
        self.assertEqual(quitkey.keysym("PageDown"), "Next")
        self.assertIsNone(quitkey.keysym("F25"))
        self.assertIsNone(quitkey.keysym("q"))          # буква сломала бы набор текста
        self.assertIsNone(quitkey.keysym("Backspace"))
        self.assertIsNone(quitkey.keysym("Unknown"))
        self.assertIsNone(quitkey.keysym(None))

    def test_hold_bindings(self):
        down, up = quitkey.bind_lines("XF86Back")
        self.assertTrue(down.startswith("bindsym --no-repeat --no-warn XF86Back exec gdbus call"))
        self.assertIn("quitDown [] {}", down)
        self.assertTrue(up.startswith("bindsym --release --no-warn XF86Back exec gdbus call"))
        self.assertIn("quitUp [] {}", up)
        # лаунчер не отвечает — кнопка сразу уходит программе, без режима sway с привязками (иначе поймали бы её снова)
        self.assertIn("|| (swaymsg mode slimhub-pass >/dev/null && (wtype -k XF86Back || true) && swaymsg mode default", down)
        for line in (down, up):
            self.assertNotIn('"', line)              # кавычки теряются при swaymsg на лету
            self.assertNotIn(";", line)              # sway делит по «;» и «,» строку на отдельные команды
            self.assertNotIn(",", line)

    def test_criteria_protects_launcher(self):
        self.assertIn(r"(?!io\.github\.trpromin\.slimhub$)", quitkey.CRITERIA)   # окно лаунчера не закрывается

    def test_old_delete_hold_option_moves_here(self):
        self.assertEqual(quitkey.remote_key({"delHold": True}), "Delete")
        self.assertEqual(quitkey.remote_key({"delHold": True, "keys": {"quit": ["F9", None]}}), "F9")
        self.assertIsNone(quitkey.remote_key({}))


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
        r = quitkey.sync({"keys": {"quit": ["MediaStop", None]}})
        self.assertEqual(r, {"ok": True, "key": "XF86AudioStop"})
        self.assertEqual(self.sway.cmds, quitkey.bind_lines("XF86AudioStop"))
        self.assertIn("# keysym: XF86AudioStop", self.text())
        self.assertIn("# hold: 1", self.text())
        self.assertIn("bindsym --release --no-warn XF86AudioStop", self.text())
        self.sway.cmds.clear()
        self.assertTrue(quitkey.sync({"keys": {"quit": ["MediaStop", None]}})["ok"])    # без изменений — sway не трогаем
        self.assertEqual(self.sway.cmds, [])
        self.assertTrue(quitkey.sync({"keys": {"quit": ["Escape", None]}})["ok"])
        self.assertEqual(self.sway.cmds, ["unbindsym XF86AudioStop", "unbindsym --release XF86AudioStop", *quitkey.bind_lines("Escape")])

    def test_old_press_binding_is_replaced(self):
        """Прежний файл закрывал по нажатию: даже с той же кнопкой его надо переписать на удержание."""
        quitkey.conf_path().parent.mkdir(parents=True, exist_ok=True)
        quitkey.conf_path().write_text("# keysym: F9\nbindsym --no-repeat F9 [con_id=__focused__] kill\n", encoding="utf-8")
        self.assertTrue(quitkey.sync({"keys": {"quit": ["F9", None]}})["ok"])
        self.assertEqual(self.sway.cmds, ["unbindsym F9", "unbindsym --release F9", *quitkey.bind_lines("F9")])
        self.assertNotIn("kill", self.text())

    def test_clear(self):
        quitkey.sync({"keys": {"quit": ["F9", None]}})
        self.sway.cmds.clear()
        self.assertTrue(quitkey.sync({})["ok"])
        self.assertEqual(self.sway.cmds, ["unbindsym F9", "unbindsym --release F9"])
        self.assertNotIn("bindsym", self.text().replace("# Создано", ""))
        self.assertIsNone(quitkey.saved_keysym())

    def test_sway_rejects(self):
        self.sway.fail_bind = True
        r = quitkey.sync({"keys": {"quit": ["F9", None]}})
        self.assertFalse(r["ok"])
        self.assertIn("boom", r["error"])
        self.assertIsNone(quitkey.saved_keysym())      # в файл неудачная привязка не попадает

    def test_without_sway_only_file(self):
        with mock.patch.object(quitkey, "_sway_ok", lambda: False):
            self.assertTrue(quitkey.sync({"keys": {"quit": ["F9", None]}})["ok"])
        self.assertEqual(self.sway.cmds, [])
        self.assertEqual(quitkey.saved_keysym(), "F9")


if __name__ == "__main__":
    unittest.main()
