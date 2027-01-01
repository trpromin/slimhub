"""Broadlink RM4 mini: свои устройства, запись и отправка кнопок, голос (slimhub/irblaster.py)."""
from __future__ import annotations

from unittest import mock

from slimhub import devpower, irblaster
from slimhub.voice import intent
from tests.test_voice_control import Sandbox


class FakeRm:
    host = ("192.168.1.50", 80)
    is_locked = False

    def __init__(self):
        self.sent, self.codes = [], [b"\x26\x01", b"\x26\x02", b"\x26\x03", b"\x26\x04"]

    def auth(self):
        return True

    def enter_learning(self):
        pass

    def check_data(self):
        return self.codes.pop(0)

    def send_data(self, data):
        self.sent.append(data.hex())


class FakeLib:
    def __init__(self, dev):
        self.dev, self.searches = dev, 0

    def hello(self, host, timeout=4):
        if host != self.dev.host[0]:
            raise OSError("нет ответа")
        return self.dev

    def discover(self, timeout=5):
        self.searches += 1
        return [self.dev]


class Ir(Sandbox):
    def setUp(self):
        super().setUp()
        self.rm = FakeRm()
        self.lib = FakeLib(self.rm)
        self.patch(irblaster, "_library", return_value=self.lib)
        irblaster._staged.clear()

    def record(self, device, mode, on=False):
        with mock.patch.object(irblaster.threading.Event, "wait", return_value=False):
            for button in irblaster.MODES[mode]:
                irblaster.learn(device, button)
        irblaster.save(device, mode, on)

    def code(self, fn, *a):
        with self.assertRaises(irblaster.Error) as e:
            fn(*a)
        return e.exception.code

    def test_name_is_remembered_at_once(self):
        fan = irblaster.add("  Вентилятор ")
        self.assertEqual(irblaster.custom(), [{"id": fan, "name": "Вентилятор"}])
        self.assertFalse(irblaster.status()["custom"][0]["ready"])
        self.assertEqual(devpower.switch(fan, True)["code"], "no_codes")

    def test_all_includes_own_devices_with_buttons(self):
        for name in ("cec_device", "ddc_available"):
            self.patch(devpower, name, return_value="")
        self.patch(devpower.outputs, "sway_ok", return_value=False)
        fan = irblaster.add("Вентилятор")
        irblaster.add("Лампа")                       # без записанных кнопок в «всё» не входит
        self.assertEqual(devpower.targets(["all"]), [])
        self.record(fan, "two")
        self.assertEqual(devpower.targets(["all"]), [fan])
        self.assertTrue(devpower.switch(fan, False)["ok"])

    def test_all_without_server_control(self):
        """«Сервер управляет устройствами» выключено: телевизор не трогаем, свои устройства — да."""
        self.patch(devpower, "method", side_effect=lambda d: "cec" if d == "tv" else "none")
        self.patch(devpower, "server_control", return_value=False)
        self.assertEqual(devpower.targets(["all"]), ["tv"])          # только чтобы объяснить, почему не вышло
        fan = irblaster.add("Вентилятор")
        self.record(fan, "two")
        self.assertEqual(devpower.targets(["all"]), [fan])

    def test_names(self):
        fan = irblaster.add("Вентилятор")
        for name, code in (("", "bl_name"), ("!!", "bl_name"), ("вентилятор", "bl_dup"), ("Телевизор", "bl_reserved"),
                           ("Ресивер", "bl_reserved"), ("Звук", "bl_reserved"), ("Всё", "bl_reserved")):
            self.assertEqual(self.code(irblaster.add, name), code, name)
        irblaster.rename(fan, "Вентилятор")        # своё же название — не повтор
        irblaster.rename(fan, "Люстра")
        self.assertEqual(irblaster.name_of(fan), "Люстра")
        irblaster.remove(fan)
        self.assertEqual(irblaster.custom(), [])

    def test_one_button_keeps_state(self):
        fan = irblaster.add("Вентилятор")
        self.record(fan, "one", on=False)
        self.assertTrue(devpower.switch(fan, False)["ok"])
        self.assertEqual(self.rm.sent, [])
        self.assertTrue(devpower.switch(fan, True)["ok"])
        self.assertTrue(devpower.switch(fan, True)["ok"])
        self.assertEqual(self.rm.sent, ["2601"])
        irblaster.send(fan, "power")                # подправить состояние: сигнал есть, память прежняя
        self.assertTrue(irblaster.status()["custom"][0]["on"])

    def test_two_buttons_for_tv(self):
        self.record("tv", "two")
        self.patch(devpower, "settings", return_value={"tv": {"method": "broadlink"}})
        self.assertTrue(devpower.switch("tv", True)["ok"])
        self.assertTrue(devpower.switch("tv", False)["ok"])
        self.assertEqual(self.rm.sent, ["2601", "2602"])

    def test_cancelled_recording_keeps_old_buttons(self):
        self.record("tv", "two")
        with mock.patch.object(irblaster.threading.Event, "wait", return_value=False):
            irblaster.learn("tv", "on")
        irblaster._staged.clear()
        irblaster.power("tv", True)
        self.assertEqual(self.rm.sent, ["2601"])

    def test_address_changed_and_locked(self):
        irblaster._remember_host("192.168.1.99")
        self.assertEqual(irblaster.find(), "192.168.1.50")
        self.assertEqual((self.lib.searches, irblaster.status()["host"]), (1, "192.168.1.50"))
        self.rm.is_locked = True
        self.assertEqual(self.code(irblaster.find, "192.168.1.50"), "bl_locked")

    def test_no_library(self):
        with mock.patch.object(irblaster, "_library", return_value=None):
            self.assertEqual(self.code(irblaster.find), "no_lib")
            self.assertFalse(irblaster.status()["installed"])


class Voice(Sandbox):
    DEVICES = [{"id": "c0000001", "name": "Вентилятор"}, {"id": "c0000002", "name": "Лампа"},
               {"id": "c0000003", "name": "Свет на кухне"}, {"id": "c0000004", "name": "Радио"}]

    def parse(self, phrase, lang="ru"):
        return intent.parse(phrase, lang, devices=self.DEVICES)

    def test_own_names(self):
        for phrase, ids, on in (("включи вентилятор", ["c0000001"], True), ("выключи пожалуйста лампу", ["c0000002"], False),
                                ("включи свет на кухне", ["c0000003"], True), ("выключи радио", ["c0000004"], False),
                                ("включи телевизор и вентилятор", ["tv", "c0000001"], True),
                                ("вентилятор выключи", ["c0000001"], False)):
            cmd = self.parse(phrase)
            self.assertEqual((cmd["kind"], cmd.get("devices"), cmd.get("on")), ("power", ids, on), phrase)
        self.assertEqual(self.parse("turn on the вентилятор", "en")["devices"], ["c0000001"])

    def test_other_phrases_stay(self):
        self.assertEqual(self.parse("включи фильм про лампу аладдина")["kind"], "cinema")
        self.assertEqual(self.parse("выключи телевизор")["devices"], ["tv"])
        self.assertNotEqual(intent.parse("включи вентилятор", "ru")["kind"], "power")
        self.assertIn("Вентилятор :3.0", intent.hotwords("ru", devices=["Вентилятор"]))
