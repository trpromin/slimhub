"""Тесты ярлыков приложений Runtipi. Запуск: python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import docker  # noqa: E402


def ctr(urn, service, state="running", ports=None):
    app = urn.split(":")[0]
    return {
        "Names": [f"/{app}-{service}"], "State": state, "Status": "Up 1 hour",
        "Labels": {"runtipi.managed": "true", "runtipi.appurn": urn, "com.docker.compose.service": service,
                   "com.docker.compose.project": app + "-migrated"},
        "Ports": ports or [],
    }


def port(public, private, ip="0.0.0.0"):
    return {"IP": ip, "PrivatePort": private, "PublicPort": public, "Type": "tcp"}


class RuntipiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repos = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def app(self, app_id, cfg):
        d = os.path.join(self.repos, "migrated", "apps", app_id)
        os.makedirs(os.path.join(d, "metadata"))
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def test_main_service_port_name_categories(self):
        self.app("immich", {"name": "Immich", "short_desc": "Photo backup", "port": 8128, "categories": ["data", "photography"]})
        items = [
            ctr("immich:migrated", "immich-redis"),
            ctr("immich:migrated", "immich", ports=[port(8128, 2283, "::"), port(8128, 2283)]),
            ctr("immich:migrated", "immich-db", ports=[port(5433, 5432)]),
        ]
        (a,) = docker.parse_runtipi(items, self.repos)
        self.assertEqual(a["urn"], "immich:migrated")
        self.assertEqual(a["name"], "Immich")
        self.assertEqual(a["sub"], "Photo backup")
        self.assertEqual(a["url"], "http://localhost:8128")   # порт главной службы, а не базы данных
        self.assertTrue(a["running"])
        self.assertEqual(a["categories"], ["data", "photography"])

    def test_runtipi_down(self):
        def core(name, state="running"):
            return {"Names": ["/" + name], "State": state, "Labels": {"com.docker.compose.project": "runtipi"}}
        app = ctr("jellyfin:migrated", "jellyfin", state="exited")
        ok = [core("runtipi"), core("runtipi-db"), app]
        self.assertFalse(docker.runtipi_down(ok, True))                        # остановлено приложение, а не Runtipi
        self.assertTrue(docker.runtipi_down([core("runtipi"), core("runtipi-db", "exited")], True))
        self.assertFalse(docker.runtipi_down([core("runtipi", "restarting")], True))
        self.assertTrue(docker.runtipi_down([app], True))                      # контейнеров Runtipi нет вовсе
        self.assertTrue(docker.runtipi_down(None, True))                       # Docker не отвечает
        self.assertFalse(docker.runtipi_down(None, False))                     # Runtipi не установлен — не тревога
        self.assertFalse(docker.containers(self.repos + "/нет.sock", {"repos": self.repos + "/нет"})["runtipiDown"])
        self.assertTrue(docker.containers(self.repos + "/нет.sock", {"repos": self.repos})["runtipiDown"])

    def test_user_port_https_suffix(self):
        self.app("plex", {"name": "Plex", "https": True, "url_suffix": "web"})
        (a,) = docker.parse_runtipi([ctr("plex:migrated", "plex", ports=[port(32401, 32400)])], self.repos, host="tv.local")
        self.assertEqual(a["url"], "https://tv.local:32401/web")

    def test_skips_no_gui_no_port_and_foreign(self):
        self.app("pihole-exporter", {"name": "Exporter", "no_gui": True})
        self.app("worker", {"name": "Worker"})
        items = [
            ctr("pihole-exporter:migrated", "pihole-exporter", ports=[port(9617, 9617)]),
            ctr("worker:migrated", "worker"),                             # работает без опубликованного порта
            {"Names": ["/runtipi"], "State": "running", "Labels": {"com.docker.compose.project": "runtipi"},
             "Ports": [port(80, 80)]},                                       # сам Runtipi — без меток приложения
        ]
        self.assertEqual(docker.parse_runtipi(items, self.repos), [])

    def test_stopped_app_and_missing_store_files(self):
        items = [ctr("jellyfin:migrated", "jellyfin", state="exited", ports=[])]
        (a,) = docker.parse_runtipi(items, self.repos)                   # остановлен — порта нет, но приложение есть
        self.assertEqual((a["url"], a["running"]), (None, False))
        items = [ctr("jellyfin:migrated", "jellyfin", ports=[port(8091, 8096)])]
        (a,) = docker.parse_runtipi(items, self.repos)                   # нет config.json — имя из id, без категорий
        self.assertEqual((a["name"], a["url"], a["categories"]), ("jellyfin", "http://localhost:8091", []))

    def test_dns_ports_are_not_the_web_port(self):
        # AdGuard Home: Docker перечисляет порты в любом порядке, ярлык должен вести на веб-порт, а не на DNS (53/853)
        web, dns, dot = port(8104, 80), port(53, 53), port(853, 853)
        for ports in ([dns, dot, web], [web, dns, dot], [dot, web, dns], [dns, dot, port(8104, 80, "::")]):
            (a,) = docker.parse_runtipi([ctr("adguard:migrated", "adguard", ports=ports)], self.repos)
            self.assertEqual(a["url"], "http://localhost:8104")
        # только DNS (веб-интерфейса нет) — порта нет, ярлык не создаётся
        self.assertEqual(docker.parse_runtipi([ctr("pihole:migrated", "pihole", ports=[dns, dot])], self.repos), [])

    def test_main_service_crashing_keeps_app(self):
        # Immich: база и redis работают, главная служба перезапускается без порта — приложение не «без интерфейса»
        items = [
            ctr("immich:migrated", "immich", state="restarting"),
            ctr("immich:migrated", "immich-db", ports=[]),
            ctr("immich:migrated", "immich-redis"),
        ]
        (a,) = docker.parse_runtipi(items, self.repos)
        self.assertEqual((a["urn"], a["url"]), ("immich:migrated", None))

    def test_path_traversal_in_urn_ignored(self):
        items = [ctr("../../etc:migrated", "x", ports=[port(1234, 1)])]
        (a,) = docker.parse_runtipi(items, self.repos)
        self.assertEqual(a["categories"], [])
        self.assertEqual(a["name"], "../../etc")


if __name__ == "__main__":
    unittest.main()
