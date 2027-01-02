"""Тесты Spotify в «Музыке»: плеер Soloist против поддельной программы (tests/fake_soloist.py), провайдер и вход против
поддельного Web API, подключение сервисов. Настоящий Spotify не нужен.
Запуск: python3 -m unittest tests.test_music_spotify -v"""
import base64
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import phonepage  # noqa: E402
from slimhub.music import others, service, soloist  # noqa: E402
from slimhub.music.providers import Context, ProviderError, spotify  # noqa: E402
from tests.test_music import Demo, FakePlayer, registry, track, wait_for  # noqa: E402

FAKE = Path(__file__).with_name("fake_soloist.py")
LINUX = sys.platform.startswith("linux")
CID = "0123456789abcdef0123456789abcdef"


def install(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "soloist"
    p.write_bytes(FAKE.read_bytes().replace(b"/usr/bin/env python3", sys.executable.encode(), 1))
    p.chmod(0o755)


@unittest.skipUnless(LINUX, "нужен Linux")
class SoloistCase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        for k, v in {"NEAR": 0.5, "OWN": 0.15, "TICK": 0.03, "LOGIN_WAIT": 0.6, "PLAY_WAIT": 2.0}.items():
            p = mock.patch.object(soloist, k, v)
            p.start()
            self.addCleanup(p.stop)
        install(self.dir / "app")
        self.installer = soloist.Installer(self.dir / "app", url="http://127.0.0.1:9/none")
        self.data = self.dir / "app" / "u1"
        self.events = []

    def make(self, session=True):
        soloist.save_key(self.installer.path, self.data, "good-key-123")
        if session:
            (self.data / "session").write_text("x")
        p = soloist.Soloist(lambda k, d: self.events.append((k, d)), self.data, self.installer)
        self.addCleanup(p.close)
        return p

    def got(self, kind):
        return [d for k, d in self.events if k == kind]

    def wait(self, kind, n=1, timeout=6):
        self.assertTrue(wait_for(lambda: len(self.got(kind)) >= n, timeout), (kind, self.events[-5:]))

    def remote(self, act):
        (self.data / "remote.tmp").write_text(act)
        (self.data / "remote.tmp").rename(self.data / "remote")

    def sent(self):
        return [json.loads(x[2:])["command"] for x in (self.data / "log").read_text().splitlines() if x[0] == "<"]


class PlayerTest(SoloistCase):
    def test_song_plays_to_the_end_and_next_follows(self):
        p = self.make()
        self.assertTrue(p.load("spotify:track:one"))
        self.wait("loaded")
        self.assertTrue(p.running())
        self.assertIsNotNone(p.pid())
        self.wait("end")
        self.assertEqual(self.got("end"), [{"reason": "eof"}])
        self.assertAlmostEqual(self.got("dur")[0]["dur"], 1.2)
        self.assertGreater(max(d["pos"] for d in self.got("pos")), 0.9)
        p.stop()
        p.load("spotify:track:one")                       # та же песня снова (повтор одной)
        self.wait("end", 2)
        self.assertEqual(len(self.got("loaded")), 2)
        self.assertEqual(self.got("remote"), [])

    def test_autoplay_of_spotify_ends_our_song(self):
        p = self.make()
        (self.data / "autoplay").write_text("x")
        p.load("spotify:track:one")
        self.wait("end")
        self.assertEqual(self.got("end"), [{"reason": "eof"}])
        self.assertTrue(wait_for(lambda: self.sent()[-1] == "pause"))

    def test_relinked_song_start_and_pause(self):
        p = self.make()
        p.load("spotify:track:linked", start=5)
        p.pause(True)                                     # пауза, пока Soloist запускается
        self.wait("loaded")
        self.assertTrue(wait_for(lambda: self.sent() == ["play", "seek", "pause"]), self.sent())
        time.sleep(0.4)
        self.assertEqual((self.got("end"), self.got("remote"), self.got("quit")), ([], [], []))
        p.seek(0)
        p.pause(False)
        self.wait("end")
        self.assertEqual(self.got("end"), [{"reason": "eof"}])

    def test_pause_and_play_on_the_phone(self):
        p = self.make()
        p.load("spotify:track:one")
        self.wait("loaded")
        time.sleep(0.2)
        self.remote("pause")
        self.wait("remote")
        self.remote("play")
        self.wait("remote", 2)
        self.assertEqual([d["playing"] for d in self.got("remote")], [False, True])

    def test_other_song_or_device_releases_player(self):
        p = self.make()
        for act in ("other", "away"):
            self.events.clear()
            p.load("spotify:track:one" + act)
            self.wait("loaded")
            self.remote(act)
            self.wait("quit")
            self.assertEqual(self.got("end"), [])
            self.assertFalse(p.running())

    def test_errors(self):
        p = self.make()
        p.load("spotify:track:broken")
        self.wait("end")
        self.assertEqual(self.got("end")[0]["code"], "play")
        p.load("spotify:track:one")
        self.wait("loaded")
        self.remote("die")
        self.wait("quit")
        p.load("spotify:track:one")                       # упал — следующая песня запускает его заново
        self.wait("loaded", 2)

    def test_not_paired(self):
        p = self.make(session=False)
        p.load("spotify:track:one")
        self.wait("end")
        self.assertEqual(self.got("end")[0], {"reason": "error", "code": "pair"})
        self.remote("pair")
        self.assertTrue(wait_for(lambda: p.logged_in))
        p.load("spotify:track:one")
        self.wait("loaded")

    def test_close_then_load_at_once(self):
        p = self.make()
        p.load("spotify:track:one")
        self.wait("loaded")
        t = threading.Thread(target=p.close)
        t.start()
        time.sleep(0.01)
        p.load("spotify:track:two")
        t.join()
        self.wait("loaded", 2)

    def test_process_dies_with_us(self):
        p = self.make()
        p.load("spotify:track:one")
        self.wait("loaded")
        proc = p.proc
        proc.stdin.close()                                # «Музыка» упала: её конец трубы закрылся
        self.assertTrue(wait_for(lambda: proc.poll() is not None))

    def test_expired_build_is_replaced(self):
        p = self.make()
        (self.data / "expired").write_text("x")
        with mock.patch.object(self.installer, "update", side_effect=lambda: self.installer.path.write_bytes(self.installer.path.read_bytes() + b"#fresh\n")) as up:
            p.load("spotify:track:one")
            self.wait("loaded")
        up.assert_called_once()

    def test_expired_build_without_network(self):
        p = self.make()
        (self.data / "expired").write_text("x")
        p.load("spotify:track:one")
        self.wait("end")
        self.assertEqual(self.got("end")[0]["code"], "network")


class InstallerTest(SoloistCase):
    def serve(self, body):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        s = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return f"http://127.0.0.1:{s.server_port}/"

    def tar(self, name):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            i = tarfile.TarInfo(name)
            i.size = 3
            t.addfile(i, io.BytesIO(b"bin"))
        return b.getvalue()

    def test_download(self):
        inst = soloist.Installer(self.dir / "new", url=self.serve(self.tar("../../soloist")))
        with mock.patch.object(soloist.platform, "machine", return_value="x86_64"):
            self.assertEqual(inst.ensure().read_bytes(), b"bin")
        self.assertEqual([x.name for x in (self.dir / "new").iterdir()], ["soloist"])
        self.assertFalse(inst.stale())
        os.utime(inst.path, (1, 1))
        self.assertTrue(inst.stale())
        self.assertFalse((self.dir.parent / "soloist").exists())

    def test_bad_archive_keeps_old(self):
        for body in (self.tar("readme"), b"<html>"):
            self.installer.url = self.serve(body)
            with mock.patch.object(soloist.platform, "machine", return_value="x86_64"), self.assertRaises(ProviderError) as e:
                self.installer.update()
            self.assertEqual(e.exception.code, "server")
            self.assertTrue(self.installer.ready())
        with mock.patch.object(soloist.platform, "machine", return_value="riscv64"), self.assertRaises(ProviderError) as e:
            self.installer.update()
        self.assertEqual(e.exception.code, "no_module")

    def test_bad_key(self):
        with self.assertRaises(ProviderError) as e:
            soloist.save_key(self.installer.path, self.data, "nope")
        self.assertEqual(e.exception.code, "bad_key")
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)


