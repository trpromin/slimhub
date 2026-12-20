"""Раскладки физической клавиатуры (slimhub/xkb.py). Запуск: python3 -m unittest discover -s tests

Файл правил xkb-data подменён коротким evdev.lst того же формата, swaymsg — подставным sway в памяти,
каталог настроек — временным.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import i18n, xkb  # noqa: E402

LST = """! model
  pc105           Generic 105-key PC

! layout
  us              English (US)
  ru              Russian
  de              German
  ua              Ukrainian
  rs              Serbian

! variant
  intl            us: English (US, intl., with dead keys)
  phonetic        ru: Russian (phonetic)
  nodeadkeys      de: German (no dead keys)
  latin           rs: Serbian (Latin)

! option
  grp                  Switching to another layout
  grp:alt_shift_toggle Alt+Shift
  grp:win_space_toggle Win+Space
  grp:caps_toggle      Caps Lock
  caps:escape          Make Caps Lock an additional Esc
"""


class FakeSway:
    def __init__(self):
        self.layouts = ["English (US)"]
        self.cmds = []
        self.fail_compile = False

    def run(self, args, timeout=5):
        if args[:2] == ["-t", "get_inputs"]:
            return 0, json.dumps([{"type": "pointer", "name": "Mouse"},
                                  {"type": "keyboard", "name": "Power Button", "xkb_layout_names": self.layouts[:1]},
                                  {"type": "keyboard", "name": "AT keyboard", "xkb_layout_names": self.layouts}]), ""
        self.cmds.append(args[0])
        if self.fail_compile:
            self.layouts = ["English (US)"]
            return 0, "", ""
        lay = var = None
        for part in args[0].split("; "):
            if 'xkb_layout "' in part:
                lay = part.split('"')[1].split(",")
            if 'xkb_variant "' in part:
                var = part.split('"')[1].split(",")
        names = []
        for i, l in enumerate(lay or []):
            v = var[i] if var and i < len(var) else ""
            names.append(xkb.describe(l, v) or "?")
        self.layouts = names
        return 0, "", ""


class XkbTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(xkb, "_rules_cache", xkb.parse_lst(LST)),
            mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name}),
        ]
        for p in self.patches:
            p.start()
        self.sway = FakeSway()
        self.sway_patches = [mock.patch.object(xkb, "_swaymsg", self.sway.run), mock.patch.object(xkb, "_sway_ok", lambda: True)]
        for p in self.sway_patches:
            p.start()

    def tearDown(self):
        for p in self.sway_patches + self.patches:
            p.stop()
        self.tmp.cleanup()
        i18n.set_language("en")

    def test_parse(self):
        r = xkb.parse_lst(LST)
        self.assertEqual(r["layouts"]["ru"], "Russian")
        self.assertIn(("phonetic", "Russian (phonetic)"), r["variants"]["ru"])
        self.assertEqual(r["options"]["grp:caps_toggle"], "Caps Lock")
        self.assertNotIn("pc105", r["layouts"])

    def test_catalog(self):
        c = xkb.catalog("en")
        self.assertTrue(c["ok"])
        ids = [l["id"] for l in c["layouts"]]
        self.assertEqual(sorted(ids), ["de", "rs", "ru", "ua", "us"])
        self.assertEqual([s["id"] for s in c["switch"]], ["grp:alt_shift_toggle", "grp:win_space_toggle", "grp:caps_toggle"])
        rs = next(l for l in c["layouts"] if l["id"] == "rs")
        self.assertFalse(rs["latin"])
        self.assertTrue(next(v for v in rs["variants"] if v["id"] == "latin")["latin"])

    def test_clean(self):
        ok = xkb.clean([{"layout": "us"}, {"layout": "ru", "variant": "phonetic"}], None)
        self.assertEqual(ok, ([{"layout": "us", "variant": ""}, {"layout": "ru", "variant": "phonetic"}],
                              ["grp:alt_shift_toggle", "grp:win_space_toggle"]))   # по умолчанию включены оба сочетания
        bad = ([], [{"layout": "xx"}], [{"layout": "ru", "variant": "intl"}], [{"layout": "us"}, {"layout": "us"}],
               [{"layout": "us"}] * 5, [{"layout": 'us" ; exec rm'}], "us", None)
        for b in bad:
            self.assertIsNone(xkb.clean(b, None), b)
        self.assertIsNone(xkb.clean([{"layout": "us"}], "caps:escape"))   # только сочетания переключения

    def test_clean_switch(self):
        us = [{"layout": "us"}]
        self.assertEqual(xkb.clean(us, "grp:caps_toggle")[1], ["grp:caps_toggle"])   # старый формат: одна строка
        self.assertEqual(xkb.clean(us, ["grp:caps_toggle", "grp:win_space_toggle"])[1], ["grp:caps_toggle", "grp:win_space_toggle"])
        for bad in (["grp:alt_shift_toggle", "grp:win_space_toggle", "grp:caps_toggle"],   # больше двух
                    ["grp:caps_toggle", "grp:caps_toggle"], ["caps:escape"], [1], 5):
            self.assertIsNone(xkb.clean(us, bad), bad)

    def test_values(self):
        lay = [{"layout": "us", "variant": ""}, {"layout": "ru", "variant": "phonetic"}]
        self.assertEqual(xkb.xkb_values(lay, ["grp:caps_toggle"]), ("us,ru", ",phonetic", "grp:caps_toggle"))
        self.assertEqual(xkb.xkb_values(lay, ["grp:alt_shift_toggle", "grp:win_space_toggle"])[2],
                         "grp:alt_shift_toggle,grp:win_space_toggle")
        self.assertEqual(xkb.xkb_values(lay[:1], ["grp:caps_toggle"]), ("us", "", ""))
        text = xkb.sway_text(lay, ["grp:caps_toggle"])
        self.assertIn('xkb_layout "us,ru"', text)
        self.assertIn('xkb_variant ",phonetic"', text)

    def test_state_from_sway(self):
        self.sway.layouts = ["German", "Russian (phonetic)"]
        st = xkb.state()
        self.assertEqual(st["layouts"], [{"layout": "de", "variant": ""}, {"layout": "ru", "variant": "phonetic"}])
        self.assertTrue(st["live"])
        self.assertFalse(st["noLatin"])

    def test_apply_saves_and_applies(self):
        res = xkb.apply([{"layout": "us", "variant": ""}, {"layout": "ru", "variant": ""}], ["grp:win_space_toggle"])
        self.assertTrue(res["ok"])
        self.assertEqual(self.sway.layouts, ["English (US)", "Russian"])
        cmd = self.sway.cmds[-1]
        self.assertTrue(cmd.startswith('input type:keyboard xkb_variant ""'))   # вариант сбрасывается первым
        self.assertIn('xkb_options "grp:win_space_toggle"', cmd)
        saved = json.loads(xkb.keyboard_json().read_text(encoding="utf-8"))
        self.assertEqual(saved["switch"], ["grp:win_space_toggle"])
        self.assertIn('xkb_layout "us,ru"', xkb.sway_conf().read_text(encoding="utf-8"))
        # следующий запуск: берётся сохранённое, а не то, что сейчас в sway
        self.sway.layouts = ["German"]
        self.assertEqual([x["layout"] for x in xkb.state()["layouts"]], ["us", "ru"])

    def test_no_latin_warning(self):
        res = xkb.apply([{"layout": "ru", "variant": ""}], None)
        self.assertTrue(res["noLatin"])
        res = xkb.apply([{"layout": "rs", "variant": "latin"}], None)
        self.assertFalse(res["noLatin"])

    def test_compile_failure_not_saved(self):
        self.assertTrue(xkb.apply([{"layout": "us", "variant": ""}], None)["ok"])
        self.sway.fail_compile = True
        res = xkb.apply([{"layout": "de", "variant": ""}, {"layout": "ru", "variant": ""}], None)
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "sway")
        saved = json.loads(xkb.keyboard_json().read_text(encoding="utf-8"))
        self.assertEqual(saved["layouts"], [{"layout": "us", "variant": ""}])

    def test_bad_args(self):
        res = xkb.apply([{"layout": "zz"}], None)
        self.assertEqual(res["code"], "bad_args")
        self.assertEqual(self.sway.cmds, [])
        self.assertFalse(xkb.keyboard_json().exists())

    def test_without_sway(self):
        with mock.patch.object(xkb, "_sway_ok", lambda: False):
            res = xkb.apply([{"layout": "de", "variant": "nodeadkeys"}], None)
            self.assertTrue(res["ok"])
            self.assertFalse(res["live"])
        self.assertEqual(self.sway.cmds, [])
        self.assertIn('xkb_variant "nodeadkeys"', xkb.sway_conf().read_text(encoding="utf-8"))

    def test_no_xkb_data(self):
        with mock.patch.object(xkb, "_rules_cache", None), mock.patch.object(xkb, "RULES_DIR", Path(self.tmp.name) / "none"):
            self.assertEqual(xkb.catalog("en")["code"], "no_xkb")
            self.assertEqual(xkb.state()["code"], "no_xkb")


if __name__ == "__main__":
    unittest.main()
