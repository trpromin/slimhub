"""Помощник slimhub-files и клиент лаунчера: какие диски показываются, проверка путей, копирование, переводы окна.
Настоящее подключение дисков проверяет tests/integration/files-usb.py (нужен root)."""
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
WEB = Path(__file__).resolve().parents[1] / "slimhub" / "web"

if os.name == "posix":
    from slimhub import files, i18n  # noqa: E402
    from slimhub.backuplib import core, targets  # noqa: E402
    from tests import webfiles  # noqa: E402
    from slimhub import filesctl as f  # noqa: E402

USB = "fs-1234-ABCD"


def usb(name="sdx", parts=(), **over):
    return {"name": name, "path": "/dev/" + name, "type": "disk", "tran": "usb", "vendor": "Samsung", "model": "PSSD T7", "size": 10 ** 12,
            "fstype": None, "uuid": None, "label": None, "mountpoints": [None], "children": list(parts), **over}


def part(name="sdx1", fs="exfat", uuid="1234-ABCD", label="Фото: 2026", mounts=(), **over):
    return {"name": name, "path": "/dev/" + name, "type": "part", "tran": None, "size": 9 * 10 ** 11, "fstype": fs, "uuid": uuid,
            "label": label, "parttype": None, "mountpoints": list(mounts) or [None], **over}


@unittest.skipUnless(os.name == "posix", "помощник работает только на Linux")
class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = Path(os.path.realpath(tmp.name))
        self.media, self.run = t / "media", t / "run"
        for d in ("data/movies", "data/images/immich/upload", "torrents/complete"):
            (self.media / d).mkdir(parents=True)
        self.stick = self.run / "mnt" / USB
        self.stick.mkdir(parents=True)
        (self.run / "job").mkdir()
        self.patch(f.shr, "MEDIA", self.media)
        self.patch(f, "RUN_DIR", self.run)
        self.patch(f, "STATE_DIR", t / "state")
        self.patch(f, "_online", lambda p: None)
        real = os.path.ismount
        self.patch(f.os.path, "ismount", lambda p: str(p) == str(self.stick) or real(p))
        self.tree = [usb(parts=[part(label="SAMSUNG T7")])]
        self.patch(f, "lsblk", lambda: self.tree)
        self.down = self.media / "torrents" / "complete"

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def put(self, rel, text="x", root=None):
        p = (root or self.stick) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def code(self, call, *args):
        with self.assertRaises(f.FileError) as e:
            call(*args)
        return e.exception.code

    def do(self, cmd, **data):
        pl = f.plan(cmd, data)
        job = f.Job(cmd, dest=pl["dest"])
        if pl["disk"]:
            pl["disk"]["dev"] = "/dev/null"
        f.execute(pl, job)
        return f.read_job()


