"""Тесты разбора системных данных. Запуск: python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import actions, apps, config, docker, stats, storage  # noqa: E402

ZPOOL_OK = """  pool: tank
 state: ONLINE
  scan: scrub repaired 0B in 01:02:03 with 0 errors on Sun Nov 29 01:26:04 2026
config:

	NAME                                       STATE     READ WRITE CKSUM
	tank                                       ONLINE       0     0     0
	  mirror-0                                 ONLINE       0     0     0
	    ata-TOSHIBA_MQ01ABD100_1234            ONLINE       0     0     0
	    ata-TOSHIBA_MQ01ABD100_5678            ONLINE       0     0     0

errors: No known data errors
"""

ZPOOL_DEGRADED = """  pool: tank
 state: DEGRADED
status: One or more devices could not be used because the label is missing or
	invalid.
config:

	NAME                                       STATE     READ WRITE CKSUM
	tank                                       DEGRADED     0     0     0
	  mirror-0                                 DEGRADED     0     0     0
	    ata-TOSHIBA_MQ01ABD100_1234            ONLINE       0     0     0
	    9876543210123456789                    UNAVAIL      0     0     0  was /dev/sdc1

errors: No known data errors
"""

MDSTAT_OK = """Personalities : [raid1] [linear] [multipath] [raid0] [raid6] [raid5] [raid4] [raid10]
md0 : active raid1 sdc1[1] sdb1[0]
      976630464 blocks super 1.2 [2/2] [UU]
      bitmap: 0/8 pages [0KB], 65536KB chunk

unused devices: <none>
"""

MDSTAT_DEGRADED = """Personalities : [raid1]
md0 : active raid1 sdb1[0] sdc1[1](F)
      976630464 blocks super 1.2 [2/1] [U_]

