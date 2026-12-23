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

    def test_sync(self):
        calls = []
        with mock.patch.object(pointers, "sway_ok", return_value=True), mock.patch.object(pointers, "sway_json", return_value=INPUTS), \
                mock.patch.object(pointers, "swaymsg", side_effect=lambda c: calls.append(c) or (0, "")):
            res = pointers.sync({"pointerOff": ["1d57:ad03:G20S_PRO_Mouse"]})
        self.assertEqual(res["applied"], 1)
        self.assertIn("input 093a:2510:PixArt_Cherry_USB_Optical_Mouse events enabled", calls)
        self.assertIn("input 1d57:ad03:G20S_PRO_Mouse events disabled", calls)


if __name__ == "__main__":
    unittest.main()
