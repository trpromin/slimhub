"""Голосовое управление и поиск по настройкам, питание устройств. Без микрофона, модели и настоящих устройств."""
import json
import os
import threading
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub import actions, devpower, i18n  # noqa: E402
from slimhub.voice import catalog, intent, players, service  # noqa: E402
from tests import webfiles  # noqa: E402
from tests.webfiles import dictionaries  # noqa: E402

WEB = ROOT / "slimhub" / "web"
APP_JS = webfiles.read(webfiles.app_files())
VOICE_JS = (WEB / "voice.js").read_text(encoding="utf-8")
ALL_JS = webfiles.read(p for p in sorted(WEB.glob("*.js")) + sorted(WEB.glob("app/*.js")) if p.name not in ("i18n.js", "bridge.js"))


def parse(text, lang="ru"):
    return intent.parse(text, lang, [])


def help_phrases():
    block = VOICE_JS[VOICE_JS.index("const HELP = ["):]
    block = block[:block.index("\n  ];")]
    return [p for group in re.findall(r"\['[^']+', \[([^\]]+)\]\]", block) for p in re.findall(r"'([^']+)'", group)]


class Infinitive(unittest.TestCase):
    def test_same_as_imperative(self):
        for a, b in (("выключи", "выключить"), ("выключи звук", "выключить звук"), ("выруби телевизор", "вырубить телевизор"),
                     ("погаси экран", "погасить экран"), ("телевизор выключи", "телевизор выключить"),
                     ("поставь на паузу", "поставить на паузу"), ("убери звук", "убрать звук")):
            self.assertEqual(parse(b), parse(a), b)
            self.assertNotEqual(parse(b)["kind"], "cinema", b)

    def test_question_about_setting_is_kept(self):
        for text in ("где выключить подсказки", "подсказки где выключить"):
            self.assertEqual(parse(text), {"kind": "setting", "id": "home.hints"}, text)


class FilmWords(unittest.TestCase):
    def test_cinema_needs_a_film_word(self):
        for word in ("фильм", "мультфильм", "мультик", "кинофильм", "кино", "сериал"):
            self.assertEqual(parse(f"найди {word} Маяк"), {"kind": "cinema", "query": "маяк"}, word)
        for text in ("найди Маяк", "Интерстеллар", "включи абракадабру"):
            self.assertEqual(parse(text), {"kind": "none"}, text)
        self.assertEqual(intent.parse("найди Маяк", "ru", [], context="cinema")["kind"], "cinema")

    def test_band_kino_is_music(self):
        for text in ("включи группу кино", "группа Кино", "кино группа", "песни группы кино"):
            self.assertEqual((parse(text)["kind"], parse(text)["query"]), ("music", "кино"), text)
        self.assertEqual(parse("найди фильм про группу кино")["kind"], "cinema")


class Guess(unittest.TestCase):
    def test_examples_are_understood(self):
        for lang, phrases in intent.EXAMPLES.items():
            for text in phrases:
                self.assertNotEqual(parse(text, lang)["kind"], "none", text)

    def test_similar_command_is_offered(self):
        self.assertEqual(parse("сделай громчи"), {"kind": "none"})
        self.assertIn("сделай громче", intent.guess("сделай громчи")["phrases"])
        self.assertEqual(intent.guess("найди Интерстеллар")["name"], "интерстеллар")
        # искать нечего — всё равно экран с командами, а не ошибка
        self.assertEqual(intent.guess("найди")["name"], "")
        self.assertEqual(intent.guess("включи")["phrases"], ["включи звук", "включи музыку", "включи телевидение"])
        self.assertTrue(intent.guess("")["phrases"])
        # общий только глагол — не похоже
        self.assertEqual(intent.guess("включи чайник")["phrases"], [])
        self.assertEqual(intent.guess("включи музику")["phrases"][0], "включи музыку")
        self.assertEqual(intent.guess("гашение экрана подольше")["ids"][0], "av.screenOff")