class Disks(Case):
    def test_usb_partition(self):
        d, = f.candidates([usb(parts=[part()])])
        self.assertEqual((d["id"], d["name"], d["disk"], d["busy"]), (USB, "Фото 2026", "sdx", False))

    def test_not_offered(self):
        for why, tree in {
            "не USB": usb(parts=[part()], tran="sata"),
            "система на USB": usb(parts=[part(), part("sdx2", "ext4", "aaaa", mounts=["/"])]),
            "подключён через fstab": usb(parts=[part(mounts=["/mnt/films"])]),
            "раздел EFI": usb(parts=[part(fs="vfat", parttype=f.EFI_PART)]),
            "участник RAID": usb(parts=[part(fs="linux_raid_member")]),
            "нет UUID": usb(parts=[part(uuid=None)]),
        }.items():
            self.assertEqual(f.candidates([tree]), [], why)

    def test_own_mount_is_not_foreign_and_backup_is_busy(self):
        self.assertFalse(f.candidates([usb(parts=[part(mounts=[str(self.stick)])])])[0]["busy"])
        self.assertTrue(f.candidates([usb(parts=[part(mounts=["/run/slimhub-backup/mnt/x"])])])[0]["busy"])

    def test_names(self):
        self.assertEqual(f.disk_name(None, "Kingston ", "DataTraveler"), "Kingston DataTraveler")
        self.assertEqual(f.disk_name("../..", "", ""), "USB")
        self.assertEqual(f.disk_name("slimhub-backup", "", ""), "slimhub-backup_")

    def test_backup_refuses_storage_disk(self):
        """«Хранилища» держат диск подключённым только для чтения: копия туда не запишется, и место это не её."""
        node = {"name": "sdx1", "path": "/dev/sdx1", "type": "part", "tran": "usb", "fstype": "ext4", "uuid": "aaaa", "size": 1,
                "mountpoints": ["/run/slimhub-storage/disk/aaaa", "/run/slimhub-storage/lib/lib-00000001"]}
        c, = targets.candidates([node])
        self.assertIsNone(c["mount"])
        with self.assertRaises(core.BackupError) as e:
            targets.Mounted("fs-aaaa", mock.Mock(), [c]).__enter__()
        self.assertEqual(e.exception.code, "dest_storage")

    def test_backup_ignores_viewer_mount(self):
        """Диск открыт в «Файлах» только для чтения: копия не должна писать в это подключение."""
        node = {"name": "sdx1", "path": "/dev/sdx1", "type": "part", "tran": "usb", "fstype": "ext4", "uuid": "aaaa", "size": 1,
                "mountpoints": [targets.FILES_MNT + "fs-aaaa"]}
        c, = targets.candidates([node])
        self.assertIsNone(c["mount"])
        self.assertEqual(c["viewed"], [targets.FILES_MNT + "fs-aaaa"])
        run = mock.Mock(run=mock.Mock(return_value=mock.Mock(returncode=32)))
        with self.assertRaises(core.BackupError) as e:
            targets.Mounted("fs-aaaa", run, [c]).__enter__()
        self.assertEqual(e.exception.code, "dest_viewed")


class Paths(Case):
    def test_cannot_leave_place(self):
        os.symlink("/etc", self.stick / "link")
        for bad in (["..", "x"], ["a/b"], [""], ["."], "DCIM", None, [1]):
            self.assertEqual(self.code(f.resolve, USB, bad), "bad_args", bad)
        self.assertEqual(self.code(f.resolve, USB, ["link"]), "path_missing")
        self.assertEqual(self.code(f.resolve, "../../etc", []), "bad_args")
        self.assertEqual(self.code(f.resolve, "fs-other", []), "disk_gone")

    def test_list_hides_links_and_junk(self):
        self.put("IMG_10.JPG"), self.put("IMG_9.heic"), self.put("DCIM/1.mkv"), self.put(".hidden"), self.put("$RECYCLE.BIN/x")
        os.symlink("/etc/passwd", self.stick / "passwd")
        r = f.listdir(USB, [])
        self.assertEqual([(i["name"], i["kind"]) for i in r["items"]], [("DCIM", "dir"), ("IMG_9.heic", "no"), ("IMG_10.JPG", "photo")])
        self.assertTrue(r["ro"])
        self.assertEqual(f.folder_info(USB, ["DCIM"])["kinds"], {"video": 1})

    def test_protected_folders(self):
        self.put("a.jpg", root=self.media / "data/images/immich/upload")
        self.put("film.mkv", root=self.media / "data/movies")
        for cmd in ("delete", "move"):
            dest = {"place": "downloads", "path": []}
            self.assertEqual(self.code(f.plan, cmd, {"place": "media", "path": ["images", "immich", "upload"], "names": ["a.jpg"], "dest": dest}), "read_only")
            self.assertEqual(self.code(f.plan, cmd, {"place": "media", "path": [], "names": ["movies"], "dest": dest}), "read_only")
            self.assertEqual(self.code(f.plan, cmd, {"place": "media", "path": [], "names": ["images"], "dest": dest}), "read_only")
        self.put("x.txt", root=self.down)
        for path in (["images", "immich"], []):
            self.assertEqual(self.code(f.plan, "copy", {"place": "downloads", "path": [], "names": ["x.txt"], "dest": {"place": "media", "path": path}}), "read_only")

    def test_usb_is_never_changed(self):
        self.put("a.txt")
        for cmd in ("delete", "move"):
            self.assertEqual(self.code(f.plan, cmd, {"place": USB, "path": [], "names": ["a.txt"]}), "read_only")
        self.assertEqual(self.code(f.rename, {"place": USB, "path": [], "name": "a.txt", "to": "b.txt"}), "read_only")


