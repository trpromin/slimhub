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


class Adding(unittest.TestCase):
    """Добавление медиатеки идёт до конца без окна."""
    LID = "lib-00000001"

    def setUp(self):
        self.job = {"lib": self.LID, "state": "done"}
        self.lib = {"id": self.LID, "name": "Кино", "kind": "movies", "state": "ok", "jf": None, "ts": 1}
        self.sudo, self.answers, self.a = [], [], storages.Adding()

        def sudo(cfg, action, data, timeout=0):
            self.sudo.append(action)
            return {"ok": True}
        for k, v in (("job", lambda name="job": self.job), ("public", lambda: {"libs": [self.lib]}), ("sudo", sudo),
                     ("jf_add", lambda cfg, lid, tries=30: self.answers.pop(0)), ("ADDING", self.a)):
            p = mock.patch.object(storages, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_library_is_created_after_the_helper(self):
        self.answers = [{"ok": True, "jf": "j"}]
        self.a.finish({}, self.LID, True)
        self.assertEqual((self.a.view()[self.LID]["phase"], self.a.last["name"], self.sudo), ("done", "Кино", []))

    def test_unreachable_storage_is_not_kept(self):
        self.job = {"lib": self.LID, "state": "error", "error": {"error": "cloud_offline"}, "message": "нет связи"}
        self.a.finish({}, self.LID, True)
        self.assertEqual((self.a.view()[self.LID]["kept"], self.sudo), (False, ["lib-remove"]))
        self.sudo.clear()
        self.a.finish({}, self.LID, False)                       # повтор для давно добавленной: настройки остаются
        self.assertEqual((self.a.view()[self.LID]["kept"], self.sudo), (True, []))

    def test_waits_for_jellyfin_and_finishes_later(self):
        self.job = {"lib": self.LID, "state": "error", "error": {"error": "jellyfin_restart"}, "message": "перезапустите"}
        self.a.finish({}, self.LID, True)
        self.assertEqual((self.sudo, [x["name"] for x in storages.hint()["waiting"]]), ([], ["Кино"]))
        self.answers = [{"ok": False, "code": "jf_failed", "error": "x"}, {"ok": True, "jf": "j"}]
        run = lambda fn, *a: fn(*a)                              # noqa: E731
        self.a.tick({}, run)
        self.assertIn("Runtipi", self.a.view()[self.LID]["error"])
        self.a.tick({}, run)                                     # не чаще раза в две минуты
        self.assertEqual(len(self.answers), 1)
        self.a.next = 0
        self.a.tick({}, run)
        self.assertEqual((self.a.view()[self.LID]["phase"], storages.hint()["waiting"]), ("done", []))

    def test_unavailable_or_ready_libraries_are_left_alone(self):
        for kw in ({"state": "login"}, {"jf": "j"}):
            self.lib.update(kw)
            self.a.next = 0
            self.a.tick({}, lambda *a: self.fail("лишняя попытка"))
            self.lib.update(state="ok", jf=None)

    def test_cancel(self):
        self.job = {"lib": self.LID, "state": "cancelled"}
        self.a.finish({}, self.LID, True)
        self.assertEqual((self.a.view(), self.a.last, self.sudo), ({}, None, []))


class SecondArray(unittest.TestCase):
    """Папки второго массива в основных медиатеках Jellyfin."""

    def setUp(self):
        self.folders = [{"Name": "Фильмы", "CollectionType": "movies", "Locations": ["/media/data/movies"]},
                        {"Name": "Сериалы", "CollectionType": "tvshows", "Locations": ["/media/data/tv", "/media/data/raid2/tv"]},
                        {"Name": "Облако", "CollectionType": "movies", "Locations": ["/media/storage/lib-00000001"]},
                        {"Name": "Фото", "CollectionType": "homevideos", "Locations": ["/media/data/images"]}]
        self.client = mock.Mock(get=lambda *a, **k: self.folders)
        p = mock.patch.object(storages, "jf_client", lambda *a: self.client)
        p.start()
        self.addCleanup(p.stop)
        self.links = storages.Links()

    def test_show_adds_folders_to_server_libraries_once(self):
        self.links.apply("raid2", True)
        self.client.post.assert_called_once_with("/Library/VirtualFolders/Paths", {"Name": "Фильмы", "PathInfo": {"Path": "/media/data/raid2/movies"}},
                                                 params={"refreshLibrary": "true"}, timeout=60)
        self.assertEqual(self.links.view(), {"name": "raid2", "state": "ok"})

    def test_hide_removes_only_its_folders(self):
        self.links.apply("raid2", False)
        self.client.call.assert_called_once_with("DELETE", "/Library/VirtualFolders/Paths",
                                                 {"name": "Сериалы", "path": "/media/data/raid2/tv", "refreshLibrary": "false"})

    def test_problem_is_explained(self):
        self.folders = []
        self.links.apply("raid2", True)
        self.assertEqual(self.links.view()["state"], "error")
        self.client = None
        self.links.apply("raid2", True)
        self.assertTrue(self.links.view()["error"])

    def test_waits_for_the_helper(self):
        from slimhub import raidctl
        for job, state in (({"state": "done", "result": {"extra": "raid2", "linked": True}}, "ok"),
                           ({"state": "done", "result": {"extra": "raid2", "linked": False}}, None), ({"state": "error"}, None)):
            jobs = [{"state": "running"}, job]
            self.links.state = {"name": "", "state": "run"}
            with mock.patch.object(raidctl, "read_job", lambda jobs=jobs: jobs.pop(0)):
                self.links.follow(None, True, every=0)
            self.assertEqual((self.links.view() or {}).get("state"), state)


class CancelledInJellyfin(unittest.TestCase):
    def test_library_created_after_cancel_is_removed(self):
        folder = {"Name": "Кино", "ItemId": "j", "Locations": ["/media/storage/lib-00000001"]}
        client = mock.Mock(get=lambda *a, **k: [folder])
        with mock.patch.object(storages, "public", lambda: {"libs": [{"id": "lib-00000001", "name": "Кино", "kind": "movies"}]}), \
                mock.patch.object(storages, "jf_client", lambda *a: client), \
                mock.patch.object(storages, "sudo", lambda *a, **k: {"ok": False, "code": "lib_missing"}):
            self.assertEqual(storages.jf_add({}, "lib-00000001")["code"], "lib_missing")
        client.call.assert_called_once_with("DELETE", "/Library/VirtualFolders", {"name": "Кино", "refreshLibrary": "false"})


if __name__ == "__main__":
    unittest.main()