class Catalog(unittest.TestCase):
    def test_titles_are_the_ones_on_screen(self):
        """Экран находит настройку по её подписи: каждое название и раздел есть в интерфейсе."""
        for key, item in catalog.ITEMS.items():
            for text in (item["title"], item.get("section")):
                if text:
                    self.assertTrue(f"'{text}'" in ALL_JS or f">{text}<" in ALL_JS, f"{key}: {text}")

    def test_settings_search_catalog(self):
        items = catalog.searchable()
        self.assertTrue(items)
        self.assertTrue(all(i["tab"] in catalog.TABS and i["words"] for i in items))

    def test_keys_and_topics(self):
        for key, item in catalog.ITEMS.items():
            if item.get("key"):
                self.assertRegex((WEB / "defaults.js").read_text(encoding="utf-8"), rf"\b{item['key']}\b", key)
        for name, topic in catalog.TOPICS.items():
            for i in topic["items"]:
                self.assertIn(i, catalog.ITEMS, name)

    @unittest.skipUnless(shutil.which("node"), "нет node")
    def test_translated(self):
        d = dictionaries()
        texts = set(catalog.TABS.values()) | set(help_phrases())
        for key in catalog.ITEMS:
            p = catalog.public(key)
            texts |= {p["title"], *p["path"], *(v[1] for v in p.get("values") or [])}
        for text in texts:
            if re.search("[А-Яа-яЁё]", text):
                for lang in ("en", "de"):
                    self.assertIn(text, d[lang], f"{lang}: {text}")