class SecondArray(Case):
    """Дополнительный массив /srv/raid2 — такое же место на сервере, как «Медиатека»."""

    def setUp(self):
        super().setUp()
        self.srv = self.media.parent / "srv"
        self.put("movies/a.mkv", "a", self.srv / "raid2")
        self.patch(f, "EXTRA_DIR", self.srv)
        self.patch(f.shr, "_fstab_mounts", lambda: [self.srv / "raid2", self.srv / "raid3", self.srv / "чужое"])
        before = f.os.path.ismount
        self.patch(f.os.path, "ismount", lambda p: str(p) == str(self.srv / "raid2") or before(p))

    def test_place(self):
        self.assertEqual(f.extra_places(), ["raid2"])
        r = f.listdir("raid2", [])
        self.assertEqual(([i["name"] for i in r["items"]], r["ro"]), (["movies"], False))
        self.assertEqual(self.code(f.listdir, "raid3", []), "media_offline")          # не подключён
        for bad in ("raid2/..", "raid", "raid999"):
            self.assertRaises(f.FileError, f.listdir, bad, [])

    def test_move_between_arrays(self):
        self.put("data/movies/b.mkv", "b", self.media)
        self.assertEqual(self.do("move", place="media", path=["movies"], names=["b.mkv"], dest={"place": "raid2", "path": ["movies"]})["state"], "done")
        self.assertEqual((self.srv / "raid2/movies/b.mkv").read_text(), "b")
        self.assertFalse((self.media / "data/movies/b.mkv").exists())
        self.assertEqual(self.do("copy", place="raid2", path=["movies"], names=["a.mkv"], dest={"place": "raid2", "path": []})["state"], "done")
        self.assertTrue((self.srv / "raid2/a.mkv").is_file())


