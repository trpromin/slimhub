"""Тесты источников «Фильмотеки»: cinema.json и перенос прежнего формата, добавление, переключение,
проверка подключения, модули источников (пример docs/examples/providers/folder.py), Jellyfin через список.
Запуск: python3 -m unittest tests.test_cinema_sources -v"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_jellyfin as fake  # noqa: E402
from slimhub.cinema import service  # noqa: E402
from slimhub.cinema.providers import Provider, ProviderError, Registry  # noqa: E402
from slimhub.cinema.sources import Sources, migrate  # noqa: E402

EXAMPLES = ROOT / "docs" / "examples" / "providers"


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class FakePlayer:
    def __init__(self):
        self.calls = []

    def play_url(self, item, url, start_sec=0, headers=None, report=None, duration=None, subs=None):
        self.calls.append({"item": item, "url": url, "start": start_sec, "report": report})
        return {"ok": True}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "cinema.json"
        self.mods = self.dir / "providers"
        self.mods.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, registry=None):
        s = Sources(self.path, "0.1.0", registry=registry or Registry(dirs=[self.mods]))
        self.addCleanup(s.close)
        return s


class FormatTest(Tmp):
    def test_fresh_has_one_jellyfin(self):
        s = self.make()
        sm = s.summary()
        self.assertEqual(len(sm["sources"]), 1)
        self.assertEqual(sm["sources"][0]["type"], "jellyfin")
        self.assertEqual(sm["active"], sm["sources"][0]["id"])
        self.assertFalse(sm["sources"][0]["account"]["loggedIn"])
        self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), "0o600")

    def test_migrate_old_account(self):
        old = {"server": "http://jf.lan:8096", "token": "tok", "userId": "u1", "userName": "Аня",
               "serverName": "Домашний", "deviceId": "slimhub-abc"}
        self.path.write_text(json.dumps(old))
        s = self.make()
        data = json.loads(self.path.read_text())
        self.assertEqual(data["version"], 2)
        src = data["sources"][0]
        self.assertEqual((src["type"], src["name"], src["token"], src["deviceId"]),
                         ("jellyfin", "Домашний", "tok", "slimhub-abc"))
        self.assertTrue(s.active().account_public()["loggedIn"])     # входить заново не нужно

    def test_migrate_keeps_new_format(self):
        d = {"version": 2, "active": "a", "startup": "last", "sources": [{"id": "a", "type": "jellyfin", "name": "X"}, {"bad": 1}]}
        m = migrate(json.loads(json.dumps(d)))
        self.assertEqual([x["id"] for x in m["sources"]], ["a"])

    def test_unknown_type_is_kept(self):
        d = {"version": 2, "active": "a", "sources": [{"id": "a", "type": "jellyfin", "name": "J"},
                                                     {"id": "b", "type": "nope", "name": "Модуль удалён"}]}
        self.path.write_text(json.dumps(d))
        s = self.make()
        pub = {x["id"]: x for x in s.summary()["sources"]}
        self.assertTrue(pub["b"]["missing"])
        with self.assertRaises(ProviderError) as e:
            s.get("b")
        self.assertEqual(e.exception.code, "missing_module")
        self.assertIn("b", [x["id"] for x in json.loads(self.path.read_text())["sources"]])  # запись не теряется


class CommandsTest(Tmp):
    def test_favorites(self):
        s = self.make()
        home = s.active_id
        item = {"id": "m1", "type": "Movie", "name": "Маяк", "played": True}
        r = s.cmd_favorite({"item": item, "on": True})
        self.assertEqual([(x["id"], x["source"]) for x in r["items"]], [("m1", home)])
        self.assertNotIn("played", r["items"][0])                 # просмотр не замораживается в списке
        s.cmd_favorite({"item": dict(item, id="m2"), "on": True, "source": home})
        self.assertEqual([x["id"] for x in self.make().cmd_favorites({})["items"]], ["m2", "m1"])
        self.assertEqual([x["id"] for x in s.cmd_favorite({"item": item, "on": False})["items"]], ["m2"])
        self.assertFalse(s.cmd_favorite({"item": item, "on": True, "source": "nope"})["ok"])

    def test_add_switch_update_remove(self):
        s = self.make()
        first = s.active_id
        r = s.cmd_sourceAdd({"type": "jellyfin", "name": "Офисный сервер", "fields": {"server": "office.local:8096/"}})
        self.assertTrue(r["ok"], r)
        sid = r["source"]["id"]
        self.assertEqual(r["source"]["address"], "http://office.local:8096")
        self.assertEqual(s.active_id, first)                       # без activate текущий не меняется
        self.assertEqual(s.cmd_sourceSwitch({"id": sid})["active"], sid)
        # вход «как будто выполнен», затем смена адреса — токен забывается
        conf = s.conf(sid)
        conf.update(token="t", userId="u")
        r = s.cmd_sourceUpdate({"id": sid, "name": "Офис", "fields": {"server": "http://other:8096"}})
        self.assertEqual(r["source"]["name"], "Офис")
        self.assertNotIn("token", s.conf(sid))
        self.assertTrue(s.cmd_sourceStartup({"value": sid})["ok"])
        r = s.cmd_sourceRemove({"id": sid})
        self.assertEqual(r["active"], first)
        self.assertEqual(r["startup"], "last")
        self.assertEqual(s.cmd_sourceRemove({"id": first})["code"], "last_source")

    def test_bad_values(self):
        s = self.make()
        with self.assertRaises(ProviderError) as e:
            s.cmd_sourceAdd({"type": "jellyfin", "fields": {"server": "ftp://x"}})
        self.assertEqual(e.exception.code, "bad_url")
        self.assertEqual(s.cmd_sourceAdd({"type": "nope"})["code"], "missing_module")
        self.assertEqual(s.cmd_sourceSwitch({"id": "zzz"})["code"], "no_source")
        self.assertEqual(s.cmd_sourceStartup({"value": "zzz"})["code"], "bad_args")

    def test_startup_source(self):
        s = self.make()
        sid = s.cmd_sourceAdd({"type": "jellyfin", "name": "B", "fields": {}})["source"]["id"]
        s.cmd_sourceStartup({"value": sid})
        s.close()
        self.assertEqual(self.make().active_id, sid)

    def test_types(self):
        r = self.make().cmd_sourceTypes({})
        jf = next(t for t in r["types"] if t["type"] == "jellyfin")
        self.assertTrue(jf["builtin"])
        self.assertEqual(jf["login"], "quick_connect")
        self.assertTrue(jf["caps"]["collections"])
        self.assertEqual(jf["fields"][0]["key"], "server")


class JellyfinThroughSources(Tmp):
    def setUp(self):
        super().setUp()
        self.state = fake.State()
        self.srv, self.url = fake.serve(self.state)
        service.QC_POLL = 0.05

    def tearDown(self):
        self.srv.shutdown()
        super().tearDown()

    def test_test_and_login(self):
        s = self.make()
        events = []
        s.on_event = lambda k, d: events.append((k, d))
        r = s.cmd_sourceTest({"type": "jellyfin", "fields": {"server": self.url}})
        self.assertEqual((r["ok"], r["state"]), (True, "login"), r)
        self.assertIn("Jellyfin", r["detail"])
        dead = s.cmd_sourceTest({"type": "jellyfin", "fields": {"server": "http://127.0.0.1:9"}})
        self.assertEqual((dead["ok"], dead["code"]), (False, "network"))

        sid = s.cmd_sourceAdd({"type": "jellyfin", "fields": {"server": self.url}, "activate": True})["source"]["id"]
        p = s.get()
        self.assertTrue(p.cmd_qcStart({"server": self.url})["ok"])
        self.state.approve()
        self.assertTrue(wait_for(lambda: any(k == "qc" for k, _ in events)))
        kind, data = events[-1]
        self.assertEqual((data["state"], data["source"]), ("ok", sid))
        self.assertEqual(s.conf(sid)["name"], "Домашний")       # имя по умолчанию — имя сервера
        self.assertEqual(s.cmd_sourceTest({"id": sid})["state"], "online")
        saved = json.loads(self.path.read_text())
        self.assertEqual(next(x for x in saved["sources"] if x["id"] == sid)["token"], fake.TOKEN)
        views = p.cmd_views({})["views"]
        self.assertEqual([v["kind"] for v in views], ["movies", "tvshows", "boxsets"])


class ModulesTest(Tmp):
    def test_example_module(self):
        reg = Registry(dirs=[EXAMPLES])
        self.assertEqual(reg.errors, [])
        self.assertIn("folder", reg.types)
        man = next(m for m in reg.manifests("en") if m["type"] == "folder")
        self.assertEqual(man["title"], "Video folder")
        self.assertFalse(man["builtin"])
        self.assertEqual(man["fields"][0]["kind"], "path")

    def test_bad_modules(self):
        (self.mods / "broken.py").write_text("raise RuntimeError('нет')\n")
        (self.mods / "noprov.py").write_text("X = 1\n")
        (self.mods / "dup.py").write_text("from slimhub.cinema.providers import Provider\n"
                                         "class P(Provider):\n    TYPE = 'jellyfin'\nPROVIDER = P\n")
        (self.mods / "badtype.py").write_text("from slimhub.cinema.providers import Provider\n"
                                             "class P(Provider):\n    TYPE = 'a b'\nPROVIDER = P\n")
        (self.mods / "_hidden.py").write_text("raise SystemExit\n")
        reg = Registry(dirs=[self.mods])
        self.assertEqual(sorted(Path(e["file"]).name for e in reg.errors), ["badtype.py", "broken.py", "dup.py", "noprov.py"])
        self.assertEqual(list(reg.types), ["jellyfin", "youtube"])

    def test_folder_source(self):
        media = self.dir / "media"
        (media / "Сериалы").mkdir(parents=True)
        (media / "Маяк (2023).mkv").write_bytes(b"x" * 10)
        (media / "Orbita.2025.1080p.mp4").write_bytes(b"x")
        (media / "Сериалы" / "notes.txt").write_text("-")
        (media / ".hidden.mkv").write_bytes(b"x")
        s = self.make(Registry(dirs=[EXAMPLES]))
        r = s.cmd_sourceAdd({"type": "folder", "name": "Фильмы на диске", "fields": {"path": str(media)}, "activate": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual(s.cmd_sourceTest({"id": r["source"]["id"]})["detail"], "2 файлов")
        p = s.get()
        items = p.cmd_items({"kind": "movies", "parent": "all"})["items"]
        self.assertEqual([(x["name"], x["year"]) for x in items], [("Orbita", 2025), ("Маяк", 2023)])
        det = p.cmd_detail({"id": items[1]["id"]})["item"]
        self.assertEqual((det["media"]["container"], det["media"]["size"]), ("MKV", 10))
        player = FakePlayer()
        self.assertTrue(p.play(player, items[1]["id"], False)["ok"])
        call = player.calls[0]
        self.assertTrue(call["url"].endswith("Маяк (2023).mkv"))
        call["report"]("stopped", 600.0, False, {"ended": False, "duration": 6000.0})
        again = p.cmd_items({})["items"][1]
        self.assertEqual((again["progress"], again["positionTicks"]), (10, 600 * 10_000_000))
        p.play(player, items[1]["id"], False)
        self.assertEqual(player.calls[1]["start"], 600.0)
        player.calls[1]["report"]("stopped", 6000.0, False, {"ended": True, "duration": 6000.0})
        self.assertTrue(p.cmd_items({})["items"][1]["played"])
        saved = json.loads(self.path.read_text())
        self.assertIn("played", next(x for x in saved["sources"] if x["type"] == "folder"))
        with self.assertRaises(ProviderError):
            s.cmd_sourceAdd({"type": "folder", "fields": {}})          # путь обязателен
        bad = s.cmd_sourceTest({"type": "folder", "fields": {"path": str(self.dir / "нет")}})
        self.assertEqual(bad["code"], "not_found")

    def test_base_provider_defaults(self):
        class P(Provider):
            TYPE = "x"
        p = P({"id": "1"})
        self.assertEqual(p.caps()["seasons"], False)
        self.assertEqual((p.caps()["search"], p.caps()["streamOptions"]), (False, False))
        for cmd in (p.cmd_search, p.cmd_streamOptions):
            with self.assertRaises(ProviderError):
                cmd({})
        with self.assertRaises(ProviderError) as e:
            p.cmd_seasons({})
        self.assertEqual(e.exception.code, "not_supported")


STREAMY = """
from slimhub.cinema.providers import Provider, ProviderError