class OwnSoundTest(unittest.TestCase):
    def test_soloist_is_not_a_foreign_sound(self):
        s = others.Streams(own=lambda: {77})
        s.feed([], 0)
        node = lambda i, client, **p: {"id": i, "type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {  # noqa: E731
            "media.class": "Stream/Output/Audio", "application.name": "X", "client.id": client, **p}}}
        client = lambda i, pid: {"id": i, "type": "PipeWire:Interface:Client", "info": {"props": {"pipewire.sec.pid": pid}}}  # noqa: E731
        s.feed([client(5, 77), node(6, 5), node(7, 9, **{"application.process.id": "77"})], 1)
        self.assertIsNone(s.due(100))
        s.feed([client(8, 78), node(10, 8)], 1)
        self.assertEqual(s.due(100), "X")


# ---------- Web API ----------
def strack(i, **kw):
    return dict({"type": "track", "id": f"t{i}", "name": f"Song {i}", "artists": [{"name": "Band"}, {"name": "Guest"}], "duration_ms": 200400,
                 "album": {"id": "al1", "name": "Album", "images": [{"url": "https://i.scdn.co/image/big", "width": 640}, {"url": "https://i.scdn.co/image/mid", "width": 300},
                                                                    {"url": "https://i.scdn.co/image/tiny", "width": 64}]}}, **kw)


