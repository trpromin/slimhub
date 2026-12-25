"""Фильмотека и медиатеки из хранилищ: кому уходит токен Jellyfin и что происходит без прав администратора."""
import http.server
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import storages  # noqa: E402
from slimhub.cinema import jellyfin as jf  # noqa: E402
from slimhub.cinema import player, service  # noqa: E402


class Token(unittest.TestCase):
    def argv(self, source, server="http://192.168.1.5:8096"):
        client = jf.Client(server, "dev", "SECRET", "u")
        client.playback_info = lambda *a: {"MediaSources": [{"Id": "m", "MediaStreams": [], **source}], "PlaySessionId": "p"}
        got = []
        with mock.patch.object(player.Session, "start", lambda self: got.append(self.argv)):
            self.assertTrue(player.Player(lambda *a: None, mpv="/usr/bin/mpv").play(client, {"id": "x", "name": "n"})["ok"])
        return got[0]

    def test_own_server_gets_the_token(self):
        self.assertTrue(any("SECRET" in a for a in self.argv({})))
        self.assertTrue(any("SECRET" in a for a in self.argv({"IsRemote": True, "Path": "http://192.168.1.5:8096/Videos/1/stream"})))

    def test_strm_address_does_not_get_the_token(self):
        for url in ("http://evil.example/x.mkv", "https://192.168.1.5:8096/x", "http://192.168.1.5:8097/x", "http://192.168.1.5:8096@evil.example/x",
                    "http://192.168.1.5.evil.example:8096/x", "http://192.168.1.5:port/x"):
            argv = self.argv({"IsRemote": True, "Path": url})
            self.assertEqual(argv[1], url)
            self.assertFalse(any("SECRET" in a or "Authorization" in a for a in argv), url)


class NotAdmin(unittest.TestCase):
    def setUp(self):
        self.folders = 403

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(h):
                if h.path.startswith("/Library/VirtualFolders"):
                    h.send_response(self.folders)
                    h.end_headers()
                    return
                body = json.dumps({"Id": "i", "Type": "Movie", "Name": "F", "Path": "/media/storage/lib-00000001/F.mkv"}).encode()
                h.send_response(200)
                h.send_header("Content-Type", "application/json")
                h.send_header("Content-Length", str(len(body)))
                h.end_headers()
                h.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.src = service.JellyfinSource({"id": "s", "type": "jellyfin", "server": f"http://127.0.0.1:{srv.server_port}",
                                           "token": "T", "userId": "u", "deviceId": "d"})
        for k, v in (("installed", lambda *a: True), ("public", lambda: {"libs": [{"id": "lib-00000001", "name": "A"}]})):
            p = mock.patch.object(storages, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_opening_a_movie_does_not_sign_out(self):
        self.assertEqual(self.src.cmd_storageItem({"id": "i"}), {"ok": True, "storage": False})
        with self.assertRaises(jf.JellyfinError) as e:
            self.src.client.get("/Library/VirtualFolders")
        self.assertEqual(e.exception.code, "forbidden")             # auth вывел бы пользователя из Фильмотеки
        self.assertEqual(storages._jf_error(e.exception)["code"], "jf_admin")

    def test_rejected_token_still_signs_out(self):
        self.folders = 401
        with self.assertRaises(jf.JellyfinError) as e:
            self.src.cmd_storageItem({"id": "i"})
        self.assertEqual(e.exception.code, "auth")


if __name__ == "__main__":
    unittest.main()
