"""Тесты «Фотографий»: клиент Immich, вход по QR-ссылке с телефона, библиотека и альбомы.
Против поддельного сервера Immich (внутри этого файла). Запуск: python3 -m unittest discover -s tests"""
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import phonepage  # noqa: E402
from slimhub.photos import immich as im  # noqa: E402
from slimhub.photos import service  # noqa: E402

TOKEN = "tok-123"
ASSETS = [{"id": f"a{i}", "type": "IMAGE", "localDateTime": f"2026-12-{18 - i % 10:02d}T10:00:00.000Z", "width": 4000, "height": 3000,
           "originalFileName": f"IMG_{i}.jpg", "exifInfo": {"fileSizeInByte": 3_000_000 + i}} for i in range(25)]
OWN = ASSETS[5:]
ALBUM_ASSETS = {"al1": ASSETS[:3] + [ASSETS[5], {"id": "v1", "type": "VIDEO", "localDateTime": "2026-12-01T00:00:00.000Z"}]}
PEOPLE = [{"id": "pe1", "name": "Маша"}, {"id": "pe2", "name": ""}, {"id": "pe3", "name": "Скрытая", "isHidden": True}]
PERSON_ASSETS = {"pe1": ("a6", "a7", "a0")}
ALBUMS = [{"id": "al1", "albumName": "Дача", "assetCount": 4, "albumThumbnailAssetId": "a1", "startDate": "2026-12-01T00:00:00Z", "endDate": "2026-12-10T00:00:00Z"},
          {"id": "al2", "albumName": "Пустой", "assetCount": 0}]


