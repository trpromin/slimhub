"""«ТВ»: разбор списков каналов, избранное на цифрах, выбор потока, голосовые команды и тексты экрана."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slimhub import i18n
from slimhub.tv import catalog, match, service, store
from slimhub.voice import intent

ROOT = Path(__file__).resolve().parents[1]

M3U = """#EXTM3U
#EXTINF:-1 tvg-id="Russia1.ru@HD" tvg-logo="",Россия 1 (1080p)
http://a.example/1.m3u8
#EXTINF:-1 tvg-id="Russia1.ru@SD",Россия 1 (576p) [Geo-blocked]
http://a.example/2.m3u8
#EXTINF:-1 tvg-id="NTV.ru@SD",НТВ
#EXTVLCOPT:http-referrer=http://ref.example/
http://a.example/ntv.m3u8
#EXTINF:-1 tvg-id="",Местный
file:///etc/passwd
#EXTINF:-1 tvg-id="Russia24.ru",Россия 24
http://a.example/24.m3u8
"""


def channels():
    return catalog.build(catalog.parse_m3u(M3U), {}, [])


class Lists(unittest.TestCase):
    def test_streams_are_grouped_and_only_network_schemes_pass(self):
        ch = channels()
        by = {c["id"]: c for c in ch}
        self.assertEqual(len(by["Russia1.ru"]["streams"]), 2)
        self.assertEqual(by["NTV.ru"]["streams"][0]["ref"], "http://ref.example/")
        urls = [s["url"] for c in ch for s in c["streams"]]
        self.assertTrue(all(u.startswith("http://") for u in urls), urls)

    def test_spoken_names(self):
        ch = channels()
        for said, name in (("россия один", "Россия 1"), ("россию один", "Россия 1"), ("россия двадцать четыре", "Россия 24"),
                           ("эн тэ вэ", "НТВ"), ("ntv", "НТВ")):
            self.assertEqual((match.find(said, ch) or {}).get("name"), name, said)
        self.assertIsNone(match.find("россия два", ch))


class Favorites(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = store.Store(Path(tmp.name) / "tv.json")
        i18n.set_language("ru")
        cat = mock.Mock()
        cat.channels.return_value = cat.cached.return_value = channels()
        self.lib = service.Library(self.store, cat)

    def test_digit_is_toggled_and_moved(self):
        self.assertEqual(self.lib.put_favorite("ru", "NTV.ru", "2")[0], "added")
        self.assertEqual(self.store.digit_of("NTV.ru", "ru"), "2")
        self.lib.put_favorite("ru", "NTV.ru", "3")
        self.assertEqual(sorted(self.store.data["favorites"]), ["3"])
        self.assertEqual(self.lib.put_favorite("ru", "NTV.ru", "3")[0], "removed")
        self.assertEqual(self.store.data["favorites"], {})

    def test_cards_never_carry_urls(self):
        self.assertNotIn("a.example/", repr(self.lib.channels("ru")))

    def test_voice(self):
        v = self.lib.voice
        self.assertEqual(v({"action": "open", "channel": "россию один", "play": True})["id"], "Russia1.ru")
        self.assertEqual(v({"action": "fav", "channel": "нтв"}, None)["toast"][0], "tv.fav_added")
        self.assertEqual(v({"action": "open", "channel": "1", "play": True})["id"], "NTV.ru")     # «канал один»
        self.assertEqual(v({"action": "open", "play": True})["id"], "NTV.ru")                     # первая цифра
        self.assertEqual(v({"action": "unfav", "channel": "нтв"})["toast"][0], "tv.fav_removed")
        self.assertEqual(v({"action": "next"}), {"do": "step", "by": 1})


NAMES = ["Первый канал", "первый", "Россия 1", "НТВ", "ZDF", "Звезда", "ТВ Центр", "РЕН ТВ"]
TILES = [{"id": "jf", "name": "Кинотеатр", "sub": "Jellyfin"}, {"id": "tv", "name": "ТВ", "sub": "Телеканалы"},
         {"id": "ff", "name": "Браузер", "sub": "Firefox"}]


def parse(text, lang="ru", context=None):
    return intent.parse(text, lang, TILES, [], [], context, channels=NAMES)


class Voice(unittest.TestCase):
    def check(self, rows, lang="ru", context=None):
        for text, want in rows:
            got = parse(text, lang, context)
            self.assertEqual({k: got.get(k) for k in want}, want, f"{text}: {got}")

    def test_open_in_any_words(self):
        for text in ("включи телевидение", "включи телепередачу", "включи канал", "включи тв", "включи что-нибудь по телику",
                     "хочу посмотреть телевизор", "ну-ка включи мне пожалуйста телевидение"):
            self.check([(text, {"kind": "tv", "action": "open", "play": True, "channel": None})])
        self.check([("turn on live TV", {"kind": "tv", "action": "open"}), ("watch TV", {"kind": "tv", "action": "open"})], "en")
        self.check([("Fernsehen einschalten", {"kind": "tv", "action": "open"})], "de")

    def test_channels(self):
        self.check([("включи канал россия один", {"kind": "tv", "channel": "россия один"}),
                    ("включи телеканал Россия 24", {"kind": "tv", "channel": "россия 24"}),
                    ("включи НТВ", {"kind": "tv", "channel": "нтв"}),
                    ("включи россию один", {"kind": "tv", "channel": "россию один"}),
                    ("включи тв центр", {"kind": "tv", "channel": "тв центр"}),
                    ("канал номер 5", {"kind": "tv", "digit": "5"}),
                    ("включи канал на кнопке три", {"kind": "tv", "digit": "3"}),
                    ("следующий канал", {"kind": "tv", "action": "next"}),
                    ("переключи канал", {"kind": "tv", "action": "next"}),
                    ("выключи телевидение", {"kind": "media", "action": "stop", "what": "tv"}),
                    ("покажи спортивные каналы", {"kind": "tv", "action": "show", "category": "sport"})])
        self.check([("switch to ZDF", {"kind": "tv", "channel": "zdf"})], "en")
        self.check([("mach ZDF an", {"kind": "tv", "channel": "zdf"}), ("nächster Sender", {"kind": "tv", "action": "next"}),
                    ("zeig mir die Sportsender", {"kind": "tv", "category": "sport"})], "de")

    def test_favorites(self):
        self.check([("добавь канал Россия 1 в избранное", {"kind": "tv", "action": "fav", "channel": "россия 1"}),
                    ("добавь первый канал в избранное на кнопку три", {"action": "fav", "channel": "первый", "digit": "3"}),
                    ("назначь канал звезда на цифру 7", {"action": "fav", "channel": "звезда", "digit": "7"}),
                    ("убери канал НТВ из избранного", {"action": "unfav", "channel": "нтв"}),
                    ("покажи избранные каналы", {"action": "show", "tab": "fav"})])

    def test_inside_tv(self):
        self.check([("следующий", {"kind": "tv", "action": "next"}), ("добавь в избранное", {"kind": "tv", "action": "fav"}),
                    ("россию один", {"kind": "tv", "channel": "россию один"}), ("выключи", {"kind": "media", "action": "stop", "what": "tv"}),
                    ("избранное", {"action": "show", "tab": "fav"}), ("громче", {"kind": "volume"}), ("пауза", {"kind": "media"}),
                    ("открой браузер", {"kind": "go"}), ("покажи погоду", {"kind": "weather"})], context="tv")

    def test_other_commands_are_not_taken(self):
        """Питание телевизора, фильмы, музыка и YouTube остаются своими."""
        self.check([("включи телевизор", {"kind": "power"}), ("выключи телевизор", {"kind": "power"}),
                    ("включи телевизор и ресивер", {"kind": "power"}), ("найди фильм про телевидение", {"kind": "cinema"}),
                    ("включи фильм Прямой эфир", {"kind": "cinema"}), ("открой канал на ютубе", {"kind": "youtube"}),
                    ("найди Звезду", {"kind": "cinema"}), ("включи маяк", {"kind": "cinema"}), ("включи музыку", {"kind": "music"}),
                    ("настройки каналов", {"kind": "suggest"})])
        self.check([("turn on the TV", {"kind": "power"}), ("find a movie about television", {"kind": "cinema"})], "en")
        self.check([("schalte den Fernseher ein", {"kind": "power"}), ("spiele den Film Der Kanal", {"kind": "cinema"})], "de")


class FakePlayer:
    def __init__(self):
        self.calls = []

    def play(self, *a, **k):
        self.calls.append(("play", a))

    def banner(self, data):
        self.calls.append(("banner", data))

    def channels(self, data):
        self.calls.append(("channels", data))

    def stop(self):
        self.calls.append(("stop",))


class Watching(unittest.TestCase):
    """Пульт во время просмотра: ← → другой канал, ↑ список, выбор из списка, подсказки плашки."""

    def setUp(self):
        from slimhub.tv.playback import Playback
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        i18n.set_language("ru")
        cat = mock.Mock()
        cat.channels.return_value = cat.cached.return_value = channels()
        self.lib = service.Library(store.Store(Path(tmp.name) / "tv.json"), cat)
        self.lib.put_favorite("ru", "NTV.ru", "3")
        self.player = FakePlayer()
        self.pb = Playback(self.lib, self.player, lambda *a: None)
        self.pb.start("ru", "Russia1.ru", ids=None, ask=False)
        self.pb.on_player("playing")
        self.player.calls.clear()

    def last(self, name):
        return [c[1] for c in self.player.calls if c[0] == name][-1]

    def test_banner_carries_info_and_hints(self):
        self.pb._banner()
        b = self.last("banner")
        self.assertEqual(b["title"], "Россия 1")
        self.assertIn("Россия", b["l1"])
        self.assertIn("прямой эфир", b["l1"])
        self.assertIn("поток 1 из 2", b["l2"])
        keys = [k for k, _t in b["hints"]]
        self.assertEqual(keys, ["← →", "↑", "↓", "OK", "◀◀ ▶▶", "Menu", "Back", "Home"])
        self.assertEqual(set(b["L"]), {"resume", "pause", "no_rec", "now", "live", "to_live", "rec_from", "rec_of",
                                       "overwrite", "chip_pause", "chip_behind"})

    def test_list_marks_current_and_favorites(self):
        self.pb.on_player("channels")
        data = self.last("channels")
        names = [i["n"] for i in data["items"]]
        self.assertIn("НТВ", names)
        self.assertEqual(names[data["at"] - 1], "Россия 1")
        self.assertEqual([i["cur"] for i in data["items"]].count(True), 1)
        self.assertEqual(next(i for i in data["items"] if i["n"] == "НТВ")["fav"], "3")
        self.assertEqual(data["L"]["title"], "Каналы")

    def test_pick_switches_channel(self):
        self.pb.on_player("channels")
        at = next(i for i, n in enumerate(self.pb.listed) if n == ("ru", "NTV.ru"))
        self.pb.on_player("pick", str(at))
        self.assertEqual(self.pb.cid, "NTV.ru")
        self.assertEqual(self.player.calls[-2][0], "play")

    def test_pick_ignores_garbage(self):
        self.pb.on_player("channels")
        for bad in ("", "x", "-1", "999"):
            self.pb.on_player("pick", bad)
        self.assertEqual(self.pb.cid, "Russia1.ru")

    def test_next_prev_keep_going_through_the_list(self):
        self.pb.on_player("next")
        first = self.pb.cid
        self.assertNotEqual(first, "Russia1.ru")
        self.pb.on_player("prev")
        self.assertEqual(self.pb.cid, "Russia1.ru")


class Player(unittest.TestCase):
    def test_argv_records_to_disk_and_lua_gets_the_theme(self):
        from slimhub.tv import player
        argv = player.build_argv("mpv", "/tmp/s.sock", {"theme": "teal"}, Path("/tmp/ts"))
        self.assertIn("--cache-on-disk=yes", argv)
        self.assertIn("--demuxer-cache-dir=" + str(Path("/tmp/ts")), argv)
        self.assertTrue(any(a.startswith("--script-opts-append=slimhub_tv-accent=#") for a in argv))
        for event in ("channels", "pick", "next", "prev"):
            self.assertIn(event, player.EVENTS)

    def test_banner_goes_as_json(self):
        from slimhub.tv import player
        p = player.MpvPlayer(lambda *a: None)
        sent = []
        p.running = lambda: True
        p._send = lambda *cmd: sent.append(cmd)
        p.banner({"title": "НТВ", "hints": [["OK", "пауза"]]})
        p.channels({"items": []})
        self.assertEqual(sent[0][:2], ("script-message", "slimhub-tv-banner"))
        self.assertIn("НТВ", sent[0][2])
        self.assertEqual(sent[1][:2], ("script-message", "slimhub-tv-channels"))


class Screen(unittest.TestCase):
    def test_every_text_is_translated(self):
        web = ROOT / "slimhub/tv/web"
        js = (web / "i18n.js").read_text(encoding="utf-8")
        app = (web / "app.js").read_text(encoding="utf-8")
        used = set(re.findall(r"\bT\('([^']*[а-яё…][^']*|1–9[^']*)'", app, re.I)) | set(re.findall(r"\bkey\([^()]*?, '([^']+)'\)", app))
        en, de = js[js.index("en: {"):js.index("de: {")], js[js.index("de: {"):js.index("function T(")]
        for text in sorted(used):
            for block in (en, de):
                self.assertIn(f"'{text}':", block, text)


if __name__ == "__main__":
    unittest.main()
