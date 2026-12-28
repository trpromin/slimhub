"""Облака в slimhub-backup: проверка ввода, вход по коду (ответы провайдеров подменены) и копия → восстановление
через настоящие restic и rclone в WebDAV-сервер, который поднимает сам тест (rclone serve webdav)."""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import cloudstore as c  # noqa: E402
from slimhub import backupctl as b  # noqa: E402
from slimhub.backuplib import core, targets, planning, report, copying  # noqa: E402
from tests.test_backupctl import Case, FakeRunner, put  # noqa: E402

RCLONE = shutil.which("rclone") and shutil.which("restic")


class CloudRunner(FakeRunner):
    """rclone, timeout (обёртка restic) и ssh-keyscan — настоящие."""

    def run(self, cmd, check=True, timeout=600, input=None, env=None):
        if cmd[0] in ("rclone", "timeout", "ssh-keyscan"):
            return core.Runner.run(self, cmd, check=check, timeout=timeout, input=input, env=env)
        return super().run(cmd, check=check, timeout=timeout, input=input, env=env)


class TestInput(unittest.TestCase):
    def test_newline_cannot_add_options(self):
        for bad in ("u\nssh = touch /tmp/x", "a\rb", "a\0b"):
            with self.assertRaises(core.BackupError):
                c.form_section("webdav", {"url": "https://x.org", "user": bad, "pass": "p"}, lambda p: p)
        with self.assertRaises(core.BackupError):
            c.dump_sections({"cloud": {"a": "b\nc = d"}})

    def test_import_takes_only_clouds_and_no_commands(self):
        ok, path, name = c.import_section('[my box]\ntype = dropbox\ntoken = {"access_token":"x","expiry":"0"}\n', "")
        self.assertEqual((ok["type"], path, name), ("dropbox", "Slimhub/slimhub-backup", "dropbox"))
        self.assertEqual(c.import_section("type = s3\nprovider = Other", "bucket")[1], "bucket/slimhub-backup")
        for text in ("[x]\ntype = local\n", "[x]\ntype = alias\nremote = /\n", "[x]\ntype = crypt\nremote = a:\n",
                     "[x]\ntype = sftp\nssh = sh -c id\n", "[x]\ntype = webdav\nbearer_token_command = id\n",
                     "[x]\ntype = sftp\nkey_file = /etc/shadow\n", "[x]\ntype = drive\nservice_account_file = /etc/shadow\n",
                     "[x]\ntype = webdav\nglobal.password_command = id\n", "[x]\ntype = s3\nshared_credentials_file = /x\n",
                     "[x]\ntype = webdav\nunix_socket = /run/docker.sock\n", "[x]\ntype = s3\n[y]\ntype = s3\n", "garbage", ""):
            with self.assertRaises(core.BackupError, msg=text) as e:
                c.import_section(text, "")
            self.assertEqual(e.exception.code, "cloud_import", text)

    def test_folder_stays_inside_the_cloud(self):
        self.assertEqual(c.folder_of("/a//b/", "x"), "a/b")
        self.assertEqual(c.folder_of("", "x"), "x")
        with self.assertRaises(core.BackupError):
            c.folder_of("a/../../b", "x")

    def test_bad_fields(self):
        for kind, f in (("webdav", {"url": "file:///etc", "user": "u", "pass": "p"}), ("webdav", {"url": "https://x.org", "user": "u"}),
                        ("sftp", {"host": "-oProxyCommand=id", "user": "u", "pass": "p"}),
                        ("sftp", {"host": "h", "port": "99999", "user": "u", "pass": "p"}),
                        ("s3", {"endpoint": "x y", "bucket": "abc", "key_id": "k", "key_secret": "s"}),
                        ("b2", {"bucket": "../x", "key_id": "k", "key_secret": "s"})):
            with self.assertRaises(core.BackupError, msg=(kind, f)) as e:
                c.form_section(kind, f, lambda p: p)
            self.assertEqual(e.exception.code, "cloud_field")

    def test_errors_are_recognised(self):
        self.assertEqual(c.classify("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded"), "no_space")
        self.assertEqual(c.classify('couldn\'t fetch token: oauth2: "invalid_grant" "Token has been expired or revoked."'), "cloud_login")
        self.assertEqual(c.classify("dial tcp: lookup www.googleapis.com: no such host"), "cloud_offline")
        self.assertIsNone(c.classify("something else"))


