"""HDMI-CEC: кто кем управляет. Телевизор не должен выключать и усыплять сервер."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slimhub import cecprefs, config, devpower
from slimhub.voice import intent

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "system" / "cec" / "slimhub-cec"
KEYMAP = ROOT / "system" / "cec" / "cec-keymap.toml"
POWER_CODES = ("0x40", "0x6b", "0x6c")


class Prefs(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(cecprefs, "PATH", self.dir / "prefs")
        p.start()
        self.addCleanup(p.stop)

    def test_defaults(self):
        self.assertEqual(cecprefs.render({}), "REMOTE=1\nCONTROL=1\nINPUT=1\nPOWER=none\n")

    def test_write(self):
        self.assertTrue(cecprefs.sync({"cecRemote": False, "cecPower": "menu"})["ok"])
        self.assertEqual(cecprefs.PATH.read_text(), "REMOTE=0\nCONTROL=1\nINPUT=1\nPOWER=menu\n")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["prefs"])

    def test_not_installed(self):
        with mock.patch.object(cecprefs, "PATH", self.dir / "no" / "prefs"):
            self.assertTrue(cecprefs.sync({})["ok"])
        self.assertFalse((self.dir / "no").exists())


@unittest.skipUnless(shutil.which("bash") and shutil.which("sed"), "нужны bash и sed")
class Service(unittest.TestCase):
    """Функции службы между метками «настройки лаунчера» выполняются отдельно от адаптера."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        src = SCRIPT.read_text(encoding="utf-8")
        self.funcs = src.split("# >>> настройки лаунчера", 1)[1].split("# <<< настройки лаунчера", 1)[0]

    def run_bash(self, prefs: str | None, tail: str) -> str:
        path = self.dir / "prefs"
        if prefs is not None:
            path.write_text(prefs, encoding="utf-8")
        code = f'set -uo pipefail\nPREFS="{path}"\nKEYMAP="{KEYMAP}"\n{self.funcs}\nread_prefs\n{tail}\n'
        return subprocess.run(["bash", "-c", code], capture_output=True, text=True, check=True).stdout

    def state(self, prefs):
        return self.run_bash(prefs, 'echo "$REMOTE $CONTROL $INPUT $POWER"').strip()

    def test_read(self):
        self.assertEqual(self.state(None), "1 1 1 none")
        self.assertEqual(self.state(cecprefs.render({"cecRemote": False, "cecControl": False, "cecInput": False,
                                                     "cecPower": "menu"})), "0 0 0 menu")

    def test_file_is_not_executed(self):
        mark = self.dir / "executed"
        self.assertEqual(self.state(f"touch {mark}\nPOWER=$(touch {mark})\nREMOTE=0; touch {mark}\n"), "1 1 1 none")
        self.assertFalse(mark.exists())

    def keymap(self, prefs):
        out = self.dir / "map.toml"
        self.run_bash(prefs, f'build_keymap "{out}"')
        return out.read_text(encoding="utf-8")

    def test_power_button_does_nothing_by_default(self):
        text = self.keymap(None)
        for code in POWER_CODES:
            self.assertNotIn(f"\n{code} ", text)
        self.assertNotIn('"KEY_POWER"', text)
        self.assertIn('0x00 = "KEY_ENTER"', text)

    def test_power_button_menu(self):
        text = self.keymap("POWER=menu\n")
        table = text.split("[protocols.scancodes]\n", 1)[1]
        for code in POWER_CODES:
            self.assertEqual(table.count(f'{code} = "KEY_PROG1"'), 1)
        self.assertNotIn('"KEY_POWER"', text)


class System(unittest.TestCase):
    def test_logind_never_powers_off_or_sleeps(self):
        conf = (ROOT / "system" / "logind-slimhub.conf").read_text(encoding="utf-8")
        for key in ("Power", "Suspend", "Hibernate"):
            for tail in ("Key", "KeyLongPress"):
                self.assertIn(f"Handle{key}{tail}=ignore", conf)


class Control(unittest.TestCase):
    def have(self, **settings):
        for target, name, value in ((config, "load_settings", settings), (devpower, "cec_device", "/dev/cec0")):
            p = mock.patch.object(target, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_server_control_off(self):
        self.have(cecControl=False)
        with mock.patch.object(devpower, "_run") as run:
            for device in ("tv", "receiver"):
                self.assertEqual(devpower.switch(device, False)["code"], "disabled")
        run.assert_not_called()

    def test_all_skips_tv_and_receiver(self):
        self.have(cecControl=False)
        with mock.patch.object(devpower, "method", side_effect=lambda d: "ddc" if d == "monitor" else "cec"):
            self.assertEqual(devpower.targets(["all"]), ["monitor"])
        with mock.patch.object(devpower, "method", side_effect=lambda d: "none" if d == "monitor" else "cec"):
            self.assertEqual(devpower.targets(["all"]), ["tv"])     # объяснить, почему ничего не выключено

    def test_tv_input_off(self):
        self.have(cecInput=False)
        sent = []
        with mock.patch.object(devpower, "_cec_send", side_effect=lambda dev, to, *a: sent.append(a[0])), \
                mock.patch.object(devpower, "_cec_address", return_value="1.0.0.0"):
            devpower.cec("tv", True)
        self.assertEqual(sent, ["--image-view-on"])


class Voice(unittest.TestCase):
    def test_remote_phrase_is_not_tv_power(self):
        for lang, text in (("ru", "выключи пульт телевизора"), ("en", "turn off tv remote"),
                           ("de", "schalte die tv fernbedienung aus")):
            self.assertEqual(intent.parse(text, lang, []), {"kind": "set", "id": "av.tvRemote", "value": False})
        self.assertEqual(intent.parse("выключи телевизор", "ru", [])["kind"], "power")


if __name__ == "__main__":
    unittest.main()
