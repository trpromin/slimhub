"""Кнопки управления: web/keys.js (интерфейс) и slimhub/keymap.py (плеер mpv). Нужен node; без него проверки keys.js пропускаются.
Запуск: python3 -m unittest discover -s tests"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from slimhub import actions, keymap  # noqa: E402
from slimhub.cinema import player  # noqa: E402

KEYS_JS = ROOT / "slimhub" / "web" / "keys.js"


def js(expr):
    """Вычислить выражение с модулем K = keys.js, вернуть результат как JSON."""
    code = f"const K=require({json.dumps(str(KEYS_JS))});process.stdout.write(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "нет node")
class WebKeys(unittest.TestCase):
    def test_defaults_match_python(self):
        self.assertEqual(js("K.DEFAULT_KEYS"), keymap.DEFAULT_KEYS)

    def test_every_action_is_listed_once(self):
        ids = js("K.ACTIONS.map(a => a[0])")
        self.assertEqual(sorted(ids), sorted(keymap.DEFAULT_KEYS))
        self.assertEqual(len(ids), len(set(ids)))

    def test_fixed_actions_are_not_in_settings(self):
        shown = js("K.GROUPS.reduce((a, g) => a.concat(g[1].map(x => x[0])), [K.POWER[0]])")
        self.assertEqual(set(shown) & set(keymap.FIXED), set())
        self.assertEqual(set(shown) | set(keymap.FIXED), set(keymap.DEFAULT_KEYS))

    def test_actions_from_defaults(self):
        def act(key, code=0):
            return js("K.actionOf(K.defaults(), { key: %s, keyCode: %d })" % (json.dumps(key), code))
        self.assertEqual(act("ArrowUp"), "up")
        self.assertEqual(act("Enter"), "ok")
        self.assertEqual(act("Escape"), "back")
        self.assertEqual(act("F2"), "menu")
        self.assertEqual(act("ContextMenu"), "menu")
        self.assertEqual(act("M"), "mute")          # буквы без учёта регистра
        self.assertEqual(act("Delete"), "del")
        self.assertEqual(act("Power"), "power")     # у кнопки питания e.key бывает разным
        self.assertEqual(act("XF86PowerOff"), "power")
        self.assertEqual(act("Unidentified", 461), "back")   # «Назад» на пультах webOS
        self.assertIsNone(act("q"))

    def test_navigation_keys_are_fixed(self):
        # стрелки и OK не переназначаются, их кнопки нельзя отдать другому действию
        self.assertEqual(js("K.FIXED"), ["up", "down", "left", "right", "ok"])
        for act in ("up", "down", "left", "right", "ok"):
            r = js("K.assign(K.defaults(), %s, 1, 'w')" % json.dumps(act))
            self.assertTrue(r["rejected"], act)
            self.assertEqual(r["map"][act], keymap.DEFAULT_KEYS[act])
        for key in ("ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter"):
            r = js("K.assign(K.defaults(), 'mute', 1, %s)" % json.dumps(key))
            self.assertTrue(r["rejected"], key)
            self.assertEqual(r["map"]["mute"], keymap.DEFAULT_KEYS["mute"])
        # занятая прежде настройка очищается при загрузке
        raw = {"up": ["w", "x"], "mute": ["ArrowUp", "Enter"], "del": ["ArrowLeft", "z"]}
        n = js("K.normalize(%s)" % json.dumps(raw))
        self.assertEqual(n["up"], keymap.DEFAULT_KEYS["up"])
        self.assertEqual(n["mute"], [None, None])
        self.assertEqual(n["del"], [None, "z"])

    def test_back_keys_survive_rebinding(self):
        # «Назад» остаётся на Esc и кнопках пультов, пока клавишу не отдали другому действию
        m = "K.assign(K.defaults(), 'back', 0, 'b').map"
        self.assertEqual(js("K.actionOf(%s, { key: 'b' })" % m), "back")
        self.assertEqual(js("K.actionOf(%s, { key: 'Escape' })" % m), "back")
        m2 = "K.assign(K.defaults(), 'menu', 0, 'Escape').map"
        self.assertEqual(js("K.actionOf(%s, { key: 'Escape' })" % m2), "menu")

    def test_assign_swaps_taken_key(self):
        r = js("K.assign(K.defaults(), 'volUp', 0, 'm')")
        self.assertEqual(r["map"]["volUp"][0], "m")
        self.assertEqual(r["map"]["mute"][1], "AudioVolumeUp")    # «Без звука» получила прежнюю кнопку «Громче»
        self.assertEqual(r["other"], ["mute", 1])
        self.assertEqual(r["old"], "AudioVolumeUp")

    def test_assign_free_key_and_clear(self):
        r = js("K.assign(K.defaults(), 'mute', 1, 'x')")
        self.assertEqual(r["map"]["mute"], ["AudioVolumeMute", "x"])
        self.assertIsNone(r["other"])
        r = js("K.assign(K.defaults(), 'mute', 1, null)")
        self.assertEqual(r["map"]["mute"], ["AudioVolumeMute", None])

    def test_normalize_matches_python(self):
        raw = {"up": ["W", ""], "down": "bad", "ok": ["Enter", 5], "nope": ["x", "y"], "mute": ["a" * 40, "Q"]}
        self.assertEqual(js("K.normalize(%s)" % json.dumps(raw)), keymap.normalize(raw))

    def test_quit_keys(self):
        # «Закрыть приложение»: Win+Q неизменна, кнопка пульта — почти любая (закрывает удержание)
        self.assertEqual(js("K.DEFAULT_KEYS.quit"), [None, "Super+q"])
        self.assertTrue(js("K.locked('quit', 1)"))
        self.assertFalse(js("K.locked('quit', 0)"))
        r = js("K.assign(K.defaults(), 'quit', 1, 'F9')")
        self.assertEqual(r["reason"], "locked")
        for key in ("q", "Backspace", "Tab", "Home", "AudioVolumeUp"):     # их держат или их уже держит sway
            r = js("K.assign(K.defaults(), 'quit', 0, %s)" % json.dumps(key))
            self.assertEqual(r["reason"], "quitKey", key)
        for key in ("Escape", "Delete", "BrowserBack"):
            self.assertEqual(js("K.assign(K.defaults(), 'quit', 0, %s).map.quit[0]" % json.dumps(key)), key)
        r = js("K.assign(K.defaults(), 'quit', 0, 'MediaStop')")
        self.assertEqual(r["map"]["quit"], ["MediaStop", "Super+q"])
        self.assertEqual(js("K.name('Super+q')"), "Win + Q")
        self.assertEqual(js("K.assign(K.defaults(), 'mute', 0, 'Super+q').reason"), "locked")

    def test_quit_key_is_shared_with_other_actions(self):
        # кнопка пульта «Закрыть приложение» работает удержанием: она может быть и кнопкой «Назад», ничего не меняется местами
        r = js("K.assign(K.defaults(), 'quit', 0, 'Escape')")
        self.assertEqual((r["map"]["quit"][0], r["map"]["back"][0], r["other"]), ("Escape", "Escape", None))
        m = "K.assign(K.defaults(), 'quit', 0, 'MediaStop').map"
        r = js("K.assign(%s, 'mute', 1, 'MediaStop')" % m)    # и наоборот: другое действие её у quit не забирает
        self.assertEqual((r["map"]["quit"][0], r["map"]["mute"][1]), ("MediaStop", "MediaStop"))
        # короткое нажатие в лаунчере — своё действие кнопки («Назад»)
        self.assertEqual(js("K.actionOf(K.assign(K.defaults(), 'quit', 0, 'Escape').map, {key: 'Escape'})"), "back")

    def test_normalize_quit_matches_python(self):
        for raw in ({"quit": ["q", "x"]}, {"quit": ["F9", None]}, {"mute": ["Super+q", "Super+q"]}, {"quit": ["Escape", "Super+q"]}):
            self.assertEqual(js("K.normalize(%s)" % json.dumps(raw)), keymap.normalize(raw), raw)

    def test_arrows_stay_up(self):
        m = "K.defaults()"
        self.assertEqual(js("K.actionOf(%s, { key: 'ArrowUp' })" % m), "up")
        self.assertEqual(js("K.actionOf(%s, { key: 'Enter' })" % m), "ok")


class Keymap(unittest.TestCase):
    def test_normalize_keeps_navigation_fixed(self):
        out = keymap.normalize({"up": ["w", "x"], "ok": [None, None], "mute": ["ArrowUp", "Enter"]})
        self.assertEqual(out["up"], keymap.DEFAULT_KEYS["up"])
        self.assertEqual(out["ok"], keymap.DEFAULT_KEYS["ok"])
        self.assertEqual(out["mute"], [None, None])

    def test_normalize_fills_and_cleans(self):
        out = keymap.normalize({"play": ["W", "x", "extra"], "volUp": "bad", "mute": [None, ""]})
        self.assertEqual(out["play"], ["w", "x"])
        self.assertEqual(out["volUp"], keymap.DEFAULT_KEYS["volUp"])
        self.assertEqual(out["mute"], [None, None])
        self.assertEqual(set(out), set(keymap.DEFAULT_KEYS))
        self.assertEqual(keymap.normalize(None), keymap.DEFAULT_KEYS)

    def test_mpv_names(self):
        self.assertEqual(keymap.mpv_name("MediaPlayPause"), "PLAYPAUSE")
        self.assertEqual(keymap.mpv_name(" "), "SPACE")
        self.assertEqual(keymap.mpv_name("p"), "p")
        self.assertEqual(keymap.mpv_name("F5"), "F5")
        self.assertIsNone(keymap.mpv_name("Unidentified"))
        self.assertIsNone(keymap.mpv_name(None))

    def test_mpv_back_fallback(self):
        # «Назад» пульта (BrowserBack) в mpv — GO_BACK; Esc и GO_BACK работают, пока их не отдали другому действию
        self.assertEqual(keymap.mpv_name("BrowserBack"), "GO_BACK")
        self.assertEqual(keymap.mpv_keys({"keys": {"back": [None, "Escape"]}})["back"], ["ESC", "GO_BACK"])
        self.assertEqual(keymap.mpv_keys({"keys": {"back": ["x", None], "menu": ["BrowserBack", None]}})["back"], ["x", "ESC"])

    def test_mpv_keys_defaults_and_custom(self):
        d = keymap.mpv_keys({})
        self.assertEqual(d["play"], ["PLAYPAUSE", "p"])
        self.assertEqual(d["rewind"], ["REWIND", "j"])
        d = keymap.mpv_keys({"keys": {"play": [None, "k"], "forward": ["F7", None]}})
        self.assertEqual(d["play"], ["k"])
        self.assertEqual(d["forward"], ["F7"])

    def test_power_mode(self):
        self.assertEqual(keymap.power_mode({}), "menu")
        self.assertEqual(keymap.power_mode({"powerKey": "off"}), "off")
        self.assertEqual(keymap.power_mode({"powerKey": "none"}), "none")
        self.assertEqual(keymap.power_mode({"powerKey": "reboot"}), "menu")

    def test_player_gets_keys(self):
        argv = player.build_argv("mpv", "http://x", "/tmp/s", 0, "t", "", "", "ru", "auth",
                                 keys={"play": ["PLAYPAUSE", "p"], "rewind": []})
        self.assertIn("--script-opts-append=slimhub_osc-key_play=PLAYPAUSE p", argv)
        self.assertFalse(any("key_rewind" in a for a in argv))
        self.assertFalse(any("key_play" in a for a in player.build_argv("mpv", "http://x", "/tmp/s", 0, "t", "", "", "ru", "auth")))


class Volume(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(actions.parse_volume("Volume: 0.45\n"), {"level": 45, "muted": False})
        self.assertEqual(actions.parse_volume("Volume: 1.00 [MUTED]"), {"level": 100, "muted": True})
        self.assertIsNone(actions.parse_volume("не то"))
        self.assertIsNone(actions.parse_volume(""))

    def test_unknown_action(self):
        self.assertFalse(actions.volume("explode")["ok"])


if __name__ == "__main__":
    unittest.main()