class Parse(unittest.TestCase):
    def test_power_supply_offers_saving(self):
        """Пример из задания: настройки «электропитания» нет — предлагается энергосбережение."""
        for text, lang in (("настройки электропитания", "ru"), ("энергосбережение", "ru"), ("power saving settings", "en"),
                           ("Energieeinstellungen", "de")):
            cmd = parse(text, lang)
            self.assertEqual(cmd["kind"], "suggest", text)
            for i in ("system.energy", "av.screenOff", "av.dim", "input.power"):
                self.assertIn(i, cmd["ids"], text)

    def test_exact_setting_opens(self):
        for text, lang in (("настройки микрофона", "ru"), ("где выключить подсказки навигации", "ru"),
                           ("how do i change the theme", "en"), ("wo kann ich die uhrzeit ändern", "de")):
            self.assertEqual(parse(text, lang)["kind"], "setting", text)

    def test_power(self):
        for text, lang, devices, on in (
                ("выключи телевизор", "ru", ["tv"], False), ("Включи телик.", "ru", ["tv"], True),
                ("выключи монитор", "ru", ["monitor"], False), ("включи усилитель", "ru", ["receiver"], True),
                ("выключи рессивер и телевизор", "ru", ["tv", "receiver"], False), ("выключи всё", "ru", ["all"], False),
                ("turn the tv off", "en", ["tv"], False), ("switch on the amplifier", "en", ["receiver"], True),
                ("schalte den Fernseher aus", "de", ["tv"], False), ("Verstärker einschalten", "de", ["receiver"], True)):
            cmd = parse(text, lang)
            self.assertEqual(cmd["kind"], "power", text)
            self.assertEqual((sorted(cmd["devices"]), cmd["on"]), (sorted(devices), on), text)

    def test_power_everything(self):
        for lang, on, texts in (
                ("ru", False, ("выключи всё", "Выключи все устройства.", "всё выключи", "все устройства выключи", "вылючи всё")),
                ("ru", True, ("включи всё", "включи все устройства", "всё включи", "все устройства включи", "влючи всё")),
                ("en", False, ("turn off all devices", "turn everything off")), ("en", True, ("switch on all my devices",)),
                ("de", False, ("schalte alle Geräte aus",)), ("de", True, ("alle Geräte einschalten",))):
            for text in texts:
                self.assertEqual(parse(text, lang), {"kind": "power", "devices": ["all"], "on": on}, text)

    def test_server_is_never_switched_by_voice(self):
        for text, lang in (("выключи сервер", "ru"), ("выключи компьютер", "ru"), ("turn off the computer", "en")):
            self.assertEqual(parse(text, lang), {"kind": "go", "target": "settings:power"}, text)

    def test_volume_and_media(self):
        self.assertEqual(parse("сделай потише")["action"], "down")
        self.assertEqual(parse("громкость на 45 процентов")["value"], 45)
        self.assertEqual(parse("выключи звук")["action"], "mute")
        self.assertEqual(parse("пауза"), {"kind": "media", "action": "pause"})
        self.assertEqual(parse("next track", "en"), {"kind": "media", "action": "next"})

    def test_change_without_object_asks_what(self):
        """«смени», «смени настройку» — не поиск фильма: спросить, что менять; названную настройку открыть; ненайденную — признать."""
        for text in ("смени", "смени настройку", "поменяй", "измени настройки"):
            self.assertEqual(parse(text), {"kind": "suggest", "query": "", "ids": []}, text)
        self.assertEqual(parse("смени настройку тема"), {"kind": "setting", "id": "home.theme"})
        r = parse("смени настройку абракадабра")
        self.assertEqual((r["kind"], r["ids"]), ("suggest", []))

    def test_port_names(self):
        for text, what, word in (("переключи изображение hdmi 1", "picture", "HDMI 1"), ("переключи выход на displayport 2", "auto", "DisplayPort 2"),
                                 ("звук на hdmi 2", "audio", "HDMI 2")):
            self.assertEqual(parse(text), {"kind": "output", "what": what, "word": word}, text)

    def test_output_is_not_power(self):
        self.assertEqual(parse("звук на ресивер")["kind"], "output")
        self.assertEqual(parse("выведи на телевизор")["kind"], "output")

    def test_film_titles_stay_films(self):
        for text in ("найди маяк", "тихая гавань", "как приручить дракона", "звук свободы", "где находится нофелет",
                     "громкое дело", "энергия", "выключатель"):
            self.assertEqual(intent.parse(text, "ru", [], context="cinema")["kind"], "cinema", text)

    def test_stop(self):
        """«Выключи …» заканчивает воспроизведение; «пауза» и «стоп» по-прежнему ставят на паузу."""
        for lang, what, phrases in (
                ("ru", "all", ("выключи", "выключи это", "выключи пожалуйста", "выруби это", "отключи плеер")),
                ("ru", "music", ("выключи музыку", "выключи песню", "отключи музыку")),
                ("ru", "video", ("выключи фильм", "выключи кино", "выключи сериал", "выключи видео", "выключи ютуб")),
                ("ru", "tv", ("выключи тв", "выключи телевидение", "выключи канал", "выключи трансляцию",
                              "выключи прямой эфир", "выключи Россию один", "выключи НТВ")),
                ("en", "all", ("turn it off", "turn this off", "turn off", "switch it off")),
                ("en", "music", ("turn off the music", "turn the music off")),
                ("en", "video", ("turn off the video", "turn off the movie")),
                ("de", "all", ("mach aus", "mach das aus", "schalte es aus")),
                ("de", "music", ("schalte die Musik aus", "Musik aus")),
                ("de", "video", ("mach den Film aus",))):
            for text in phrases:
                self.assertEqual(intent.parse(text, lang, [], [], [], channels=["Россия 1", "НТВ"]),
                                 {"kind": "media", "action": "stop", "what": what}, text)
        for text in ("стоп", "пауза", "останови фильм"):
            self.assertEqual(parse(text), {"kind": "media", "action": "pause"}, text)
        for text in ("выключи телевизор", "выключи телек", "выключи тв и ресивер", "выключи всё", "выключи экран"):
            self.assertEqual(parse(text)["kind"], "power", text)
        self.assertEqual(parse("turn off the TV", "en")["kind"], "power")
        self.assertEqual(parse("выключи звук")["action"], "mute")

    @unittest.skipUnless(shutil.which("node"), "нет node")
    def test_help_examples_are_understood(self):
        """Примеры на экране «Что можно сказать» помощник понимает на всех трёх языках одинаково."""
        d = dictionaries()
        phrases = help_phrases()
        self.assertGreaterEqual(len(phrases), 20)
        for text in phrases:
            kinds = {lang: parse(text if lang == "ru" else d[lang][text], lang)["kind"] for lang in ("ru", "en", "de")}
            self.assertEqual(len(set(kinds.values())), 1, f"{text}: {kinds}")


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {f"XDG_{k}_HOME": f"{self.tmp.name}/{k.lower()}" for k in ("CONFIG", "DATA", "CACHE", "STATE")}
        env.update(SWAYSOCK="", XDG_RUNTIME_DIR=self.tmp.name)
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        i18n.set_language("ru")

    def patch(self, *a, **kw):
        p = mock.patch.object(*a, **kw)
        self.addCleanup(p.stop)
        return p.start()