class Copy(Case):
    def test_structure_is_kept_under_disk_name(self):
        self.put("DCIM/100/a.jpg", "a"), self.put("DCIM/b.jpg", "bb"), self.put("DCIM/.cfg", "c"), self.put("top.txt", "t")
        os.utime(self.stick / "DCIM/b.jpg", (1000, 1000))
        j = self.do("copy", place=USB, path=["DCIM", "100"], names=["a.jpg"])
        self.assertEqual((j["state"], j["dest"]), ("done", {"place": "downloads", "path": ["SAMSUNG T7", "DCIM", "100"]}))
        self.assertEqual((self.down / "SAMSUNG T7/DCIM/100/a.jpg").read_text(), "a")
        j = self.do("copy", place=USB, path=[], names=None)          # весь диск: имеющееся пропускается, остальное добавляется
        self.assertEqual((j["state"], j["files"], j["skipped"], j["failed"]), ("done", 3, 1, 0))
        self.assertEqual(j["done"], j["total"])
        got = sorted(str(p.relative_to(self.down)) for p in self.down.rglob("*") if p.is_file())
        self.assertEqual(got, ["SAMSUNG T7/DCIM/.cfg", "SAMSUNG T7/DCIM/100/a.jpg", "SAMSUNG T7/DCIM/b.jpg", "SAMSUNG T7/top.txt"])
        self.assertEqual(int((self.down / "SAMSUNG T7/DCIM/b.jpg").stat().st_mtime), 1000)

    def test_dest_from_request_is_ignored_for_usb(self):
        self.put("a.txt")
        j = self.do("copy", place=USB, path=[], names=["a.txt"], dest={"place": "media", "path": ["movies"]})
        self.assertEqual(j["dest"]["path"], ["SAMSUNG T7"])
        self.assertFalse((self.media / "data/movies/a.txt").exists())

    def test_existing_file_is_not_overwritten(self):
        self.put("a.txt", "newer"), self.put("SAMSUNG T7/a.txt", "old", self.down)
        j = self.do("copy", place=USB, path=[], names=["a.txt"])
        self.assertEqual((j["state"], j["skipped"], j.get("conflicts")), ("done", 0, 1))
        self.assertEqual((self.down / "SAMSUNG T7/a.txt").read_text(), "old")

    def test_no_space(self):
        self.put("a.txt", "12345")
        self.patch(f, "space", lambda p: (4, 100))
        j = self.do("copy", place=USB, path=[], names=None)
        self.assertEqual((j["state"], j["error"]["error"], j["error"]["need"]), ("error", "no_space", 5))
        self.assertEqual(list(self.down.rglob("*")), [])

    def test_cancel_leaves_no_partial_file(self):
        self.put("a.txt", "12345")
        real = f.Job.tick

        def tick(job, force=False):
            if job.data["done"]:
                (self.run / "cancel").touch()
            real(job, force)
        self.patch(f.Job, "tick", tick)
        self.assertEqual(self.do("copy", place=USB, path=[], names=None)["state"], "cancelled")
        self.assertEqual([p for p in self.down.rglob("*") if p.is_file()], [])

    def test_unreadable_and_unplugged(self):
        self.put("a.txt"), self.put("b.txt")
        real = f.copy_file

        def broken(src, *a):
            if src.name == "a.txt":
                raise OSError(5, "I/O error")
            real(src, *a)
        self.patch(f, "copy_file", broken)
        j = self.do("copy", place=USB, path=[], names=None)
        self.assertEqual((j["state"], j["failed"], j["files"]), ("done", 1, 1))
        pl = f.plan("copy", {"place": USB, "path": [], "names": None})
        pl["disk"]["dev"] = "/dev/нет-такого"
        (self.down / "SAMSUNG T7/b.txt").unlink()
        f.execute(pl, f.Job("copy"))
        self.assertEqual(f.read_job()["error"]["error"], "disk_gone")

    def test_server_files(self):
        self.put("D/film.mkv", "f", self.down)
        os.chmod(self.down / "D/film.mkv", 0o640)
        j = self.do("move", place="downloads", path=["D"], names=["film.mkv"], dest={"place": "media", "path": ["movies"]})
        self.assertEqual(j["state"], "done")
        self.assertTrue((self.media / "data/movies/film.mkv").is_file())
        self.assertEqual(self.code(f.plan, "copy", {"place": "downloads", "path": [], "names": ["D"], "dest": {"place": "downloads", "path": ["D"]}}), "same_place")
        self.assertEqual(f.rename({"place": "downloads", "path": [], "name": "D", "to": " Отпуск "})["name"], "Отпуск")
        for bad in (".x", "a/b", "..", ""):
            self.assertIn(self.code(f.rename, {"place": "downloads", "path": [], "name": "Отпуск", "to": bad}), ("bad_name", "bad_args"))
        self.assertEqual(self.do("delete", place="downloads", path=[], names=["Отпуск"])["state"], "done")
        self.assertEqual(list(self.down.iterdir()), [])

    def test_move_to_other_filesystem(self):
        self.put("D/a.txt", "a", self.down)
        self.patch(f.os, "rename", mock.Mock(side_effect=OSError(18, "EXDEV")))
        self.do("move", place="downloads", path=[], names=["D"], dest={"place": "media", "path": ["movies"]})
        self.assertEqual((self.media / "data/movies/D/a.txt").read_text(), "a")
        self.assertFalse((self.down / "D").exists())