class TestDeviceLogin(Case):
    KEYS = {"kind": "google", "client_id": "1234567890.apps.googleusercontent.com", "client_secret": "s3cret"}

    def setUp(self):
        super().setUp()
        self.sent, self.answers = [], []

        def fake(url, form=None, bearer=None, timeout=15):
            self.sent.append((url, form))
            if "/device" in url:
                return 200, {"device_code": "DEV", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device",
                             "interval": 5, "expires_in": 1800}
            return self.answers.pop(0)
        p = mock.patch.object(c, "http_json", fake)
        p.start()
        self.addCleanup(p.stop)
        self.r = FakeRunner(self.usb)

    def poll(self, cid):
        p = c.read_json(c.ETC / "cloud-pending.json")
        if p:
            c.write_json(c.ETC / "cloud-pending.json", {**p, "asked": 0})
        return c.cmd_cloud_poll({"id": cid}, self.r)

    def test_code_then_token(self):
        with self.assertRaises(core.BackupError) as e:
            c.cmd_cloud_start({"kind": "google"}, self.r)
        self.assertEqual(e.exception.code, "cloud_no_keys")
        c.cmd_cloud_keys(self.KEYS, self.r)
        s = c.cmd_cloud_start({"kind": "google"}, self.r)
        self.assertEqual((s["code"], s["url"]), ("ABCD-EFGH", "https://www.google.com/device"))
        self.assertNotIn("DEV", json.dumps(s))                         # device_code остаётся у помощника
        self.answers = [(428, {"error": "authorization_pending"}), (403, {"error": "slow_down"}),
                        (200, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3599})]
        self.assertEqual(self.poll(s["id"])["state"], "pending")
        self.assertEqual(self.poll(s["id"])["state"], "pending")
        done = self.poll(s["id"])
        self.assertEqual(done["state"], "ok")
        sec = c.read_sections(c.cloud_file(s["id"], "conf").read_text())["cloud"]
        self.assertEqual((sec["type"], sec["scope"]), ("drive", "drive.file"))
        self.assertEqual(json.loads(sec["token"])["refresh_token"], "RT")
        self.assertEqual(os.stat(c.cloud_file(s["id"], "conf")).st_mode & 0o777, 0o600)
        scan = json.dumps(c.cloud_state(self.r)) + json.dumps(c.list_clouds())
        self.assertNotIn("s3cret", scan)
        self.assertNotIn("RT", scan)

    def test_denied_and_expired(self):
        c.cmd_cloud_keys(self.KEYS, self.r)
        for answer, code in ((403, {"error": "access_denied"}), "cloud_denied"), ((400, {"error": "expired_token"}), "cloud_expired"):
            cid = c.cmd_cloud_start({"kind": "google"}, self.r)["id"]
            self.answers = [answer]
            with self.assertRaises(core.BackupError) as e:
                self.poll(cid)
            self.assertEqual(e.exception.code, code)
            self.assertEqual(c.list_clouds(), [])

    def test_yandex_uses_its_own_grant_and_microsoft_has_no_secret(self):
        c.device_start("yandex", {"client_id": "y"})
        self.answers = [(400, {"error": "authorization_pending"})]
        self.assertIsNone(c.device_poll("yandex", {"client_id": "y", "client_secret": "z"}, "D"))
        self.assertEqual(self.sent[-1][1], {"client_id": "y", "client_secret": "z", "grant_type": "device_code", "code": "D"})
        c.cmd_cloud_keys({"kind": "onedrive", "client_id": "0bab2433-3de3-41a9", "client_secret": "extra"}, self.r)
        self.assertEqual(c.read_json(c.ETC / "cloud-keys.json")["onedrive"], {"client_id": "0bab2433-3de3-41a9"})


