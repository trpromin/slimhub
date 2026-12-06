"""Тесты мастера RAID (slimhub/raidctl.py): выбор дисков, разбор /sys, команды создания и замены без реальных дисков.
Запуск: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import raidctl  # noqa: E402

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

    def __init__(self, fail_on=None):
        super().__init__()
        self.calls = []
        self.fail_on = fail_on

    def run(self, cmd, check=True, timeout=600.0, quiet_fail=False):
        self.calls.append(cmd)
        out = ""
        if cmd[0] == "blkid":
            out = "1234-ABCD\n"
        elif cmd[:2] == ["mdadm", "--detail"]:
            out = "ARRAY /dev/md0 metadata=1.2 name=slimhub:0 UUID=aaaa:bbbb:cccc:dddd\n"
        elif cmd[:2] == ["systemctl", "is-active"]:
            out = "active\n"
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
        self._old = (raidctl.FSTAB, raidctl.MDADM_CONF, raidctl.DOCKER_DROPIN, raidctl.STATE_DIR, raidctl.DEV_DIR)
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
        raidctl.FSTAB, raidctl.MDADM_CONF, raidctl.DOCKER_DROPIN, raidctl.STATE_DIR, raidctl.DEV_DIR = self._old
        raidctl.MOUNT_PREFIXES = self._prefixes
        self.tmp.cleanup()

    def test_create_raid1_commands_and_config(self):
        r = FakeRunner()
        res = raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        cmds = [" ".join(c) for c in r.calls]
        self.assertIn("mdadm --create /dev/md0 --run --level=1 --raid-devices=2 --metadata=1.2 /dev/sdb /dev/sdc", cmds)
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

    def test_failure_is_recorded_in_job(self):
        with self.assertRaises(raidctl.RaidError):
            raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, FakeRunner(fail_on="mkfs.ext4"), self.state)
        job = raidctl.read_job()
        self.assertEqual(job["state"], "error")
        self.assertEqual(job["error"]["error"], "command_failed")
        self.assertEqual([s["status"] for s in job["steps"]][:3], ["ok", "ok", "error"])
        self.assertFalse(any("UUID=1234" in l for l in raidctl.FSTAB.read_text().splitlines()), "fstab не тронут после сбоя")

    def test_docker_restart_only_for_default_mount(self):
        r = FakeRunner()
        raidctl.create("1", ["sdb", "sdc"], self.mount, 1000, r, self.state)
        self.assertNotIn(["systemctl", "restart", "docker"], r.calls)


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