class Conflicts(Case):
    def setUp(self):
        super().setUp()
        self.put("DCIM/a.jpg", "new a"), self.put("DCIM/b.jpg", "new b"), self.put("DCIM/c.jpg", "same"), self.put("DCIM/d.jpg", "d")
        self.put("SAMSUNG T7/DCIM/a.jpg", "old", self.down), self.put("SAMSUNG T7/DCIM/b.jpg", "old", self.down)
        same = self.put("SAMSUNG T7/DCIM/c.jpg", "same", self.down)
        for p in (same, self.stick / "DCIM/c.jpg"):
            os.utime(p, (1000, 1000))
        self.dir = self.down / "SAMSUNG T7/DCIM"

    def resolve(self, **pick):
        b = f.pending().batches()[0]
        keep, work = f.resolve_plan({"picks": [{"id": b["id"], **pick}]})
        for x, numbers in keep:
            f.pending().settle(x["id"], numbers)
        if work:
            f.resolve_run(work, f.Job("resolve"))
        return f.read_job()

    def test_user_decides(self):
        j = self.do("copy", place=USB, path=[], names=None)
        self.assertEqual((j["state"], j["files"], j["skipped"], j["conflicts"]), ("done", 1, 1, 2))   # c.jpg тот же: не спрашиваем
        self.assertEqual((self.dir / "a.jpg").read_text(), "old")
        self.patch(files, "PENDING", f.pending())
        self.assertEqual(files.Watch().hint()["conflicts"], 2)
        b, = f.pending().batches()
        self.assertEqual([(x["rel"], x["old"]["size"], x["new"]["size"]) for x in b["items"]], [("DCIM/a.jpg", 3, 5), ("DCIM/b.jpg", 3, 5)])
        j = self.resolve(choices={"0": "replace"})
        self.assertEqual((j["state"], j["files"], j["conflicts"]), ("done", 1, 1))
        self.assertEqual((self.dir / "a.jpg").read_text(), "new a")
        self.assertEqual((self.dir / "b.jpg").read_text(), "old")                                     # о нём ещё не решили
        self.resolve(all="both")
        self.assertEqual(((self.dir / "b.jpg").read_text(), (self.dir / "b (2).jpg").read_text()), ("old", "new b"))
        self.assertEqual(f.pending().count(), 0)

    def test_disk_must_be_there(self):
        self.do("copy", place=USB, path=[], names=None)
        self.patch(files, "PENDING", f.pending())
        b = f.pending().batches()[0]
        self.tree = []
        r = files.call({}, "resolve", {"picks": [{"id": b["id"], "all": "replace"}]})
        self.assertEqual(r["code"], "disk_needed")
        self.assertIn("SAMSUNG T7", r["error"])
        calls = []
        self.patch(files, "_sudo", lambda c, a, d: calls.append(a) or {"ok": True})
        files.call({}, "resolve", {"picks": [{"id": b["id"], "all": "keep"}]})                        # отказаться можно и без диска
        self.tree = [usb(parts=[part()])]
        files.call({}, "resolve", {"picks": [{"id": b["id"], "all": "replace"}]})
        self.assertEqual(calls, ["resolve", "open", "resolve"])

    def test_move_merges_folders_and_asks(self):
        self.put("Кино/film.mkv", "new", self.down), self.put("Кино/extra.mkv", "e", self.down)
        self.put("data/movies/Кино/film.mkv", "old", self.media)
        j = self.do("move", place="downloads", path=[], names=["Кино"], dest={"place": "media", "path": ["movies"]})
        self.assertEqual((j["state"], j["conflicts"]), ("done", 1))
        there = self.media / "data/movies/Кино"
        self.assertEqual(((there / "film.mkv").read_text(), (there / "extra.mkv").read_text()), ("old", "e"))
        self.assertTrue((self.down / "Кино/film.mkv").exists())
        self.assertEqual(self.resolve(all="replace")["state"], "done")
        self.assertEqual((there / "film.mkv").read_text(), "new")
        self.assertFalse((self.down / "Кино").exists())

    def test_link_does_not_give_the_file_away(self):
        """Каталог хода операции принадлежит пользователю: по его ссылке root не должен менять владельца чужого файла."""
        victim = self.run / "victim"
        victim.write_text("x")
        os.symlink(victim, f.job_file())
        got = []
        me = mock.Mock(pw_uid=1234, pw_gid=1234, pw_name="tv")
        self.patch(f.shr, "media_owner", lambda: "tv")
        self.patch(f.pwd, "getpwnam", lambda n: me)
        self.patch(f.os, "chown", lambda p, u, g, follow_symlinks=True: got.append((os.path.basename(p), follow_symlinks)))
        for name in ("initgroups", "setgid", "setuid", "chdir"):
            self.patch(f.os, name, lambda *a: None)
        old = os.umask(0o022)
        try:
            f.become_owner()
        finally:
            os.umask(old)
        self.assertIn(("job.json", False), got)


