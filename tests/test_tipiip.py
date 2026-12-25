"""Адрес сервера в Runtipi (slimhub/tipiip.py): помощник slimhub-tipi-ip на подставных ip и docker."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import tipiip as t  # noqa: E402

SETTINGS = ('{\n  "domain": "example.com",\n  "port": 80,\n  "listenIp": "192.168.1.110",\n'
            '  "internalIp": "192.168.1.110",\n  "appsRepoUrl": "https://github.com/runtipi/runtipi-appstore"\n}')
ENV = "ROOT_FOLDER_HOST=/opt/runtipi\nINTERNAL_IP=192.168.1.110\nNGINX_PORT=80\n"


class FakeRunner(t.Runner):
    """ip -j addr/route и docker inspect/compose; Runtipi при старте пишет INTERNAL_IP в .env из listenIp."""

    def __init__(self, case):
        self.case = case
        self.clock = 1000.0
        self.calls = []
        self.links = {"wlx0": ["192.168.1.111"], "docker0": ["172.17.0.1"], "tun0": ["172.16.219.2"]}
        self.routes = [{"dst": "default", "dev": "tun0", "metric": 0},
                       {"dst": "default", "dev": "wlx0", "prefsrc": "192.168.1.111", "metric": 600}]
        self.compose_rc = 0
        self.runtipi_regenerates = True
        self.ctr_env = "192.168.1.110"

    def now(self):
        return self.clock

    def sleep(self, sec):
        self.clock += sec

    def run(self, cmd, timeout=60):
        self.calls.append(cmd)
        out, rc = "", 0
        if cmd[:4] == ["ip", "-j", "-4", "addr"]:
            out = json.dumps([{"ifname": d, "addr_info": [{"family": "inet", "local": ip, "scope": "global"} for ip in ips]}
                              for d, ips in self.links.items()])
        elif cmd[:4] == ["ip", "-j", "-4", "route"]:
            out = json.dumps(self.routes)
        elif cmd[:2] == ["docker", "inspect"]:
            out = json.dumps([{"State": {"Running": True}, "Config": {"Env": ["NODE_ENV=production", f"INTERNAL_IP={self.ctr_env}"], "Labels": {
                "com.docker.compose.project": "runtipi", "com.docker.compose.service": "runtipi",
                "com.docker.compose.project.working_dir": str(t.TIPI),
                "com.docker.compose.project.config_files": str(t.TIPI / "docker-compose.yml"),
                "com.docker.compose.project.environment_file": str(t.TIPI / ".env")}}}])
        elif cmd[:2] == ["docker", "compose"]:
            rc = self.compose_rc
            if rc == 0:
                env = t.env_path().read_text()
                self.ctr_env = re.search(r"(?m)^INTERNAL_IP=(.*)$", env).group(1)
                if self.runtipi_regenerates:
                    ip = json.loads(t.settings_path().read_text())["listenIp"]
                    t.env_path().write_text(re.sub(r"(?m)^INTERNAL_IP=.*$", f"INTERNAL_IP={ip}", env))
                else:                                    # Runtipi вернул прежний адрес (как будто берёт его не оттуда)
                    t.env_path().write_text(re.sub(r"(?m)^INTERNAL_IP=.*$", "INTERNAL_IP=192.168.1.110", env))
        return subprocess.CompletedProcess(cmd, rc, out, "")

    def composes(self):
        return [c for c in self.calls if c[:2] == ["docker", "compose"]]


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        (root / "tipi" / "state").mkdir(parents=True)
        for k, v in (("TIPI", root / "tipi"), ("STATE_DIR", root / "state"), ("STATUS_FILE", root / "state" / "status.json")):
            p = mock.patch.object(t, k, v)
            p.start()
            self.addCleanup(p.stop)
        t.settings_path().write_text(SETTINGS)
        t.env_path().write_text(ENV)
        self.r = FakeRunner(self)

    def settings(self):
        return json.loads(t.settings_path().read_text())

    def later(self, sec):
        self.r.clock += sec


class TestCheck(Case):
    def test_address_still_on_the_server_is_left_alone(self):
        self.r.links["eth0"] = ["192.168.1.110"]
        self.assertEqual(t.check(self.r)["state"], "ok")
        self.assertEqual(t.settings_path().read_text(), SETTINGS)
        self.assertFalse(self.r.composes())

    def test_waits_before_changing_then_sets_the_default_route_address(self):
        st = t.check(self.r)
        self.assertEqual((st["state"], st["old"], st["new"]), ("stale", "192.168.1.110", "192.168.1.111"))
        self.later(t.GRACE - 10)
        self.assertEqual(t.check(self.r)["state"], "stale")
        self.assertFalse(self.r.composes())
        self.later(20)
        st = t.check(self.r)
        self.assertEqual((st["state"], st["addr"], st["fixed"]["old"]), ("ok", "192.168.1.111", "192.168.1.110"))
        s = self.settings()
        self.assertEqual((s["listenIp"], s["internalIp"]), ("192.168.1.111", "192.168.1.111"))
        # меняются только два поля, порядок и вид файла прежние (Runtipi пишет без перевода строки в конце)
        self.assertEqual(t.settings_path().read_text(), SETTINGS.replace("192.168.1.110", "192.168.1.111"))
        self.assertEqual(t.env_path().read_text(), ENV.replace("192.168.1.110", "192.168.1.111"))
        self.assertEqual((t.TIPI / "state" / "settings.json.slimhub-prev").read_text(), SETTINGS)
        self.assertEqual(self.r.composes(), [["docker", "compose", "-p", "runtipi", "--project-directory", str(t.TIPI),
                                              "-f", str(t.TIPI / "docker-compose.yml"), "--env-file", str(t.TIPI / ".env"),
                                              "up", "-d", "--no-deps", "--force-recreate", "runtipi"]])
        self.assertIsNone(t.summary(now=self.r.clock))

    def test_short_outage_does_not_change_anything(self):
        t.check(self.r)
        self.later(60)
        self.r.links["eth0"] = ["192.168.1.110"]                # кабель вернулся
        self.assertEqual(t.check(self.r)["state"], "ok")
        del self.r.links["eth0"]
        self.later(t.GRACE - 10)                                 # отсчёт начался заново
        self.assertEqual(t.check(self.r)["state"], "stale")
        self.assertFalse(self.r.composes())

    def test_vpn_docker_and_bridges_are_not_the_server_address(self):
        self.r.links["docker0"] = ["192.168.1.110"]              # совпадение на мосту Docker не в счёт
        st = t.check(self.r)
        self.assertEqual((st["state"], st["new"]), ("stale", "192.168.1.111"))   # маршрут через tun0 пропущен

    def test_cable_wins_over_wifi_by_metric(self):
        self.r.links["eth0"] = ["192.168.1.50"]
        self.r.routes.append({"dst": "default", "dev": "eth0", "metric": 100})
        self.assertEqual(t.check(self.r)["new"], "192.168.1.50")

    def test_no_network_no_change(self):
        self.r.routes = []
        self.later(1)
        self.assertEqual(t.check(self.r)["state"], "nonet")
        self.later(t.GRACE * 3)
        self.assertEqual(t.check(self.r)["state"], "nonet")
        self.assertFalse(self.r.composes())

    def test_old_address_left_in_env_is_noticed(self):
        """Настройки уже новые (прошлая попытка), а Runtipi работает со старым .env — это не «в порядке»."""
        t.settings_path().write_text(SETTINGS.replace("192.168.1.110", "192.168.1.111"))
        st = t.check(self.r)
        self.assertEqual((st["state"], st["old"], st["new"]), ("stale", "192.168.1.110", "192.168.1.111"))

    def test_without_runtipi_nothing_to_do(self):
        t.settings_path().unlink()
        self.assertEqual(t.check(self.r)["state"], "none")
        self.assertIsNone(t.summary(now=self.r.clock))


class TestFailure(Case):
    def test_not_taken_by_runtipi_is_shown_and_not_retried_until_the_button(self):
        self.r.runtipi_regenerates = False
        t.check(self.r)
        self.later(t.GRACE + 1)
        st = t.check(self.r)
        self.assertEqual((st["state"], st["error"]), ("failed", "not_applied"))
        self.assertEqual(t.summary(now=self.r.clock), {"state": "failed", "old": "192.168.1.110", "new": "192.168.1.111", "error": "not_applied"})
        n = len(self.r.composes())
        for _ in range(5):                                       # таймер: эту пару больше не пробует
            self.later(600)
            self.assertEqual(t.check(self.r)["state"], "failed")
        self.assertEqual(len(self.r.composes()), n)
        self.r.runtipi_regenerates = True                        # кнопка «Исправить»
        st = t.check(self.r, force=True)
        self.assertEqual(st["state"], "ok")
        self.assertIsNone(t.summary(now=self.r.clock))

    def test_compose_error(self):
        self.r.compose_rc = 1
        self.assertEqual(t.check(self.r, force=True)["error"], "compose_failed")

    def test_fix_button_works_without_waiting(self):
        self.assertEqual(t.check(self.r, force=True)["state"], "ok")
        self.assertEqual(self.settings()["listenIp"], "192.168.1.111")

    def test_stale_for_long_is_shown(self):
        with mock.patch.object(t, "apply", lambda r, new: None):
            t.check(self.r)
        self.assertIsNone(t.summary(now=self.r.clock + 60))
        self.assertEqual(t.summary(now=self.r.clock + t.ATTN_AFTER + 1)["state"], "stale")

    @unittest.skipIf(os.name == "nt", "права файлов — только на Linux")
    def test_status_is_readable_by_the_launcher(self):
        t.check(self.r)
        self.assertEqual(t.STATUS_FILE.stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
