"""Имена устройств и голосовые команды по ним (devnames.py, voice/naming.py)."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import config, devices, devnames, devpower, irblaster  # noqa: E402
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
        self.fails("name_reserved", "tv", ["всё"])
        devnames.set_names("tv", ["телевизор"])          # привычное слово можно сделать своим именем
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
        self.assertEqual(self.say("включи фильм маяк")["kind"], "cinema")
        self.assertEqual(self.say("выключи музыку")["kind"], "media")


class TestDevices(Base):
    """Список устройств, закреплённый выход и свои команды (devices.py, irblaster.py, voice/devcmd.py)."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(devpower, "cec_device", lambda: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self, device, name, two=False):
        for button in (("cmd_on", "cmd_off") if two else ("cmd",)):
            irblaster._staged[(device, button)] = "2600"
        return irblaster.command_save(device, name, two)

    def parse(self, text):
        return intent.parse(text, "ru", devices=devnames.voice(), commands=irblaster.commands(),
                            outputs=devices.outputs_map())

    def test_only_monitor_at_first(self):
        self.assertEqual(devices.listed(), ["monitor"])

    def test_configured_devices_stay(self):
        config._write_json_atomic(config.config_dir() / "device-names.json", {"names": {"tv": ["Ящик"]}, "sys": {}})
        self.assertEqual(devices.listed(), ["tv", "monitor"])

    def test_add_any_name_and_remove(self):
        amp = devices.add("receiver", "Усилитель")
        self.assertEqual((amp, devices.type_of(amp)), ("receiver", "receiver"))
        second = devices.add("receiver", "Саундбар")
        self.assertTrue(second.startswith("c"))
        self.assertEqual(devices.type_of(second), "receiver")
        with self.assertRaises(devnames.Error):
            devices.add("tv", "усилитель")
        self.assertEqual(self.parse("выключи саундбар")["devices"], [second])
        devices.remove(amp)
        self.assertEqual(devices.listed(), ["monitor", second])

    def test_free_phrases(self):
        tv = devices.add("tv", "Телевизор")
        cmd = self.command(tv, "Подсветка")
        for text, on in (("включи подсветку телевизора", True), ("включи посветку телевизора", True),
                         ("телевизор, подсветка", None), ("выключи подсветку", False)):
            r = self.parse(text)
            self.assertEqual((r["kind"], r.get("cmd"), r.get("on")), ("ircmd", cmd, on), text)
        r = self.parse("включи на телевизоре свет сзади")
        self.assertEqual((r["kind"], r["said"]), ("ircmd_ask", "свет сзади"))
        irblaster.command_edit(tv, cmd, phrases=["Свет сзади"])
        self.assertEqual(self.parse("включи на телевизоре свет сзади")["cmd"], cmd)
        self.assertEqual(self.parse("включи кино")["kind"], "cinema")
        self.assertEqual(self.parse("фильм про телевизор")["kind"], "cinema")

    def test_builtin_without_own_name(self):
        """Команда записана телевизору, которому не давали своего имени: слово «телевизор» всё равно о нём."""
        cmd = self.command("tv", "Подсветка")
        for text, on in (("Телевизор, подсветка", None), ("включи подсветку телевизора", True),
                         ("выключи подсветку телевизора", False), ("подсветку телевизора выключить", False),
                         ("на телике включи подсветку", True), ("подсветка телевизора", None)):
            r = self.parse(text)
            self.assertEqual((r["kind"], r.get("device"), r.get("cmd"), r.get("on"), r.get("name")),
                             ("ircmd", "tv", cmd, on, "Телевизор"), text)
        self.assertEqual(self.parse("выключи телевизор")["kind"], "power")

    def test_key_words(self):
        """Название команды бывает с глаголом и устройством, фраза — в любом порядке и с ослышкой."""
        tv = devices.add("tv", "Телевизор")
        for name in ("Подсветка телевизора", "Подсветка вкл/выкл", "Включить подсветку"):
            cmd = self.command(tv, name)
            for text, on in (("выключи подсветку телевизора", False), ("подсветку телевизор", None),
                             ("выключи телевизор подсветка", False), ("выключите подсветку телевизора", False),
                             ("выключи под светку телевизора", False), ("выключи подцветку телевизора", False),
                             ("включи подсветку", True), ("подсветка", None)):
                r = self.parse(text)
                self.assertEqual((r["kind"], r.get("cmd"), r.get("on")), ("ircmd", cmd, on), (name, text))
            self.assertEqual(self.parse("выключи телевизор")["kind"], "power")
            irblaster.command_remove(tv, cmd)

    def test_pair_of_commands(self):
        """Включение и выключение записаны двумя командами: решает глагол, без него — вопрос."""
        tv = devices.add("tv", "Телевизор")
        on, off = self.command(tv, "Включить подсветку"), self.command(tv, "Выключить подсветку")
        self.command(tv, "Яркость")
        self.assertEqual(self.parse("выключи подсветку телевизора")["cmd"], off)
        self.assertEqual(self.parse("включи подсветку")["cmd"], on)
        r = self.parse("подсветка телевизора")
        self.assertEqual((r["kind"], [i["id"] for i in r["items"]]), ("ircmd_ask", [on, off]))

    def test_part_of_names(self):
        hall = devices.add("other", "Телевизор в зале")
        cmd = self.command(hall, "Фоновая подсветка")
        self.assertEqual(self.parse("выключи фоновую подсветку телевизора").get("cmd"), cmd)
        self.assertEqual(self.parse("выключи подсветку телевизора в зале").get("cmd"), cmd)
        self.assertEqual(self.parse("выключи подсветку")["kind"], "unknown_device")      # ни устройства, ни точного названия
        self.assertEqual(self.parse("фильм подсветка")["kind"], "cinema")

    def test_bound_output(self):
        amp = devices.add("receiver", "Усилитель")
        devices.set_output(amp, "sink:spdif")
        self.assertEqual(self.parse("звук на усилитель")["id"], "sink:spdif")
        devices.set_output(amp, "bt:" + MAC)
        self.assertEqual(self.parse("звук на усилитель")["mac"], MAC)

    def test_command_buttons(self):
        tv = devices.add("tv", "Телевизор")
        cmd = self.command(tv, "Подсветка", two=True)
        with mock.patch.object(irblaster, "_transmit") as send:
            irblaster.command_send(tv, cmd, False)
        send.assert_called_once_with("2600")
        with self.assertRaises(irblaster.Error):
            self.command(tv, "подсветка")
        # запись кнопок питания команды не стирает
        irblaster._staged[(tv, "power")] = "2600"
        irblaster.save(tv, "one", True)
        self.assertEqual([c["name"] for c in irblaster.commands()[tv]], ["Подсветка"])


if __name__ == "__main__":
    unittest.main()
