"""Тесты мастера RAID (slimhub/raidctl.py): выбор дисков, разбор /sys, команды создания и замены без реальных дисков.
Запуск: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import raid, raidctl  # noqa: E402

GB = 10 ** 9


def disk(name, size=1000 * GB, children=None, **kw):
    d = {"name": name, "path": "/dev/" + name, "type": "disk", "size": size, "model": "TOSHIBA MQ01", "serial": "S-" + name,
         "tran": "sata", "rota": True, "rm": False, "ro": False, "fstype": None, "mountpoints": [None], "children": children or []}
    d.update(kw)
    return d


def part(name, fstype=None, mounts=None, size=100 * GB, children=None):
    return {"name": name, "path": "/dev/" + name, "type": "part", "size": size, "fstype": fstype,
            "mountpoints": mounts or [None], "children": children or []}


def by_name(tree):
    return {d["name"]: d for d in raidctl.analyze_disks(tree)}


class FakeRunner(raidctl.Runner):
    """Записывает команды и отвечает как настоящие mdadm/blkid."""

    def __init__(self, fail_on=None, rsync_rc=(), stubborn=False):
        super().__init__()
        self.calls = []
        self.fail_on = fail_on
        self.active = set(raidctl.APPS)                  # работающие службы
        self.rsync_rc = list(rsync_rc)
        self.stubborn = stubborn                         # службы не останавливаются
        self.hook = None

    def run(self, cmd, check=True, timeout=600.0, quiet_fail=False):
        self.calls.append(cmd)
        out = ""
        if cmd[0] == "blkid":
            out = "1234-ABCD\n"
        elif cmd[:2] == ["mdadm", "--detail"]:
            out = "ARRAY /dev/md0 metadata=1.2 name=slimhub:0 UUID=aaaa:bbbb:cccc:dddd\n"
        elif cmd[:2] == ["systemctl", "is-active"]:
            out = "active\n" if cmd[2] in self.active else "inactive\n"
        elif cmd[:2] == ["systemctl", "stop"] and not self.stubborn:
            self.active -= set(cmd[2:])
        elif cmd[:2] == ["systemctl", "start"]:
            self.active |= set(cmd[2:])
        elif cmd[0] == "rsync" and self.rsync_rc:
            return subprocess.CompletedProcess(cmd, self.rsync_rc.pop(0), stdout="", stderr="")
        if self.hook:
            self.hook(cmd)
        if self.fail_on and cmd[0] == self.fail_on:
            raise raidctl.RaidError("command_failed", command=cmd[0], rc=1, output="boom")
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")


class DiskSelectionTest(unittest.TestCase):
    def test_free_disk_is_eligible(self):
        d = by_name([disk("sdb")])["sdb"]
        self.assertTrue(d["eligible"])
        self.assertEqual((d["reason"], d["has_data"]), (None, []))

    def test_system_disk_and_mounted_are_rejected(self):
        tree = [disk("sdc", children=[part("sdc1", "vfat", ["/boot/efi"]), part("sdc3", "LVM2_member", children=[
            {"name": "vg-root", "path": "/dev/mapper/vg-root", "type": "lvm", "size": 1, "fstype": "ext4", "mountpoints": ["/"], "children": []}])])]
        d = by_name(tree)["sdc"]
        self.assertEqual((d["eligible"], d["reason"]), (False, "mounted"))

    def test_active_array_member_is_rejected(self):
        tree = [disk("sda", children=[{"name": "md0", "path": "/dev/md0", "type": "raid1", "size": 1, "fstype": "ext4",
                                       "mountpoints": [None], "children": []}])]
        self.assertEqual(by_name(tree)["sda"]["reason"], "md_member")

    def test_other_reasons(self):
        tree = [disk("sdd", tran="usb"), disk("sde", ro=True), disk("sdf", size=2 * GB),
                disk("sdg", fstype="swap"), disk("sdh", fstype="zfs_member")]
        r = {n: d["reason"] for n, d in by_name(tree).items()}
        self.assertEqual(r, {"sdd": "usb", "sde": "readonly", "sdf": "too_small", "sdg": "swap", "sdh": "zfs"})

    def test_disk_with_data_is_eligible_but_flagged(self):
        d = by_name([disk("sdb", children=[part("sdb1", "ntfs"), part("sdb2")])])["sdb"]
        self.assertTrue(d["eligible"])
        self.assertEqual(d["has_data"], ["ntfs", "partition"])
        self.assertEqual(d["partitions"], ["/dev/sdb1", "/dev/sdb2"])

    def test_stale_raid_signature_is_data(self):
        d = by_name([disk("sdb", fstype="linux_raid_member")])["sdb"]
        self.assertEqual((d["eligible"], d["has_data"]), (True, ["linux_raid_member"]))

    def test_every_disk_of_a_mounted_btrfs_is_busy(self):
        tree = [disk("sdb", fstype="btrfs", uuid="b1", mountpoints=["/srv/x"]), disk("sdc", fstype="btrfs", uuid="b1"),
                disk("sdd", children=[dict(part("sdd1", "btrfs"), uuid="b1")]), disk("sde", fstype="btrfs", uuid="b2")]
        self.assertEqual({n: d["reason"] for n, d in by_name(tree).items()}, {"sdb": "mounted", "sdc": "mounted", "sdd": "mounted", "sde": None})

    def test_non_disks_are_ignored(self):
        tree = [{"name": "loop0", "type": "loop", "size": 100 * GB}, {"name": "sr0", "type": "rom", "size": GB}, disk("sdb")]
        self.assertEqual(list(by_name(tree)), ["sdb"])


class MathTest(unittest.TestCase):
    def test_capacity_and_tolerance(self):
        s = [1000, 1000, 1000, 1000]
        self.assertEqual([raidctl.capacity(l, s) for l in "1 5 6 10".split()], [1000, 3000, 2000, 2000])
        self.assertEqual(raidctl.capacity("5", [2000, 1000, 1000]), 2000)       # ограничивает самый маленький
        self.assertEqual([raidctl.fault_tolerance(l, 4) for l in "1 5 6 10".split()], [3, 1, 2, 1])

    def test_level_check(self):
        self.assertIsNone(raidctl.level_check("1", 2))
        self.assertEqual(raidctl.level_check("1", 1), "too_few_disks")
        self.assertEqual(raidctl.level_check("1", 5), "too_many_disks")
        self.assertEqual(raidctl.level_check("5", 2), "too_few_disks")
        self.assertIsNone(raidctl.level_check("5", 3))
        self.assertEqual(raidctl.level_check("6", 3), "too_few_disks")
        self.assertEqual(raidctl.level_check("10", 3), "too_few_disks")
        self.assertEqual(raidctl.level_check("0", 4), "bad_level")
        self.assertEqual(raidctl.level_check("1; rm -rf /", 2), "bad_level")


@unittest.skipUnless(sys.platform.startswith("linux"), "нужны симлинки /sys")
class ArrayParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "block").mkdir()
        (self.root / "class" / "block").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def md(self, name, level="raid1", disks=2, members=(), size_kib=976630464, action="idle", completed="none"):
        md = self.root / "block" / name / "md"
        md.mkdir(parents=True)
        for k, v in {"level": level, "raid_disks": disks, "component_size": size_kib, "sync_action": action,
                     "sync_completed": completed, "array_state": "clean"}.items():
            (md / k).write_text(str(v) + "\n")
        (self.root / "block" / name / "size").write_text(str(size_kib * 2) + "\n")
        for i, (dev, state) in enumerate(members):
            d = md / f"dev-{dev}"
            d.mkdir()
            (d / "state").write_text(state + "\n")
            target = self.root / "block" / dev.rstrip("0123456789") / dev          # sda1 лежит внутри sda
            target.mkdir(parents=True, exist_ok=True)
            if dev != dev.rstrip("0123456789"):
                (target / "partition").write_text("1\n")
            (self.root / "class" / "block" / dev).symlink_to(target)
            (d / "block").symlink_to(target)

    def test_degraded_raid1(self):
        self.md("md0", members=[("sda", "in_sync")])
        (a,) = raidctl.read_arrays(self.root / "block", "/dev/md0 /opt/runtipi/media ext4 rw 0 0\n")
        self.assertEqual((a["level"], a["raid_disks"], a["active"], a["missing"], a["degraded"]), ("raid1", 2, 1, 1, True))
        self.assertTrue(a["whole_disk_members"])
        self.assertEqual((a["mount"], a["component_size"]), ("/opt/runtipi/media", 976630464 * 1024))

    def test_folder_inside_the_media_library_is_not_the_mount(self):
        self.md("md1", members=[("sda", "in_sync"), ("sdb", "in_sync")])
        (a,) = raidctl.read_arrays(self.root / "block", "/dev/md1 /srv/raid2 ext4 rw 0 0\n/dev/md1 /opt/runtipi/media/data/raid2 ext4 rw 0 0\n")
        self.assertEqual(a["mount"], "/srv/raid2")

    def test_healthy_and_rebuilding(self):
        self.md("md0", members=[("sda", "in_sync"), ("sdb", "in_sync")])
        self.assertFalse(raidctl.read_arrays(self.root / "block", "")[0]["degraded"])
        tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(tmp2.cleanup)
        self.md("md1", members=[("sdc", "in_sync"), ("sdd", "spare")], action="recover", completed="500 / 1000")
        a = [x for x in raidctl.read_arrays(self.root / "block", "") if x["name"] == "md1"][0]
        self.assertEqual((a["degraded"], a["recovering"], a["progress"]), (True, True, 50.0))

    def test_partition_members_are_not_whole_disk(self):
        self.md("md0", members=[("sda1", "in_sync")])
        (a,) = raidctl.read_arrays(self.root / "block", "")
        self.assertEqual((a["members"][0]["disk"], a["whole_disk_members"]), ("sda", False))

    def test_scan_offers_replacement_disk(self):
        self.md("md0", members=[("sda", "in_sync")])
        tree = [disk("sda", children=[{"name": "md0", "type": "raid1", "size": 1, "mountpoints": ["/opt/runtipi/media"], "children": []}]),
                disk("sdb", size=1100 * GB), disk("sdc", size=100 * GB)]
        st = raidctl.scan(tree, self.root / "block")
        self.assertEqual(st["free"], ["sdb", "sdc"])
        self.assertEqual(st["replace"], [{"array": "md0", "disk": "sdb"}])      # sdc меньше компонента массива


@unittest.skipUnless(sys.platform.startswith("linux"), "нужны симлинки /sys")
class ReplaceOfferTest(unittest.TestCase):
    def test_disk_goes_to_the_biggest_array_it_fits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "block").mkdir()
            for name, kib, dev in (("md0", 976630464, "sda"), ("md1", 9000000, "sdx")):
                md = root / "block" / name / "md"
                md.mkdir(parents=True)
                for k, v in {"level": "raid1", "raid_disks": 2, "component_size": kib, "sync_action": "idle", "array_state": "clean"}.items():
                    (md / k).write_text(f"{v}\n")
                d = md / ("dev-" + dev)
                d.mkdir()
                (d / "state").write_text("in_sync\n")
            tree = [disk("sdb", size=1100 * GB), disk("sdc", size=50 * GB), disk("sdd", size=4 * GB)]
            st = raidctl.scan(tree, root / "block")
            # диск ровно такого размера, как компонент массива, подходит (такой же диск, как вышедший из строя)
            exact = raidctl.scan([disk("sdz", size=976630464 * 1024)], root / "block")
            self.assertEqual(exact["replace"], [{"array": "md0", "disk": "sdz"}])
            # sdb подходит обоим массивам — достаётся большему (md0); sdc помещается только в md1; sdd слишком мал
            self.assertEqual(st["replace"], [{"array": "md0", "disk": "sdb"}, {"array": "md1", "disk": "sdc"}])


@unittest.skipUnless(sys.platform.startswith("linux"), "нужны симлинки /sys")
class PortAndSmartTest(unittest.TestCase):
    def test_sata_port_from_sys_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "block").mkdir()
            dev = root / "devices" / "pci0000:00" / "ata2" / "host1" / "target1:0:0" / "block" / "sdb"
            dev.mkdir(parents=True)
            (root / "block" / "sdb").symlink_to(dev)
            nv = root / "devices" / "pci0000:00" / "nvme" / "nvme0" / "nvme0n1"
            nv.mkdir(parents=True)
            (root / "block" / "nvme0n1").symlink_to(nv)
            self.assertEqual(raidctl.sata_port("sdb", root / "block"), 2)
            self.assertIsNone(raidctl.sata_port("nvme0n1", root / "block"))
            self.assertIsNone(raidctl.sata_port("sdz", root / "block"))

    def test_rebuild_eta(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            md = root / "block" / "md0" / "md"
            md.mkdir(parents=True)
            for k, v in {"level": "raid1", "raid_disks": 2, "component_size": 1000, "sync_action": "recover",
                         "sync_completed": "2000 / 4000", "sync_speed": 100}.items():
                (md / k).write_text(f"{v}\n")
            (a,) = raidctl.read_arrays(root / "block", "")
            self.assertEqual((a["progress"], a["eta"]), (50.0, 10))     # 2000 секторов = 1000 КиБ при 100 КиБ/с

    def test_smart_marks_disk_and_removes_it_from_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            md = root / "block" / "md0" / "md"
            md.mkdir(parents=True)
            for k, v in {"level": "raid1", "raid_disks": 2, "component_size": 1000, "sync_action": "idle"}.items():
                (md / k).write_text(f"{v}\n")
            (md / "dev-sda").mkdir()
            (md / "dev-sda" / "state").write_text("in_sync\n")
            tree = [disk("sdb"), disk("sdc")]
            st = raidctl.scan(tree, root / "block", smart={"sdb": ["pending", "reallocated"]})
            self.assertEqual({d["name"]: d["smart"] for d in st["disks"]}, {"sdb": ["pending", "reallocated"], "sdc": []})
            self.assertEqual(st["replace"], [{"array": "md0", "disk": "sdc"}])
            self.assertEqual(st["free"], ["sdb", "sdc"])               # для нового массива диск остаётся доступным (с предупреждением в интерфейсе)

    def test_smart_disks_only_for_real_disks(self):
        class R(FakeRunner):
            def run(self, cmd, **kw):
                self.calls.append(cmd)
                out = json.dumps({"smart_status": {"passed": True}, "ata_smart_attributes": {"table": [{"id": 197, "raw": {"value": 3}}]}})
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        state = {"disks": raidctl.analyze_disks([disk("sdb"), disk("sdc")])}
        orig = raidctl.shutil.which
        raidctl.shutil.which = lambda n: "/usr/sbin/smartctl" if n == "smartctl" else orig(n)
        try:
            r = R()
            res = raidctl.smart_disks(["sdb", "sdz", "sdb; ls", "/dev/sdc"], r, state)
        finally:
            raidctl.shutil.which = orig
        self.assertEqual(res, {"sdb": ["pending"]})                     # чужие и подозрительные имена отброшены
        self.assertEqual(len(r.calls), 1)


class CreateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self._old = (raidctl.FSTAB, raidctl.MDADM_CONF, raidctl.DOCKER_DROPIN, raidctl.STATE_DIR, raidctl.DEV_DIR, raidctl.LIB_DIR)
        raidctl.LIB_DIR = t / "lib"
        raidctl.DEV_DIR = t / "dev"                                              # без настоящих /dev/md*
        raidctl.DEV_DIR.mkdir()
        raidctl.FSTAB, raidctl.MDADM_CONF = t / "fstab", t / "mdadm.conf"
        raidctl.DOCKER_DROPIN, raidctl.STATE_DIR = t / "docker.conf", t / "state"
        raidctl.FSTAB.write_text("UUID=root / ext4 defaults 0 1\n")
        self.mount = str(t / "media")                                            # вне MOUNT_PREFIXES — проверяется ниже отдельно
        self._prefixes = raidctl.MOUNT_PREFIXES
        raidctl.MOUNT_PREFIXES = (str(t) + "/",)
        self.state = {"ok": True, "mdadm": True, "arrays": [], "disks": raidctl.analyze_disks([disk("sdb"), disk("sdc"), disk("sdd", children=[part("sdd1", "ext4", ["/"])])])}

    def tearDown(self):
        raidctl.FSTAB, raidctl.MDADM_CONF, raidctl.DOCKER_DROPIN, raidctl.STATE_DIR, raidctl.DEV_DIR, raidctl.LIB_DIR = self._old
        raidctl.MOUNT_PREFIXES = self._prefixes
        self.tmp.cleanup()

    def lose_power(self, at):
        """Выключение, когда мастер дошёл до команды at: журнал остаётся, отменять некому."""
        r = FakeRunner()

        def hook(cmd):
            if cmd[:len(at)] == at:
                raise KeyboardInterrupt
        r.hook = hook
        with self.assertRaises(KeyboardInterrupt):
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        return json.loads(raidctl.journal_file().read_text())

    def undo(self, uuid, mount=None, gone=False, members=("sdx", "sdy")):
        """После перезагрузки диски могли сменить имена, а массив — называться md127."""
        arr = {"name": "md127", "path": "/dev/md127", "uuid": raidctl._uuid(uuid), "mount": mount, "members": [{"name": m} for m in members]}
        r, now = FakeRunner(), [0.0]
        look = lambda: {"arrays": [] if gone or ["mdadm", "--stop", "/dev/md127"] in r.calls else [arr]}      # noqa: E731
        res = raidctl.undo_create(r, 15, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0], look=look)
        return res, [" ".join(c) for c in r.calls if c[0] == "mdadm"]

    def test_power_loss_during_create_is_undone_at_boot(self):
        fstab, conf = raidctl.FSTAB.read_text(), "ARRAY /dev/md5 UUID=1:2:3:4\n"
        raidctl.MDADM_CONF.write_text(conf)
        for at in (["mkfs.ext4"], ["blkid"], ["mdadm", "--detail"], ["systemctl", "daemon-reload"][:1]):
            with self.subTest(at=at):
                j = self.lose_power(at)
                if at == ["systemctl"]:
                    self.assertIn("/media ext4", raidctl.FSTAB.read_text())      # запись в fstab — создание закончено
                    self.assertEqual(self.undo(j["uuid"]), (False, []))
                    self.assertIn("/media ext4", raidctl.FSTAB.read_text())
                else:
                    self.assertEqual(self.undo(j["uuid"]), (True, ["mdadm --stop /dev/md127", "mdadm --zero-superblock --force /dev/sdx",
                                                                   "mdadm --zero-superblock --force /dev/sdy"]))
                    self.assertEqual((raidctl.FSTAB.read_text(), raidctl.MDADM_CONF.read_text()), (fstab, conf))
                self.assertFalse(raidctl.journal_file().exists())

    def test_undo_never_touches_a_mounted_or_foreign_array(self):
        j = self.lose_power(["mkfs.ext4"])
        self.assertEqual(self.undo("0:0:0:0"), (False, []))                      # нашего массива нет: ждём следующей загрузки
        self.assertEqual([json.loads(raidctl.journal_file().read_text())[k] for k in ("added", "before")], [[], {}])   # правки не вернёт дважды
        self.assertEqual(self.undo(j["uuid"], members=("sdx",))[0], False)       # второй диск ещё не появился: освободим и его
        self.assertTrue(raidctl.journal_file().exists())
        self.assertEqual(self.undo(j["uuid"], mount="/mnt/x"), (False, []))      # его уже подключили вручную
        self.assertFalse(raidctl.journal_file().exists())
        raidctl.journal_file().write_text("{оборвано")
        self.assertEqual(self.undo(j["uuid"]), (False, []))

    def test_create_raid1_commands_and_config(self):
        r = FakeRunner()
        res = raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        cmds = [" ".join(c) for c in r.calls]
        made = next(c for c in cmds if c.startswith("mdadm --create"))
        self.assertRegex(made, r"^mdadm --create /dev/md0 --run --level=1 --raid-devices=2 --metadata=1\.2 --uuid=[0-9a-f]{8}(:[0-9a-f]{8}){3} /dev/sdb /dev/sdc$")
        self.assertFalse(raidctl.journal_file().exists())
        self.assertTrue(any(c.startswith("mkfs.ext4 -F -q -L media -m 1 /dev/md0") for c in cmds))
        order = [next(i for i, c in enumerate(cmds) if c.startswith(p)) for p in ("wipefs", "mdadm --create", "mkfs.ext4", "mount /dev/md0", "mount -T " + str(raidctl.FSTAB) + " " + self.mount)]
        self.assertEqual(order, sorted(order))
        self.assertIn(f"UUID=1234-ABCD {self.mount} ext4 defaults,nofail,x-systemd.device-timeout=120s 0 2", raidctl.FSTAB.read_text())
        self.assertIn("UUID=aaaa:bbbb:cccc:dddd", raidctl.MDADM_CONF.read_text())
        self.assertTrue(raidctl.FSTAB.with_name("fstab.slimhub-bak").exists())
        self.assertEqual((res["array"], res["capacity"], res["disks"]), ("md0", 1000 * GB, ["sdb", "sdc"]))
        self.assertEqual(raidctl.read_job()["state"], "done")

    def test_second_run_does_not_duplicate_config(self):
        raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, FakeRunner(), self.state)
        raidctl.FSTAB.write_text(raidctl.FSTAB.read_text())      # тот же UUID — повторной записи нет
        raidctl._append_once(raidctl.FSTAB, "UUID=1234-ABCD again", "UUID=1234-ABCD")
        self.assertEqual(raidctl.FSTAB.read_text().count("UUID=1234-ABCD"), 1)

    def test_refuses_unsafe_requests_before_touching_disks(self):
        cases = [
            (("1", ["sdb", "sdd"]), "disk_unavailable"),       # sdd — системный
            (("1", ["sdb", "sdb"]), "duplicate_disk"),
            (("1", ["sdb", "sdx"]), "disk_unknown"),
            (("1", ["sdb"]), "too_few_disks"),
            (("5", ["sdb", "sdc"]), "too_few_disks"),
            (("1", ["sdb", "/dev/sdc"]), "disk_unknown"),
            (("1", ["sdb", "sdc; reboot"]), "disk_unknown"),
        ]
        for (level, names), code in cases:
            r = FakeRunner()
            with self.assertRaises(raidctl.RaidError) as cm:
                raidctl.create(level, names, self.mount, 1000, r, self.state)
            self.assertEqual(cm.exception.code, code, names)
            self.assertEqual(r.calls, [], "до проверки ничего не запускается: " + str(names))

    def test_bad_mount_points(self):
        for m in ("/etc", "/opt/../etc", "/opt/x/", "relative", "/opt/with space"):
            raidctl.MOUNT_PREFIXES = self._prefixes
            with self.assertRaises(raidctl.RaidError) as cm:
                raidctl._check_mount(m)
            self.assertEqual(cm.exception.code, "bad_mount", m)

    def test_mount_already_in_fstab_is_refused(self):
        raidctl.FSTAB.write_text(f"UUID=old {self.mount} ext4 defaults 0 2\n")
        with self.assertRaises(raidctl.RaidError) as cm:
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, FakeRunner(), self.state)
        self.assertEqual(cm.exception.code, "mount_in_fstab")

    def stale(self, **kw):
        r = self.default(**kw)
        raidctl.FSTAB.write_text(f"UUID=root / ext4 defaults 0 1\nUUID=old-1 {self.mount} ext4 defaults,nofail 0 2\n")
        raidctl.MDADM_CONF.write_text("MAILADDR root\nARRAY /dev/md0 UUID=11:22:33:44\nARRAY /dev/md7 UUID=aa:bb:cc:dd\n")
        self.state.update(fstab_stale=True, arrays=[{"name": "md7", "uuid": "aabbccdd"}])
        return r

    def test_new_array_takes_the_place_of_removed_disks(self):
        raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, self.stale(), self.state)
        tab = raidctl.FSTAB.read_text().splitlines()
        self.assertEqual([x for x in tab if self.mount in x and not x.startswith("#")], [f"UUID=1234-ABCD {self.mount} ext4 defaults,nofail,x-systemd.device-timeout=120s 0 2"])
        self.assertIn(f"# slimhub, прежний диск: UUID=old-1 {self.mount} ext4 defaults,nofail 0 2", tab)
        conf = raidctl.MDADM_CONF.read_text()
        self.assertIn("# slimhub, прежний диск: ARRAY /dev/md0 UUID=11:22:33:44\n", conf)
        self.assertIn("\nARRAY /dev/md7 UUID=aa:bb:cc:dd\n", conf)                          # этот массив работает

    def test_failure_returns_the_old_lines(self):
        r = self.stale(rsync_rc=[0, 11])
        old = raidctl.FSTAB.read_text(), raidctl.MDADM_CONF.read_text()
        with self.assertRaises(raidctl.RaidError):
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        self.assertEqual((raidctl.FSTAB.read_text(), raidctl.MDADM_CONF.read_text()), old)

    def test_failure_is_recorded_in_job(self):
        with self.assertRaises(raidctl.RaidError):
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, FakeRunner(fail_on="mkfs.ext4"), self.state)
        job = raidctl.read_job()
        self.assertEqual(job["state"], "error")
        self.assertEqual(job["error"]["error"], "command_failed")
        self.assertEqual([s["status"] for s in job["steps"]][:3], ["ok", "ok", "error"])
        self.assertFalse(any("UUID=1234" in l for l in raidctl.FSTAB.read_text().splitlines()), "fstab не тронут после сбоя")

    def test_docker_is_paused_only_for_default_mount(self):
        r = FakeRunner()
        raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        self.assertFalse([c for c in r.calls if c[:2] in (["systemctl", "stop"], ["systemctl", "start"])])

    def default(self, **kw):
        """Папка медиатеки с файлом: приложения работают и пишут в неё."""
        p = mock.patch.object(raidctl, "DEFAULT_MOUNT", self.mount)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(raidctl.shutil, "which", lambda n: "/usr/bin/" + n if n == "rsync" else None)
        p.start()
        self.addCleanup(p.stop)
        Path(self.mount).mkdir()
        (Path(self.mount) / "film").write_text("x")
        return FakeRunner(**kw)

    def test_last_changes_are_copied_and_mounted_while_apps_are_stopped(self):
        r = self.default(rsync_rc=[24, 0])                       # 24 — приложение удалило временный файл: не ошибка
        res = raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        c = [" ".join(x) for x in r.calls]
        at = lambda start, n=0: [i for i, x in enumerate(c) if x.startswith(start)][n]      # noqa: E731
        order = [at("rsync -a " + self.mount), at("systemctl stop docker.socket docker.service smbd.service"), at("rsync -a --delete"),
                 at("mount -T"), at("systemctl start docker.socket docker.service smbd.service")]
        self.assertEqual(order, sorted(order))
        self.assertTrue(res["docker_restarted"])
        self.assertEqual(r.active, set(raidctl.APPS))

    def test_fstab_is_written_after_the_last_copy(self):
        r = self.default()
        seen = []
        r.hook = lambda cmd: seen.append("UUID=1234" in raidctl.FSTAB.read_text()) if cmd[0] == "rsync" else None
        raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        self.assertEqual(seen, [False, False])

    def test_failure_before_mount_is_undone(self):
        for kw in ({"rsync_rc": [0, 11]}, {"fail_on": "chown"}, {"stubborn": True}):
            with self.subTest(kw):
                Path(self.mount).exists() and __import__("shutil").rmtree(self.mount)
                raidctl.MDADM_CONF.write_text("MAILADDR root\n")
                fstab = raidctl.FSTAB.read_text()
                r = self.default(**kw)
                with self.assertRaises(raidctl.RaidError):
                    raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
                self.assertEqual(raidctl.read_job()["state"], "error")
                self.assertEqual((raidctl.FSTAB.read_text(), raidctl.MDADM_CONF.read_text()), (fstab, "MAILADDR root\n"))
                self.assertFalse(raidctl.DOCKER_DROPIN.exists())
                for cmd in (["mdadm", "--stop", "/dev/md0"], ["mdadm", "--zero-superblock", "--force", "/dev/sdc"]):
                    self.assertIn(cmd, r.calls)                  # диски свободны: создание можно повторить
                self.assertEqual(r.active, set(raidctl.APPS))
                self.assertEqual((Path(self.mount) / "film").read_text(), "x")

    def test_unexpected_error_does_not_leave_job_running(self):
        r = self.default()
        with mock.patch.object(raidctl, "_append_once", side_effect=OSError("нет места")), self.assertRaises(raidctl.RaidError) as cm:
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        self.assertEqual((cm.exception.code, raidctl.read_job()["state"]), ("internal", "error"))


class ExtraArrayTest(unittest.TestCase):
    """Второй массив: своя папка /srv/raid2 и bind-подключение внутри медиатеки."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.media, self.srv = str(t / "media"), str(t / "srv")
        os.makedirs(self.media + "/data")
        for k, v in {"FSTAB": t / "fstab", "MDADM_CONF": t / "mdadm.conf", "PROC_MOUNTS": t / "mounts", "STATE_DIR": t / "state", "DEV_DIR": t / "dev", "LIB_DIR": t / "lib",
                     "DEFAULT_MOUNT": self.media, "EXTRA_DIR": self.srv, "DOCKER_DROPIN": t / "docker.d" / "slimhub-media.conf",
                     "MOUNT_PREFIXES": (str(t) + "/",), "SHARES_HELPER": "/нет", "_attr": lambda flag, path: self.attrs.append((flag, path))}.items():
            p = mock.patch.object(raidctl, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.attrs = []
        raidctl.FSTAB.write_text(f"UUID=1 {self.media} ext4 defaults,nofail 0 2\n")
        self.mounts = [self.media]
        self.save()
        self.state = {"ok": True, "mdadm": True, "arrays": [], "fstab_stale": False, "disks": raidctl.analyze_disks([disk("sdb"), disk("sdc")])}

    def save(self):
        raidctl.PROC_MOUNTS.write_text("".join(f"/dev/x {m} ext4 rw 0 0\n" for m in self.mounts))

    def runner(self, **kw):
        r = FakeRunner(**kw)

        def hook(cmd):
            if cmd[0] == "mount" and cmd[1] == "-T":
                self.assertTrue(raidctl.fstab_lines(cmd[-1]), cmd)
                self.mounts.append(cmd[-1])
            elif cmd[0] == "umount" and cmd[-1] in self.mounts:
                self.mounts.remove(cmd[-1])
            self.save()
        r.hook = hook
        return r

    def create(self, r, show=True):
        return raidctl.create("1", ["sdb", "sdc"], self.srv + "/raid2", os.getuid(), r, self.state, extra="raid2", in_media=show)

    def order(self, r):
        return [" ".join(c[:2]) if c[0] == "systemctl" else c[0] + " " + c[-1] for c in r.calls
                if c[0] in ("umount",) or c[:2] in (["systemctl", "stop"], ["systemctl", "start"], ["mount", "-T"])]

    def test_array_without_media_does_not_touch_apps(self):
        r = self.runner()
        res = self.create(r, show=False)
        self.assertEqual((res["mount"], res["linked"]), (self.srv + "/raid2", False))
        self.assertFalse([c for c in r.calls if c[0] == "systemctl" and c[1] in ("stop", "start")])
        self.assertNotIn(f"{self.media}/data/raid2", raidctl.FSTAB.read_text())
        self.assertFalse(raidctl.DOCKER_DROPIN.exists())
        self.assertIn(("+i", self.srv + "/raid2"), self.attrs)              # пока массив не подключён, в папку не пишут
        self.assertEqual([(x["name"], x["online"], x["link"]) for x in raidctl.extras()], [("raid2", True, False)])
        self.assertEqual(raidctl.free_extra(), "raid3")

    def test_array_in_the_media_library(self):
        r = self.runner()
        self.assertTrue(self.create(r)["linked"])
        dst = f"{self.media}/data/raid2"
        self.assertEqual([x for x in self.order(r) if "slimhub-raid-" not in x],
                         ["mount " + self.srv + "/raid2", "systemctl stop", "mount " + dst, "systemctl start"])
        self.assertIn(f"{self.srv}/raid2 {dst} none bind,nofail,", raidctl.FSTAB.read_text())
        self.assertIn("After=opt-runtipi-media-data-raid2.mount", raidctl.link_dropin("raid2").read_text())
        self.assertEqual(sorted(os.listdir(self.srv + "/raid2")), ["movies", "music", "tv"])
        self.assertEqual(r.active, set(raidctl.APPS))
        job = raidctl.read_job()
        self.assertEqual((job["state"], {s["status"] for s in job["steps"]}), ("done", {"ok"}))
        # убрать: файлы и сам массив остаются
        raidctl.link(r, "raid2", False, raidctl.Job("media", raidctl.LINK_STEPS))
        self.assertEqual([(x["online"], x["link"], x["linked"]) for x in raidctl.extras()], [(True, False, False)])
        self.assertFalse(os.path.exists(dst) or raidctl.link_dropin("raid2").exists())
        self.assertTrue(os.path.isdir(self.srv + "/raid2/movies"))

    def test_failed_link_keeps_the_array_and_starts_apps(self):
        r = self.runner()
        hook = r.hook

        def bad(cmd):
            if cmd[0] == "mount" and cmd[-1].endswith("data/raid2"):
                raise raidctl.RaidError("command_failed", command="mount", rc=32, output="boom")
            hook(cmd)
        r.hook = bad
        res = self.create(r)
        self.assertEqual((res["linked"], res["link_error"]["error"], raidctl.read_job()["state"]), (False, "command_failed", "done"))
        self.assertEqual([(x["online"], x["link"]) for x in raidctl.extras()], [(True, False)])
        self.assertEqual((r.active, os.listdir(self.media + "/data")), (set(raidctl.APPS), []))

    def test_foreign_folder_or_link_is_not_used(self):
        os.makedirs(self.srv + "/raid2")
        Path(self.srv, "raid2", "моё").write_text("x")
        os.symlink("/etc", f"{self.media}/data/raid3")
        self.assertEqual(raidctl.free_extra(), "raid4")
        with self.assertRaises(raidctl.RaidError):
            raidctl._seal(f"{self.media}/data/raid3")
        for bad in ("raid2/../x", "x", "", "raid", "raid2 "):
            with self.assertRaises(raidctl.RaidError):
                raidctl.extra_mount(bad)

    def test_failed_creation_is_undone(self):
        r = self.runner(fail_on="mount")
        r.fail_on = None
        r.hook = lambda cmd: (_ for _ in ()).throw(raidctl.RaidError("command_failed", command="mount", rc=1, output="")) if cmd[:2] == ["mount", "-T"] else None
        with self.assertRaises(raidctl.RaidError):
            self.create(r)
        self.assertEqual((raidctl.extras(), os.path.exists(self.srv + "/raid2")), ([], False))
        self.assertIn(["mdadm", "--stop", "/dev/md0"], r.calls)

    def test_start_mounts_what_is_missing(self):
        r = self.runner()
        self.create(r)
        self.mounts = [self.media]
        self.save()
        self.assertEqual(raidctl.offline_mounts(), [self.srv + "/raid2", f"{self.media}/data/raid2"])
        r.calls.clear()
        raidctl.start(r, {"arrays": [], "offline_mounts": raidctl.offline_mounts(), "media_offline": False})
        self.assertEqual(raidctl.offline_mounts(), [])
        self.assertEqual(self.order(r), ["systemctl stop", f"mount {self.srv}/raid2", f"mount {self.media}/data/raid2", "systemctl start"])


@unittest.skipUnless(sys.platform.startswith("linux"), "нужны симлинки /sys")
class StoppedArrayTest(unittest.TestCase):
    """После отказа диска и перезагрузки ядро может не запустить массив: «md0 : inactive sda[0](S)»."""
    U = "836cffa8:64ba6cb0:f2748c29:4296a825"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.sys = t / "block"
        self.mount = str(t / "media")
        for k, v in {"FSTAB": t / "fstab", "MDADM_CONF": t / "mdadm.conf", "PROC_MOUNTS": t / "mounts", "STATE_DIR": t / "state", "LIB_DIR": t / "lib",
                     "SYS_BLOCK": self.sys, "DEFAULT_MOUNT": self.mount}.items():
            p = mock.patch.object(raidctl, k, v)
            p.start()
            self.addCleanup(p.stop)
        raidctl.FSTAB.write_text(f"UUID=1 {self.mount} ext4 defaults,nofail 0 2\n")
        raidctl.MDADM_CONF.write_text(f"ARRAY /dev/md0 metadata=1.2 UUID={self.U}\n")
        raidctl.PROC_MOUNTS.write_text("/dev/vda / ext4 rw 0 0\n")
        self.md("md0", "sda", "inactive")
        self.tree = [disk("sda", fstype="linux_raid_member", uuid="836cffa8-64ba-6cb0-f274-8c294296a825")]

    def md(self, name, dev, state, meta="1.2", raid_disks=""):
        md = self.sys / name / "md"
        (md / ("dev-" + dev)).mkdir(parents=True, exist_ok=True)
        (self.sys / dev).mkdir(exist_ok=True)
        if not (md / ("dev-" + dev) / "block").is_symlink():
            (md / ("dev-" + dev) / "block").symlink_to(self.sys / dev)
        (md / ("dev-" + dev) / "state").write_text("spare\n" if state == "inactive" else "in_sync\n")
        for k, v in {"array_state": state, "metadata_version": meta, "raid_disks": raid_disks, "level": "" if state == "inactive" else "raid1"}.items():
            (md / k).write_text(f"{v}\n")

    def scan(self, tree=None):
        return raidctl.scan(tree or self.tree, self.sys)

    def runner(self, starts=True):
        r = FakeRunner()

        def hook(cmd):
            if cmd[:2] == ["mdadm", "--run"] and starts:
                self.md("md0", "sda", "clean", raid_disks=2)
        r.hook = hook
        return r

    def test_stopped_array_is_reported(self):
        st = self.scan()
        self.assertEqual([(a["stopped"], a["offline"]) for a in st["arrays"]], [(True, True)])
        self.assertTrue(st["media_offline"])
        raidctl.PROC_MOUNTS.write_text(f"/dev/md0 {self.mount} ext4 rw 0 0\n")
        self.assertFalse(self.scan()["media_offline"])

    def test_foreign_array_and_container_are_not_an_alarm(self):
        raidctl.MDADM_CONF.write_text("ARRAY /dev/md5 UUID=1:2:3:4\n")
        self.assertEqual([(a["stopped"], a["offline"]) for a in self.scan()["arrays"]], [(True, False)])
        self.md("md0", "sda", "inactive", meta="external:imsm")
        self.assertEqual([(a["stopped"], a["offline"]) for a in self.scan()["arrays"]], [(False, False)])

    def test_disk_of_unassembled_array_cannot_be_erased(self):
        import shutil
        shutil.rmtree(self.sys / "md0")
        d = self.scan()["disks"][0]
        self.assertEqual((d["eligible"], d["reason"]), (False, "md_member"))
        self.md("md0", "sdb", "clean", raid_disks=2)             # массив работает без него: прежний диск можно вернуть
        tree = [*self.tree, disk("sdb", fstype="linux_raid_member", uuid="836cffa8-64ba-6cb0-f274-8c294296a825")]
        self.assertTrue(self.scan(tree)["disks"][0]["eligible"])

    def test_old_mount_line_is_stale_only_when_nothing_of_it_is_left(self):
        import shutil
        new = [disk("sdb"), disk("sdc")]
        self.assertFalse(self.scan()["fstab_stale"])                                    # массив остановлен, но диск на месте
        shutil.rmtree(self.sys / "md0")
        self.assertFalse(self.scan()["fstab_stale"])                                    # не собран, диск на месте
        self.assertTrue(self.scan(new)["fstab_stale"])
        self.assertFalse(self.scan([*new, disk("sdd", children=[dict(part("sdd1", "ext4"), uuid="1")])])["fstab_stale"])
        self.assertFalse(raidctl.scan([], self.sys)["fstab_stale"])                     # lsblk не ответил
        raidctl.FSTAB.write_text(f"/dev/sdx1 {self.mount} ext4 defaults 0 2\n")
        self.assertFalse(self.scan(new)["fstab_stale"])

    def test_empty_disks_are_offered_first(self):
        self.md("md0", "sda", "clean", raid_disks=2)
        (self.sys / "md0" / "md" / "component_size").write_text(str(900 * 10 ** 6))
        st = self.scan([*self.tree, disk("sdb", fstype="ntfs"), disk("sdc")])
        self.assertEqual([x["disk"] for x in st["replace"]], ["sdc", "sdb"])

    def test_start_runs_array_and_mounts_media_with_apps_stopped(self):
        r = self.runner()
        raidctl.start(r, self.scan())
        c = [" ".join(x) for x in r.calls if x[:2] != ["systemctl", "is-active"]]
        self.assertEqual([x.split()[:2] for x in c], [["mdadm", "--run"], ["udevadm", "settle"], ["systemctl", "stop"], ["mount", "-T"], ["systemctl", "start"]])
        self.assertEqual((raidctl.read_job()["kind"], raidctl.read_job()["state"], r.active), ("start", "done", set(raidctl.APPS)))

    def test_dead_array_does_not_hold_the_healthy_one(self):
        self.md("md1", "sdb", "inactive")
        srv = str(Path(self.tmp.name) / "srv")
        raidctl.FSTAB.write_text(f"UUID=1 {self.mount} ext4 defaults,nofail 0 2\nUUID=2 {srv}/raid2 ext4 defaults,nofail 0 2\n")
        raidctl.MDADM_CONF.write_text(raidctl.MDADM_CONF.read_text() + "ARRAY /dev/md1 UUID=11111111:22222222:33333333:44444444\n")
        tree = [*self.tree, disk("sdb", fstype="linux_raid_member", uuid="11111111-2222-2222-3333-333344444444")]
        r = self.runner()
        with mock.patch.object(raidctl, "EXTRA_DIR", srv), self.assertRaises(raidctl.RaidError) as cm:
            raidctl.start(r, self.scan(tree))
        self.assertEqual((cm.exception.code, cm.exception.detail["array"]), ("array_not_started", "md1"))
        self.assertIn(self.mount, [c[-1] for c in r.calls if c[0] == "mount"])
        self.assertEqual(r.active, set(raidctl.APPS))

    def test_start_failures(self):
        with self.assertRaises(raidctl.RaidError) as cm:
            raidctl.start(self.runner(starts=False), self.scan())
        self.assertEqual(cm.exception.code, "array_not_started")
        r = self.runner()
        r.fail_on = "mount"
        with self.assertRaises(raidctl.RaidError) as cm:
            raidctl.start(r, self.scan())
        self.assertEqual((cm.exception.code, r.active), ("media_not_mounted", set(raidctl.APPS)))
        raidctl.PROC_MOUNTS.write_text(f"/dev/md0 {self.mount} ext4 rw 0 0\n")
        with self.assertRaises(raidctl.RaidError) as cm:         # массив уже запущен предыдущей попыткой
            raidctl.start(self.runner(), self.scan())
        self.assertEqual(cm.exception.code, "nothing_to_start")

    def boot(self, look, r):
        now = [0.0]
        res = raidctl.boot(r, 30, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0], look=look)
        return res, now[0]

    def test_boot_waits_for_disk_then_starts_without_it(self):
        r = self.runner()
        self.assertEqual(self.boot(self.scan, r), (["md0"], 30.0))
        self.assertEqual(r.calls, [["mdadm", "--run", "/dev/md0"]])

    def test_boot_does_nothing_when_disk_appears(self):
        r, n = self.runner(), [0]

        def look():
            n[0] += 1
            if n[0] == 5:
                self.md("md0", "sda", "clean", raid_disks=2)
            return self.scan()
        self.assertEqual(self.boot(look, r), ([], 4.0))
        self.assertEqual(r.calls, [])

    def test_boot_without_own_arrays_does_not_wait(self):
        raidctl.MDADM_CONF.unlink()
        self.assertEqual(self.boot(self.scan, self.runner()), ([], 0.0))

    def test_hint_is_quiet_during_boot_and_operations(self):
        st = self.scan()
        with mock.patch.object(raid, "_scan", lambda cfg: st):
            for up, state, want in ((60, None, False), (600, "running", False), (600, "done", True)):
                with mock.patch.object(raid, "uptime", lambda up=up: up), \
                        mock.patch.object(raidctl, "read_job", lambda state=state: state and {"state": state}):
                    h = raid.hint({})
                    self.assertEqual((h["stopped"], h["offline"]), (want, want))


class AddTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = raidctl.STATE_DIR
        raidctl.STATE_DIR = Path(self.tmp.name)
        arr = {"name": "md0", "path": "/dev/md0", "degraded": True, "recovering": False, "whole_disk_members": True,
               "component_size": 900 * GB, "members": [], "level": "raid1"}
        self.state = {"ok": True, "mdadm": True, "arrays": [arr],
                      "disks": raidctl.analyze_disks([disk("sdb"), disk("sdc", size=100 * GB), disk("sdd", children=[part("sdd1", "ext4", ["/"])])])}

    def tearDown(self):
        raidctl.STATE_DIR = self._old
        self.tmp.cleanup()

    def test_add_commands(self):
        r = FakeRunner()
        res = raidctl.add("md0", "sdb", r, self.state, ignore_smart=True)
        cmds = [" ".join(c) for c in r.calls]
        self.assertIn("mdadm /dev/md0 --remove failed", cmds)
        self.assertIn("mdadm /dev/md0 --remove detached", cmds)
        self.assertEqual(cmds[-1], "mdadm --manage /dev/md0 --add /dev/sdb")
        self.assertLess(cmds.index("wipefs -a -f /dev/sdb"), cmds.index("mdadm --manage /dev/md0 --add /dev/sdb"))
        self.assertEqual(res, {"array": "md0", "disk": "sdb"})

    def test_refusals(self):
        def code(array, name, **mods):
            st = json.loads(json.dumps(self.state))
            st["arrays"][0].update(mods)
            r = FakeRunner()
            with self.assertRaises(raidctl.RaidError) as cm:
                raidctl.add(array, name, r, st, ignore_smart=True)
            self.assertEqual(r.calls, [])
            return cm.exception.code
        self.assertEqual(code("md0", "sdd"), "disk_unavailable")
        self.assertEqual(code("md0", "sdc"), "disk_too_small")
        self.assertEqual(code("md7", "sdb"), "array_unknown")
        self.assertEqual(code("md0; ls", "sdb"), "array_unknown")
        self.assertEqual(code("md0", "sdb", degraded=False), "array_healthy")
        self.assertEqual(code("md0", "sdb", recovering=True), "array_rebuilding")
        self.assertEqual(code("md0", "sdb", whole_disk_members=False), "layout_unsupported")

    def test_smart_problem_blocks_unless_ignored(self):
        class SmartRunner(FakeRunner):
            def run(self, cmd, **kw):
                if cmd[0] == "smartctl":
                    self.calls.append(cmd)
                    out = json.dumps({"smart_status": {"passed": True}, "ata_smart_attributes": {"table": [
                        {"id": 5, "raw": {"value": 8}}, {"id": 197, "raw": {"value": 40}}, {"id": 9, "raw": {"value": 5}}]}})
                    return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
                return super().run(cmd, **kw)
        orig = raidctl.shutil.which
        raidctl.shutil.which = lambda n: "/usr/sbin/smartctl" if n == "smartctl" else orig(n)
        try:
            r = SmartRunner()
            with self.assertRaises(raidctl.RaidError) as cm:
                raidctl.add("md0", "sdb", r, self.state)
            self.assertEqual((cm.exception.code, cm.exception.detail["problems"]), ("smart_bad", ["reallocated", "pending"]))
            self.assertFalse(any(c[0] == "mdadm" for c in r.calls))
            raidctl.add("md0", "sdb", SmartRunner(), self.state, ignore_smart=True)
        finally:
            raidctl.shutil.which = orig


if __name__ == "__main__":
    unittest.main()