class FakeApi(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log: list = []
    liked: set = set()
    fail: dict = {}
    user = {"id": "maria", "display_name": "Мария"}
    challenge = ""
    refresh = "R1"
    n = 0

    def log_message(self, *a): pass

    def reply(self, code, d, **head):
        b = json.dumps(d).encode() if d is not None else b""
        self.send_response(code)
        for k, v in head.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        C = type(self)
        q = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        C.log.append(("token", q["grant_type"]))
        if q["client_id"] != CID:
            return self.reply(400, {"error": "invalid_client"})
        if q["grant_type"] == "authorization_code":
            ch = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).decode().rstrip("=")
            if q["code"] != "CODE" or ch != C.challenge or q["redirect_uri"] != spotify.REDIRECT:
                return self.reply(400, {"error": "invalid_grant"})
        elif q["refresh_token"] != C.refresh:
            return self.reply(400, {"error": "invalid_grant"})
        C.n += 1
        C.refresh = f"R{C.n + 1}"                                # Spotify меняет и ключ обновления
        self.reply(200, {"access_token": f"A{C.n}", "refresh_token": C.refresh, "expires_in": 3600})

    def do_GET(self):
        C, u = type(self), urlparse(self.path)
        q, p = {k: v[0] for k, v in parse_qs(u.query).items()}, u.path.removeprefix("/v1")
        C.log.append((self.command, p, q))
        if self.headers["Authorization"] != f"Bearer A{C.n}":
            return self.reply(401, {})
        if p in C.fail:
            code, head = C.fail.pop(p)
            return self.reply(code, {"error": {"reason": head.pop("reason", "")}}, **head)
        base = f"http://{self.headers['Host']}/v1"
        if p == "/me/library":
            (C.liked.add if self.command == "PUT" else C.liked.discard)(q["uris"])
            return self.reply(200, None)
        if p == "/me/library/contains":
            ids = q["uris"].split(",")
            return self.reply(200, [x in C.liked for x in ids]) if len(ids) <= 40 else self.reply(400, {})
        if int(q.get("limit") or 1) > (10 if p == "/search" else 50):
            return self.reply(400, {})
        pl = lambda i, o, **kw: dict({"id": i, "name": i, "owner": {"id": o, "display_name": o}, "images": None}, **kw)  # noqa: E731
        off = int(q.get("offset") or 0)
        R = {"/me": C.user,
             "/me/playlists": {"items": [pl("mine", "maria"), pl("foreign", "x"), pl("shared", "x", collaborative=True), None], "next": None},
             "/me/player/recently-played": {"items": [{"track": strack(1)}, {"track": strack(2)}]},
             "/me/top/artists": {"items": [{"id": "ar1", "name": "Band"}]},
             "/me/albums": {"items": [{"album": {"id": "al1", "name": "Album", "artists": [{"name": "Band"}], "release_date": "2024-05-01"}}]},
             "/me/following": {"artists": {"items": [{"id": "ar1", "name": "Band"}], "next": None}},
             "/me/tracks": {"items": [{"track": strack(i)} for i in range(off, min(off + 50, 70))], "next": f"{base}/me/tracks?limit=50&offset=50" if not off else None},
             "/search": {"tracks": {"items": [strack(i) for i in range(off, off + 10)], "next": "x"}, "artists": {"items": [{"id": "ar1", "name": "Band"}]}, "albums": {"items": []}},
             "/albums/al1": {"id": "al1", "name": "Album", "artists": [{"name": "Band"}], "release_date": "2024", "images": [],
                             "tracks": {"items": [{k: v for k, v in strack(1).items() if k != "album"}, strack(2, is_playable=False)], "next": None}},
             "/playlists/mine": pl("mine", "maria"),
             "/playlists/mine/items": {"items": [{"item": strack(1)}, {"item": {"type": "episode", "id": "e"}}, {"item": None}, {"item": strack(3, is_local=True)}], "next": None},
             "/artists/ar1": {"id": "ar1", "name": "Band", "images": []},
             "/artists/ar1/albums": {"items": [{"id": "al1", "name": "Album", "release_date": "2024"}], "next": None}}
        return self.reply(200, R[p]) if p in R else self.reply(404, {})

    do_PUT = do_DELETE = do_GET