FILMS = [{"id": "f%d" % i, "type": "Movie", "name": "Film %d" % i} for i in range(300)]


class Streamy(Provider):
    TYPE = "streamy"
    TITLE = "Streamy"
    CAPS = {"search": True, "streamOptions": True}

    def cmd_search(self, a):
        self.conf["lastSearch"] = dict(a)
        if a["query"] == "auth":
            raise ProviderError("auth")
        return {"items": FILMS + [{"name": "без id"}, "мусор"]}

    def cmd_streamOptions(self, a):
        if a["id"] == "empty":
            return {"groups": [], "message": {"ru": "Нет вариантов", "en": "No variants"}}
        voice = a["choice"].get("voice") or "dub"
        quality = {"dub": ["1080", "720"], "orig": ["480"]}[voice]
        return {"groups": [
            {"id": "voice", "label": {"ru": "Озвучка", "en": "Audio"}, "value": voice,
             "options": [{"id": "dub", "label": "Дубляж", "sub": "студия"}, {"id": "orig", "label": "Оригинал"}]},
            {"id": "quality", "label": "Качество", "value": a["choice"].get("quality"),
             "options": [{"id": q, "label": q + "p"} for q in quality] + [{"label": "без id"}]},
            {"id": "empty", "label": "Пусто", "options": []}]}

    def play(self, player, item_id, from_start, option=None):
        self.conf["played"] = {"id": item_id, "option": option}
        return {"ok": True}


