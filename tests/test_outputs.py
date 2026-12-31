"""Выходы изображения и звука (slimhub/outputs): разбор sway и PipeWire, связь HDMI, картинка, долгое «Меню».
Запуск: python3 -m unittest tests.test_outputs"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import outputs  # noqa: E402
from slimhub.outputs import menukey  # noqa: E402

SWAY = [
    {"name": "HDMI-A-2", "make": "Denon", "model": "AVR-X1600H", "active": True, "power": True,
     "current_mode": {"width": 1920, "height": 1080, "refresh": 60000}, "current_workspace": "slimhub-blank-HDMI-A-2"},
    {"name": "HDMI-A-1", "make": "LG Electronics", "model": "LG TV SSCR2", "active": True, "power": True,
     "current_mode": {"width": 3840, "height": 2160, "refresh": 59940}, "current_workspace": "1"},
    {"name": "HEADLESS-1", "active": True},
]


def route(idx, name, monitor, profiles, avail="yes"):
    info = [2, "port.type", "hdmi", "device.product.name", monitor] if monitor else [1, "port.type", "hdmi"]
    return {"index": idx, "direction": "Output", "name": name, "description": "HDMI / DisplayPort", "available": avail,
            "profiles": profiles, "info": info}


PW = [
    {"id": 40, "type": "PipeWire:Interface:Device", "info": {"props": {"media.class": "Audio/Device"}, "params": {
        "EnumProfile": [{"index": 0, "name": "off"}, {"index": 3, "name": "output:hdmi-stereo", "available": "yes"},
                        {"index": 4, "name": "output:hdmi-stereo-extra1", "available": "yes"}],
        "EnumRoute": [route(5, "hdmi-output-0", "LG TV SSCR2", [3]), route(6, "hdmi-output-1", "AVR-X1600H", [4]),
                      route(7, "hdmi-output-2", "", [], "no"),
                      {"index": 1, "direction": "Output", "name": "analog-output-speaker", "profiles": [1]}]}}},
    {"id": 55, "type": "PipeWire:Interface:Node", "info": {"props": {
        "media.class": "Audio/Sink", "node.name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo-extra1",
        "node.description": "Built-in Audio Digital Stereo (HDMI 2)", "device.id": 40, "device.profile.name": "hdmi-stereo-extra1"}}},
    {"id": 70, "type": "PipeWire:Interface:Node", "info": {"props": {
        "media.class": "Audio/Sink", "node.name": "bluez_output.AA_BB_CC_DD_EE_FF.1", "node.description": "WH-1000XM4",
        "api.bluez5.address": "AA:BB:CC:DD:EE:FF", "device.id": 60}}},
    {"id": 71, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Source", "node.name": "mic"}}},
    {"id": 30, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}, "metadata": [
        {"subject": 0, "key": "default.audio.sink", "type": "Spa:String:JSON",
         "value": {"name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo-extra1"}}]},
]


class ParseTest(unittest.TestCase):
    def test_sway_outputs(self):
        v = outputs.parse_sway_outputs(SWAY)
        self.assertEqual([x["name"] for x in v], ["HDMI-A-1", "HDMI-A-2"])     # по разъёмам, без HEADLESS
        self.assertEqual(v[0]["label"], "HDMI 1")
        self.assertEqual(v[0]["refresh"], 60)
        self.assertEqual(outputs.connector_label("DP-3"), ("dp", "DisplayPort 3"))

    def test_pw_dump(self):
        a = outputs.parse_pw_dump(PW)
        self.assertEqual(a["default"], "alsa_output.pci-0000_00_1f.3.hdmi-stereo-extra1")
        self.assertEqual([s["kind"] for s in a["sinks"]], ["hdmi", "bt"])
        self.assertEqual([r["name"] for r in a["routes"]], ["hdmi-output-0", "hdmi-output-1", "hdmi-output-2"])
        self.assertEqual(a["routes"][1]["monitor"], "AVR-X1600H")
        self.assertEqual(a["routes"][1]["profile_names"], ["output:hdmi-stereo-extra1"])

    def test_match_by_monitor_name(self):
        m = outputs.match_hdmi(outputs.parse_sway_outputs(SWAY), outputs.parse_pw_dump(PW))
        self.assertEqual(m["HDMI-A-1"]["route"]["name"], "hdmi-output-0")
        self.assertIsNone(m["HDMI-A-1"]["sink"])                  # профиль карты сейчас другой
        self.assertEqual(m["HDMI-A-2"]["route"]["name"], "hdmi-output-1")
        self.assertEqual(m["HDMI-A-2"]["sink"]["id"], 55)

    def test_match_by_order_without_names(self):
        sway = [dict(o, model="") for o in SWAY]
        pw = outputs.parse_pw_dump(PW)
        for r in pw["routes"]:
            r["monitor"] = ""
        m = outputs.match_hdmi(outputs.parse_sway_outputs(sway), pw)
        self.assertEqual(m["HDMI-A-1"]["route"]["name"], "hdmi-output-0")
        self.assertEqual(m["HDMI-A-2"]["route"]["name"], "hdmi-output-1")

    def test_rows(self):
        videos = outputs.parse_sway_outputs(SWAY)
        rows = outputs.build_rows(videos, outputs.parse_pw_dump(PW), ["HDMI-A-1"])
        self.assertEqual([r["id"] for r in rows], ["out:HDMI-A-1", "out:HDMI-A-2", "sink:bluez_output.AA_BB_CC_DD_EE_FF.1"])
        tv, avr, bt = rows
        self.assertTrue(tv["picture"] and not tv["audio"] and tv["audioOk"])
        self.assertTrue(avr["audio"] and avr["picture"] is False)
        self.assertEqual(avr["label"], "HDMI 2 · AVR-X1600H")
        self.assertIsNone(bt["picture"])
        self.assertEqual([r["id"] for r in outputs.cycle_rows(rows, ["out:HDMI-A-2", "sink:gone"])], ["out:HDMI-A-2"])
        self.assertEqual(len(outputs.cycle_rows(rows, None)), 3)
        self.assertEqual(len(outputs.cycle_rows(rows, ["sink:gone"])), 3)   # выбранных нет — все

    def test_absent_connectors(self):
        with tempfile.TemporaryDirectory() as d:
            for name, st in {"card0-HDMI-A-1": "connected", "card0-HDMI-A-2": "disconnected", "card0-DP-1": "disconnected",
                             "card0-Writeback-1": "disconnected", "card1-DP-1": "disconnected"}.items():
                (Path(d) / name).mkdir()
                (Path(d) / name / "status").write_text(st + "\n")
            self.assertEqual(outputs.absent_connectors(["HDMI-A-1"], d), ["DP-1", "HDMI-A-2"])
            self.assertEqual(outputs.absent_connectors([], d + "/нет"), [])

    def card_dump(self, analog="unknown", active=None):
        dev = {"id": 41, "type": "PipeWire:Interface:Device", "info": {
            "props": {"media.class": "Audio/Device", "device.name": "alsa_card.pci-0000_00_1f.3", "device.description": "Built-in Audio"},
            "params": {"EnumProfile": [
                {"index": 0, "name": "off"},
                {"index": 1, "name": "output:analog-stereo+input:analog-stereo", "available": analog},
                {"index": 2, "name": "output:analog-stereo", "description": "Analog Stereo Output", "available": analog},
                {"index": 5, "name": "output:iec958-stereo", "description": "Digital Stereo (IEC958) Output", "available": "unknown"}]}}}
        sink = {"id": 80, "type": "PipeWire:Interface:Node", "info": {"props": {
            "media.class": "Audio/Sink", "node.name": f"alsa_output.pci-0000_00_1f.3.{active}", "device.id": 41,
            "node.description": "Built-in Audio " + str(active), "device.profile.name": active}}}
        return outputs.parse_pw_dump([dev] + ([sink] if active else []))

    def test_card_outputs_of_other_profiles(self):
        a = self.card_dump(active="iec958-stereo")
        self.assertEqual([(c["node"], c["kind"]) for c in a["cards"]], [("alsa_output.pci-0000_00_1f.3.analog-stereo", "analog")])
        rows = outputs.build_rows([], a, [], ["DP-1"])
        self.assertEqual([(r["label"], r["audioOk"], bool(r.get("absent"))) for r in rows],
                         [("Built-in Audio iec958-stereo", True, False), ("Built-in Audio Analog Stereo", True, False),
                          ("DisplayPort 1", False, True)])
        # штекера нет — внизу, без переключателей и не в окне «Звук»
        rows = outputs.build_rows([], self.card_dump(analog="no", active="iec958-stereo"), [])
        self.assertTrue(rows[-1]["absent"] and rows[-1]["kind"] == "analog")
        self.assertEqual(len(outputs.cycle_rows(rows, None)), 1)

    def test_set_audio_switches_card_profile(self):
        cmds = []
        states = [self.card_dump(active="iec958-stereo"), self.card_dump(active="analog-stereo")]
        with mock.patch.object(outputs.shutil, "which", return_value="/usr/bin/x"), mock.patch.object(outputs.time, "sleep"), \
                mock.patch.object(outputs, "audio_state", side_effect=states), \
                mock.patch.object(outputs, "_run", side_effect=lambda c, timeout=5: cmds.append(c) or (0, "")):
            self.assertEqual(outputs.set_audio("sink:alsa_output.pci-0000_00_1f.3.analog-stereo"), {"ok": True})
        self.assertEqual(cmds, [["wpctl", "set-profile", "41", "2"], ["wpctl", "set-default", "80"]])


class PictureTest(unittest.TestCase):
    def setUp(self):
        self.videos = outputs.parse_sway_outputs(SWAY)

    def test_fallback_first_output(self):
        self.assertEqual(outputs.effective_picture(self.videos, None), ["HDMI-A-1"])
        self.assertEqual(outputs.effective_picture(self.videos, ["DP-9"]), ["HDMI-A-1"])   # защита 4
        self.assertEqual(outputs.effective_picture(self.videos, ["HDMI-A-2"]), ["HDMI-A-2"])
        self.assertEqual(outputs.effective_picture([], ["HDMI-A-1"]), [])

    def test_new_output_does_not_steal_picture(self):
        # картинка на HDMI-A-2, подключили HDMI-A-1 (разъём раньше по порядку) — картинка остаётся на HDMI-A-2
        v = [{"name": "HDMI-A-1", "active": True, "workspace": "slimhub-blank-HDMI-A-1"},
             {"name": "HDMI-A-2", "active": True, "workspace": "1"}]
        self.assertEqual(outputs.effective_picture(v, None), ["HDMI-A-2"])
        self.assertEqual(outputs.effective_picture(v, ["DP-9"]), ["HDMI-A-2"])

    def test_steady_state_touches_nothing(self):
        ws = [{"name": "1", "output": "HDMI-A-1", "focused": True},
              {"name": "slimhub-blank-HDMI-A-2", "output": "HDMI-A-2"}]
        self.assertEqual(outputs.plan_commands(self.videos, ["HDMI-A-1"], ws, power=False), [])
        self.assertEqual(len(outputs.plan_commands(self.videos, ["HDMI-A-1"], ws, power=True)), 2)

    def test_move_picture(self):
        ws = [{"name": "1", "output": "HDMI-A-1", "focused": True}, {"name": "3", "output": "HDMI-A-1"},
              {"name": "slimhub-blank-HDMI-A-2", "output": "HDMI-A-2"}]
        cmds = outputs.plan_commands(self.videos, ["HDMI-A-2"], ws, power=False)
        self.assertIn('workspace --no-auto-back-and-forth "1"; move workspace to output "HDMI-A-2"', cmds)
        self.assertIn('workspace --no-auto-back-and-forth "3"; move workspace to output "HDMI-A-2"', cmds)
        self.assertIn('focus output "HDMI-A-1"; workspace --no-auto-back-and-forth "slimhub-blank-HDMI-A-1"', cmds)
        self.assertEqual(cmds[-1], 'workspace --no-auto-back-and-forth "1"')

    def test_last_picture_refused(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d}), \
                mock.patch.object(outputs, "video_outputs", return_value=self.videos), \
                mock.patch.object(outputs, "apply", return_value={"ok": True}) as ap:
            self.assertEqual(outputs.set_picture([])["error"], "last_picture")      # защита 1
            self.assertEqual(outputs.set_picture(["DP-9"])["error"], "last_picture")
            ap.assert_not_called()
            outputs.save_picture(["HDMI-A-1", "DP-1"])     # DP-1 сейчас не подключён — остаётся в списке
            self.assertTrue(outputs.set_picture(["HDMI-A-2"])["ok"])
            self.assertEqual(outputs.load_picture(), ["HDMI-A-2", "DP-1"])

    def test_idle_off_keeps_audio_output(self):
        calls = []
        with mock.patch.object(outputs, "sway_ok", return_value=True), \
                mock.patch.object(outputs, "video_outputs", return_value=self.videos), \
                mock.patch.object(outputs, "load_picture", return_value=["HDMI-A-1"]), \
                mock.patch.object(outputs, "swaymsg", side_effect=lambda c: calls.append(c) or (0, "")):
            with mock.patch.object(outputs, "settings", return_value={}):
                outputs.idle_off()
            self.assertEqual(calls, ['output "HDMI-A-1" power off'])
            calls.clear()
            with mock.patch.object(outputs, "settings", return_value={"outKeepAwake": False}):
                outputs.idle_off()
            self.assertEqual(len(calls), 2)


class MenuKeyTest(unittest.TestCase):
    def test_keysyms(self):
        self.assertEqual(menukey.keysyms({}), ["XF86AudioMute"])   # «m» клавиатуры sway не привязывает
        self.assertEqual(menukey.keysyms({"keys": {"mute": ["Escape", "a"]}}), [])

    def test_conf(self):
        text = menukey.conf_text(["XF86AudioMute"])
        self.assertIn("# keysyms: XF86AudioMute", text)
        self.assertIn("# long: 1", text)
        self.assertIn("bindsym --no-repeat --no-warn XF86AudioMute exec gdbus call", text)
        self.assertIn("bindsym --release --no-warn XF86AudioMute exec gdbus call", text)
        self.assertIn("muteDown [] {}", text)
        self.assertIn("muteUp [] {}", text)
        self.assertNotIn('"', text.split("# long: 1")[1])   # кавычки теряются при swaymsg на лету
        off = menukey.conf_text(["XF86AudioMute"], False)
        self.assertIn("# long: 0", off)
        self.assertNotIn("--release", off)
        self.assertIn("muteToggle [] {}", off)
        self.assertNotIn('"', off.split("# long: 0")[1])

    def test_hold(self):
        timers = {}

        class FakeGLib:
            @staticmethod
            def timeout_add(ms, fn):
                timers[1] = (ms, fn)
                return 1

            @staticmethod
            def source_remove(t):
                timers.pop(t, None)
        longs, shorts = [], []
        h = menukey.Hold(FakeGLib, lambda: longs.append(1), lambda: shorts.append(1))
        h.down("XF86AudioMute")
        self.assertEqual(timers[1][0], 650)
        h.up("XF86AudioMute")                         # отпустили раньше — обычное нажатие: звук переключается
        self.assertEqual((longs, shorts), ([], [1]))
        h.down("XF86AudioMute")
        timers[1][1]()                                # прошло 650 мс
        h.up("XF86AudioMute")
        self.assertEqual((longs, shorts), ([1], [1]))  # после удержания звук не переключается

    def test_old_delete_bindings_are_removed(self):
        """Прежняя опция «Удержание «Удалить»» жила в sway-menu.conf; теперь это кнопка «Закрыть приложение» (quitkey.py)."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
            cmds = []
            old = menukey.conf_text(["XF86AudioMute"]) + "# delkeys: 0:Delete\n"
            menukey.conf_path().parent.mkdir(parents=True, exist_ok=True)
            menukey.conf_path().write_text(old, encoding="utf-8")
            with mock.patch.object(menukey, "sway_ok", lambda: True),                     mock.patch.object(menukey, "swaymsg", lambda c: (cmds.append(c), (0, ""))[1]):
                self.assertTrue(menukey.sync({})["ok"])
            self.assertIn("unbindsym Delete", cmds)
            self.assertIn("unbindsym --release Delete", cmds)
            self.assertNotIn("delkeys", menukey.conf_path().read_text(encoding="utf-8"))

    def test_hold_long_and_orphan_up(self):
        timers, longs, shorts = {}, [], []

        class FakeGLib:
            @staticmethod
            def timeout_add(ms, fn):
                timers[1] = (ms, fn)
                return 1

            @staticmethod
            def source_remove(t):
                timers.pop(t, None)
        h = menukey.Hold(FakeGLib, lambda: longs.append(1), lambda: shorts.append(1), ms=1500)
        h.down()
        self.assertEqual(timers[1][0], 1500)
        timers[1][1]()
        h.up()
        self.assertEqual((longs, shorts), ([1], []))
        h.up()                                        # «отпускание» пришло раньше «нажатия» (быстрое касание)
        h.down()
        self.assertEqual(shorts, [1])
        self.assertFalse(h.timer)