class SpotifyCase(SoloistCase):
    def setUp(self):
        super().setUp()
        FakeApi.log, FakeApi.liked, FakeApi.fail, FakeApi.n, FakeApi.refresh = [], {"spotify:track:t1"}, {}, 0, "R1"
        FakeApi.user = {"id": "maria", "display_name": "Мария"}
        s = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        base, inst = f"http://127.0.0.1:{s.server_port}", self.installer

        class Sp(spotify.Spotify):
            ACCOUNTS, API = base, base + "/v1"
            make_installer = staticmethod(lambda: inst)
        self.Sp = Sp
        self.data = Sp({})._dir("maria")
        p = mock.patch.object(phonepage, "local_ip", return_value="127.0.0.1")
        p.start()
        self.addCleanup(p.stop)

    def provider(self, **conf):
        self.data.mkdir(parents=True, exist_ok=True)
        self.saved = []
        p = self.Sp(dict({"id": "s1", "client_id": CID, "refresh": "R1", "uid": "maria"}, **conf), Context(lang="ru", save=lambda: self.saved.append(1)))
        self.addCleanup(p.close)
        return p

    @staticmethod
    def submit(url, **values):
        """То, что делает страница на телефоне."""
        addr, key = url.split("#")
        k = phonepage.unb64(key)
        body = phonepage.b64(phonepage.seal(k, json.dumps(values).encode())).encode()
        with urlopen(Request(addr, data=body, method="POST"), timeout=10) as r:
            d = json.loads(r.read())
        if d.get("next"):
            d["next"] = json.loads(phonepage.unseal(k, phonepage.unb64(d["next"])))
        return d

    @staticmethod
    def authorize(url):
        """Ссылка на Spotify со страницы шага 2 → то, что окажется в адресной строке телефона."""
        import html
        page = html.unescape(urlopen(url.split("#")[0], timeout=10).read().decode())
        link = re.search(r'href="([^"]+/authorize\?[^"]+)"', page).group(1)
        q = {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}
        FakeApi.challenge = q["code_challenge"]
        return q, spotify.REDIRECT + "?" + urlencode({"code": "CODE", "state": q["state"]})


