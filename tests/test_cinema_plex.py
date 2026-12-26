"""Тесты модуля источника Plex (plugins/cinema/plex.py): вход по коду, выбор сервера, каталог, картинки,
воспроизведение и отчёты. Сеть не нужна — tests/fake_plex.py.
Запуск: python3 -m unittest tests.test_cinema_plex -v"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_plex as fake  # noqa: E402
from slimhub.cinema.providers import ProviderError, Registry  # noqa: E402
from slimhub.cinema.sources import Sources  # noqa: E402

PLUGINS = ROOT / "plugins" / "cinema"


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class FakePlayer:
    def __init__(self):
        self.calls = []

    def play_url(self, item, url, start_sec=0, headers=None, report=None, duration=None, subs=None):
        self.calls.append(dict(item=item, url=url, start=start_sec, headers=headers, report=report,
                               duration=duration, subs=subs))
        return {"ok": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = fake.start()
        self.st = self.srv.state
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cinema.json"
        registry = Registry(dirs=[PLUGINS])
        self.assertEqual(registry.errors, [])
        self.sources = Sources(self.path, "0.1.0", registry=registry)
        self.addCleanup(self.sources.close)
        self.mod = sys.modules["slimhub_provider_plex"]
        self.mod.PLEX_TV = self.mod.CLIENTS = self.srv.url
        self.mod.POLL = 0.02
        self.events = []
        self.sources.on_event = lambda kind, data: self.events.append((kind, data))
        r = self.sources.cmd_sourceAdd({"type": "plex", "fields": {}, "activate": True})
        self.sid = r["source"]["id"]
        self.p = self.sources.get()

    def login(self):
        self.st.claimed = True
        self.p.cmd_qcStart({})
        self.assertTrue(wait_for(lambda: self.events), "нет события qc")
        kind, data = self.events.pop()
        self.assertEqual((kind, data["state"]), ("qc", "ok"), data)

    def saved(self):
        return next(s for s in json.loads(self.path.read_text())["sources"] if s["id"] == self.sid)


class LoginTest(Base):
    def test_type(self):
        t = next(t for t in self.sources.cmd_sourceTypes({})["types"] if t["type"] == "plex")
        self.assertEqual((t["login"], t["builtin"], t["caps"]["search"]), ("link", False, True))
        self.assertFalse(self.p.account_public()["loggedIn"])

    def test_link_login(self):
        r = self.p.cmd_qcStart({})
        self.assertEqual((r["code"], r["phoneUrl"]), ("K7QD", "https://plex.tv/link/?pin=K7QD"))
        self.assertEqual(len(r["screen"]["steps"]), 3)
        time.sleep(0.1)
        self.assertEqual(self.events, [])                  # код ещё не подтверждён
        self.st.claimed = True
        self.assertTrue(wait_for(lambda: self.events))
        self.assertEqual(self.events[0][1]["state"], "ok")
        self.assertEqual(self.events[0][1]["source"], self.sid)
        c = self.saved()
        self.assertEqual((c["token"], c["accountToken"], c["base"], c["userName"], c["name"]),
                         (fake.SERVER_TOKEN, fake.ACCOUNT, self.srv.url, "Анна", "Дом"))
        for _, path, _, headers in self.st.log:            # токен — только заголовком и не до проверки сервера
            if path == "/identity":
                self.assertNotIn("X-Plex-Token", headers)
        self.assertNotIn(fake.SERVER_TOKEN, json.dumps(self.sources.summary()))

    def test_expired_and_cancel(self):
        self.st.expired = True
        self.p.cmd_qcStart({})
        self.assertTrue(wait_for(lambda: self.events))
        self.assertEqual(self.events.pop()[1]["state"], "expired")
        self.st.expired = False
        self.p.cmd_qcStart({})
        self.p.cmd_qcCancel({})
        self.st.claimed = True
        time.sleep(0.2)
        self.assertEqual(self.events, [])
        self.assertFalse(self.p.account_public()["loggedIn"])

    def test_manual_address_of_foreign_server(self):
        self.p.conf["url"] = self.srv.url
        real = self.p._probe
        self.p._probe = lambda url: "чужой"
        with self.assertRaises(ProviderError) as e:
            self.p.connect(fake.ACCOUNT)
        self.assertEqual(e.exception.code, "wrong_server")
        self.p._probe = real
        self.assertEqual(self.p.connect(fake.ACCOUNT)["base"], self.srv.url)

    def test_logout_and_revoked(self):
        self.login()
        self.st.revoked = True
        with self.assertRaises(ProviderError) as e:
            self.p.cmd_views({})
        self.assertEqual(e.exception.code, "auth")
        self.p.session_expired()
        self.assertEqual(self.events.pop()[0], "auth")
        self.assertNotIn("accountToken", self.saved())
        self.st.revoked = False
        self.login()
        self.assertFalse(self.p.cmd_logout({})["account"]["loggedIn"])
        self.assertNotIn("token", self.saved())

    def test_connection_check(self):
        self.assertEqual(self.sources.cmd_sourceTest({"id": self.sid})["state"], "login")
        self.login()
        self.assertEqual(self.sources.cmd_sourceTest({"id": self.sid})["state"], "online")
        self.st.revoked = True
        self.assertEqual(self.sources.cmd_sourceTest({"id": self.sid})["state"], "auth")

    def test_address_changed(self):
        self.login()
        self.p.conf["base"] = "http://127.0.0.1:1"         # сервер переехал
        self.assertTrue(self.p.cmd_views({})["views"])
        self.assertEqual(self.saved()["base"], self.srv.url)


class CatalogTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_views_items_detail(self):
        views = self.p.cmd_views({})["views"]
        self.assertEqual([(v["id"], v["kind"]) for v in views],
                         [("1", "movies"), ("2", "tvshows"), ("collections", "boxsets")])
        items = self.p.cmd_items({"kind": "movies", "parent": "1"})["items"]
        self.assertEqual([x["name"] for x in items], ["Ёлка", "Маяк"])
        m = items[1]
        self.assertEqual((m["progress"], m["positionTicks"], m["minutes"], m["age"], m["rating"], m["badge"]),
                         (25, 15_000_000_000, 100, "16", 7.5, "4K HDR"))
        self.assertTrue(items[0]["played"])
        d = self.p.cmd_detail({"id": "11"})["item"]
        self.assertEqual(d["media"], {"video": "2160p · HEVC · HDR", "audio": "RUS 5.1", "subs": "ENG",
                                      "channels": "5.1", "container": "MKV", "size": 1000, "bitrate": 17_000_000,
                                      "file": "Маяк.mkv"})
        self.assertEqual(d["people"][0]["img"], "/person/abcdef0123456789.jpg")
        box = self.p.cmd_items({"kind": "boxsets", "parent": "collections"})["items"]
        self.assertEqual((box[0]["type"], box[0]["children"]), ("BoxSet", 2))
        self.assertEqual(len(self.p.cmd_items({"kind": "collection", "parent": "40"})["items"]), 2)

    def test_series(self):
        r = self.p.cmd_seasons({"seriesId": "20"})
        self.assertEqual([s["season"] for s in r["seasons"]], [1, 2, 0])
        self.assertEqual(r["nextUp"]["id"], "34")
        eps = self.p.cmd_episodes({"seriesId": "20"})["episodes"]
        self.assertEqual([e["id"] for e in eps], ["32", "33", "34", "35", "31"])
        self.assertEqual([e["id"] for e in self.p.cmd_episodes({"seriesId": "20", "seasonId": "22"})["episodes"]],
                         ["34", "35"])
        self.assertEqual(self.p.cmd_nextEpisode({"id": "33", "seriesId": "20"})["item"]["id"], "34")
        show = self.p.cmd_items({"kind": "tvshows", "parent": "2"})["items"][0]
        self.assertEqual((show["type"], show["unplayed"], show["played"]), ("Series", 2, False))

    def test_search_paging_pulse(self):
        r = self.sources.cmd_search({"query": "  маяк ", "kind": "movies", "parent": "1"})
        self.assertEqual([x["id"] for x in r["items"]], ["11"])
        self.st.page = 1
        self.assertEqual(len(self.p.cmd_items({"kind": "movies", "parent": "1"})["items"]), 2)
        before = self.p.cmd_pulse({})["fp"]
        self.assertEqual(before, self.p.cmd_pulse({})["fp"])
        self.st.movies[0]["updatedAt"] = 2
        after = self.p.cmd_pulse({})["fp"]
        self.assertNotEqual(before["1"], after["1"])
        self.assertEqual(before["2"], after["2"])

    def test_bad_ids(self):
        for call in (lambda: self.p.cmd_detail({"id": "1/../.."}), lambda: self.p.cmd_items({"kind": "movies"}),
                     lambda: self.p.cmd_seasons({"seriesId": "-1"})):
            with self.assertRaises(ProviderError) as e:
                call()
            self.assertEqual(e.exception.code, "bad_args")

    def test_images(self):
        data, ctype = self.p.image("/library/metadata/11/thumb/170", {"maxHeight": "600", "quality": "85"})
        self.assertEqual(ctype, "image/png")
        self.assertTrue(data.startswith(b"\x89PNG"))
        _, path, q, headers = self.st.log[-1]
        self.assertEqual((path, q["url"], q["height"]), ("/photo/:/transcode", "/library/metadata/11/thumb/170", "600"))
        self.assertNotIn("X-Plex-Token", q)
        for bad in ("/library/parts/11/1/file.mkv", "/library/metadata/11/thumb/../..", "http://evil/x",
                    "/person/../../x.jpg"):
            self.assertIsNone(self.p.image(bad, {}), bad)

    def test_play_and_reports(self):
        pl = FakePlayer()
        self.assertTrue(self.sources.play(pl, {"id": "11"})["ok"])
        c = pl.calls[0]
        self.assertEqual(c["url"], self.srv.url + "/library/parts/11/1/file.mkv")
        self.assertEqual((c["start"], c["duration"], c["headers"]), (1500, 6000, {"X-Plex-Token": fake.SERVER_TOKEN}))
        self.assertEqual(c["subs"][0]["url"], self.srv.url + "/library/streams/9")
        self.assertEqual(self.sources.play(pl, {"id": "11", "fromStart": True}) and pl.calls[1]["start"], 0)
        del self.st.log[:]
        c["report"]("start", 1500.0, False, {})
        c["report"]("progress", 1600.0, True, {})
        c["report"]("stopped", 6000.0, False, {"ended": True, "duration": 6000.0})
        sent = [(m, p, q.get("state"), q.get("time")) for m, p, q, _ in self.st.log]
        self.assertEqual(sent, [("GET", "/:/timeline", "playing", "1500000"),
                                ("GET", "/:/timeline", "paused", "1600000"),
                                ("GET", "/:/timeline", "stopped", "6000000"),
                                ("GET", "/:/scrobble", None, None)])

    def test_missing_file(self):
        self.st.movies[0]["Media"][0]["Part"][0]["exists"] = False
        with self.assertRaises(ProviderError) as e:
            self.p.play(FakePlayer(), "11", False)
        self.assertEqual(e.exception.code, "no_source")


if __name__ == "__main__":
    unittest.main()
