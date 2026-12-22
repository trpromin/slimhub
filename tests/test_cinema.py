"""Тесты «Фильмотеки»: клиент Jellyfin, вход Quick Connect, медиатеки, плеер mpv с отчётами.
Против поддельного сервера (fake_jellyfin.py) в режимах Jellyfin 12 и 10.8.
Запуск: python3 -m unittest discover -s tests"""
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_jellyfin as fake  # noqa: E402
from slimhub.cinema import jellyfin as jf  # noqa: E402
from slimhub.cinema import player as pl  # noqa: E402
from slimhub.cinema import service  # noqa: E402


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Base(unittest.TestCase):
    legacy = False

    def setUp(self):
        self.state = fake.State(legacy=self.legacy)
        self.srv, self.url = fake.serve(self.state)
        self.tmp = tempfile.TemporaryDirectory()
        service.QC_POLL = 0.05
        self.lib = service.Library(Path(self.tmp.name) / "cinema.json", "0.1.0")
        self.events = []
        self.lib.on_event = lambda k, d: self.events.append((k, d))

    def tearDown(self):
        self.lib.cancel_login()
        self.srv.shutdown()
        self.tmp.cleanup()

    def login(self):
        res = self.lib.cmd_qcStart({"server": self.url})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["code"], "123456")
        self.state.approve()
        self.assertTrue(wait_for(lambda: any(k == "qc" for k, _ in self.events)))
        return res


class ClientTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(jf.normalize_server("192.168.1.5:8096/"), "http://192.168.1.5:8096")
        self.assertEqual(jf.normalize_server(" https://jf.lan "), "https://jf.lan")
        with self.assertRaises(jf.JellyfinError):
            jf.normalize_server("ftp://x")

    def test_auth_header_only(self):
        c = jf.Client("http://x", "dev1", token="abc")
        h = c.auth_header()
        self.assertTrue(h.startswith("MediaBrowser "))
        self.assertIn('Token="abc"', h)
        self.assertIn('DeviceId="dev1"', h)
        self.assertNotIn("api_key", c.url("/Items", {"a": 1}))

    def test_summary(self):
        s = jf.item_summary(fake.MOVIES[0])
        self.assertEqual(s["progress"], 42)
        self.assertEqual(s["minutes"], 114)
        self.assertEqual(s["badge"], "4K")
        self.assertEqual(s["people"][0]["name"], "Анна Левкова")
        self.assertTrue(s["poster"].startswith("/Items/m1/Images/Primary"))
        played = jf.item_summary(fake.MOVIES[2])
        self.assertTrue(played["played"])
        self.assertEqual(played["progress"], 0)

    def test_media_info(self):
        d = jf.item_detail(fake.detail(fake.MOVIES[0]))
        self.assertEqual(d["media"]["video"], "2160p · HEVC · HDR10")
        self.assertIn("RUS 5.1", d["media"]["audio"])
        self.assertEqual(d["media"]["container"], "MKV")

    def test_track_ids(self):
        streams = fake.detail(fake.MOVIES[0])["MediaSources"][0]["MediaStreams"]
        aids, sids = pl.track_ids(streams)
        self.assertEqual(aids, {1: 1, 2: 2})
        self.assertEqual(sids, {3: 1})      # внешние субтитры добавляются отдельно


class LoginTest(Base):
    def test_discover(self):
        self.lib.account["server"] = self.url
        res = self.lib.cmd_discover({})
        self.assertEqual(res["servers"][0]["url"], self.url)
        self.assertEqual(res["servers"][0]["name"], "Домашний")

    def test_quick_connect(self):
        self.login()
        kind, data = next((k, d) for k, d in self.events if k == "qc")
        self.assertEqual(data["state"], "ok")
        self.assertEqual(data["userName"], "Тимур")
        saved = service.Library(self.lib.path, "0.1.0")
        self.assertTrue(saved.account_public()["loggedIn"])
        self.assertEqual(self.lib.path.stat().st_mode & 0o777, 0o600)

    def test_qc_disabled(self):
        self.state.qc_enabled = False
        res = self.lib.cmd_qcStart({"server": self.url})
        self.assertEqual(res["code"], "qc_disabled")

    def test_logout_and_expired(self):
        self.login()
        self.lib.cmd_logout({})
        self.assertFalse(self.lib.account_public()["loggedIn"])
        self.assertRaises(jf.JellyfinError, self.lib.cmd_views, {})

    def test_bad_token(self):
        self.login()
        self.lib.client.token = "wrong"
        with self.assertRaises(jf.JellyfinError) as cm:
            self.lib.cmd_views({})
        self.assertEqual(cm.exception.code, "auth")