unused devices: <none>
"""


class TestStats(unittest.TestCase):
    def test_cpu_line(self):
        self.assertEqual(stats.parse_cpu_line("cpu  100 0 50 800 50 0 0 0 0 0"), (850, 1000))
        self.assertIsNone(stats.parse_cpu_line("cpu0 1 2 3 4"))

    def test_meminfo(self):
        m = stats.parse_meminfo("MemTotal:       16000000 kB\nMemFree:  1000 kB\nMemAvailable:   12000000 kB\n")
        self.assertEqual(m["total"], 16000000 * 1024)
        self.assertEqual(m["used"], 4000000 * 1024)

    def test_default_iface(self):
        route = ("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
                 "enp2s0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\n"
                 "enp2s0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\n")
        self.assertEqual(stats.parse_default_iface(route), "enp2s0")

    def test_lan_ip_from_physical_iface(self):
        # Кабель отключён, Wi-Fi работает, маршрут по умолчанию — через VPN: адрес берётся у Wi-Fi.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "proc" / "net").mkdir(parents=True)
            (root / "proc" / "net" / "route").write_text(
                "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
                "tun0\t00000000\t00000000\t0001\t0\t0\t0\t00000000\n")
            for name, oper, wifi in (("eno1", "down", False), ("tun0", "unknown", False), ("wlx1", "up", True)):
                p = root / "sys" / "class" / "net" / name
                p.mkdir(parents=True)
                (p / "operstate").write_text(oper + "\n")
                if wifi:
                    (p / "wireless").mkdir()
            ips = {"wlx1": "192.168.1.111", "tun0": "172.16.219.2"}
            r = stats.lan(root / "proc", root / "sys", ip_of=ips.get)
            self.assertEqual((r["iface"], r["wireless"], r["ip"]), ("wlx1", True, "192.168.1.111"))
            (root / "sys" / "class" / "net" / "wlx1" / "operstate").write_text("down\n")
            self.assertEqual(stats.lan(root / "proc", root / "sys", ip_of=ips.get)["ip"], None)


class TestStorage(unittest.TestCase):
    def test_zpool_ok(self):
        r = storage.parse_zpool_status(ZPOOL_OK)
        self.assertEqual(r["state"], "ONLINE")
        self.assertEqual(r["type"], "mirror")
        self.assertEqual(len(r["devices"]), 2)
        self.assertTrue(all(s == "ONLINE" for _, s in r["devices"]))

    def test_zpool_degraded(self):
        r = storage.parse_zpool_status(ZPOOL_DEGRADED)
        self.assertEqual(r["state"], "DEGRADED")
        self.assertEqual([s for _, s in r["devices"]], ["ONLINE", "UNAVAIL"])

    def test_mdstat_ok(self):
        a = storage.parse_mdstat(MDSTAT_OK)[0]
        self.assertEqual((a["name"], a["level"], a["total"], a["working"]), ("md0", "raid1", 2, 2))
        self.assertEqual(sorted(a["members"]), ["sdb1", "sdc1"])

    def test_mdstat_degraded(self):
        a = storage.parse_mdstat(MDSTAT_DEGRADED)[0]
        self.assertEqual((a["total"], a["working"]), (2, 1))
        self.assertEqual(a["members"], ["sdb1"])

    def test_human(self):
        self.assertEqual(storage.human_disk(1_000_204_886_016), "1 ТБ")
        self.assertEqual(storage.human_disk(500_107_862_016), "500 ГБ")
        self.assertEqual(storage.describe("ZFS mirror", 2, [1_000_204_886_016] * 2, "tank"), "ZFS mirror, 2 × 1 ТБ · tank")


class TestDocker(unittest.TestCase):
    def test_parse(self):
        items = [
            {"Names": ["/jellyfin"], "State": "running", "Status": "Up 3 days", "Labels": {"com.docker.compose.project": "jellyfin"}},
            {"Names": ["/immich_machine_learning"], "State": "restarting", "Status": "Restarting (1) 5 seconds ago", "Labels": {"com.docker.compose.project": "immich"}},
            {"Names": ["/immich_server"], "State": "running", "Status": "Up 5 hours (unhealthy)", "Labels": {"com.docker.compose.project": "immich"}},
            {"Names": ["/old"], "State": "exited", "Status": "Exited (0) 2 weeks ago", "Labels": {}},
        ]
        out = {c["name"]: c for c in docker.parse_containers(items)}
        self.assertEqual(out["jellyfin"], {"name": "jellyfin", "app": "Jellyfin", "state": "up", "uptime": "3 дн"})
        self.assertEqual(out["immich_machine_learning"]["state"], "restart")
        self.assertEqual(out["immich_server"]["state"], "restart")
        self.assertEqual(out["old"]["state"], "down")

    def test_uptime(self):
        self.assertEqual(docker._uptime_ru("Up About an hour"), "1 ч")
        self.assertEqual(docker._uptime_ru("Up 12 minutes (healthy)"), "12 мин")
        self.assertEqual(docker._uptime_ru("Up 40 seconds"), "<1 мин")

    def test_no_socket(self):
        r = docker.containers("/nonexistent/docker.sock")
        self.assertFalse(r["ok"])


class TestApps(unittest.TestCase):
    def test_desktop(self):
        text = "[Desktop Entry]\nType=Application\nName=Video Player\nName[ru]=Видеоплеер\nExec=mpv --player-operation-mode=pseudo-gui -- %U\nCategories=AudioVideo;Video;Player;\n[Desktop Action new]\nName=Other\nExec=other\n"
        a = apps.parse_desktop(text)
        self.assertEqual(a, {"name": "Видеоплеер", "sub": "mpv", "icon": "film", "target": "mpv --player-operation-mode=pseudo-gui --"})

    def test_flatpak(self):
        text = "[Desktop Entry]\nType=Application\nName=Jellyfin Desktop\nExec=/usr/bin/flatpak run --branch=stable --arch=x86_64 --command=jellyfin org.jellyfin.JellyfinDesktop @@u %U @@\nCategories=AudioVideo;\n"
        a = apps.parse_desktop(text)
        self.assertEqual(a["sub"], "org.jellyfin.JellyfinDesktop")
        self.assertNotIn("@@", a["target"])

    def test_hidden(self):
        self.assertIsNone(apps.parse_desktop("[Desktop Entry]\nType=Application\nName=X\nExec=x\nNoDisplay=true\n"))
        self.assertIsNone(apps.parse_desktop("[Desktop Entry]\nType=Application\nName=X\nExec=htop\nTerminal=true\n"))


class TestSway(unittest.TestCase):
    def test_workspace_windows(self):
        tree = {"type": "root", "nodes": [{"type": "output", "nodes": [
            {"type": "workspace", "num": 1, "nodes": [{"type": "con", "app_id": "io.github.trpromin.slimhub", "pid": 10, "nodes": []}]},
            {"type": "workspace", "num": 2, "nodes": [], "floating_nodes": []},
            {"type": "workspace", "num": 3, "nodes": [{"type": "con", "nodes": [{"type": "con", "pid": 22, "app_id": "mpv", "nodes": []}]}]},
        ]}]}
        self.assertEqual(actions.workspace_windows(tree, 1), 1)
        self.assertEqual(actions.workspace_windows(tree, 2), 0)
        self.assertEqual(actions.workspace_windows(tree, 3), 1)
        self.assertEqual(actions.workspace_windows(tree, 9), 0)

    def test_kiosk_argv(self):
        import shutil as _sh
        from unittest import mock
        tile = {"name": "Фото"}
        cfg = {"engine": "auto", "browsers": ["chromium"], "flags": ["--no-first-run"]}
        with mock.patch.object(_sh, "which", lambda n: "/usr/bin/chromium" if n == "chromium" else None):
            self.assertEqual(actions.kiosk_argv(tile, "http://localhost:2283", cfg),
                             ["/usr/bin/chromium", "--no-first-run", "--enable-wayland-ime",
                              "--wayland-text-input-version=3", "--app=http://localhost:2283"])
            # флаги экранной клавиатуры не дублируются и выключаются через "ime": false
            own = {**cfg, "flags": ["--wayland-text-input-version=1"]}
            self.assertEqual(actions.kiosk_argv(tile, "http://x", own)[1:-1],
                             ["--wayland-text-input-version=1", "--enable-wayland-ime"])
            self.assertEqual(actions.kiosk_argv(tile, "http://x", {**cfg, "ime": False}),
                             ["/usr/bin/chromium", "--no-first-run", "--app=http://x"])
            # webkit задан явно — Chromium не используется
            argv = actions.kiosk_argv(tile, "http://x", {**cfg, "engine": "webkit"})
            self.assertEqual(argv[-4:], ["slimhub.webapp", "--title", "Фото", "http://x"])
        with mock.patch.object(_sh, "which", lambda n: None), mock.patch("os.path.exists", lambda p: False):
            # auto без Chromium — встроенное окно
            self.assertIn("slimhub.webapp", actions.kiosk_argv(tile, "http://x", cfg))
            # chromium обязателен, но не найден — понятная ошибка
            r = actions.open_tile({"kind": "url", "mode": "app", "target": "http://x"}, {}, {**cfg, "engine": "chromium"})
            self.assertFalse(r["ok"])
            self.assertIn("Chromium", r["error"])

    def test_open_validation(self):
        self.assertFalse(actions.open_tile({"kind": "url", "target": "ftp://x"}, {})["ok"])
        self.assertFalse(actions.open_tile({"kind": "app", "target": "definitely-not-a-command"}, {})["ok"])
        self.assertFalse(actions.open_tile({"kind": "app", "target": ""}, {})["ok"])


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_CONFIG_HOME"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("XDG_CONFIG_HOME", None)
        self.tmp.cleanup()

    def test_defaults_and_merge(self):
        cfg = config.load_config()
        self.assertEqual(cfg["browser"]["workspace"], 2)
        p = Path(self.tmp.name) / "slimhub" / "config.json"
        self.assertTrue(p.exists())
        p.write_text(json.dumps({"storage": {"type": "mdadm"}}))
        cfg = config.load_config()
        self.assertEqual(cfg["storage"]["type"], "mdadm")
        self.assertEqual(cfg["storage"]["name"], "")  # остальное из значений по умолчанию

    def test_settings_roundtrip(self):
        self.assertIsNone(config.load_settings())
        config.save_settings({"theme": "teal", "city": "Москва"})
        self.assertEqual(config.load_settings(), {"theme": "teal", "city": "Москва"})

    def test_wallpapers(self):
        d = config.wallpaper_dir()
        d.mkdir(parents=True)
        (d / "Мой фон.jpg").write_bytes(b"x")
        (d / "notes.txt").write_text("x")
        w = config.list_wallpapers()
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["id"], "file:Мой фон.jpg")
        self.assertTrue(w[0]["url"].startswith("slimhub://wallpaper/"))


class TestWebDefaults(unittest.TestCase):
    def test_defaults_js_is_valid(self):
        """defaults.js должен оставаться корректным объектом: проверяем через node, если он есть."""
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node не установлен")
        web = Path(__file__).resolve().parents[1] / "slimhub" / "web"
        js, keys_js = web / "defaults.js", web / "keys.js"   # defaults.js берёт заводские кнопки из keys.js
        code = "global.window={};require(%r);require(%r);const d=window.SLIMHUB_DEFAULTS;if(!Array.isArray(d.tiles)||!d.tiles.length)process.exit(1);console.log(d.tiles.length)" % (str(keys_js), str(js))
        r = subprocess.run([node, "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
