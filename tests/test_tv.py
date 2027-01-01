"""«ТВ»: разбор списков каналов, избранное на цифрах, выбор потока, голосовые команды и тексты экрана."""
import datetime as dt
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slimhub import i18n
from slimhub.tv import catalog, check, match, service, store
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


OWN = """#EXTM3U
#EXTINF:-1 tvg-id="Kino.ru" group-title="Movies",Мой кинозал
http://own.example/kino.m3u8
#EXTINF:-1 tvg-id="Heimat.de",Heimat TV
http://own.example/heimat.m3u8
#EXTINF:-1,Без страны
http://own.example/none.m3u8
"""


class OwnLists(unittest.TestCase):
    """Встроенные списки, свои ссылки и папка «Загрузки → tv-playlist»: что включено, то и в каналах."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dir = self.root / "tv-playlist"
        self.dir.mkdir()
        self.fetched = []

        def get(url, timeout=25):
            self.fetched.append(url)
            if "iptv" in url or "githubusercontent.com/iptv-org/iptv" in url:
                return M3U.encode()
            if url.endswith("home.m3u"):
                return OWN.encode()
            if "database" in url:
                return (b"id,name,country,categories,is_nsfw,alt_names\n" if "channels" in url
                        else b"channel,feed,url,in_use\n")
            raise OSError("нет сети")

        self.store = store.Store(self.root / "tv.json")
        self.lib = service.Library(self.store, folder=lambda: self.dir)
        self.lib.catalog = catalog.Catalog(self.root / "cache", get=get, own=self.lib.own_sources, builtin=self.lib.builtin_state)
        i18n.set_language("ru")

    def ids(self, cc):
        return {c["id"] for c in self.lib.catalog.channels(cc)}

    def test_old_single_link_becomes_the_first_list(self):
        (self.root / "tv.json").write_text('{"url": "https://x.example/a.m3u"}', encoding="utf-8")
        d = store.Store(self.root / "tv.json").data
        self.assertEqual([(x["url"], x["on"]) for x in d["links"]], [("https://x.example/a.m3u", True)])
        self.assertTrue(d["builtin"])
        self.assertNotIn("url", d)

    def test_builtin_and_countries_can_be_switched_off(self):
        self.assertIn("NTV.ru", self.ids("ru"))
        self.lib.set_country("ru", False)
        self.assertEqual(self.ids("ru"), set())
        self.assertNotIn("ru", self.lib.catalog.available())
        self.lib.set_country("ru", True)
        self.lib.set_builtin(False)
        self.assertEqual(self.ids("ru"), set())
        self.assertEqual(self.lib.catalog.available(), set())

    def test_link_is_added_validated_and_streams_come_first(self):
        self.assertEqual(self.lib.add_link("file:///etc/passwd.m3u")[0], "bad_url")
        self.assertEqual(self.lib.add_link("https://x.example/list.txt")[0], "bad_url")
        err, cid = self.lib.add_link("https://tv.example/home.m3u")
        self.assertEqual((err, bool(cid)), ("", True))
        self.assertEqual(self.lib.add_link("https://tv.example/home.m3u")[0], "dup")
        self.assertEqual(self.lib.lists("ru", refresh=True)["links"][0]["n"], 3)
        ru, de = self.lib.catalog.channels("ru"), self.lib.catalog.channels("de")
        self.assertIn("Kino.ru", {c["id"] for c in ru})
        self.assertIn("Heimat.de", {c["id"] for c in de})
        self.assertTrue(all(s["own"] for c in ru if c["id"] == "Kino.ru" for s in c["streams"]))
        self.assertIn("xx", self.lib.catalog.available())            # канал без страны
        self.lib.set_link(cid, False)
        self.assertNotIn("Kino.ru", self.ids("ru"))
        self.assertTrue(self.lib.del_link(cid))
        self.assertFalse(self.lib.del_link(cid))

    def test_only_own_lists_work_without_builtin(self):
        self.lib.add_link("https://tv.example/home.m3u")
        self.lib.catalog.source_size({"kind": "link", "url": "https://tv.example/home.m3u"}, refresh=True)
        self.lib.set_builtin(False)
        self.assertEqual(self.ids("ru"), {"Kino.ru"})
        self.assertEqual(self.lib.catalog.available(), {"ru", "de", "xx"})
        self.lib.set_country("ru", False)       # встроенный выключен — выбор стран ничего не меняет
        self.assertEqual(self.ids("ru"), {"Kino.ru"})

    def test_folder_files_are_found_off_by_default_and_follow_the_disk(self):
        (self.dir / "kino.m3u").write_text(OWN, encoding="utf-8")
        (self.dir / "radio.M3U8").write_text(OWN, encoding="utf-8")
        (self.dir / "notes.txt").write_text("x", encoding="utf-8")
        (self.dir / "sub").mkdir()
        (self.dir / "sub" / "deep.m3u").write_text(OWN, encoding="utf-8")
        self.assertEqual(self.lib.scan(), (["kino.m3u", "radio.M3U8"], []))
        files = self.lib.lists("ru")["files"]
        self.assertEqual([(f["name"], f["on"], f["new"], f["n"]) for f in files], [("kino.m3u", False, True, 3), ("radio.M3U8", False, True, 3)])
        self.assertNotIn("Kino.ru", self.ids("ru"))
        self.assertTrue(self.lib.set_file("kino.m3u", True))
        self.assertIn("Kino.ru", self.ids("ru"))
        self.assertFalse(self.lib.set_file("missing.m3u", True))
        self.lib.mark_seen()
        self.assertFalse(any(f["new"] for f in self.lib.lists("ru")["files"]))
        (self.dir / "kino.m3u").unlink()                               # файл исчез — запись тоже
        self.assertEqual(self.lib.scan(), ([], ["kino.m3u"]))
        self.assertNotIn("Kino.ru", self.ids("ru"))
        self.assertEqual(self.lib.scan(), ([], []))

    def test_changed_file_is_read_again_and_missing_folder_keeps_states(self):
        (self.dir / "a.m3u").write_text(OWN, encoding="utf-8")
        self.lib.scan()
        self.lib.set_file("a.m3u", True)
        self.lib.refresh_own()
        self.assertIn("Kino.ru", self.ids("ru"))
        (self.dir / "a.m3u").write_text(OWN.replace("Kino.ru", "Film.ru"), encoding="utf-8")
        self.lib.refresh_own()
        self.assertIn("Film.ru", self.ids("ru"))
        self.assertNotIn("Kino.ru", self.ids("ru"))
        self.lib.folder = lambda: self.root / "gone"                   # диск не подключён: ничего не забываем
        self.assertEqual(self.lib.scan(), ([], []))
        self.assertEqual(list(self.store.data["files"]), ["a.m3u"])
        self.assertFalse(self.lib.lists("ru")["folder"]["found"])

    def test_country_moves_when_the_selected_one_has_nothing(self):
        self.store.set("country", "ru")
        self.lib.set_country("ru", False)
        self.assertNotEqual(self.lib.cc, "ru")
        self.assertIn(self.lib.cc, self.lib.catalog.available())

    def test_file_names_cannot_leave_the_folder(self):
        self.store.data["files"]["../evil.m3u"] = {"on": True, "seen": True}
        self.assertEqual(self.lib.own_sources(), [])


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
                    ("найди фильм Звезда", {"kind": "cinema"}), ("включи фильм маяк", {"kind": "cinema"}), ("включи музыку", {"kind": "music"}),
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
        self.assertEqual(keys, ["← →", "↑", "↓", "Play", "◀◀ ▶▶", "OK·удерж.", "Back", "Home"])
        self.assertEqual(set(b["L"]), {"resume", "pause", "no_rec", "now", "live", "to_live", "rec_from", "rec_of",
                                       "overwrite", "rec_title", "rec_text", "cancel", "switch"})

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


class StreamCheck(unittest.TestCase):
    """Проверка потоков: не открывшиеся убираются, канал без живых скрывается, без сети ничего не меняется."""

    def setUp(self):
        from slimhub.tv.playback import Playback
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        i18n.set_language("ru")
        cat = mock.Mock()
        cat.channels.return_value = cat.cached.return_value = channels()
        cat.available.return_value = {"ru"}
        self.lib = service.Library(store.Store(Path(tmp.name) / "tv.json"), cat)
        self.lib.scan = lambda: None
        self.pb = Playback(self.lib, FakePlayer(), lambda *a: None)

    def run_check(self, dead=(), online=True):
        res = check.run(self.lib, self.lib.check_path, probe=lambda url, ref, ua: url.rsplit("/", 1)[1] not in dead,
                        online=lambda: online)
        self.lib.reload_check()
        return res

    def cards(self):
        return {c["id"]: c for c in self.lib.channels("ru")}

    def test_dead_stream_is_removed_and_channel_without_streams_hidden_until_it_returns(self):
        res = self.run_check(dead=("1.m3u8", "ntv.m3u8"))
        self.assertEqual((res["removed"], res["hidden"], res["error"]), (2, 1, ""))
        self.assertEqual(len(self.lib.get("ru", "Russia1.ru")["streams"]), 1)
        self.assertTrue(self.cards()["NTV.ru"]["hidden"])
        self.assertFalse(self.cards()["Russia1.ru"].get("hidden"))
        res = self.run_check()
        self.assertEqual((res["removed"], res["returned"]), (0, 1))
        self.assertFalse(self.cards()["NTV.ru"].get("hidden"))

    def test_without_network_the_previous_result_stays(self):
        self.run_check(dead=("ntv.m3u8",))
        res = self.run_check(dead=("1.m3u8", "2.m3u8", "24.m3u8"), online=False)
        self.assertEqual(res["error"], "net")
        self.assertEqual(res["dead"], ["http://a.example/ntv.m3u8"])

    def test_next_channel_skips_hidden(self):
        self.run_check(dead=("ntv.m3u8",))
        self.pb.start("ru", "Russia1.ru", ids=None, ask=False)
        seen = set()
        for _ in range(4):
            self.pb.step(1)
            seen.add(self.pb.cid)
        self.assertNotIn("NTV.ru", seen)

    def test_schedule(self):
        def at(*a):
            return dt.datetime(2026, 12, *a)
        done = at(30, 4, 1).timestamp()             # среда
        self.assertFalse(check.due("day", done, at(30, 23, 0)))
        self.assertTrue(check.due("day", done, at(31, 4, 0)))
        self.assertFalse(check.due("6h", done, at(30, 9, 59)))
        self.assertTrue(check.due("6h", done, at(30, 10, 0)))
        # пропущенный срок не догоняется: раскатка или перезагрузка днём проверку не запускают
        for every in ("6h", "day", "week"):
            self.assertFalse(check.due(every, 0, at(31, 15, 0)))
        self.assertFalse(check.due("week", done, at(31, 12, 0)))
        self.assertTrue(check.due("week", done, dt.datetime(2027, 1, 4, 4, 0)))

    def test_schedule_before_backup(self):
        cfg = {"dests": [{"freq": {"settings": "daily"}}], "schedule": dict(check.core.DEFAULT_SCHEDULE)}
        slot = check.planning.next_slot(cfg, dt.datetime(2026, 12, 30, 12, 0))
        now = dt.datetime.fromtimestamp
        done = slot - 86400 - 7000                  # перед прошлой копией проверили
        self.assertFalse(check.due("backup", done, now(slot - 7300), cfg))
        self.assertTrue(check.due("backup", done, now(slot - 7100), cfg))
        self.assertFalse(check.due("backup", slot - 7000, now(slot - 600), cfg))

    def test_probe_follows_playlist_to_a_segment(self):
        pages = {"http://s.example/m.m3u8": b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nv/i.m3u8\n",
                 "http://s.example/v/i.m3u8": b"#EXTM3U\n#EXTINF:6,\na.ts\n", "http://s.example/v/a.ts": b"G" * 188,
                 "http://s.example/page": b"<!DOCTYPE html><html></html>"}

        def get(url, headers, limit):
            return url, pages[url][:limit]

        with mock.patch.object(check, "_get", get):
            self.assertTrue(check.probe("http://s.example/m.m3u8"))
            self.assertFalse(check.probe("http://s.example/page"))
            del pages["http://s.example/v/a.ts"]
            self.assertFalse(check.probe("http://s.example/m.m3u8"))


class Screen(unittest.TestCase):
    def test_every_text_is_translated(self):
        web = ROOT / "slimhub/tv/web"
        js = (web / "i18n.js").read_text(encoding="utf-8")
        app = (web / "app.js").read_text(encoding="utf-8")
        used = set(re.findall(r"\bT\('([^']*[а-яё…][^']*|1–9[^']*)'", app, re.I)) | set(re.findall(r"\bkey\([^()]*?, '([^']+)'\)", app))
        used |= set(re.findall(r"\bdfail\('([^']+)'", app))
        for line in app.splitlines():           # T(условие ? 'один' : 'другой') и dfail(… ? '…' : '…')
            if "T(" in line or "dfail(" in line:
                for one, two in re.findall(r"\? '([^']*[а-яё][^']*)' : '([^']*[а-яё][^']*)'", line, re.I):
                    used |= {one, two}
        en, de = js[js.index("en: {"):js.index("de: {")], js[js.index("de: {"):js.index("function T(")]
        for text in sorted(used):
            for block in (en, de):
                self.assertIn(f"'{text}':", block, text)


class CheckSettingsCommand(unittest.TestCase):
    def test_check_set(self):
        """Выключатель и период «Проверки потоков» (команда страницы check_set)."""
        try:
            from slimhub.tv.app import TvApp
        except (ImportError, ValueError) as e:
            self.skipTest(f"нет GTK/WebKit: {e}")
        with tempfile.TemporaryDirectory() as d:
            st = store.Store(Path(d) / "tv.json")
            app = mock.Mock()
            app.lib.store = st
            TvApp.cmd_check_set(app, {"auto": False})
            self.assertEqual(st.data["check"], {"auto": False, "every": "day"})
            TvApp.cmd_check_set(app, {"every": "week"})
            self.assertEqual(st.data["check"], {"auto": True, "every": "week"})
            TvApp.cmd_check_set(app, {"every": "чушь"})
            self.assertEqual(st.data["check"]["every"], "week")


if __name__ == "__main__":
    unittest.main()