class FakeImmich(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            self.send_json({"message": "Authentication required"}, 401)
            return False
        return True

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/server/version":
            return self.send_json({"major": 3, "minor": 4, "patch": 3})
        if not self.authed():
            return
        if u.path == "/api/albums":
            return self.send_json(ALBUMS)
        if u.path == "/api/people":
            return self.send_json({"people": PEOPLE, "total": len(PEOPLE), "hasNextPage": False})
        if u.path == "/api/albums/al1":     # Immich 3.x: без снимков
            return self.send_json({"id": "al1", "albumName": "Дача", "assetCount": 4})
        if u.path.startswith("/api/assets/") and u.path.endswith("/thumbnail"):
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Content-Length", "4")
            self.end_headers()
            self.wfile.write(b"WEBP")
            return
        self.send_json({}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if u.path == "/api/auth/login":
            if body.get("email") == "a@b.c" and body.get("password") == "pw":
                return self.send_json({"accessToken": TOKEN, "userEmail": "a@b.c", "name": "Алекс"}, 201)
            return self.send_json({"message": "Incorrect email or password"}, 401)
        if not self.authed():
            return
        if u.path == "/api/search/metadata":
            page, size = int(body.get("page", 1)), int(body.get("size", 1000))
            pool = ALBUM_ASSETS.get((body.get("albumIds") or [None])[0], []) if body.get("albumIds") else OWN
            if body.get("personIds"):                   # лица — только среди своих снимков, как в Immich
                pool = [a for a in pool if a["id"] in PERSON_ASSETS.get(body["personIds"][0], ())]
            if body.get("type"):
                pool = [a for a in pool if a.get("type") == body["type"]]
            items = pool[(page - 1) * size: page * size]
            nxt = str(page + 1) if page * size < len(pool) else None
            return self.send_json({"assets": {"items": items, "nextPage": nxt, "count": len(items), "total": len(pool)}})
        if u.path == "/api/auth/logout":
            return self.send_json({"successful": True})
        self.send_json({}, 404)


def _retry_os(fn, tries=6):
    for i in range(tries):
        try:
            return fn()
        except ConnectionError:
            if i == tries - 1:
                raise
            time.sleep(0.05)


def _retry(fn, tries=6):
    """Loopback в Windows иногда сбрасывает соединение с тестовым сервером (ConnectionReset) — повторяем в тестах."""
    for i in range(tries):
        try:
            return fn()
        except (im.ImmichError, ConnectionError) as e:
            if i == tries - 1 or (isinstance(e, im.ImmichError) and e.code != "network"):
                raise
            time.sleep(0.05)


_raw = im.Client.raw
im.Client.raw = lambda self, *a, **kw: _retry(lambda: _raw(self, *a, **kw))


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeImmich)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        for _ in range(20):             # первое соединение сразу после запуска сервера в Windows иногда сбрасывается
            try:
                urlopen(self.url + "/api/server/version", timeout=2).read()
                break
            except OSError:
                time.sleep(0.05)
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()


class TestClient(Base):
    def test_normalize(self):
        self.assertEqual(im.normalize_server("192.168.1.5:2283/"), "http://192.168.1.5:2283")
        self.assertEqual(im.normalize_server("https://x.y/api"), "https://x.y")
        with self.assertRaises(im.ImmichError):
            im.normalize_server("  ")

    def test_login_ok_and_wrong(self):
        c = im.Client(self.url)
        r = c.login("a@b.c", "pw")
        self.assertEqual((r["token"], r["userName"]), (TOKEN, "Алекс"))
        with self.assertRaises(im.ImmichError) as cm:
            im.Client(self.url).login("a@b.c", "bad")
        self.assertEqual(cm.exception.code, "login")

    def test_photos_paged_and_compact(self):
        c = im.Client(self.url, TOKEN)
        im.PAGE = 10
        try:
            photos = c.photos()
        finally:
            im.PAGE = 1000
        self.assertEqual(len(photos), 20)
        self.assertEqual(photos[0], {"id": "a5", "t": "2026-12-13T10:00:00.000Z", "w": 4000, "h": 3000, "n": "IMG_5.jpg", "s": 3000005})

    def test_albums_skip_empty_and_album_images_only(self):
        c = im.Client(self.url, TOKEN)
        self.assertEqual([a["n"] for a in c.albums()], ["Дача"])
        self.assertEqual([a["id"] for a in c.album("al1")], ["a0", "a1", "a2", "a5"])   # без видео

    def test_auth_error_and_thumbnail(self):
        with self.assertRaises(im.ImmichError) as cm:
            im.Client(self.url, "wrong").albums()
        self.assertEqual(cm.exception.code, "auth")
        data, ctype = im.Client(self.url, TOKEN).thumbnail("a1", "thumbnail")
        self.assertEqual((data, ctype), (b"WEBP", "image/webp"))

    def test_network_error(self):
        with self.assertRaises(im.ImmichError) as cm:
            im.Client("http://127.0.0.1:9", timeout=1).ping()
        self.assertEqual(cm.exception.code, "network")


class TestLibraryPairing(Base):
    def setUp(self):
        super().setUp()
        service.FALLBACK_SERVERS = [self.url]
        self.path = Path(self.tmp.name) / "photos.json"
        self.lib = service.Library(self.path)
        self.events = []
        self.lib.on_event = lambda k, d: self.events.append((k, d))
        self._port = service.PAIR_PORT

    def tearDown(self):
        self.lib.cancel_pair()
        super().tearDown()

    def start_pair(self):
        service.PAIR_PORT = 0   # свободный порт
        r = self.lib.cmd_pairStart({})
        self.assertTrue(r["ok"], r)
        return r

    def post(self, url, **form):
        base, key = url.split("#")                       # ключ — только в QR-коде, по сети не уходит
        body = phonepage.b64(phonepage.seal(phonepage.unb64(key), json.dumps(form).encode())).encode()
        req = Request(base, data=body, method="POST")

        def go():
            try:
                with urlopen(req, timeout=5) as r:
                    return r.status, r.read().decode()
            except HTTPError as e:
                return e.code, e.read().decode()
        return _retry_os(go)

    def test_pairing_flow_stores_token_not_password(self):
        r = self.start_pair()
        self.assertEqual(r["server"], self.url)
        pair = r["url"].replace(phonepage.local_ip(), "127.0.0.1")
        self.assertIn("<form", _retry_os(lambda: urlopen(pair, timeout=5).read().decode()))   # страница для телефона
        code, body = self.post(pair, email="a@b.c", password="bad")  # неверный пароль: токена нет
        self.assertEqual(code, 200)
        self.assertFalse(self.lib.account.get("token"))
        code, body = self.post(pair, email="a@b.c", password="pw")
        self.assertEqual(code, 200)
        self.assertEqual(self.lib.account["token"], TOKEN)
        self.assertTrue(json.loads(body)["done"])
        self.assertIsNotNone(self.lib.client)
        saved = self.path.read_text()
        self.assertNotIn("pw", json.loads(saved).values())
        self.assertNotIn('"password"', saved)
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o600") if sys.platform != "win32" else None
        self.assertTrue(any(k == "pair" and d["state"] == "ok" for k, d in self.events))
        self.assertTrue(service.Library(self.path).account_public()["loggedIn"])   # после перезапуска вход сохранён

    def test_wrong_token_and_tries_limit(self):
        r = self.start_pair()
        base = r["url"].replace(phonepage.local_ip(), "127.0.0.1")
        self.assertEqual(self.post(base.replace("t=", "t=x"), email="a@b.c", password="pw")[0], 404)
        for _ in range(phonepage.TRIES):
            self.post(base, email="a@b.c", password="bad")
        self.assertEqual(self.post(base, email="a@b.c", password="pw")[0], 410)   # попытки исчерпаны
        self.assertFalse(self.lib.account.get("token"))

    def test_library_albums_and_logout(self):
        self.lib.account = {"server": self.url, "token": TOKEN, "userName": "Алекс"}
        self.lib.client = im.Client(self.url, TOKEN)
        r = self.lib.cmd_library({})
        # «Все фото»: свои 20 и снимки расшаренного альбома (a0…a2; a5 уже есть) — 23 без повторов, новые первыми
        ids = [p["id"] for p in r["photos"]]
        self.assertEqual((len(ids), len(set(ids)), [a["n"] for a in r["albums"]]), (23, 23, ["Дача"]))
        self.assertEqual([p["t"] for p in r["photos"]], sorted((p["t"] for p in r["photos"]), reverse=True))
        self.assertEqual(len(self.lib.cmd_album({"id": "al1"})["photos"]), 4)
        self.assertEqual(self.lib.cmd_album({})["code"], "bad_args")
        out = self.lib.cmd_logout({})
        self.assertFalse(out["account"]["loggedIn"])
        self.assertNotIn("token", self.lib.load())
        with self.assertRaises(im.ImmichError):
            self.lib.cmd_library({})

    def test_people_and_filter(self):
        self.lib.account = {"server": self.url, "token": TOKEN}
        self.lib.client = im.Client(self.url, TOKEN)
        self.assertEqual(self.lib.client.people(), [{"id": "pe1", "name": "Маша"}])      # без безымянных и скрытых
        ids = lambda r: sorted(p["id"] for p in r["photos"])                               # noqa: E731
        self.assertEqual(len(self.lib.cmd_filter({"year": 2026})["photos"]), 23)          # год — по всем фото, и расшаренным
        self.assertEqual(self.lib.cmd_filter({"year": 2019})["photos"], [])
        self.assertEqual(ids(self.lib.cmd_filter({"person": "pe1"})), ["a6", "a7"])       # a0 — чужой снимок альбома
        self.assertEqual(len(self.lib.cmd_filter({"album": "al1", "year": 2026})["photos"]), 4)
        for bad in ({}, {"year": "2019"}, {"person": 5}, {"year": 1800}):
            self.assertEqual(self.lib.cmd_filter(bad)["code"], "bad_args", bad)

    def test_hide_album_from_all_photos(self):
        self.lib.account = {"server": self.url, "token": TOKEN}
        self.lib.client = im.Client(self.url, TOKEN)
        self.assertEqual(len(self.lib.cmd_library({})["photos"]), 23)
        r = self.lib.cmd_setHidden({"id": "al1", "hidden": True})
        ids = {p["id"] for p in r["photos"]}
        # a0…a2 есть только в скрытом альбоме, a5 — свой, но тоже лежит только в нём: все четыре пропали
        self.assertEqual((len(ids), ids & {"a0", "a1", "a2", "a5"}), (19, set()))
        self.assertTrue(r["albums"][0]["hidden"])                       # в списке альбомов он остаётся, помеченный
        self.assertEqual(self.lib.load()["hiddenAlbums"], ["al1"])      # выбор сохранён на диск
        self.assertTrue(service.Library(self.path).hidden_ids() == {"al1"})
        self.assertEqual(len(self.lib.cmd_album({"id": "al1"})["photos"]), 4)   # внутри альбома снимки на месте
        r = self.lib.cmd_setHidden({"id": "al1", "hidden": False})
        self.assertEqual((len(r["photos"]), r["albums"][0]["hidden"]), (23, False))
        self.assertEqual(self.lib.cmd_setHidden({})["code"], "bad_args")
        self.lib.cmd_setHidden({"id": "al1", "hidden": True})
        self.lib.cmd_logout({})
        self.assertNotIn("hiddenAlbums", self.lib.load())

    def test_no_server(self):
        service.FALLBACK_SERVERS = ["http://127.0.0.1:9"]
        lib = service.Library(Path(self.tmp.name) / "x.json")
        self.assertEqual(lib.cmd_pairStart({})["code"], "no_server")


if __name__ == "__main__":
    unittest.main()