class CatalogTest(SpotifyCase):
    def test_catalog(self):
        p = self.provider()
        home = p.home()
        self.assertEqual([[x["id"] for x in s["items"]] for s in home], [["likes"], ["mine", "shared"], ["al1"], ["ar1"]])
        self.assertEqual([s["title"] for s in p.library()], ["Плейлисты", "Альбомы", "Исполнители"])
        r = p.search("band")
        self.assertEqual((len(r["tracks"]), [s["title"] for s in r["sections"]]), (20, ["Исполнители"]))
        likes = p.open("likes", "likes")["tracks"]
        self.assertEqual(len(likes), 70)
        self.assertEqual(likes[1], {"id": "t1", "title": "Song 1", "artist": "Band, Guest", "album": "Album", "albumId": "al1", "dur": 200,
                                    "cover": "https://i.scdn.co/image/mid https://i.scdn.co/image/big"})
        self.assertEqual([t["id"] for t in p.open("playlist", "mine")["tracks"]], ["t1"])       # без выпусков и файлов с телефона
        al = p.open("album", "al1")
        self.assertEqual(([t["album"] for t in al["tracks"]], al["sub"]), (["Album"], "Band · 2024"))
        self.assertEqual(p.open("artist", "ar1")["sections"][0]["items"][0]["kind"], "album")
        self.assertEqual(p.stream("t1").url, "spotify:track:t1")
        with self.assertRaises(ProviderError):
            p.stream("t1:x")

    def test_likes_are_asked_in_portions_and_remembered(self):
        p = self.provider()
        self.assertEqual(p.liked_of([f"t{i}" for i in range(90)]), {"t1"})
        asked = lambda: sum(x[1:2] == ("/me/library/contains",) for x in FakeApi.log)  # noqa: E731
        self.assertEqual(asked(), 3)
        p.like("t2", True)
        p.like("t1", False)
        self.assertEqual(FakeApi.liked, {"spotify:track:t2"})
        self.assertEqual(p.liked_of(["t1", "t2"]), {"t2"})
        self.assertEqual(asked(), 3)

    def test_tokens(self):
        p = self.provider()
        p.home()
        self.assertEqual((p.conf["refresh"], len(self.saved)), ("R2", 1))      # новый ключ обновления сохранён
        FakeApi.n += 1                                                       # ключ отозван раньше срока: 401 → новый
        FakeApi.refresh = "R2"
        p.home()
        self.assertEqual(len(self.saved), 2)
        p.conf.update(exp=0, refresh="OLD")
        p.ctx.reload = lambda pid: {"refresh": FakeApi.refresh, "exp": 0}      # обновил slimhub-music --check
        p.home()
        p.conf.update(exp=0, refresh="OLD")
        p.ctx.reload = lambda pid: None
        with self.assertRaises(ProviderError) as e:
            p.home()
        self.assertEqual(e.exception.code, "auth")

    def test_limits_and_errors(self):
        p = self.provider()
        FakeApi.fail = {"/search": (429, {"Retry_After": "0"})}
        self.assertEqual(len(p.search("x")["tracks"]), 20)
        for head in ({"Retry_After": "600"}, {"Retry_After": "0", "reason": "QUOTA_EXCEEDED"}):
            FakeApi.fail = {"/search": (429, dict(head))}
            with self.assertRaises(ProviderError) as e:
                p.search("x")
            self.assertEqual(e.exception.code, "limit")
        FakeApi.fail = {"/me/top/artists": (403, {})}
        self.assertEqual(len(p.home()), 3)                                   # один раздел не ответил — остальные видны
        self.Sp.API = "http://127.0.0.1:9/v1"
        with self.assertRaises(ProviderError) as e:
            p.home()
        self.assertEqual(e.exception.code, "network")

    def test_requests_and_images_go_only_to_spotify(self):
        p = self.provider()
        for bad in ("http://i.scdn.co/a", "https://evil.example/a", "https://i.scdn.co.evil.example/a", "https://i.scdn.co:8443/a", "file:///etc/passwd"):
            with self.assertRaises(ProviderError):
                p.image(bad, 200)
        with self.assertRaises(ProviderError):
            p._api("GET", "https://evil.example/v1/me")

    def test_every_text_has_three_languages(self):
        for k, v in spotify.L.items():
            self.assertEqual(set(v), {"ru", "en", "de"}, k)