VIDEO = {"name": "HDMI-A-1", "label": "HDMI 1", "model": "LG TV"}


class Power(Sandbox):
    def have(self, cec="", ddc=False, sway=False, cfg=None, settings=None):
        self.patch(devpower, "cec_device", return_value=cec)
        self.patch(devpower, "ddc_available", return_value=ddc)
        self.patch(devpower.outputs, "sway_ok", return_value=sway)
        self.patch(devpower, "commands", side_effect=lambda d: (cfg or {}).get(d, {}))
        self.patch(devpower, "settings", return_value=settings or {})

    def test_method_choice(self):
        self.have(cec="/dev/cec0", ddc=True, sway=True)
        self.assertEqual([devpower.method(d) for d in devpower.DEVICES], ["cec", "ddc", "cec"])

    def test_method_fallbacks_and_settings(self):
        self.have(sway=True, settings={"receiver": {"method": "denon"}, "tv": {"method": "bogus"}})
        self.assertEqual([devpower.method(d) for d in devpower.DEVICES], ["dpms", "dpms", "denon"])

    def test_nothing_to_control_with(self):
        self.have()
        self.assertEqual(devpower.switch("receiver", False), {"ok": False, "device": "receiver", "method": "none", "on": False, "code": "none"})
        self.assertEqual(devpower.targets(["all"]), [])

    def test_all_counts_one_screen_once(self):
        self.have(sway=True)
        self.patch(devpower.device_list, "listed", return_value=["tv", "monitor"])
        self.assertEqual(devpower.targets(["all"]), ["tv"])

    def test_own_command_wins(self):
        self.have(cec="/dev/cec0", cfg={"tv": {"on": ["ir", "on"], "off": ["ir", "off"]}})
        run = self.patch(devpower, "_run", return_value="")
        self.assertTrue(devpower.switch("tv", False)["ok"])
        run.assert_called_once_with(["ir", "off"], 20)

    def test_cec_tv(self):
        self.have(cec="/dev/cec0")
        run = self.patch(devpower, "_run", return_value="Physical Address : 1.0.0.0")
        self.assertTrue(devpower.switch("tv", True)["ok"])
        sent = [c.args[0] for c in run.call_args_list]
        self.assertIn("--image-view-on", sent[0])
        self.assertEqual(sent[-1][-2:], ["--active-source", "phys-addr=1.0.0.0"])

    def test_cec_without_answer(self):
        self.have(cec="/dev/cec0")
        self.patch(devpower, "_run", return_value="Tx, Not Acknowledged (4), Max Retries")
        self.assertEqual(devpower.switch("receiver", False)["code"], "no_answer")

    def test_dark_screen_always_has_a_way_back(self):
        """Выход гасится только после того, как запущено пробуждение по кнопке."""
        self.have(sway=True)
        self.patch(devpower, "_videos", return_value=[VIDEO])
        order = []
        self.patch(devpower, "arm_wake", side_effect=lambda *a: order.append("wake"))
        self.patch(devpower.outputs, "swaymsg", side_effect=lambda c: order.append(c) or (0, ""))
        self.assertTrue(devpower.switch("monitor", False)["ok"])
        self.assertEqual(order[0], "wake")
        self.assertIn("power off", order[1])
        argv = devpower.wake_argv("HDMI-A-1", "4")
        self.assertEqual(argv[:4], ["swayidle", "-w", "timeout", "1"])
        self.assertIn("--noverify --bus 4 setvcp d6 01", argv[-1])

    def test_no_wake_no_darkness(self):
        self.have(sway=True)
        self.patch(devpower, "_videos", return_value=[VIDEO])
        self.patch(devpower.shutil, "which", return_value=None)
        sway = self.patch(devpower.outputs, "swaymsg")
        self.assertFalse(devpower.switch("monitor", False)["ok"])
        sway.assert_not_called()

    def test_which_output(self):
        self.have(sway=True)
        self.patch(devpower, "_videos", return_value=[VIDEO, {"name": "DP-1", "label": "DisplayPort 1"}])
        self.patch(devpower.outputs, "effective_picture", return_value=["HDMI-A-1", "DP-1"])
        res = devpower.switch("tv", True)
        self.assertEqual(res["code"], "which_output")
        self.assertEqual([o["name"] for o in res["outputs"]], ["HDMI-A-1", "DP-1"])

    def test_monitor_without_ddc_is_blanked(self):
        self.have(ddc=True, sway=True)
        self.patch(devpower, "ddc", side_effect=devpower.Failed("no_ddc"))
        blank = self.patch(devpower, "dpms")
        res = devpower.switch("monitor", False)
        self.assertEqual((res["ok"], res["method"]), (True, "dpms"))
        blank.assert_called_once_with("monitor", False)

    def test_parse_ddc(self):
        text = ("Display 1\n   I2C bus:  /dev/i2c-4\n   DRM connector:  card1-HDMI-A-1\n   Monitor:  DEL:DELL U2415:ABC\n\n"
                "Invalid display\n   I2C bus:  /dev/i2c-5\n")
        self.assertEqual(devpower.parse_ddc(text), [{"bus": "4", "connector": "HDMI-A-1", "model": "DELL U2415"}])

    def test_network_protocols(self):
        for how, on, expected in (("denon", True, b"PWON\r"), ("denon", False, b"PWSTANDBY\r"), ("onkyo", False, devpower.eiscp("PWR00"))):
            self.have(settings={"receiver": {"method": how, "host": "192.168.1.40"}})
            sent = self.patch(devpower, "_tcp")
            self.assertTrue(devpower.switch("receiver", on)["ok"], how)
            self.assertEqual(sent.call_args.args[2], expected)
        packet = devpower.eiscp("PWR01")
        self.assertEqual(packet[:4], b"ISCP")
        self.assertEqual(struct.unpack(">II", packet[4:12]), (16, len(packet) - 16))

    def test_bad_host(self):
        self.have(settings={"receiver": {"method": "denon", "host": "a b; rm"}})
        self.assertEqual(devpower.switch("receiver", True)["code"], "no_host")