class TestTokenRelay(unittest.TestCase):
    def test_secret_is_removed(self):
        got = []

        def fake(url, form=None, bearer=None, timeout=15):
            got.append((url, form))
            return 200, {"access_token": "new", "refresh_token": "next", "expires_in": 3600}
        with mock.patch.object(c, "http_json", fake), c.TokenRelay("https://ms.example/token") as relay:
            body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": "RT"}).encode()
            req = urllib.request.Request(relay.url, data=body, headers={"Authorization": "Basic bXktaWQ6YnVpbHRpbi1zZWNyZXQ="})
            out = json.loads(urllib.request.urlopen(req, timeout=5).read())
            self.assertEqual(out["access_token"], "new")
            req = urllib.request.Request(relay.url, data=b"grant_type=password&client_id=x&client_secret=y")
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(req, timeout=5)
        self.assertEqual(got, [("https://ms.example/token", {"grant_type": "refresh_token", "refresh_token": "RT", "client_id": "my-id"})])


@unittest.skipUnless(RCLONE, "нужны rclone и restic")
class TestWithWebdav(Case):
    def setUp(self):
        super().setUp()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.remote = self.tmp / "remote"
        self.remote.mkdir()
        self.srv = None
        self.serve()
        self.addCleanup(lambda: self.stop())
        self.r = CloudRunner(self.usb)
        self.r.usb = self.usb

    def serve(self):
        self.srv = subprocess.Popen(["rclone", "serve", "webdav", "--addr", f"127.0.0.1:{self.port}", "--user", "anna", "--pass", "p%ss w\"rd",
                                     str(self.remote)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                return
            except OSError:
                time.sleep(0.1)
        self.fail("rclone serve webdav")

    def stop(self):
        if self.srv:
            self.srv.terminate()
            self.srv.wait()
            self.srv = None

    def login(self, **kw):
        return c.cmd_cloud_form({"kind": "webdav", "fields": {"url": f"http://127.0.0.1:{self.port}", "user": "anna",
                                                              "pass": "p%ss w\"rd", "folder": "Backups/tv"}, **kw}, self.r)

    def cloud_only(self, freq=None):
        self.fill()
        cid = self.login()["id"]
        key = b.cmd_keygen({}, self.r)["key"]
        b.cmd_setup({"dests": [{"id": cid, "freq": freq or {"sys": "daily", "photo": "weekly", "film": "off", "rest": "monthly"}}],
                     "user_uid": None, "language": "ru"}, self.r)
        return cid, key

    def snaps(self, cid):
        with targets.Place(cid, self.r) as p:
            return p.restic().snapshots()

    def stops(self):
        return [x for x in self.r.calls if x[:2] == ["docker", "stop"]]

    def test_wrong_password_is_not_saved(self):
        with self.assertRaises(core.BackupError) as e:
            c.cmd_cloud_form({"kind": "webdav", "fields": {"url": f"http://127.0.0.1:{self.port}", "user": "anna", "pass": "no"}}, self.r)
        self.assertEqual(e.exception.code, "cloud_login")
        self.assertEqual(c.list_clouds(), [])
        self.assertEqual(list((c.ETC / "clouds").glob("*")), [])

    def test_backup_upload_and_restore_on_a_new_install(self):
        cid, key = self.cloud_only()
        cfg = core.load_config()
        res = copying.run_backup(cfg, planning.all_pairs(cfg), self.r)
        self.assertEqual(res["errors"], {}, self.job())
        self.assertTrue((self.remote / "Backups" / "tv" / "config").is_file())
        self.assertEqual({s["item"] for s in self.snaps(cid)}, {"slim", "app:migrated/immich", "app:migrated/jellyfin", "photo", "rest"})
        self.assertEqual([s["id"] for s in self.job()["steps"]], ["check", "stop", "copy", "start"])
        self.assertEqual([s["id"] for s in self.job()["bg"]], ["upload", f"files:photo:{cid}", f"files:rest:{cid}", "keep"])   # фоном
        self.assertEqual({s["net"] for s in self.job()["bg"][:3]}, {"up"})
        self.assertTrue((core.STATE / core.STAGE / "config").is_file())
        info = next(x for x in b.cmd_scan({}, self.r)["dests"] if x["id"] == cid)
        self.assertTrue(info["has_repo"])

        # новая установка: другой вход, ключ с бумаги
        shutil.rmtree(core.ETC)
        shutil.rmtree(c.ETC)
        shutil.rmtree(core.STATE)
        shutil.rmtree(self.tipi)
        new = self.login()["id"]
        self.assertNotEqual(new, cid)
        with self.foreground(self.r):
            token = b.cmd_open({"dest": new, "key": key}, self.r)
            self.assertTrue(token["pending"])
            listing = b.cmd_open({"token": token["token"]}, self.r)
            self.assertEqual(listing["sizes"]["photo"], len("photo-a"))         # размер — из метки снимка
            b.cmd_restore({"dest": new, "run": listing["dates"][0]["run"], "mode": "full", "key": key}, self.r)
        self.assertEqual(self.job()["state"], "done", self.job())
        self.assertEqual((self.tipi / ".env").read_text(), "SECRET=1")
        self.assertEqual((self.tipi / "media" / "data" / "images" / "a.jpg").read_text(), "photo-a")
        self.assertEqual((self.tipi / "media" / "torrents" / "file").read_text(), "rest")
        self.assertEqual([d["id"] for d in core.load_config()["dests"]], [new])     # копии продолжаются под новым входом
        self.assertEqual(list(core.RUN.glob("key.*")), [])

    def test_fresh_disk_copy_is_uploaded_without_stopping_apps(self):
        cid, key = self.cloud_only({"sys": "daily"})
        b.cmd_setup({"dests": [{"id": "fs-aaaa-bbbb", "freq": {"sys": "daily"}}]}, self.r)
        cfg = core.load_config()
        copying.run_backup(cfg, [("fs-aaaa-bbbb", "sys")], self.r)
        self.assertEqual(len(self.stops()), 1)
        res = copying.run_backup(cfg, [(cid, "sys")], self.r, reuse=True)
        self.assertEqual(res["errors"], {})
        self.assertEqual(len(self.stops()), 1)                                   # второй раз не останавливали
        self.assertEqual(len(self.snaps(cid)), 3)
        self.assertFalse((core.STATE / core.STAGE).exists())                           # своё хранилище не понадобилось
        # вручную — всегда свежая копия
        copying.run_backup(cfg, [(cid, "sys")], self.r)
        self.assertEqual(len(self.stops()), 2)

    def test_unreachable_cloud_does_not_stop_apps(self):
        cid, key = self.cloud_only()
        self.stop()
        cfg = core.load_config()
        res = copying.run_backup(cfg, planning.all_pairs(cfg), self.r)
        self.assertEqual(res["errors"], {cid: "cloud_offline"})
        self.assertEqual(self.stops(), [])
        self.assertEqual(self.job()["error"]["error"], "cloud_offline")

    def test_vpn_down_then_upload_continues_without_a_new_stop(self):
        cid, key = self.cloud_only({"sys": "daily", "photo": "weekly"})
        self.vpn["state"] = "connected"
        orig = self.r.run

        def run_(cmd, *a, **k):
            if cmd[:2] == ["nft", "-f"]:
                self.vpn["state"] = "disconnected"
            return orig(cmd, *a, **k)
        self.r.run = run_
        cfg = core.load_config()
        with mock.patch.dict(os.environ, {"SLIMHUB_BACKUP_VPN_WAIT": "0.1"}):
            res = copying.run_backup(cfg, planning.all_pairs(cfg), self.r)
        self.assertEqual(res["waiting"], {cid: "vpn"})
        self.assertEqual(self.job()["state"], "done", self.job())                # не ошибка: копия сделана, отправка позже
        self.assertEqual(len(self.stops()), 1)
        with mock.patch.object(planning, "busy", lambda r: None):
            self.assertEqual(b.cmd_tick({}, self.r)["skipped"], "not_due")       # интернет ещё закрыт
            self.vpn["state"] = "connected"
            self.assertIn([cid, "sys"], b.cmd_tick({}, self.r)["ran"])
        self.assertEqual(len(self.stops()), 1)
        self.assertEqual({s["item"] for s in self.snaps(cid)}, {"slim", "app:migrated/immich", "app:migrated/jellyfin", "photo"})
        self.assertNotIn("resume", report.load_status()["dests"][cid])

    def test_partial_upload_is_not_an_error_and_resumes(self):
        cid, key = self.cloud_only({"photo": "weekly"})
        orig = self.r.run

        def slow(cmd, *a, **k):
            if cmd[0] == "timeout" and "backup" in cmd:
                return subprocess.CompletedProcess(cmd, 124, "", "")
            return orig(cmd, *a, **k)
        self.r.run = slow
        self.r.watch = lambda cmd, **k: slow(cmd)                    # большие файлы идут с наблюдением за ходом
        cfg = core.load_config()
        res = copying.run_backup(cfg, planning.all_pairs(cfg), self.r)
        self.assertEqual((res["waiting"], res["errors"]), ({cid: "partial"}, {}))
        self.assertEqual(self.job()["bg"][0]["status"], "skip")     # не ошибка: продолжится сама
        self.r.run = orig
        del self.r.watch
        with mock.patch.object(planning, "busy", lambda r: None):
            self.assertEqual(b.cmd_tick({}, self.r)["ran"], [[cid, "photo"]])

    def test_speed_limit_changes_on_the_fly(self):
        env = core.rc_start()
        rc = json.loads((core.RUN / "rc.json").read_text())
        p = subprocess.Popen(["rclone", "serve", "webdav", "--addr", "127.0.0.1:0", str(self.remote)],
                             env={**os.environ, **env, "RCLONE_BWLIMIT": core.bwlimit({"up": 5, "down": 0})},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    socket.create_connection(("127.0.0.1", rc["port"]), 0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)

            def rate():
                req = urllib.request.Request(f"http://127.0.0.1:{rc['port']}/core/bwlimit", data=b"{}", method="POST",
                                             headers={"Content-Type": "application/json", "Authorization": "Basic " + base64.b64encode(
                                                 f"slimhub:{rc['pass']}".encode()).decode()})
                return json.loads(urllib.request.urlopen(req, timeout=5).read())
            r = rate()                                                          # rclone взял ограничение из окружения: 5 Мбит/с
            self.assertEqual((r["bytesPerSecondTx"], r["bytesPerSecondRx"]), (5 * core.MBIT, -1), r)
            self.assertTrue(core.rc_bwlimit({"up": 0, "down": 20}))
            r = rate()
            self.assertEqual((r["bytesPerSecondTx"], r["bytesPerSecondRx"]), (-1, 20 * core.MBIT), r)
            with self.assertRaises(urllib.error.HTTPError):                     # без пароля пульт не отвечает
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{rc['port']}/core/bwlimit", data=b"{}"), timeout=5)
        finally:
            p.terminate()
            p.wait()
            core.rc_stop()
        self.assertFalse(core.rc_bwlimit({"up": 2, "down": 0}))                    # отправки больше нет

    def test_removing_the_destination_keeps_the_login(self):
        cid, key = self.cloud_only()
        b.cmd_remove({"id": cid}, self.r)
        self.assertEqual([x["id"] for x in c.list_clouds()], [cid])         # вход остаётся в «Хранилищах»
        self.assertEqual(core.load_config()["dests"], [])


if __name__ == "__main__":
    unittest.main()