class ScreenAndMusic(unittest.TestCase):
    """Кнопки музыки не включают погашенный экран; «Не гасить экран при воспроизведении музыки»."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def wake(self, music, pressed):
        if pressed:
            outputs.music_remote.mark_key()
        with mock.patch.object(outputs.music_now, "read", return_value=music), \
                mock.patch.object(outputs, "idle_on") as on, mock.patch.object(outputs.subprocess, "Popen") as popen:
            outputs.idle_on_wake(wait=0.1)
        return on.called, popen.called

    def test_music_key_keeps_screen_off_and_arms_next_wake(self):
        self.assertEqual(self.wake({"playing": True}, pressed=True), (False, True))

    def test_other_keys_wake(self):
        self.assertEqual(self.wake({"playing": True}, pressed=False), (True, False))
        self.assertEqual(self.wake(None, pressed=True), (True, False))      # музыки нет — кнопки не её

    def test_screen_stays_on_while_music_plays(self):
        for keep, playing, off in ((True, True, False), (True, False, True), (False, True, True)):
            with mock.patch.object(outputs, "sway_ok", return_value=True), \
                    mock.patch.object(outputs, "settings", return_value={"keepScreenMusic": keep}), \
                    mock.patch.object(outputs.music_now, "read", return_value={"playing": playing}), \
                    mock.patch.object(outputs, "video_outputs", return_value=[{"name": "HDMI-A-1"}]), \
                    mock.patch.object(outputs, "effective_picture", return_value={"HDMI-A-1"}), \
                    mock.patch.object(outputs, "load_picture", return_value=None), \
                    mock.patch.object(outputs, "swaymsg") as sway:
                outputs.idle_off()
            self.assertEqual(sway.called, off, (keep, playing))


if __name__ == "__main__":
    unittest.main()