PROVIDER = Streamy
"""


class SearchStreamsTest(Tmp):
    """CAPS search и streamOptions: ответы модуля приводятся к виду интерфейса, выбор доходит до play."""

    def setUp(self):
        super().setUp()
        (self.mods / "streamy.py").write_text(STREAMY, encoding="utf-8")
        self.s = self.make()
        r = self.s.cmd_sourceAdd({"type": "streamy", "name": "S", "activate": True})
        self.assertTrue(r["ok"], r)
        self.p = self.s.get()

    def test_caps_in_manifest(self):
        man = next(m for m in self.s.cmd_sourceTypes({})["types"] if m["type"] == "streamy")
        self.assertTrue(man["caps"]["search"])
        self.assertTrue(man["caps"]["streamOptions"])
        jf = next(m for m in self.s.cmd_sourceTypes({})["types"] if m["type"] == "jellyfin")
        self.assertFalse(jf["caps"]["search"])
        self.assertFalse(jf["caps"]["streamOptions"])

    def test_search(self):
        r = self.s.cmd_search({"query": "  маяк   2023 ", "kind": "movies", "parent": "v1", "junk": 1})
        self.assertEqual(r["query"], "маяк 2023")
        self.assertEqual(len(r["items"]), 200)                        # SEARCH_MAX, элементы без id отброшены
        self.assertEqual(self.p.conf["lastSearch"], {"query": "маяк 2023", "kind": "movies", "parent": "v1"})
        self.assertEqual(self.s.cmd_search({"query": "   "})["items"], [])
        with self.assertRaises(ProviderError) as e:
            self.s.cmd_search({"query": "auth"})
        self.assertEqual(e.exception.code, "auth")

    def test_stream_options(self):
        r = self.s.cmd_streamOptions({"id": "f1"})
        self.assertEqual([g["id"] for g in r["groups"]], ["voice", "quality"])   # группа без вариантов скрыта
        voice, quality = r["groups"]
        self.assertEqual((voice["label"], voice["value"]), ("Озвучка", "dub"))
        self.assertEqual(voice["options"][0], {"id": "dub", "label": "Дубляж", "sub": "студия"})
        self.assertEqual(voice["options"][1]["sub"], "")
        self.assertEqual(quality["value"], "1080")                    # нет value — первый вариант
        self.assertEqual([o["id"] for o in quality["options"]], ["1080", "720"])
        r = self.s.cmd_streamOptions({"id": "f1", "choice": {"voice": "orig", "quality": "1080", "bad": 5}})
        self.assertEqual(r["groups"][1]["value"], "480")              # качество зависит от озвучки
        empty = self.s.cmd_streamOptions({"id": "empty"})
        self.assertEqual((empty["groups"], empty["message"]), ([], "Нет вариантов"))
        self.assertEqual(self.s.cmd_streamOptions({})["code"], "bad_args")

    def test_play_with_option(self):
        self.assertTrue(self.s.play(FakePlayer(), {"id": "f1", "option": {"voice": "orig", "x": 1}})["ok"])
        self.assertEqual(self.p.conf["played"], {"id": "f1", "option": {"voice": "orig"}})
        self.s.play(FakePlayer(), {"id": "f2"})
        self.assertEqual(self.p.conf["played"], {"id": "f2", "option": None})
        self.assertEqual(self.s.play(FakePlayer(), {"id": 5})["code"], "bad_args")

    def test_search_all(self):
        """Поиск во всех источниках, кроме текущего: с поиском — у источника, без — по списку (названия)."""
        media = self.dir / "m2"
        media.mkdir()
        (media / "Маяк (2023).mkv").write_bytes(b"x")
        (media / "Орбита (2025).mkv").write_bytes(b"x")
        s = self.make(Registry(dirs=[self.mods, EXAMPLES]))
        first = s.cmd_sourceAdd({"type": "streamy", "name": "S1", "activate": True})["source"]["id"]
        s.cmd_sourceAdd({"type": "streamy", "name": "S2"})
        s.cmd_sourceAdd({"type": "folder", "name": "Диск", "fields": {"path": str(media)}})
        r = s.cmd_searchAll({"query": "маяк", "except": first})
        names = {g["name"]: g for g in r["groups"]}
        self.assertEqual(set(names), {"S", "S2", "Диск"})            # текущий S1 пропущен, Jellyfin без входа — тоже
        self.assertEqual(len(names["S2"]["items"]), 200)
        self.assertEqual([x["name"] for x in names["Диск"]["items"]][:1], ["Маяк"])
        self.assertEqual(s.cmd_searchAll({"query": "  "})["groups"], [])

    def test_without_caps(self):
        """Источник без возможностей: поиск и варианты — not_supported, option в play не передаётся."""
        media = self.dir / "media"
        media.mkdir()
        (media / "Маяк (2023).mkv").write_bytes(b"x")
        s = self.make(Registry(dirs=[EXAMPLES]))
        sid = s.cmd_sourceAdd({"type": "folder", "fields": {"path": str(media)}, "activate": True})["source"]["id"]
        for cmd in (s.cmd_search, s.cmd_streamOptions):
            with self.assertRaises(ProviderError) as e:
                cmd({"query": "x", "id": "x", "source": sid})
            self.assertEqual(e.exception.code, "not_supported")
        iid = s.get().cmd_items({})["items"][0]["id"]
        player = FakePlayer()
        self.assertTrue(s.play(player, {"id": iid, "option": {"voice": "dub"}})["ok"])   # play(player, id, fs) без option
        self.assertEqual(len(player.calls), 1)


class PlayerStructureTest(unittest.TestCase):
    """Без mpv: запуск воспроизведения доходит до Session.start (PlayerTest в test_cinema.py без mpv пропускается)."""

    def test_session_has_mpv_methods(self):
        from slimhub.cinema import player as pl
        for name in ("start", "connect", "send", "on_loaded", "run"):
            self.assertTrue(callable(getattr(pl.Session, name, None)), name)

    def test_play_url_starts_session(self):
        from slimhub.cinema import player as pl
        started = []
        orig = pl.Session.start
        pl.Session.start = lambda self: started.append(self)
        try:
            p = pl.Player(lambda k, d: None, mpv="mpv")
            res = p.play_url({"id": "a", "name": "A"}, "http://x/v.mkv", 10, headers={"X-Token": "t"})
        finally:
            pl.Session.start = orig
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(started), 1)
        self.assertIn("--http-header-fields-append=X-Token: t", started[0].argv)


if __name__ == "__main__":
    unittest.main()
