"""Тесты «Музыки»: сервисы и модули, профили и вход, очередь, поток, плеер mpv, провайдер Яндекс Музыки.
Яндекс проверяется настоящей библиотекой yandex-music против поддельного сервера внутри файла (нет библиотеки — пропуск).
Запуск: python3 -m unittest tests.test_music -v"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub.music import check, mediakeys, now, others, player, providers, remote, service  # noqa: E402
from slimhub.music.providers import Context, ProviderError, Registry, Stream  # noqa: E402

LINUX = sys.platform.startswith("linux")


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def track(i, **kw):
    return dict({"id": f"t{i}", "title": f"Песня {i}", "artist": "Группа", "album": "Альбом", "albumId": "a1", "dur": 100, "cover": ""}, **kw)


class Demo(providers.MusicProvider):
    """Сервис без сети: ведёт себя как настоящий, ошибки включаются полями класса."""
    TYPE = "demo"
    TITLE = "Demo"
    LOGIN = "device"
    CAPS = {"home": True, "library": True, "search": True, "like": True, "radio": True}
    fail: dict = {}
    log: list = []
    polls = 0
    user = ("Анна", 1)

    def logged_in(self):
        return bool(self.conf.get("token"))

    def login_start(self):
        return {"url": "https://example.org/device", "code": "ABC", "expires": 5, "interval": 0.01}

    def login_poll(self):
        type(self).polls += 1
        if self.polls < 3:
            return None
        self.conf.update(token="tok", uid=self.user[1])
        return self.user[0]

    def logout(self):
        self.conf.pop("token", None)

    def home(self):
        return [{"title": "", "items": [{"kind": "radio", "id": "wave", "title": "Волна", "sub": "", "cover": ""}]}]

    def open(self, kind, item_id):
        if item_id == "auth":
            raise ProviderError("auth")
        return {"title": item_id, "sub": "", "cover": "", "tracks": [track(1), track(2)]}

    def search(self, query):
        return {"sections": [], "tracks": [track(1)]}

    def liked(self):
        return {"t2"}

    def like(self, track_id, on):
        self.log.append(("like", track_id, on))

    def stream(self, track_id):
        self.log.append(("stream", track_id))
        if track_id in self.fail:
            raise ProviderError(self.fail[track_id])
        return Stream("http://x/" + track_id, {"X-Key": "1"})

    def radio(self, station, after=None):
        n = 1 if after is None else int(after[1:])
        return [track(i) for i in range(n, n + 3)]

    def report(self, what, t, seconds, station):
        self.log.append((what, t["id"], round(seconds), station))


class FakePlayer:
    def __init__(self):
        self.on_event = lambda k, d: None
        self.log, self.up = [], False

    def running(self):
        return self.up

    def load(self, url, headers=None, start=0):
        self.up = True
        self.log.append(("load", url, start))
        self.on_event("loaded", {})
        return True

    def pause(self, on):
        self.log.append(("pause", on))

    def stop(self):
        self.log.append(("stop",))

    def seek(self, sec):
        self.log.append(("seek", sec))

    def quit(self):
        self.up = False
        self.log.append(("quit",))

    def loads(self):
        return [x[1].rsplit("/", 1)[1] for x in self.log if x[0] == "load"]


def registry(*types):
    r = Registry(dirs=[], builtin=False)
    for t in types:
        r.types[t.TYPE] = t
    return r


class MusicCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        Demo.fail, Demo.log, Demo.polls, Demo.user = {}, [], 0, ("Анна", 1)
        p = mock.patch.object(service, "DEFAULT_TYPE", "demo")
        p.start()
        self.addCleanup(p.stop)
        self.events = []

    def make(self, profiles=True, player_=None):
        if profiles:
            (self.dir / "music.json").write_text(json.dumps({"active": "p1", "profiles": [
                {"id": "p1", "type": "demo", "name": "Анна", "token": "x", "uid": 1},
                {"id": "p2", "type": "demo", "name": "Саша", "token": "y", "uid": 2}]}))
        m = service.Music(self.dir / "music.json", self.dir / "queue.json", registry=registry(Demo), player=player_ or FakePlayer())
        m.on_event = lambda k, d: self.events.append((k, d))
        self.addCleanup(m.close)
        return m

    def play(self, m, n=3, **kw):
        self.assertTrue(m.cmd_play(dict({"tracks": [track(i) for i in range(1, n + 1)], "index": 0}, **kw))["ok"])
        self.settle(m)

    def settle(self, m):
        self.assertTrue(wait_for(lambda: not m.loading and not m.extending))

    def errors(self):
        return [d["code"] for k, d in self.events if k == "error"]


class CatalogCacheTest(MusicCase):
    def test_catalog_cache_shows_saved_first(self):
        m = service.Music(self.dir / "music.json", self.dir / "queue.json", registry=registry(Demo), player=FakePlayer(),
                          cache_dir=self.dir / "cat")
        self.addCleanup(m.close)
        (self.dir / "music.json").write_text(json.dumps({"active": "p1", "profiles": [
            {"id": "p1", "type": "demo", "name": "Анна", "token": "x", "uid": 1}]}))
        m.data = m._load()
        m.providers = {p["id"]: m._make(p) for p in m.data["profiles"]}
        self.assertEqual(m.cmd_cached({"what": "home"})["code"], "no_cache")         # ещё не открывали
        fresh = m.cmd_home({})
        saved = m.cmd_cached({"what": "home"})
        self.assertTrue(saved["cached"])
        self.assertEqual(saved["sections"], fresh["sections"])
        self.assertEqual(m.cmd_cached({"what": "x"})["code"], "bad_args")
        self.assertEqual(len(list((self.dir / "cat").glob("*.json"))), 1)
        with mock.patch.object(service, "CATALOG_KEEP", 2):                          # старые экраны удаляются
            for i in range(4):
                m._remember({"ok": True, "sections": []}, "open", "album", f"a{i}")
        self.assertEqual(len(list((self.dir / "cat").glob("*.json"))), 2)
        self.assertFalse(list((self.dir / "cat").glob("*.tmp")))


class RegistryTest(unittest.TestCase):
    def test_builtin_and_module_from_folder(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "radio.py").write_text(
                "from slimhub.music.providers import MusicProvider\n"
                "class P(MusicProvider):\n    TYPE='radio'\n    TITLE={'ru':'Радио'}\n    CAPS={'radio':True}\nPROVIDER=P\n")
            Path(d, "broken.py").write_text("raise RuntimeError('x')")
            Path(d, "clash.py").write_text("from slimhub.music.providers import MusicProvider\n"
                                           "class P(MusicProvider):\n    TYPE='yandex'\nPROVIDER=P\n")
            r = Registry(dirs=[Path(d)])
            self.assertEqual(set(r.types), {"yandex", "spotify", "radio"})
            self.assertEqual({Path(e["file"]).name for e in r.errors}, {"broken.py", "clash.py"})
            self.assertEqual(r.get("yandex").__module__, "slimhub.music.providers.yandex")
            p = r.get("radio")({})
            self.assertTrue(p.logged_in())          # вход не объявлен — не нужен
            self.assertTrue(p.caps()["radio"])
            self.assertFalse(p.caps()["search"])
            with self.assertRaises(ProviderError):
                p.search("x")


class ProfilesTest(MusicCase):
    def login(self, m, **a):
        self.events.clear()
        r = m.cmd_loginStart(a)
        self.assertEqual((r["ok"], r["code"]), (True, "ABC"))
        self.assertTrue(wait_for(lambda: any(k == "login" for k, _ in self.events)))
        return next(d for k, d in self.events if k == "login")

    def test_login_creates_profile_and_same_person_does_not_double(self):
        m = self.make(profiles=False)
        self.assertEqual(m.summary()["profiles"], [])
        with self.assertRaises(ProviderError) as e:
            m.cmd_home({})
        self.assertEqual(e.exception.code, "auth")
        self.assertEqual(self.login(m)["state"], "ok")
        self.assertEqual([p["name"] for p in m.summary()["profiles"]], ["Анна"])
        self.assertTrue(m.cmd_home({})["ok"])
        self.assertEqual((self.dir / "music.json").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("tok", json.dumps(m.summary()))
        self.login(m)
        self.assertEqual(len(m.summary()["profiles"]), 1)
        Demo.user = ("Саша", 2)
        self.login(m)
        self.assertEqual([(p["name"], p["active"]) for p in m.summary()["profiles"]], [("Анна", False), ("Саша", True)])

    def test_cancelled_login_leaves_nothing(self):
        m = self.make(profiles=False)
        Demo.polls = -10 ** 6
        m.cmd_loginStart({})
        m.cmd_loginCancel({})
        time.sleep(0.05)
        self.assertEqual((m.summary()["profiles"], self.events), ([], []))

    def test_unknown_service(self):
        m = self.make(profiles=False)
        self.assertEqual(m.cmd_loginStart({"type": "nope"})["code"], "no_module")

    def test_profile_of_missing_service_is_kept(self):
        (self.dir / "music.json").write_text(json.dumps({"active": "z", "profiles": [{"id": "z", "type": "gone", "name": "Z", "token": "s"}]}))
        m = self.make(profiles=False)
        with self.assertRaises(ProviderError) as e:
            m.cmd_home({})
        self.assertEqual(e.exception.code, "no_module")
        m.save()
        self.assertEqual(json.loads((self.dir / "music.json").read_text())["profiles"][0]["token"], "s")

    def test_expired_session(self):
        m = self.make()
        with self.assertRaises(ProviderError):
            m.cmd_open({"kind": "album", "id": "auth"})
        self.assertEqual([d["id"] for k, d in self.events if k == "auth"], ["p1"])
        self.assertFalse(m.summary()["profiles"][0]["loggedIn"])

    def test_remove_profile_clears_its_queue(self):
        m = self.make()
        self.play(m)
        r = m.cmd_profileRemove({"id": "p1"})
        self.assertEqual((r["active"], len(r["profiles"])), ("p2", 1))
        self.assertIsNone(m.state()["track"])


class CatalogTest(MusicCase):
    def test_open_marks_profile_and_likes(self):
        m = self.make()
        r = m.cmd_open({"kind": "album", "id": "a1"})
        self.assertEqual([(t["p"], t["liked"]) for t in r["tracks"]], [("p1", False), ("p1", True)])
        self.assertEqual(m.cmd_open({"kind": "bad", "id": "a1"})["code"], "bad_args")

    def test_search_blank_does_not_ask_service(self):
        m = self.make()
        with mock.patch.object(Demo, "search", side_effect=AssertionError):
            self.assertEqual(m.cmd_search({"query": "  "})["tracks"], [])
        self.assertEqual(len(m.cmd_search({"query": " рок "})["tracks"]), 1)

    def test_like_goes_to_profile_of_track(self):
        m = self.make()
        self.play(m)
        m.cmd_profileSwitch({"id": "p2"})
        self.assertTrue(m.cmd_like({"track": track(1, p="p1"), "on": True})["liked"])
        self.assertTrue(m.state()["track"]["liked"])


class QueueTest(MusicCase):
    def test_plays_through_and_closes_mpv(self):
        m = self.make()
        self.play(m, 2)
        self.assertEqual(m.state()["track"]["id"], "t1")
        m._on_player("end", {"reason": "eof"})
        self.settle(m)
        self.assertEqual(m.player.loads(), ["t1", "t2"])
        m._on_player("end", {"reason": "eof"})
        self.assertFalse(m.playing)
        self.assertEqual(m.player.log[-1], ("quit",))
        self.assertEqual(m.state()["track"]["id"], "t2")     # строка плеера не пустеет
        self.assertTrue(wait_for(lambda: ("finish", "t2", 100, None) in Demo.log))

    def test_repeat(self):
        m = self.make()
        self.play(m, 2, index=1)
        self.assertEqual(m.cmd_repeat({})["repeat"], "all")
        m._on_player("end", {"reason": "eof"})
        self.settle(m)
        self.assertEqual(m.state()["track"]["id"], "t1")
        self.assertEqual(m.cmd_repeat({})["repeat"], "one")
        m._on_player("end", {"reason": "eof"})
        self.settle(m)
        self.assertEqual(m.state()["track"]["id"], "t1")
        m.cmd_next({})                                          # вручную — всё равно дальше
        self.settle(m)
        self.assertEqual(m.state()["track"]["id"], "t2")
        self.assertEqual(m.cmd_repeat({})["repeat"], "off")

    def test_shuffle_and_back(self):
        m = self.make()
        self.play(m, 6, index=2)
        before = [t["id"] for t in m.queue]
        loads = len(m.player.loads())
        self.assertTrue(m.cmd_shuffle({})["shuffle"])
        self.assertTrue(m.state()["shuffle"])
        self.assertEqual((m.state()["track"]["id"], m.idx), ("t3", 0))       # играет та же песня, остальные — после неё
        self.assertEqual(sorted(t["id"] for t in m.queue), sorted(before))
        m._restore()                                                         # порядок переживает перезапуск
        self.assertTrue(m.state()["shuffle"])
        m.cmd_next({})
        self.settle(m)
        now = m.state()["track"]["id"]
        self.assertFalse(m.cmd_shuffle({})["shuffle"])
        self.assertEqual([t["id"] for t in m.queue], before)
        self.assertEqual(m.state()["track"]["id"], now)
        self.assertEqual(len(m.player.loads()), loads + 1)                   # сама кнопка песню не перезапускает

    def test_prev_returns_to_start_first(self):
        m = self.make()
        self.play(m, 3, index=1)
        m._on_player("pos", {"pos": 30.0})
        m.cmd_prev({})
        self.assertEqual((m.state()["track"]["id"], m.player.log[-1]), ("t2", ("seek", 0.0)))
        m.cmd_prev({})
        self.settle(m)
        self.assertEqual(m.state()["track"]["id"], "t1")

    def test_unavailable_track_is_skipped(self):
        Demo.fail = {"t2": "forbidden"}
        m = self.make()
        self.play(m)
        m.cmd_next({})
        self.assertTrue(wait_for(lambda: m.player.loads() == ["t1", "t3"]))
        self.assertEqual(self.errors(), ["forbidden"])

    def test_gives_up_after_three_and_at_once_without_network(self):
        Demo.fail = {f"t{i}": "forbidden" for i in range(1, 9)}
        m = self.make()
        m.cmd_play({"tracks": [track(i) for i in range(1, 9)], "index": 0})
        self.assertTrue(wait_for(lambda: len(self.errors()) == 3 and not m.playing))
        time.sleep(0.05)
        self.assertEqual(len(self.errors()), 3)
        self.events.clear()
        Demo.fail = {"t1": "network"}
        m.cmd_play({"tracks": [track(1), track(2)], "index": 0})
        self.assertTrue(wait_for(lambda: self.errors() == ["network"] and not m.playing))
        self.assertEqual(m.player.loads(), [])

    def test_fast_skipping_plays_only_the_last(self):
        m = self.make()
        gate = threading.Event()
        real = Demo.stream

        def slow(self_, tid):
            gate.wait(5)
            return real(self_, tid)
        with mock.patch.object(Demo, "stream", slow):
            m.cmd_play({"tracks": [track(i) for i in range(1, 6)], "index": 0})
            for _ in range(3):
                m.cmd_next({})
            gate.set()
            self.settle(m)
        self.assertEqual(m.player.loads(), ["t4"])

    def test_pause_while_address_is_on_the_way(self):
        m = self.make()
        gate = threading.Event()
        real = Demo.stream
        with mock.patch.object(Demo, "stream", lambda s, t: (gate.wait(5), real(s, t))[1]):
            m.cmd_play({"tracks": [track(1)], "index": 0})
            m.cmd_toggle({})
            gate.set()
            self.settle(m)
        self.assertEqual(m.player.log[-1], ("pause", True))
        self.assertFalse(m.playing)

    def test_parallel_toggles_agree_with_player(self):
        m = self.make()
        self.play(m)
        for _ in range(50):
            ts = [threading.Thread(target=m.cmd_toggle, args=({},)) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual([x for x in m.player.log if x[0] == "pause"][-1], ("pause", not m.playing))

    def test_long_pause_closes_mpv_and_resume_continues(self):
        m = self.make()
        self.play(m)
        m._on_player("pos", {"pos": 42.0})
        with mock.patch.object(service, "IDLE_QUIT", 0.02):
            m.cmd_toggle({})
            self.assertTrue(wait_for(lambda: not m.player.running()))
        m.cmd_toggle({})
        self.settle(m)
        self.assertEqual(m.player.log[-1], ("load", "http://x/t1", 42.0))

    def test_queue_survives_restart_without_autoplay(self):
        m = self.make()
        self.play(m, 3, index=1)
        m._on_player("pos", {"pos": 12.0})
        m.pause()
        m2 = self.make(profiles=False)
        st = m2.state()
        self.assertEqual((st["track"]["id"], st["playing"], st["pos"]), ("t2", False, 12.0))
        self.assertEqual(m2.player.log, [])
        m2.cmd_toggle({})
        self.settle(m2)
        self.assertEqual(m2.player.log[-1], ("load", "http://x/t2", 12.0))

    def test_broken_queue_file_is_ignored(self):
        for text in ("{", "[]", '{"idx": 5, "queue": [{}]}', '{"idx": 0, "queue": [{"id": "t1", "p": "gone"}]}'):
            (self.dir / "queue.json").write_text(text)
            self.assertIsNone(self.make().state()["track"], text)

    def test_shuffle_keeps_all_tracks(self):
        m = self.make()
        self.play(m, 20, shuffle=True)
        self.assertEqual(sorted(t["id"] for t in m.cmd_queue({})["tracks"]), sorted(f"t{i}" for i in range(1, 21)))

    def test_radio_extends_without_doubles(self):
        m = self.make()
        self.assertTrue(m.cmd_radio({"id": "wave", "title": "Волна"})["ok"])
        self.settle(m)
        for _ in range(5):
            m._on_player("end", {"reason": "eof"})
            self.settle(m)
        ids = [t["id"] for t in m.cmd_queue({})["tracks"]]
        self.assertEqual(m.state()["track"]["id"], "t6")
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(len(ids), 6)
        self.assertTrue(wait_for(lambda: ("finish", "t1", 100, "wave") in Demo.log))

    def test_next_address_is_taken_in_advance(self):
        m = self.make()
        self.play(m)
        m._on_player("dur", {"dur": 100.0})
        m._on_player("pos", {"pos": 85.0})
        self.assertTrue(wait_for(lambda: m.next_stream is not None))
        Demo.fail = {"t2": "network"}                        # сеть пропала, а адрес уже есть
        m._on_player("end", {"reason": "eof"})
        self.settle(m)
        self.assertEqual(m.player.loads(), ["t1", "t2"])

    def test_page_cannot_pass_garbage(self):
        m = self.make()
        self.assertEqual(m.cmd_play({"tracks": [None, {}, {"id": 5}]})["code"], "empty")
        self.assertEqual(m.cmd_play({"tracks": "x"})["code"], "empty")
        self.assertEqual(m.cmd_seek({"pos": "x"})["code"], "bad_args")
        self.assertEqual(m.cmd_jump({"index": 99})["code"], "bad_args")


class HoldTest(MusicCase):
    """Кому достаются кнопки пульта и виджет: пока музыка играет или недавно на паузе — ей."""

    def test_held_while_playing_and_shortly_after_pause(self):
        m = self.make()
        self.assertFalse(m.state()["held"])
        self.play(m, 1)
        self.assertTrue(m.state()["held"])
        with mock.patch.object(service, "HOLD_KEYS", 0.05):
            m.pause()
        self.assertTrue(m.state()["held"])
        self.assertTrue(wait_for(lambda: not m.state()["held"]))
        self.assertTrue(wait_for(lambda: self.events[-1][0] == "state" and not self.events[-1][1]["held"]))
        m.resume()
        self.assertTrue(m.state()["held"])
        m._on_player("end", {"reason": "eof"})
        self.assertFalse(m.state()["held"])

    def test_resume_cancels_the_timer(self):
        m = self.make()
        self.play(m)
        with mock.patch.object(service, "HOLD_KEYS", 0.05):
            m.pause()
            m.resume()
        time.sleep(0.12)
        self.assertTrue(m.state()["held"])

    def test_yield_pauses_and_gives_keys_away(self):
        m = self.make()
        self.play(m)
        m.yield_()
        st = m.state()
        self.assertEqual((st["playing"], st["held"], st["track"]["id"]), (False, False, "t1"))
        m.pause()                                               # уже на паузе: кнопки назад не забирает
        self.assertFalse(m.state()["held"])
        self.play(m)
        m.pause()
        m.yield_()                                              # пауза была своя, но заиграло другое
        self.assertFalse(m.state()["held"])


class StreamsTest(unittest.TestCase):
    @staticmethod
    def node(i, state="running", app="Firefox", cls="Stream/Output/Audio", mute=False):
        return {"id": i, "info": {"state": state, "props": {"media.class": cls, "application.name": app}, "params": {"Props": [{"mute": mute}]}}}

    def setUp(self):
        self.s = others.Streams(delay=1.0)
        self.s.feed([self.node(1), self.node(2, "idle")], 0)

    def test_new_sound_counts_once_and_only_if_long(self):
        self.s.feed([self.node(5)], 10)
        self.assertIsNone(self.s.due(10.5))
        self.assertAlmostEqual(self.s.wait(10.5), 0.5)
        self.assertEqual(self.s.due(11), "Firefox")
        self.assertIsNone(self.s.due(20))
        self.s.feed([self.node(5, "idle")], 21)
        self.s.feed([self.node(5)], 22)
        self.assertEqual(self.s.due(23), "Firefox")               # сняли с паузы — снова считается
        self.s.feed([self.node(6)], 30)
        self.s.feed([{"id": 6, "info": None}], 30.4)
        self.assertIsNone(self.s.due(40))                         # короткий звук

    def test_what_does_not_count(self):
        self.assertIsNone(self.s.due(100))                        # звучал до начала слежения
        self.s.feed([self.node(7, app=player.CLIENT), self.node(8, mute=True), self.node(9, cls="Stream/Input/Audio"),
                     self.node(10, cls="Audio/Sink"), None, {"id": "x"}], 0)
        self.assertIsNone(self.s.due(100))
        self.s.feed("мусор", 0)
        self.s.feed([self.node(1, "idle")], 0)
        self.s.feed([self.node(1)], 1)
        self.assertEqual(self.s.due(5), "Firefox")                # старый поток замолчал и заиграл заново

    @unittest.skipUnless(LINUX, "нужен Linux")
    def test_process_output_in_pieces(self):
        first, second = json.dumps([self.node(1)]), json.dumps([dict(self.node(3), x="ы" * 50)], ensure_ascii=False)
        code = ("import sys,time;w=sys.stdout.buffer;b=%r.encode();w.write(b[:9]);w.flush();time.sleep(.05);w.write(b[9:]);w.flush();"
                "time.sleep(.05);b=%r.encode();w.write(b[:-61]);w.flush();time.sleep(.05);w.write(b[-61:]);w.flush();time.sleep(5)" % (first, second))
        got = []
        o = others.OtherAudio(got.append, [sys.executable, "-c", code], delay=0.1)
        o.watch(True)
        self.addCleanup(o.watch, False)
        self.assertTrue(wait_for(lambda: got))
        self.assertEqual(got, ["Firefox"])
        p = o.proc
        o.watch(False)
        self.assertTrue(wait_for(lambda: p.poll() is not None))


class MediaKeysTest(unittest.TestCase):
    def setUp(self):
        self.cmds = []
        for p in (mock.patch.object(mediakeys.quitkey, "saved_keysym", return_value=None), mock.patch.object(mediakeys.quitkey, "_sway_ok", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.k = mediakeys.MediaKeys(lambda: None, run=lambda c: (self.cmds.append(c), (0, ""))[1])

    def test_bound_only_while_music_owns_them(self):
        self.k.focus("firefox")
        self.assertEqual(self.k.bound, {})
        self.k.hold(True)
        self.assertEqual(self.k.bound["XF86AudioPlay"], "toggle")
        line = next(c for c in self.cmds if c.startswith("bindsym") and " XF86AudioPlay " in c)
        self.assertIn("ActivateAction toggle [] {}", line)
        self.assertIn("wtype -k XF86AudioPlay", line)             # «Музыка» не ответила — клавишу получит программа
        self.assertNotIn(";", line)
        self.assertNotIn(",", line)
        for app in sorted(mediakeys.OWN):
            self.k.focus(app)
            self.assertEqual(self.k.bound, {}, app)
            self.k.focus("io.github.trpromin.slimhub.webapp")
            self.assertTrue(self.k.bound, app)
        self.k.hold(False)
        self.assertEqual(self.k.bound, {})
        binds = [c.split()[3] for c in self.cmds if c.startswith("bindsym")]
        self.assertEqual(sorted(binds), sorted(c.split()[1] for c in self.cmds if c.startswith("unbindsym")))

    def test_music_over_photos(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d.name}):
            self.k.hold(True)
            self.k.focus(mediakeys.PHOTOS_ID)
            self.assertEqual(self.k.bound, {})                     # по умолчанию кнопки — «Фотографиям»
            remote.set_music_over_photos(True)
            self.k.resync()
            self.assertEqual(self.k.bound["XF86AudioNext"], "next")
            remote.set_music_over_photos(False)
            self.k.resync()
            self.assertEqual(self.k.bound, {})

    def test_user_keys(self):
        b = mediakeys.bindings({"keys": {"play": ["MediaStop", "p"], "forward": ["F5", None]}})
        self.assertEqual(b["XF86AudioStop"], "toggle")
        self.assertTrue(all(k.startswith("XF86Audio") for k in b))   # буквы и F-клавиши нужны программам
        self.assertNotIn("XF86AudioPlay", mediakeys.bindings(None, "XF86AudioPlay"))   # отдана «Закрыть приложение»

    def test_focus_from_tree(self):
        tree = {"nodes": [{"nodes": [{"app_id": "a"}, {"app_id": "firefox", "focused": True}]}, {"floating_nodes": []}]}
        self.assertEqual(mediakeys.focused_app(tree), "firefox")
        self.assertEqual(mediakeys.focused_app({"nodes": [{"focused": True, "app_id": None, "window_properties": {"class": "Kodi"}}]}), "Kodi")
        self.assertEqual(mediakeys.focused_app({"type": "workspace", "focused": True}), "")


class NowTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": d.name})
        p.start()
        self.addCleanup(p.stop)

    ST = {"track": track(1), "held": True, "playing": True, "pos": 5.0, "dur": 100.0}

    @unittest.skipUnless(LINUX, "нужен Linux")
    def test_round_trip(self):
        self.assertIsNone(now.read())
        now.write(self.ST, "a" * 40)
        d = now.read()
        self.assertEqual((d["title"], d["artist"], d["cover"], d["playing"], d["pos"]), ("Песня 1", "Группа", "a" * 40, True, 5.0))
        self.assertAlmostEqual(d["at"], time.time(), delta=5)
        now.write(dict(self.ST, held=False))
        self.assertFalse(now.path().exists())

    def test_bad_files(self):
        for text in ("", "[]", "{}", '{"pid": 1, "title": "x", "pos": "ы"}', '{"pid": 999999999, "title": "x"}'):
            now.path().write_text(text)
            self.assertIsNone(now.read(), text)

    @unittest.skipUnless(LINUX, "нужен Linux")
    def test_cover_is_only_a_cache_name(self):
        now.write(self.ST, "../../etc/passwd")
        self.assertEqual(now.read()["cover"], "")


class RemoteTest(unittest.TestCase):
    def test_send(self):
        with mock.patch.object(remote.shutil, "which", return_value="/usr/bin/gdbus"), mock.patch.object(remote.subprocess, "Popen") as p:
            self.assertFalse(remote.send("rm"))
            self.assertTrue(remote.send("pause"))
        argv = p.call_args[0][0]
        self.assertIn("io.github.trpromin.slimhub.music", argv)
        self.assertIn("/io/github/trpromin/slimhub/music", argv)
        self.assertEqual(remote.MEDIA["XF86AudioPlay"], "toggle")


@unittest.skipUnless(LINUX and shutil.which("mpv"), "нет mpv")
class MpvTest(MusicCase):
    def wav(self, name, sec):
        p = self.dir / name
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\0\0" * int(8000 * sec))
        return str(p)

    def setUp(self):
        super().setUp()
        self.got = []
        self.pl = player.MusicPlayer(lambda k, d: self.got.append((k, d)), extra=["--ao=null"])
        self.addCleanup(self.pl.quit)

    def has(self, kind, **d):
        return any(k == kind and all(x.get(a) == b for a, b in d.items()) for k, x in self.got)

    def test_play_to_end_replace_and_errors(self):
        a, b = self.wav("a.wav", 30), self.wav("b.wav", 0.6)
        self.assertTrue(self.pl.load(a, start=10))
        self.assertTrue(wait_for(lambda: any(k == "pos" and d["pos"] > 10 for k, d in self.got)))
        self.assertTrue(self.has("dur", dur=30.0))
        self.got.clear()
        self.pl.load(b, {"X-Key": "a, b"})
        self.assertTrue(wait_for(lambda: self.has("end", reason="eof")))
        self.assertEqual(len([1 for k, _ in self.got if k == "end"]), 1)     # конец прежнего файла не считается
        self.assertLess(max(d["pos"] for k, d in self.got if k == "pos"), 2)   # start прежнего трека сброшен
        self.got.clear()
        self.pl.load(str(self.dir / "нет.wav"))
        self.assertTrue(wait_for(lambda: self.has("end", reason="error")))
        self.assertTrue(self.pl.running())

    def test_quit_is_silent_and_death_is_reported(self):
        a = self.wav("a.wav", 30)
        self.pl.load(a)
        self.assertTrue(wait_for(lambda: self.has("loaded")))
        proc = self.pl.proc
        self.pl.quit()
        self.assertIsNotNone(proc.poll())
        time.sleep(0.1)
        self.assertFalse(self.has("quit"))
        self.pl.load(a)
        self.assertTrue(wait_for(self.pl.running))
        self.pl.proc.kill()
        self.assertTrue(wait_for(lambda: self.has("quit")))
        self.assertTrue(self.pl.load(a))

    def test_whole_queue_with_real_mpv(self):
        files = {f"t{i}": self.wav(f"{i}.wav", 0.5) for i in (1, 2)}
        m = self.make(player_=self.pl)
        with mock.patch.object(Demo, "stream", lambda s, t: Stream(files[t])):
            m.cmd_play({"tracks": [track(1), track(2)], "index": 0})
            self.assertTrue(wait_for(lambda: m.idx == 1 and not m.playing, 10))
        self.assertFalse(self.pl.running())
        self.assertEqual(self.errors(), [])


# ---------- Яндекс Музыка ----------
try:
    from slimhub.music.providers import yandex
    yandex.library()
    YM = True
except ProviderError:
    YM = False

ARTIST = {"id": 7, "name": "Полустанок", "cover": {"type": "pic", "uri": "avatars.yandex.net/art/%%"}}
ALBUM = {"id": 70, "title": "Перегон", "year": 2020, "artists": [ARTIST], "coverUri": "avatars.yandex.net/alb/%%", "trackCount": 2}


def ytrack(i, **kw):
    return dict({"id": str(i), "title": f"Песня {i}", "available": True, "artists": [ARTIST], "albums": [ALBUM],
                 "durationMs": 180400, "coverUri": "avatars.yandex.net/tr/%%"}, **kw)


PLAYLIST = {"uid": 5, "kind": 3, "title": "Кухня", "trackCount": 1, "owner": {"uid": 5, "login": "anna", "name": "Анна"},
            "tracks": [{"id": 1, "timestamp": "x", "track": ytrack(1)}, {"id": 2, "timestamp": "x"}]}


class FakeYandex(BaseHTTPRequestHandler):
    seen: list = []
    denied: set = set()
    pending = 1

    def log_message(self, *a):
        pass

    def send(self, data, code=200, ctype="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        FakeYandex.seen.append((self.command, p, q, body))
        base = f"http://127.0.0.1:{self.server.server_port}"
        if p == "/device/code":
            return self.send({"device_code": "DC", "user_code": "abcd12", "verification_url": "https://ya.ru/device", "expires_in": 300, "interval": 1})
        if p == "/token":
            if FakeYandex.pending:
                FakeYandex.pending -= 1
                return self.send({"error": "authorization_pending", "error_description": "wait"}, 400)
            return self.send({"access_token": "TOK", "refresh_token": "R", "expires_in": 100, "token_type": "bearer"})
        if p == "/info.xml":
            return self.send(b"<download-info><host>cdn.example</host><path>/a/b</path><ts>1</ts><region>-1</region><s>zz</s></download-info>", ctype="text/xml")
        if self.headers.get("Authorization") != "OAuth TOK" or p in self.denied:
            return self.send({"error": {"name": "session-expired", "message": "no"}}, 403 if p in self.denied else 401)
        res = {
            "/account/status": {"account": {"now": "x", "uid": 5, "login": "anna", "firstName": "Анна", "serviceAvailable": True}, "permissions": {"until": "x", "values": [], "default": []}},
            "/landing3": {"pumpkin": False, "contentId": "x", "blocks": [{"id": "b", "type": "personal-playlists", "typeForFrom": "x", "title": "Для вас",
                "entities": [{"id": "e", "type": "personal-playlist", "data": {"type": "playlistOfTheDay", "ready": True, "notify": False, "data": dict(PLAYLIST, title="Плейлист дня")}}]}]},
            "/landing3/metatags": {"trees": [{"title": "Жанры", "navigationId": "genres", "leaves": [
                {"tag": "pop", "title": "Поп"}, {"tag": "rock", "title": "Рок", "leaves": [{"tag": "rusrock", "title": "Русский рок"}]}]}]},
            "/metatags/rusrock": {"id": "rusrock", "title": {"title": "Рок", "fullTitle": "Русский рок"}, "stationId": "genre:rusrock", "albums": [ALBUM], "artists": [ARTIST], "playlists": []},
            "/metatags/rusrock/playlists": {"id": "rusrock", "playlists": [PLAYLIST]},
            "/users/5/playlists/list": [PLAYLIST],
            "/users/5/playlists/3": PLAYLIST,
            "/users/5/likes/playlists": [{"playlist": PLAYLIST, "timestamp": "x"}, {"playlist": dict(PLAYLIST, uid=9, kind=1, title="Чужой"), "timestamp": "x"}],
            "/users/5/likes/albums": [{"id": 70, "timestamp": "x", "album": ALBUM}],
            "/users/5/likes/artists": [{"artist": ARTIST, "timestamp": "x"}],
            "/users/5/likes/tracks": {"library": {"uid": 5, "revision": 1, "tracks": [{"id": "2", "albumId": "70", "timestamp": "x"}, {"id": "1", "albumId": "70", "timestamp": "x"}]}},
            "/users/5/likes/tracks/add-multiple": {"revision": 2},
            "/users/5/likes/tracks/remove": {"revision": 3},
            "/tracks": [ytrack(1), ytrack(2, version="Live"), ytrack(3, available=False)],
            "/albums/70/with-tracks": dict(ALBUM, volumes=[[ytrack(1)], [ytrack(2)]]),
            "/artists/7/brief-info": {"artist": ARTIST, "albums": [], "alsoAlbums": [], "popularTracks": [], "similarArtists": [], "allCovers": [], "concerts": [], "videos": [], "vinyls": [], "hasPromotions": False, "lastReleaseIds": [], "playlistIds": [], "stats": {}, "customWave": {}, "playlists": []},
            "/artists/7/tracks": {"tracks": [ytrack(1)], "pager": {"total": 1, "page": 0, "perPage": 100}},
            "/search": {"searchRequestId": "x", "text": "рок", "tracks": {"type": "track", "total": 1, "perPage": 20, "order": 0, "results": [ytrack(1)]},
                        "albums": {"type": "album", "total": 1, "perPage": 20, "order": 1, "results": [ALBUM]}},
            "/tracks/1:70/download-info": [
                {"codec": "mp3", "bitrateInKbps": 192, "gain": False, "preview": False, "downloadInfoUrl": base + "/info.xml", "direct": False},
                {"codec": "aac", "bitrateInKbps": 320, "gain": False, "preview": True, "downloadInfoUrl": base + "/bad.xml", "direct": False}],
            "/tracks/2:70/download-info": [],
            "/rotor/station/user:onyourwave/tracks": {"id": {"type": "user", "tag": "onyourwave"}, "sequence": [{"type": "track", "liked": False, "track": ytrack(1)}], "batchId": "B1", "pumpkin": False},
            "/rotor/station/user:onyourwave/feedback": "ok",
            "/play-audio": "ok",
        }.get(p)
        if res is None:
            return self.send({"error": {"name": "not-found", "message": p}}, 404)
        self.send({"invocationInfo": {}, "result": res})

    do_GET = do_POST = handle_any


@unittest.skipUnless(YM, "нет библиотеки yandex-music")
class YandexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeYandex)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        import yandex_music._client.device_auth as da
        FakeYandex.seen, FakeYandex.denied, FakeYandex.pending = [], set(), 1
        for p in (mock.patch.object(yandex.YandexMusic, "BASE_URL", self.url), mock.patch.object(da, "_OAUTH_BASE_URL", self.url)):
            p.start()
            self.addCleanup(p.stop)
        self.y = yandex.YandexMusic({"id": "p1", "token": "TOK", "uid": 5}, Context(lang="ru"))

    def code(self, fn, *a):
        with self.assertRaises(ProviderError) as e:
            fn(*a)
        return e.exception.code

    def test_login(self):
        y = yandex.YandexMusic({"id": "n"}, Context())
        self.assertEqual(self.code(y.home), "auth")
        info = y.login_start()
        self.assertEqual((info["url"], info["code"]), ("https://ya.ru/device", "abcd12"))
        self.assertIsNone(y.login_poll())
        self.assertEqual(y.login_poll(), "Анна")
        self.assertEqual({k: y.conf[k] for k in ("token", "uid")}, {"token": "TOK", "uid": 5})
        self.assertNotIn("refresh", y.conf)
        self.assertTrue(y.home())
        y.logout()
        self.assertEqual(y.conf, {"id": "n"})

    def test_token_is_not_logged(self):
        with self.assertLogs(level="DEBUG") as logs:
            y = yandex.YandexMusic({"id": "n"}, Context())
            y.login_start()
            while y.login_poll() is None:
                pass
            yandex.log.debug("конец")
        self.assertNotIn("TOK", "".join(logs.output))

    def test_home_has_russian_rock_first(self):
        secs = self.y.home()
        self.assertEqual([x["kind"] for x in secs[0]["items"]], ["radio", "likes"])
        self.assertEqual(secs[1]["items"][0]["title"], "Плейлист дня")
        self.assertEqual([x["title"] for x in secs[2]["items"]], ["Русский рок", "Поп", "Рок"])

    def test_home_survives_partial_failure(self):
        FakeYandex.denied = {"/landing3/metatags"}
        self.assertEqual(len(self.y.home()), 2)
        FakeYandex.denied = {"/landing3/metatags", "/landing3"}
        self.assertEqual(self.code(self.y.home), "forbidden")

    def test_tag_page(self):
        r = self.y.open("tag", "rusrock")
        self.assertEqual(r["title"], "Русский рок")
        self.assertEqual([(x["kind"], x["id"]) for x in r["sections"][0]["items"]], [("radio", "genre:rusrock"), ("playlist", "5:3")])
        self.assertEqual([s["title"] for s in r["sections"]], ["Плейлисты", "Альбомы", "Исполнители"])

    def test_library_without_doubles(self):
        secs = self.y.library()
        self.assertEqual([x["title"] for x in secs[0]["items"]], ["Мне нравится", "Кухня", "Чужой"])
        self.assertEqual(secs[1]["items"][0]["sub"], "Полустанок · 2020")

    def test_lists(self):
        likes = self.y.open("likes", "likes")["tracks"]
        self.assertEqual([t["title"] for t in likes], ["Песня 2 (Live)", "Песня 1"])       # порядок избранного сохранён
        self.assertEqual(likes[1], {"id": "1:70", "title": "Песня 1", "artist": "Полустанок", "album": "Перегон", "albumId": "70",
                                    "dur": 180, "cover": "avatars.yandex.net/tr/%%"})
        self.assertEqual(len(self.y.open("playlist", "5:3")["tracks"]), 2)
        self.assertEqual(len(self.y.open("album", "70")["tracks"]), 2)
        self.assertEqual(self.y.open("artist", "7")["title"], "Полустанок")
        self.assertEqual(self.code(self.y.open, "album", "404"), "not_found")
        self.assertEqual(self.code(self.y.open, "playlist", "x"), "bad_args")

    def test_search(self):
        r = self.y.search("рок")
        self.assertEqual((len(r["tracks"]), [s["title"] for s in r["sections"]]), (1, ["Альбомы"]))

    def test_like(self):
        self.assertEqual(self.y.liked(), {"1", "2"})
        self.y.like("1:70", False)
        self.assertEqual(self.y.liked(), {"2"})
        self.y.like("9:1", True)
        self.assertIn("9", self.y.liked())
        self.assertEqual([p for m, p, *_ in FakeYandex.seen if m == "POST"], ["/users/5/likes/tracks/remove", "/users/5/likes/tracks/add-multiple"])

    def test_requests_go_through_one_session(self):
        """Запросы библиотеки — через общую requests.Session: соединение переиспользуется (DNS и TLS один раз)."""
        req = self.y.client.request
        self.assertEqual(type(req).__name__, "SessionRequest")
        with mock.patch.object(yandex.http(), "request", wraps=yandex.http().request) as spy:
            self.y.home()
        self.assertTrue(spy.called)
        self.assertEqual(self.code(self.y.open, "album", "999999"), "not_found")       # ошибки — как у библиотеки

    def test_final_url_follows_api_redirect(self):
        r = mock.MagicMock(is_redirect=True, headers={"Location": "https://strm-fra-05.strm.yandex.net/x"})
        with mock.patch.object(yandex.http(), "head", return_value=r) as head:
            self.assertEqual(yandex.final_url("https://api.music.yandex.net/get-mp3/a"), "https://strm-fra-05.strm.yandex.net/x")
            self.assertEqual(yandex.final_url("https://cdn.example/a"), "https://cdn.example/a")          # чужой хост не трогаем
        self.assertEqual(head.call_count, 1)

    def test_stream_prefers_full_track(self):
        s = self.y.stream("1:70")
        self.assertTrue(s.url.startswith("https://cdn.example/get-mp3/"))
        self.assertFalse(s.preview)
        self.assertEqual(self.code(self.y.stream, "2:70"), "forbidden")

    def test_denied_track_is_not_end_of_session(self):
        FakeYandex.denied = {"/tracks/1:70/download-info"}
        self.assertEqual(self.code(self.y.stream, "1:70"), "forbidden")
        self.y.client.token = None
        bad = yandex.YandexMusic({"token": "OLD", "uid": 5}, Context())
        self.assertEqual(self.code(bad.stream, "1:70"), "auth")

    def test_no_network(self):
        with mock.patch.object(yandex.YandexMusic, "BASE_URL", "http://127.0.0.1:9"):
            y = yandex.YandexMusic({"token": "TOK", "uid": 5}, Context())
            self.assertEqual(self.code(y.search, "x"), "network")

    def test_wave_and_reports(self):
        t = self.y.radio(yandex.WAVE)[0]
        self.y.radio(yandex.WAVE, "1:70")
        self.y.report("start", t, 0, yandex.WAVE)
        self.y.report("finish", t, 180, yandex.WAVE)
        fb = [json.loads(b)["type"] for m, p, q, b in FakeYandex.seen if p.endswith("/feedback")]
        self.assertEqual(fb, ["radioStarted", "trackStarted", "trackFinished"])
        self.assertEqual(len([1 for _, p, *_ in FakeYandex.seen if p == "/play-audio"]), 1)

    def test_cover_only_from_yandex(self):
        self.assertEqual(self.code(self.y.image, "evil.example/x/%%", 200), "bad_url")
        self.assertEqual(self.code(self.y.image, "http://evilyandex.net/%%", 200), "bad_url")

    def test_check_command(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(check.config, "config_dir", return_value=Path(d)), \
                mock.patch.object(yandex.YandexMusic, "stream", lambda s, t: Stream(self.url + "/info.xml")):
            Path(d, "music.json").write_text(json.dumps({"profiles": [{"id": "a", "type": "yandex", "token": "TOK", "uid": 5}]}))
            out = io.StringIO()
            check.i18n.set_language("ru")
            with redirect_stdout(out):
                self.assertEqual(check.run("yandex", Registry(dirs=[])), 0, out.getvalue())
        self.assertIn("Проверка пройдена", out.getvalue())
        self.assertNotIn("TOK", out.getvalue())


class WebTest(unittest.TestCase):
    WEB = Path(__file__).resolve().parents[1] / "slimhub" / "music" / "web"

    @unittest.skipUnless(shutil.which("node"), "нет node")
    def test_every_text_is_translated(self):
        """Все русские строки app.js (кроме комментариев) есть в словарях en и de."""
        src = (self.WEB / "app.js").read_text(encoding="utf-8")
        src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
        src = re.sub(r"(^|\s)//.*", "", src)
        texts = {t for t in re.findall(r"'((?:[^'\\\n]|\\.)*)'", src) if re.search("[а-яё]", t, re.I)}
        self.assertGreater(len(texts), 60)
        code = ("global.window={MUSIC_BOOT:{language:'en'}};global.document={documentElement:{}};require(%r);"
                "console.log(JSON.stringify(window.MusicI18n.dict))" % str(self.WEB / "i18n.js"))
        d = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
        for lang in ("en", "de"):
            self.assertEqual(sorted(t for t in texts if t not in d[lang]), [], lang)
        self.assertEqual(set(d["en"]), set(d["de"]))

    def test_no_hover(self):
        for f in ("app.css", "app.js"):
            self.assertNotRegex((self.WEB / f).read_text(encoding="utf-8"), r":hover|mouseenter|mouseover")


class NoLibraryTest(unittest.TestCase):
    def test_understandable_code(self):
        from slimhub.music.providers import yandex as y
        with mock.patch.dict(sys.modules, {"yandex_music": None}), mock.patch.object(y, "LIB_DIR", os.devnull):
            with self.assertRaises(ProviderError) as e:
                y.YandexMusic({}, Context()).login_start()
        self.assertEqual(e.exception.code, "no_module")


if __name__ == "__main__":
    unittest.main()