class OneButton(Sandbox):
    """Одна ИК-кнопка питания: по команде с именем сигнал уходит всегда, по «выключи всё» — по памяти."""

    def test_named_device_is_always_sent(self):
        data = {"devices": {"tv": {"mode": "one", "on": False, "codes": {"power": "x"}}}}
        self.patch(devpower.irblaster, "_load", return_value=data)
        self.patch(devpower.irblaster, "_save")
        send = self.patch(devpower.irblaster, "_transmit")
        devpower.irblaster.power("tv", False)
        send.assert_not_called()
        devpower.irblaster.power("tv", False, named=True)
        send.assert_called_once_with("x")


class PowerButton(Sandbox):
    """Кнопка питания с выбранными устройствами: переключаются только они, в одну сторону."""

    def run_toggle(self, states, devices=("tv", "receiver", "dev-gone")):
        sent = []
        devpower._last.clear()
        with mock.patch.object(devpower.device_list, "listed", return_value=["tv", "receiver"]), \
                mock.patch.object(devpower, "believed", side_effect=lambda d: states.get(d)), \
                mock.patch.object(devpower, "switch", side_effect=lambda d, on: sent.append((d, on))):
            devpower.toggle(list(devices))
        return sent

    def test_direction(self):
        for states, on in (({}, False), ({"tv": True, "receiver": False}, False), ({"tv": False, "receiver": False}, True)):
            self.assertEqual(self.run_toggle(states), [("tv", on), ("receiver", on)], states)

    def test_nothing_chosen(self):
        self.assertEqual(self.run_toggle({}, ()), [])


class Players(Sandbox):
    def test_only_playing_ones(self):
        path = os.path.join(self.tmp.name, "slimhub-cinema-mpv-1.sock")
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(4)
        self.addCleanup(server.close)
        got = []

        def serve():
            for _ in range(2):
                conn, _addr = server.accept()
                with conn:
                    got.append(json.loads(conn.recv(4096))["command"])
                    conn.sendall(b'{"event":"x"}\n{"request_id":1,"data":false,"error":"success"}\n')

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        self.assertEqual(players.playing(), [path])
        players.set_pause([path], True)
        t.join(5)
        self.assertEqual(got, [["get_property", "pause"], ["set_property", "pause", True]])


