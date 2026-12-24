"""Отключение указателей (аэромышь пульта): отбор устройств и команды sway."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from slimhub import pointers  # noqa: E402

INPUTS = [
    {"identifier": "1d57:ad03:G20S_PRO_Mouse", "name": "G20S PRO Mouse", "type": "pointer"},
    {"identifier": "1d57:ad03:G20S_PRO_Keyboard", "name": "G20S PRO Keyboard", "type": "pointer"},
    {"identifier": "1d57:ad03:G20S_PRO_Keyboard", "name": "G20S PRO Keyboard", "type": "keyboard"},
    {"identifier": "093a:2510:PixArt_Cherry_USB_Optical_Mouse", "name": "PixArt Cherry USB Optical Mouse", "type": "pointer"},
    {"identifier": "0:1:Sleep_Button", "name": "Sleep Button", "type": "keyboard"},
]


class PointersTest(unittest.TestCase):
    def test_devices(self):
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=INPUTS):
            ids = [d["id"] for d in pointers.devices()]
        # узел «Keyboard» с тем же идентификатором, что у клавиатуры, не предлагается: иначе отключилась бы клавиатура пульта
        self.assertEqual(ids, ["1d57:ad03:G20S_PRO_Mouse", "093a:2510:PixArt_Cherry_USB_Optical_Mouse"])

    def test_query_type(self):
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=[]) as sj:
            pointers.devices()
        sj.assert_called_once_with("get_inputs")   # swaymsg не знает тип «inputs»: ответ был бы пустым

    def test_off_ids(self):
        self.assertEqual(pointers.off_ids({"pointerOff": ["a:b:c", "a:b:c", 5, "bad id; rm"]}), ["a:b:c"])
        self.assertEqual(pointers.off_ids({}), [])

    def test_remote_ids(self):
        # G20S: у Mouse есть «брат» Keyboard с тем же vid:pid — это пульт; обычная USB-мышь — нет
        self.assertEqual(pointers.remote_ids(INPUTS), {"1d57:ad03:G20S_PRO_Mouse", "1d57:ad03:G20S_PRO_Keyboard"})

    def test_sync(self):
        calls = []
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=INPUTS),                 mock.patch.object(pointers, "swaymsg", side_effect=lambda c: calls.append(c) or (0, "")):
            res = pointers.sync({"pointerOff": ["093a:2510:PixArt_Cherry_USB_Optical_Mouse"]})
        self.assertEqual(res["applied"], 1)
        # обычная мышь отключается целиком, указатель пульта остаётся включённым
        self.assertIn("input 093a:2510:PixArt_Cherry_USB_Optical_Mouse events disabled", calls)
        self.assertIn("input 1d57:ad03:G20S_PRO_Mouse events enabled", calls)
        self.assertFalse([c for c in calls if "G20S_PRO_Mouse events disabled" in c])

    def test_sync_remote_pointer_off(self):
        # аэромышь пульта: OK и «Назад» приходят кнопками мыши — отключать устройство нельзя, кнопки отдаём клавишам
        calls = []
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=INPUTS),                 mock.patch.object(pointers, "swaymsg", side_effect=lambda c: calls.append(c) or (0, "")):
            res = pointers.sync({"pointerOff": ["1d57:ad03:G20S_PRO_Mouse"]})
        self.assertEqual(res["applied"], 1)
        self.assertNotIn("input 1d57:ad03:G20S_PRO_Mouse events disabled", calls)
        self.assertIn("input 1d57:ad03:G20S_PRO_Mouse events enabled", calls)
        self.assertIn("bindsym --whole-window --input-device=1d57:ad03:G20S_PRO_Mouse BTN_LEFT exec wtype -k Return", calls)
        self.assertIn("bindsym --whole-window --input-device=1d57:ad03:G20S_PRO_Mouse BTN_RIGHT exec wtype -k Escape", calls)

    def test_sync_remote_pointer_back_on(self):
        calls = []
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=INPUTS),                 mock.patch.object(pointers, "swaymsg", side_effect=lambda c: calls.append(c) or (0, "")):
            pointers.sync({"pointerOff": []})
        self.assertIn("unbindsym --whole-window --input-device=1d57:ad03:G20S_PRO_Mouse BTN_LEFT", calls)
        self.assertFalse([c for c in calls if c.startswith("bindsym")])


if __name__ == "__main__":
    unittest.main()
