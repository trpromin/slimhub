"""Имена устройств и голосовые команды по ним (devnames.py, voice/naming.py)."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import config, devnames, irblaster  # noqa: E402
from slimhub.voice import intent  # noqa: E402

LIVE = [{"id": "bt:AA:BB:CC:DD:EE:FF", "sys": "JBL Flip 6", "kind": "bt", "icon": "speaker"},
        {"id": "out:optic", "sys": "Оптический выход", "kind": "out", "icon": "spdif"}]
BT, MAC = LIVE[0]["id"], "AA:BB:CC:DD:EE:FF"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(config, "config_dir", lambda: Path(tmp.name)),
                  mock.patch.object(devnames, "_live", lambda: list(LIVE))):
            p.start()
            self.addCleanup(p.stop)

    def say(self, text):
        return intent.parse(text, "ru", devices=devnames.voice())

    def fails(self, code, *args):
        with self.assertRaises(devnames.Error) as e:
            devnames.set_names(*args)
        self.assertEqual(e.exception.code, code)


class TestStore(Base):
    def test_several_names_and_rules(self):
        devnames.set_names("tv", ["Ящик", "Гостиная", "ящик"])
        self.assertEqual(devnames.known()[0]["names"], ["Ящик", "Гостиная"])
        self.fails("name_dup", "receiver", ["гостиная"])
        self.fails("name_reserved", "tv", ["телевизор"])
        self.fails("name_empty", "tv", [" "])
        self.fails("name_many", "tv", ["а1", "а2", "а3", "а4", "а5", "а6"])
        devnames.set_names("tv", [])
        self.assertEqual(devnames.known()[0]["names"], [])

    def test_own_device(self):
        fan = irblaster.add("Вентилятор")
        devnames.set_names(fan, ["Обдув", "Вентилятор"])
        self.assertEqual(irblaster.name_of(fan), "Обдув")
        self.fails("name_last", fan, [])
        with self.assertRaises(irblaster.Error):
            irblaster.add("вентилятор")          # это уже второе имя другого устройства
        self.assertEqual(self.say("выключи вентилятор")["devices"], [fan])


class TestVoice(Base):
    def test_commands(self):
        self.assertEqual(self.say("назови телевизор ящик"),
                         {"kind": "names", "op": "add", "id": "tv", "at": None, "name": "Ящик", "unknown": ""})
        self.assertEqual(self.say("дай имя устройству")["id"], "")
        self.assertEqual(self.say("назови чайник")["unknown"], "чайник")
        devnames.set_names("tv", ["Ящик", "Гостиная"])
        cmd = self.say("переименуй гостиную в зал")
        self.assertEqual((cmd["op"], cmd["id"], cmd["at"], cmd["name"]), ("change", "tv", 1, "Зал"))
        cmd = self.say("удали имя телевизора")
        self.assertEqual((cmd["op"], cmd["id"], cmd["at"]), ("remove", "tv", None))
        self.assertEqual(self.say("удалить имя ящик")["at"], 0)

    def test_power_by_name(self):
        devnames.set_names("tv", ["Ящик"])
        self.assertEqual(self.say("выключить ящик"),
                         {"kind": "power", "devices": ["tv"], "names": {"tv": "Ящик"}, "on": False})
        self.assertEqual(self.say("выключить телевизор")["devices"], ["tv"])

    def test_bluetooth_and_output_by_name(self):
        devnames.set_names(BT, ["Колонка на кухне"])
        devnames.set_names("out:optic", ["Оптика"])
        cmd = self.say("выключить колонку на кухне")
        self.assertEqual((cmd["kind"], cmd["action"], cmd["mac"]), ("bt", "disconnect", MAC))
        self.assertEqual(self.say("включи оптику")["id"], "optic")
        self.assertEqual(self.say("выведи звук на оптику")["id"], "optic")

    def test_unknown_off_is_not_a_film(self):
        for text in ("выключить люстру", "выключи кондиционер", "отключить колонку"):
            self.assertEqual(self.say(text)["kind"], "unknown_device", text)
        self.assertEqual(self.say("включи маяк")["kind"], "cinema")
        self.assertEqual(self.say("выключи музыку")["kind"], "media")


if __name__ == "__main__":
    unittest.main()