class Client(Case):
    def test_watch(self):
        cfg, w, calls = {}, files.Watch(), []
        self.patch(files, "installed", lambda c: True)
        self.patch(f, "usb_present", lambda: True)
        self.patch(f, "mounted_ids", lambda: [])
        res = {"ok": True, "used": 5, "total": 10, "backup": False}
        self.patch(files, "_sudo", lambda c, a, d: calls.append((a, d["id"])) or res)
        run = lambda fn, *a: fn(*a)
        w.tick(cfg, run)
        self.assertEqual([d["name"] for d in w.hint()["disks"]], ["SAMSUNG T7"])
        w.tick(cfg, run)
        self.assertEqual(calls, [("probe", USB)])                    # проверка — один раз
        self.tree = []
        w.tick(cfg, run)
        self.assertEqual(w.hint()["disks"], [])
        self.tree, res["backup"] = [usb(parts=[part()])], True       # диск с резервной копией не показывается
        w.tick(cfg, run)
        self.assertEqual(w.hint()["disks"], [])

    def test_errors_have_texts(self):
        src = (WEB.parent / "filesctl.py").read_text(encoding="utf-8") + (WEB.parent / "files.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'(?:FileError|_fail)\("(\w+)"', src)) | {"interrupted", "no_mpv", "no_owner"}
        for lang in ("ru", "en", "de"):
            cat = json.loads((WEB.parent / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual([c for c in codes if "files.err." + c not in cat], [], lang)
        i18n.set_language("ru")
        self.assertIn("2,5 ГБ", files.message({"error": "no_space", "need": 2.5e9, "free": 0}))

    def test_positions(self):
        self.patch(files.config, "state_dir", lambda: self.run)
        p = files.Play()
        p.remember("a", 100, 1000, False)
        self.assertEqual(p.positions(), {"a": 100})
        p.remember("a", 990, 1000, False)                            # досмотрено
        self.assertEqual(p.positions(), {})

    def test_window_is_translated(self):
        i18n_js = webfiles.read(webfiles.dictionary_files())
        text = "".join((WEB / n).read_text(encoding="utf-8") for n in ("files.js", "conflicts.js"))
        for key in set(re.findall(r"\bT\('([^']+)'", text)):
            self.assertGreaterEqual(i18n_js.count(f"'{key}':") + i18n_js.count(f'"{key}":'), 2, key)


class Files(unittest.TestCase):
    def test_sudoers_match_helper(self):
        root = WEB.parents[1]
        rules = set(re.findall(r"/usr/local/sbin/slimhub-files ([a-z]+)", (root / "system/files/sudoers").read_text(encoding="utf-8")))
        self.assertEqual(rules, {*f.DISK_CMDS, "copy", "move", "delete", "rename", "cancel", "resolve"})
        self.assertTrue((root / "system/files/slimhub-files").stat().st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