class LibraryTest(Base):
    def test_views_and_items(self):
        self.login()
        views = self.lib.cmd_views({})["views"]
        self.assertEqual([v["kind"] for v in views], ["movies", "tvshows", "boxsets"])   # музыка не показывается
        movies = self.lib.cmd_items({"kind": "movies", "parent": "v-movies"})["items"]
        self.assertEqual(len(movies), 3)
        series = self.lib.cmd_items({"kind": "tvshows", "parent": "v-tv"})["items"]
        self.assertEqual(series[0]["type"], "Series")
        boxes = self.lib.cmd_items({"kind": "boxsets", "parent": "v-box"})["items"]
        inside = self.lib.cmd_items({"kind": "collection", "parent": boxes[0]["id"]})["items"]
        self.assertEqual(len(inside), 2)

    def test_pulse_detects_library_changes(self):
        self.login()
        a = self.lib.cmd_pulse({})
        self.assertTrue(a["ok"])
        self.assertEqual(sorted(a["fp"]), ["v-box", "v-movies", "v-tv"])     # музыка не проверяется
        self.assertEqual(a["fp"], self.lib.cmd_pulse({})["fp"])              # без изменений отпечатки те же
        fake.MOVIES.append(dict(fake.MOVIES[-1], Id="m-new", Name="Новинка"))
        try:
            b = self.lib.cmd_pulse({})["fp"]
        finally:
            fake.MOVIES.pop()
        self.assertNotEqual(a["fp"]["v-movies"], b["v-movies"])
        self.assertEqual(a["fp"]["v-tv"], b["v-tv"])
        self.assertEqual(a["fp"]["v-box"], b["v-box"])

    def test_series(self):
        self.login()
        res = self.lib.cmd_seasons({"seriesId": "s1"})
        self.assertEqual(len(res["seasons"]), 2)
        self.assertEqual(res["nextUp"]["id"], "e12")
        eps = self.lib.cmd_episodes({"seriesId": "s1", "seasonId": "se2"})["episodes"]
        self.assertEqual([e["episode"] for e in eps], [1, 2, 3])
        self.assertEqual(eps[0]["season"], 2)

    def test_next_episode(self):
        self.login()
        nxt = lambda i: self.lib.cmd_nextEpisode({"id": i, "seriesId": "s1"})["item"]
        self.assertEqual(nxt("e11")["id"], "e12")
        self.assertEqual(nxt("e13")["id"], "e21")       # конец сезона — первая серия следующего
        self.assertIsNone(nxt("e23"))
        self.assertFalse(self.lib.cmd_nextEpisode({"id": "e11"})["ok"])
        missing = dict(fake.EPISODES[0], Id="gone", LocationType="Virtual")     # серии нет на диске
        fake.EPISODES.insert(1, missing)
        try:
            self.assertEqual(nxt("e11")["id"], "e12")
        finally:
            fake.EPISODES.remove(missing)

    def test_detail_and_play_item(self):
        self.login()
        d = self.lib.cmd_detail({"id": "m1"})["item"]
        self.assertEqual(d["media"]["container"], "MKV")
        it = self.lib.play_item("m1", False)
        self.assertEqual(it["startTicks"], 48 * 60 * fake.T)
        self.assertEqual(it["meta"], "2023 · Драма, Триллер · 16+")
        self.assertEqual(self.lib.play_item("m1", True)["startTicks"], 0)
        ep = self.lib.play_item("e21", False)
        self.assertTrue(ep["meta"].startswith("S2 E1 · Тихая гавань"))


class LegacyTest(LibraryTest):
    """Jellyfin 10.8: старые пути /Users/{id}/… и GET /QuickConnect/Initiate."""
    legacy = True


@unittest.skipUnless(shutil.which("mpv") and shutil.which("ffmpeg"), "нужны mpv и ffmpeg")
class PlayerTest(Base):
    def setUp(self):
        super().setUp()
        self.video = str(Path(self.tmp.name) / "v.mkv")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=10",
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "3", "-c:v", "libx264", "-preset",
                        "ultrafast", "-c:a", "aac", self.video], check=True)
        self.state.video = self.video
        pl.PROGRESS_EVERY = 0.5

    def test_play_reports(self):
        self.login()
        ended = []
        player = pl.Player(lambda k, d: ended.append(d))
        orig = pl.build_argv
        pl.build_argv = lambda *a, **k: orig(*a, **k) + ["--vo=null", "--ao=null", "--fs=no"]
        try:
            item = self.lib.play_item("m2", True)
            res = player.play(self.lib.client, item, item.pop("startTicks"), self.lib.track_prefs())
            self.assertTrue(res["ok"], res)
            self.assertTrue(wait_for(lambda: ended, 30), "mpv не завершился")
        finally:
            pl.build_argv = orig
        self.assertTrue(ended[0]["ended"], ended)
        kinds = [k for k, _ in self.state.reports]
        self.assertEqual(kinds[0], "start")
        self.assertEqual(kinds[-1], "stopped")
        self.assertEqual(self.state.reports[0][1]["PlayMethod"], "DirectPlay")
        self.assertEqual(self.state.reports[-1][1]["PlaySessionId"], "ps1")
        self.assertGreater(self.state.reports[-1][1]["PositionTicks"], 2 * fake.T)
        # поток запрошен с токеном в заголовке Authorization, а не в адресе
        self.assertTrue(self.state.stream_auth and 'Token="tok-123"' in self.state.stream_auth[0])
        self.assertFalse(any("api_key" in r for r in self.state.requests))
        # внешние субтитры загружены
        self.assertTrue(any("/Subtitles/4/" in r for r in self.state.requests))


if __name__ == "__main__":
    unittest.main()
