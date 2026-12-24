"""Помощник slimhub-shares и клиент лаунчера: проверки ввода, smb.conf, состояние, корзина.
Samba, учётные записи и службы подменены; настоящую Samba проверяет tests/integration/shares-samba.sh."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if os.name == "posix":
    import grp
    import pwd

    from slimhub import i18n, shares  # noqa: E402
    from slimhub import sharesctl as s  # noqa: E402


@unittest.skipUnless(os.name == "posix", "помощник работает только на Linux")
class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = Path(os.path.realpath(tmp.name))
        self.media, self.disks = t / "media", t / "disks"
        (self.media / "data" / "images" / "immich").mkdir(parents=True)
        (self.media / "data" / "movies").mkdir()
        self.disks.mkdir()
        self.owner = pwd.getpwuid(os.getuid()).pw_name
        for name, value in (("MEDIA", self.media), ("ROOTS", [self.disks]), ("STATE_DIR", t / "state"), ("RUN_DIR", t / "run"),
                            ("SMB_CONF", t / "smb.conf"), ("AVAHI_FILE", t / "avahi.service"), ("SYSTEMD", t / "none"),
                            ("media_owner", lambda: self.owner)):
            p = mock.patch.object(s, name, value)
            p.start()
            self.addCleanup(p.stop)

    def state(self, **over):
        st = {"on": True, "configured": True, "owner": self.owner, "opts": dict(s.DEFAULT_OPTS),
              "users": [{"name": "anna", "created": True}, {"name": "max", "created": True}],
              "shares": [{"id": "s1", "name": "Фильмы", "path": str(self.media / "data" / "movies"), "trash": True,
                          "access": {"anna": "rw", "max": "no"}}]}
        st.update(over)
        return st

    def code(self, call, *args):
        with self.assertRaises(s.ShareError) as e:
            call(*args)
        return e.exception.code


class Validation(Case):
    def test_names_and_passwords(self):
        self.assertEqual(s.check_user_name("anna-2"), "anna-2")
        for bad in ("Anna", "1a", "a", "a b", "root;rm", "", None):
            self.assertEqual(self.code(s.check_user_name, bad), "bad_user", bad)
        s.check_password('violin copper "meadow"')
        for bad in ("short", "a" * 128, "line\nbreak-12345", None):
            self.assertEqual(self.code(s.check_password, bad), "bad_password")
        self.assertEqual(s.check_share_name("  Фото и видео (Immich) "), "Фото и видео (Immich)")
        for bad in ("", "global", "homes", "a/b", "a]b", "a%b", ".x", "x.", "a" * 61):
            self.assertEqual(self.code(s.check_share_name, bad), "bad_name", bad)
        for bad in ("..", ".hidden", "a/b", "a%U", "slimhub-backup"):
            self.assertEqual(self.code(s.check_folder_name, bad), "bad_name", bad)

    def test_forbidden_folders(self):
        for path, why in ((self.media, "root"), (self.disks, "root"), (Path("/etc"), "root"), (Path("/"), "root"),
                          (self.media / "data", "immich"), (self.media / "data" / "images", "immich"),
                          (self.media / "slimhub-backup", "backup"), (self.media / ".trash", "hidden")):
            self.assertEqual(s.refuse_reason(path), why, path)
        self.assertIsNone(s.refuse_reason(self.media / "data" / "movies"))
        self.assertIsNone(s.refuse_reason(s.immich_dir()))
        self.assertTrue(s.read_only_path(s.immich_dir() / "library"))
        (self.disks / "usb" / "slimhub-backup").mkdir(parents=True)
        self.assertEqual(s.refuse_reason(self.disks / "usb"), "backup")

    def test_links_and_traversal_do_not_escape(self):
        (self.media / "out").symlink_to("/etc")
        self.assertEqual(self.code(s.check_path, str(self.media / "out")), "path_missing")
        self.assertEqual(self.code(s.check_path, str(self.media / "data" / ".." / "..")), "path_root")
        self.assertEqual(self.code(s.listdir, str(self.media / "out")), "path_missing")
        self.assertEqual(self.code(s.listdir, "/etc"), "path_missing")
        self.assertNotIn("out", [d["name"] for d in s.listdir(str(self.media))["dirs"]])

    def test_make_dirs(self):
        s.make_dirs(self.media / "a" / "b", self.owner)
        self.assertTrue((self.media / "a" / "b").is_dir())
        (self.media / "link").symlink_to(self.disks)
        self.assertEqual(self.code(s.make_dirs, self.media / "link" / "x", self.owner), "path_missing")
        self.assertFalse((self.disks / "x").exists())

    def test_listdir(self):
        (self.disks / "USB").mkdir()
        top = s.listdir("")
        self.assertEqual([d.get("kind") for d in top["dirs"]], ["media", "disk"])
        data = s.listdir(str(self.media / "data"))
        self.assertEqual((data["reason"], data["up"], data["ro"]), ("immich", str(self.media), False))
        self.assertTrue(s.listdir(str(s.immich_dir()))["ro"])


class Config(Case):
    def conf(self, **over):
        return s.render_conf(self.state(**over), self.owner)

    def test_global(self):
        c = self.conf()
        self.assertIn("server min protocol = SMB3_00", c)
        self.assertIn("map to guest = never", c)
        self.assertIn("hosts deny = 0.0.0.0/0 ::/0", c)
        old = self.conf(opts={"discover": True, "smb2": True, "encrypt": True})
        self.assertIn("server min protocol = SMB2_02", old)
        self.assertIn("server smb encrypt = default", old)

    def test_share_rights_and_trash(self):
        c = self.conf()
        self.assertIn("[Фильмы]", c)
        self.assertIn("valid users = anna", c)
        self.assertIn("write list = anna", c)
        self.assertIn(f"force user = {self.owner}", c)
        self.assertIn(f"force group = {grp.getgrgid(pwd.getpwnam(self.owner).pw_gid).gr_name}", c)
        self.assertIn("vfs objects = recycle", c)

    def test_share_without_users_or_folder_is_closed(self):
        closed = self.state()
        closed["shares"][0]["access"] = {"anna": "no"}
        gone = self.state()
        gone["shares"][0]["path"] = str(self.media / "gone")
        for st in (closed, gone):
            c = s.render_conf(st, self.owner)
            self.assertIn("available = no", c)
            self.assertNotIn("valid users", c)

    def test_immich_is_view_only(self):
        st = self.state()
        st["shares"][0].update(path=str(s.immich_dir()), access={"anna": "rw"})
        c = s.render_conf(st, self.owner)
        self.assertIn("valid users = anna", c)
        self.assertNotIn("write list", c)
        self.assertNotIn("recycle", c)

    def test_foreign_config(self):
        self.assertFalse(s.foreign_config())
        s.SMB_CONF.write_text("[global]\n[printers]\n")
        self.assertFalse(s.foreign_config())
        s.SMB_CONF.write_text("[global]\n[files]\n path = /srv\n")
        self.assertTrue(s.foreign_config())
        s.SMB_CONF.write_text(s.MARK + "\n[files]\n")
        self.assertFalse(s.foreign_config())


class Runner(object):
    def __init__(self):
        self.calls = []

    def run(self, cmd, check=True, timeout=0, input=None):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")


class Actions(Case):
    def setUp(self):
        super().setUp()
        s.save_state(self.state())
        self.runner = Runner()

    def share(self, **over):
        data = {"id": "s1", "name": "Кино", "trash": True, "access": {"anna": "rw", "max": "ro"}}
        data.update(over)
        s.share_save(self.runner, data)
        return s.load_state()["shares"]

    def test_rename_closes_old_sessions(self):
        self.assertEqual(self.share()[0]["name"], "Кино")
        self.assertIn(["smbcontrol", "-s", str(s.SMB_CONF), "smbd", "close-share", "Фильмы"], self.runner.calls)
        self.assertIn("[Кино]", s.SMB_CONF.read_text())

    def test_new_share(self):
        (self.disks / "USB").mkdir()
        got = self.share(id=None, path=str(self.disks / "USB"))
        self.assertEqual([x["id"] for x in got], ["s1", "s2"])
        self.assertEqual(self.code(s.share_save, self.runner, {"name": "кино", "path": str(self.media / "data" / "movies"),
                                                              "access": {}}), "name_taken")
        self.assertEqual(self.code(s.share_save, self.runner, {"name": "Ещё", "path": str(self.disks / "USB"), "access": {}}),
                         "path_taken")

    def test_unknown_user_or_right(self):
        for access in ({"eve": "rw"}, {"anna": "admin"}, None):
            self.assertEqual(self.code(s.share_save, self.runner, {"id": "s1", "name": "Кино", "access": access}), "bad_args")

    def test_last_user_stays(self):
        with mock.patch.object(s, "account", lambda n: None):
            s.user_del(self.runner, {"name": "max"})
            self.assertEqual(self.code(s.user_del, self.runner, {"name": "anna"}), "last_user")
        self.assertEqual(s.load_state()["shares"][0]["access"], {"anna": "rw"})

    def test_only_created_system_accounts_are_removed(self):
        def acc(uid):
            return lambda n: mock.Mock(pw_uid=uid)
        for created, uid, removed in ((True, 998, True), (False, 998, False), (True, 1000, False)):
            runner = Runner()
            with mock.patch.object(s, "account", acc(uid)):
                s.drop_user(runner, {"name": "anna", "created": created})
            self.assertEqual(["userdel", "anna"] in runner.calls, removed, (created, uid))

    def test_system_account_names_are_refused(self):
        with mock.patch.object(s, "account", lambda n: mock.Mock(pw_uid=1)):
            self.assertEqual(self.code(s.check_account, "daemon", {"users": []}), "user_taken")

    def test_encryption_needs_smb3(self):
        s.set_opts(self.runner, {"smb2": True})
        self.assertEqual(self.code(s.set_opts, self.runner, {"encrypt": True}), "encrypt_smb2")

    def test_setup_is_planned_before_any_change(self):
        s.state_file().unlink()
        ok = {"user": "anna", "pass": "maple-orbit-12", "presets": [{"id": "photo", "name": "Фото"}, {"id": "movies", "name": "Фильмы"}]}
        with mock.patch.object(s, "samba_installed", lambda: True), mock.patch.object(s, "recycle_installed", lambda: True), \
                mock.patch.object(s, "account", lambda n: None):
            st, name, _ = s.plan_setup(ok)
            self.assertEqual([x["access"][name] for x in st["shares"]], ["ro", "rw"])
            self.assertEqual(self.code(s.plan_setup, {**ok, "presets": []}), "bad_args")
            self.assertEqual(self.code(s.plan_setup, {**ok, "presets": [{"id": "etc", "name": "x"}]}), "bad_args")
        with mock.patch.object(s, "recycle_installed", lambda: False):
            self.assertEqual(self.code(s.plan_setup, ok), "samba_missing")
        self.assertFalse(s.state_file().exists())
        self.assertFalse(s.SMB_CONF.exists())


class Trash(Case):
    def test_old_files_are_removed_and_links_not_followed(self):
        share = self.media / "data" / "movies"
        top = share / s.TRASH_DIR / "anna" / "sub"
        top.mkdir(parents=True)
        old, new, outside = top / "old.mkv", top / "new.mkv", self.media / "keep.txt"
        for f in (old, new, outside):
            f.write_text("x")
        past = time.time() - (s.TRASH_DAYS + 1) * 86400
        os.utime(old, (past, past))
        os.utime(outside, (past, past))
        (top / "link").symlink_to(outside)
        s.clean_trash(share)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertTrue(outside.exists())


class Client(Case):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language, i18n.get_language())

    def test_messages(self):
        i18n.set_language("ru")
        self.assertIn("8", shares.message({"error": "bad_password", "min": 8}))
        self.assertIn("nonsense", shares.message({"error": "nonsense"}))

    def test_every_error_code_has_a_text(self):
        import re
        source = Path(s.__file__).read_text(encoding="utf-8")
        codes = set(re.findall(r'ShareError\("([a-z0-9_]+)"', source)) | {"path_root", "path_immich", "path_backup", "path_hidden"}
        codes.discard("path_")
        for lang in ("ru", "en", "de"):
            i18n.set_language(lang)
            for code in codes:
                self.assertNotEqual(i18n.t("shares.err." + code), "shares.err." + code, (lang, code))

    def test_job_of_a_dead_helper_is_an_error(self):
        s.Job(s.SETUP_STEPS)
        j = shares.job()
        self.assertEqual((j["state"], j["error"]["error"]), ("error", "interrupted"))
        self.assertTrue(j["message"])

    def test_scan_and_hint(self):
        s.save_state(self.state(on=False))
        r = shares.scan({"helper": "/nonexistent"})
        self.assertFalse(r["installed"])
        self.assertEqual(r["users"], ["anna", "max"])
        self.assertEqual([p["id"] for p in r["presets"]], ["share", "movies", "tv", "music", "photo", "down"])
        self.assertEqual(shares.hint(), {"on": False, "configured": True, "count": 1})

    def test_bad_requests(self):
        cfg = {"helper": "/nonexistent"}
        self.assertEqual(shares.call(cfg, "power", {"on": True})["code"], "not_installed")
        self.assertEqual(shares.call(cfg, "apply")["code"], "bad_args")
        self.assertEqual(shares.call(cfg, "phone-start", {"user": "../x"})["code"], "bad_args")
        self.assertEqual(shares.call(cfg, "phone-poll")["state"], "expired")


if __name__ == "__main__":
    unittest.main()