class Quick(Sandbox):
    """«Громче» и «пауза» не уводят из того, что человек смотрел."""

    def setUp(self):
        super().setUp()
        self.v = service.Voice(lambda *a: None, lambda: None)
        self.volume = self.patch(actions, "volume", return_value={"level": 50})
        self.ws = self.patch(actions, "goto_workspace")
        self.pause = self.patch(players, "set_pause")
        self.music = self.patch(service.music_remote, "send")
        self.patch(service.Osd, "show")

    def run_cmd(self, cmd, ws=3, playing=("p",)):
        self.v.prev_ws, self.v.playing = ws, list(playing)
        self.v._quick(service.Session("search", "ui"), cmd)

    def test_volume_keeps_film_playing(self):
        self.run_cmd({"kind": "volume", "action": "up", "step": 10, "value": None})
        self.assertEqual(self.volume.call_count, 2)
        self.ws.assert_called_once_with(3)
        self.pause.assert_called_once_with(["p"], False)

    def test_pause_stays_paused(self):
        self.run_cmd({"kind": "media", "action": "pause"})
        self.pause.assert_called_once_with(["p"], True)
        self.music.assert_called_once_with("voice-pause")

    def test_stop_ends_playback(self):
        tv = "/run/slimhub-cinema-mpv-tv-7.sock"
        for what, quit_, resumed, music in (("all", ["p", tv], [], True), ("video", ["p", tv], [], False),
                                            ("tv", [tv], ["p"], False), ("music", [], ["p", tv], True)):
            for m in (self.pause, self.music):
                m.reset_mock()
            with mock.patch.object(players, "sockets", return_value=["p", tv]), mock.patch.object(players, "_send") as send:
                self.run_cmd({"kind": "media", "action": "stop", "what": what}, playing=("p", tv))
            self.assertEqual([c.args for c in send.call_args_list], [(path, ["quit"]) for path in quit_], what)
            self.pause.assert_called_once_with(resumed, False)
            self.assertEqual(self.music.call_args_list, [mock.call("voice-yield")] if music else [], what)

    def test_film_resumes_only_after_power_on(self):
        for resume, calls in ((True, 1), (False, 0)):
            self.pause.reset_mock()
            self.v.prev_ws, self.v.playing = 3, ["p"]
            self.v.close(False, resume)
            self.assertEqual(self.pause.call_count, calls)

    def test_mute_and_set(self):
        self.run_cmd({"kind": "volume", "action": "mute", "step": 0, "value": None}, ws=None, playing=())
        self.volume.assert_called_with("silence", None)
        self.run_cmd({"kind": "volume", "action": "set", "step": 0, "value": 30}, ws=None, playing=())
        self.volume.assert_called_with("set", 30)


class Volume(unittest.TestCase):
    def test_set_and_silence(self):
        out = mock.Mock(stdout="Volume: 0.40")
        with mock.patch.object(actions.shutil, "which", return_value="/usr/bin/wpctl"), \
                mock.patch.object(actions.subprocess, "run", return_value=out) as run:
            actions.volume("set", 130)
            self.assertTrue(any(c.args[0][-1] == "1.00" for c in run.call_args_list))
            actions.volume("silence")
            self.assertTrue(any(c.args[0][-3:-2] == ["set-mute"] and c.args[0][-1] == "1" for c in run.call_args_list))


if __name__ == "__main__":
    unittest.main()


class Dictate(unittest.TestCase):
    """Микрофон рядом с полем поиска: сказанное уходит в поле, а не разбирается как команда."""

    def run_dictate(self, field, phrase):
        from slimhub.voice import service
        shown = []
        v = service.Voice.__new__(service.Voice)
        v.lock, v.session, v.prev_ws = threading.RLock(), None, None
        v.show = lambda s, step, **kw: shown.append((step, kw, s.extra))
        v.error = lambda s, code: shown.append((code, {}, s.extra))
        s = service.Session("dictate", "ui")
        s.extra, s.phrase = {"field": field}, phrase
        v.session = s
        v._dictated(s)
        return shown

    def test_text_goes_to_the_field(self):
        self.assertEqual(self.run_dictate("vpn", "  Германия "), [("dictated", {"text": "Германия"}, {"field": "vpn"})])

    def test_timezone_by_city(self):
        with mock.patch("slimhub.weather.timezone", return_value="Europe/Moscow"):
            self.assertEqual(self.run_dictate("tz", "Москва")[0][1], {"text": "Europe/Moscow"})

    def test_nothing_heard(self):
        self.assertEqual(self.run_dictate("hw", " ")[0][0], "empty")