class LoginTest(SpotifyCase):
    def music(self, *types):
        m = service.Music(self.dir / "music.json", self.dir / "queue.json", registry=registry(*(types or (Demo, self.Sp))), player=FakePlayer())
        m.on_event = lambda k, d: self.events.append((k, d))
        self.addCleanup(m.close)
        return m

    def step(self, name):
        self.assertTrue(wait_for(lambda: any(d.get("step") == name for d in self.got("login")), 8), self.events)
        return [d for d in self.got("login") if d.get("step") == name][-1]

    def sign_in(self, m, **a):
        r = m.cmd_loginStart(a or {"type": "spotify"})
        self.assertEqual((r["ok"], r["step"], r["title"]), (True, "prep", "Spotify"))
        k = self.step("keys")
        self.assertIn("Redirect URI", urlopen(k["url"].split("#")[0], timeout=5).read().decode())
        self.assertIn("32", self.submit(k["url"], client="abc", key="good-key-1")["msg"])
        ans = self.submit(k["url"], client=CID, key="good-key-1")
        self.assertTrue(ans["done"])
        s = self.step("access")
        self.assertEqual(ans["next"]["url"], s["url"])                       # телефон идёт дальше сам
        q, back = self.authorize(s["url"])
        self.assertEqual((q["client_id"], q["code_challenge_method"]), (CID, "S256"))
        self.assertIn("http://127.0.0.1", self.submit(s["url"], addr="https://example.org")["msg"])
        self.assertFalse(self.submit(s["url"], addr=back.replace("state=", "state=x"))["ok"])
        self.assertTrue(self.submit(s["url"], addr=" " + back + "\n")["ok"])
        self.assertEqual(self.step("pair")["url"], "")
        self.remote("pair")
        self.assertTrue(wait_for(lambda: self.got("login")[-1].get("state") == "ok", 8), self.events[-3:])

    def test_full_login_play_and_forget(self):
        m = self.music()
        self.assertFalse(m.enabled("spotify"))
        self.sign_in(m)
        prof = m.summary()["profiles"]
        self.assertEqual([(p["name"], p["service"], p["loggedIn"], p["caps"]["voice"]) for p in prof], [("Мария", "Spotify", True, False)])
        raw = (self.dir / "music.json").read_text()
        self.assertNotIn("good-key", raw)
        self.assertNotIn("good-key", json.dumps(self.events))
        r = m.cmd_search({"query": "band"})
        self.assertEqual([t["liked"] for t in r["tracks"][:3]], [False, True, False])
        m.cmd_play({"tracks": r["tracks"][:2], "index": 0})
        self.assertTrue(wait_for(lambda: m.state()["playing"] and not m.state()["loading"], 8))
        self.assertEqual(len(m.own_pids()), 1)
        self.assertFalse(m.voice_allowed())
        self.assertTrue(wait_for(lambda: m.state()["idx"] == 1, 8))          # первая доиграла — пошла вторая
        self.assertTrue(wait_for(lambda: not m.state()["playing"], 8))
        self.assertEqual([x for x in m.mpv.log if x[0] == "load"], [])
        self.assertEqual(self.got("error"), [])
        m.cmd_profileRemove({"id": prof[0]["id"]})
        self.assertFalse(self.data.exists())
        self.assertNotIn("refresh", (self.dir / "music.json").read_text())

    def test_expired_access_repeats_only_second_step(self):
        m = self.music()
        self.sign_in(m)
        pid = m.summary()["active"]
        conf = m._conf(pid)
        conf.update(refresh="DEAD", exp=0)
        m.save()
        with self.assertRaises(ProviderError):
            m.cmd_home({})
        self.assertFalse(m.summary()["profiles"][0]["loggedIn"])
        self.events.clear()
        m.cmd_loginStart({"id": pid})
        s = self.step("access")
        FakeApi.user = {"id": "other"}
        self.assertIn("другой", self.submit(s["url"], addr=self.authorize(s["url"])[1])["msg"])
        FakeApi.user = {"id": "maria"}
        self.assertTrue(self.submit(s["url"], addr=self.authorize(s["url"])[1])["ok"])
        self.assertTrue(wait_for(lambda: self.got("login")[-1].get("state") == "ok", 8))   # вход Soloist сохранился
        self.assertEqual(len(m.summary()["profiles"]), 1)
        self.assertTrue(m.cmd_home({})["ok"])

    def test_cancel_closes_pages(self):
        m = self.music()
        m.cmd_loginStart({"type": "spotify"})
        url = self.step("keys")["url"]
        m.cmd_loginCancel({})
        self.assertTrue(wait_for(lambda: self._dead(url)))
        self.assertEqual(m.summary()["profiles"], [])

    @staticmethod
    def _dead(url):
        try:
            urlopen(url.split("#")[0], timeout=1).close()
            return False
        except OSError:
            return True


class ModulesTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def music(self, *types, **data):
        if data:
            (self.dir / "music.json").write_text(json.dumps(data))
        m = service.Music(self.dir / "music.json", self.dir / "queue.json", registry=registry(*types), player=FakePlayer())
        self.addCleanup(m.close)
        return m

    def test_switch_off_hides_profiles_and_stops_music(self):
        class Two(Demo):
            TYPE, TITLE = "two", "Two"
        m = self.music(Demo, Two, active="a", profiles=[{"id": "a", "type": "demo", "name": "A", "token": "x"}, {"id": "b", "type": "two", "name": "B", "token": "y"}])
        self.assertEqual([(x["type"], x["on"], x["profiles"]) for x in m.cmd_modules({})["modules"]], [("demo", True, 1), ("two", True, 1)])
        m.cmd_play({"tracks": [track(1)], "index": 0})
        self.assertTrue(wait_for(lambda: not m.loading))
        r = m.cmd_moduleSet({"type": "demo", "on": False})
        self.assertEqual(([p["id"] for p in r["profiles"]], r["active"]), (["b"], "b"))
        self.assertIsNone(m.state()["track"])
        self.assertEqual(m.cmd_profileSwitch({"id": "a"})["code"], "bad_args")
        m2 = self.music(Demo, Two)                                              # решение и вход пережили перезапуск
        self.assertEqual(m2.summary()["active"], "b")
        r = m2.cmd_moduleSet({"type": "demo", "on": True})
        self.assertEqual([p["loggedIn"] for p in r["profiles"]], [True, True])
        self.assertEqual(m2.cmd_moduleSet({"type": "zzz", "on": True})["code"], "bad_args")

    def test_all_off(self):
        m = self.music(Demo, active="a", profiles=[{"id": "a", "type": "demo", "name": "A", "token": "x"}])
        r = m.cmd_moduleSet({"type": "demo", "on": False})
        self.assertEqual((r["profiles"], r["active"]), ([], ""))

    def test_service_without_login(self):
        class Shelf(Demo):
            TYPE, TITLE, LOGIN = "shelf", "Полка", ""

            def logged_in(self):
                return True
        m = self.music(Shelf)
        self.assertFalse(m.enabled("shelf"))
        for _ in range(2):
            r = m.cmd_loginStart({"type": "shelf"})
            self.assertEqual((r["done"], [p["name"] for p in r["profiles"]]), (True, ["Полка"]))

    def test_queue_of_two_services_changes_player(self):
        pl = FakePlayer()
        pl.close, pl.pid = pl.quit, lambda: None

        class Own(Demo):
            TYPE = "own"

            def player(self, on_event):
                pl.on_event = on_event
                return pl
        m = self.music(Demo, Own, active="a", profiles=[{"id": "a", "type": "demo", "name": "A", "token": "x"}, {"id": "b", "type": "own", "name": "B", "token": "y"}])
        m.cmd_play({"tracks": [track(1), track(2, p="b")], "index": 0})
        self.assertTrue(wait_for(lambda: m.mpv.loads() == ["t1"]))
        m.cmd_next({})
        self.assertTrue(wait_for(lambda: pl.loads() == ["t2"]))
        self.assertEqual(m.mpv.log[-1], ("quit",))
        m._on_player("remote", {"playing": False})                             # пауза на телефоне
        self.assertEqual((m.playing, m.held), (False, True))
        self.assertNotIn(("pause", True), pl.log)
        m._on_player("remote", {"playing": True})
        self.assertTrue(m.playing)


if __name__ == "__main__":
    unittest.main()
