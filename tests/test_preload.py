"""Тесты «Улучшения быстродействия» (slimhub/preload.py, slimhub/warm.py). Запуск: python3 -m unittest discover -s tests"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import preload  # noqa: E402
from slimhub.cinema.service import BACKDROP_SIZE, POSTER_SIZE, cached_image, image_path  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402
from slimhub.photos.service import cached_thumb  # noqa: E402

LINUX = sys.platform.startswith("linux")

HA = {"id": "ha", "name": "Home Assistant", "kind": "url", "mode": "app", "ws": 10, "target": "http://localhost:8123"}
CK = {"id": "ck", "name": "Cockpit", "kind": "url", "mode": "app", "ws": 6, "target": "https://localhost:9090"}
JF = {"id": "jf", "name": "Кинотеатр", "kind": "app", "ws": 3, "target": "slimhub-cinema"}
PF = {"id": "pf", "name": "Фотографии", "kind": "app", "ws": 4, "target": "slimhub-photos"}
FF = {"id": "ff", "name": "Браузер", "kind": "app", "ws": 2, "target": "firefox"}
TAB = {"id": "tab", "name": "Вкладка", "kind": "url", "mode": "tab", "target": "https://example.org"}
PH = {"id": "ph-immich", "ph": "immich", "kind": "url", "mode": "app", "ws": 8, "target": "http://localhost/app-store/x"}
RT = {"id": "rt:jellyfin:migrated", "kind": "url", "mode": "app", "ws": 11, "target": "http://localhost:8091"}
TILES = [JF, PF, PH, FF, RT, CK, HA, TAB]


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.dir)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class KindTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(preload.tile_kind(HA), "kiosk")
        self.assertEqual(preload.tile_kind(JF), "cinema")
        self.assertEqual(preload.tile_kind(PF), "photos")
        self.assertEqual(preload.tile_kind({**PF, "id": "mu", "target": "slimhub-music"}), "music")
        self.assertEqual(preload.tile_kind({**JF, "target": "/usr/local/bin/slimhub-cinema --windowed"}), "cinema")

    def test_not_preloadable(self):
        for t in (FF, TAB, {**HA, "visible": False}, {**HA, "target": "ftp://x"}, {**HA, "id": ""},
                  {**JF, "target": "slimhub-cinema 'oops"}, None, "x"):
            self.assertIsNone(preload.tile_kind(t), t)

    def test_tile_key_is_safe_filename(self):
        self.assertEqual(preload.tile_key("rt:jellyfin:migrated"), "rt_jellyfin_migrated")
        self.assertEqual(preload.tile_key("../../etc"), ".._.._etc")
        self.assertEqual(preload.tile_key(""), "tile")
        self.assertNotIn("/", preload.tile_key("a/b"))

    def test_levels(self):
        self.assertEqual(preload.normalize_level("high"), "high")
        self.assertEqual(preload.normalize_level("turbo"), "off")
        self.assertEqual(preload.normalize_level(None), "off")


class UsageTest(TmpCase):
    def test_decay_and_persistence(self):
        clock = Clock()
        u = preload.Usage(self.dir / "usage.json", clock)
        u.record("ha")
        self.assertAlmostEqual(u.score("ha"), 1.0)
        clock.t += preload.HALF_LIFE
        self.assertAlmostEqual(u.score("ha"), 0.5)
        u.record("ha")
        self.assertAlmostEqual(u.score("ha"), 1.5)
        again = preload.Usage(self.dir / "usage.json", clock)
        self.assertAlmostEqual(again.score("ha"), 1.5)
        self.assertEqual(again.score("nope"), 0.0)

    def test_frequent_beats_single_recent(self):
        clock = Clock()
        u = preload.Usage(self.dir / "usage.json", clock)
        for _ in range(5):
            u.record("jf")
        clock.t += 86400
        u.record("ck")      # один запуск вчера-сегодня не вытесняет постоянное приложение
        self.assertGreater(u.score("jf"), u.score("ck"))

    def test_forgotten_entries_dropped(self):
        clock = Clock()
        u = preload.Usage(self.dir / "usage.json", clock)
        u.record("old")
        clock.t += 30 * preload.HALF_LIFE
        u.record("new")
        self.assertNotIn("old", u.data)

    def test_broken_file(self):
        (self.dir / "usage.json").write_text("{broken")
        self.assertEqual(preload.Usage(self.dir / "usage.json").data, {})
        (self.dir / "usage.json").write_text('{"a": {"s": "x", "t": 1}, "b": {"s": 2, "t": 1}}')
        self.assertEqual(list(preload.Usage(self.dir / "usage.json").data), ["b"])


class PickTest(TmpCase):
    def usage(self, *ids):
        clock = Clock()
        u = preload.Usage(self.dir / "usage.json", clock)
        for i in ids:
            clock.t += 60
            u.record(i)
        return u

    def ids(self, level, u):
        return [t["id"] for t, _ in preload.pick(level, TILES, u)]

    def test_off_and_low_have_no_windows(self):
        u = self.usage("ha")
        self.assertEqual(self.ids("off", u), [])
        self.assertEqual(self.ids("low", u), [])

    def test_without_history_home_screen_order(self):
        u = self.usage()
        # пример-заготовка (ph) без запусков пропускается, Firefox и вкладка не подходят
        self.assertEqual(self.ids("medium", u), ["jf", "pf", "rt:jellyfin:migrated"])
        self.assertEqual(self.ids("high", u), ["jf", "pf", "rt:jellyfin:migrated", "ck", "ha"])

    def test_recent_first_then_order(self):
        u = self.usage("ha", "ck", "ha")
        self.assertEqual(self.ids("medium", u), ["ha", "ck", "jf"])

    def test_max_takes_all(self):
        u = self.usage("ph-immich")
        got = self.ids("max", u)
        self.assertEqual(set(got), {"jf", "pf", "ph-immich", "rt:jellyfin:migrated", "ck", "ha"})
        self.assertEqual(got[0], "ph-immich")

    def test_warm_argv(self):
        argv = preload.warm_argv(TILES)
        self.assertEqual(argv[:4], [sys.executable, "-P", "-m", "slimhub.warm"])
        self.assertIn("--cinema", argv)
        self.assertIn("--photos", argv)
        self.assertIn("http://localhost:8123", argv)
        self.assertNotIn("http://localhost/app-store/x", argv)    # заготовки не греем
        self.assertNotIn("https://example.org", argv)              # вкладка браузера — не киоск
        self.assertIsNone(preload.warm_argv([FF, TAB]))

    def test_window_argv(self):
        argv = preload.window_argv(RT, "kiosk")
        self.assertEqual(argv[-2:], ["--preload", "rt_jellyfin_migrated"])
        self.assertIn("slimhub.webapp", argv)
        with mock.patch.object(preload.shutil, "which", return_value="/usr/local/bin/slimhub-cinema"):
            self.assertEqual(preload.window_argv(JF, "cinema"), ["slimhub-cinema", "--preload", "jf"])
        with mock.patch.object(preload.shutil, "which", return_value=None):
            self.assertIsNone(preload.window_argv(JF, "cinema"))


@unittest.skipUnless(LINUX, "pid-файлы и сигналы проверяются на Linux")
class HiddenProcessTest(TmpCase):
    def start(self, key):
        # процесс с --preload <ключ> в командной строке, как скрытое окно
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "--preload", key])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        preload.runtime_dir().mkdir(parents=True, exist_ok=True)
        preload.pid_path(key).write_text(f"{p.pid}\n")
        return p

    def test_hidden_pid_and_stop(self):
        p = self.start("ha")
        self.assertEqual(preload.hidden_pid("ha"), p.pid)
        self.assertEqual(preload.hidden_keys(), ["ha"])
        self.assertTrue(preload.stop_hidden("ha"))
        p.wait(5)
        self.assertIsNone(preload.hidden_pid("ha"))
        self.assertFalse(preload.pid_path("ha").exists())    # устаревший pid-файл удалён

    def test_foreign_pid_is_not_ours(self):
        preload.runtime_dir().mkdir(parents=True, exist_ok=True)
        preload.pid_path("ha").write_text(f"{os.getpid()}\n")    # живой процесс, но без --preload ha
        self.assertIsNone(preload.hidden_pid("ha"))

    def test_reveal_sends_sigusr2(self):
        self.start("ha")
        with mock.patch.object(preload.os, "kill") as kill:
            kill.side_effect = lambda pid, sig: None
            with mock.patch.object(preload, "_is_hidden_process", return_value=True):
                self.assertTrue(preload.reveal(HA))
        self.assertEqual(kill.call_args[0][1], preload.signal.SIGUSR2)
        self.assertFalse(preload.reveal(CK))      # у Cockpit скрытого окна нет
        self.assertFalse(preload.reveal(FF))      # программа без скрытого старта


class WebKitSignalTest(unittest.TestCase):
    def test_nobody_takes_sigusr1(self):
        """SIGUSR1 занят JavaScriptCore (остановка потоков при сборке мусора): свой обработчик вешает окно WebKit."""
        root = Path(preload.__file__).resolve().parent
        bad = [str(p.relative_to(root)) for p in root.rglob("*.py")
               if "signal.SIGUSR1" in p.read_text(encoding="utf-8")]
        self.assertEqual(bad, [])


class PreloaderStepTest(TmpCase):
    def make(self, level, tiles, hidden=(), windows=(), mem=8 * preload.GiB, history=()):
        clock = Clock()
        u = preload.Usage(self.dir / "usage.json", clock)
        for i in history:
            clock.t += 60
            u.record(i)
        spawned, stopped = [], []
        p = preload.Preloader(u, spawn=spawned.append, has_windows=lambda ws: ws in windows,
                              mem=lambda: mem, start_delay=3600, gap=0, check=3600)
        p.level, p.tiles, p.configured = level, list(tiles), True
        self.addCleanup(p.stop)
        hk = mock.patch.object(preload, "hidden_keys", return_value=list(hidden))
        sh = mock.patch.object(preload, "stop_hidden", side_effect=lambda k: stopped.append(k) or True)
        wh = mock.patch.object(preload.shutil, "which", side_effect=lambda c: "/usr/local/bin/" + c)
        for m in (hk, sh, wh):
            m.start()
            self.addCleanup(m.stop)
        return p, spawned, stopped

    @staticmethod
    def windows(spawned):
        return [a[-1] for a in spawned if "--preload" in a]

    def test_low_warms_only(self):
        p, spawned, _ = self.make("low", TILES)
        p.step()
        self.assertEqual(len(spawned), 1)
        self.assertIn("slimhub.warm", spawned[0])
        p.step()
        self.assertEqual(len(spawned), 1)     # прогрев один раз

    def test_medium_launches_three(self):
        p, spawned, _ = self.make("medium", TILES, history=("ha",))
        p.step()
        self.assertEqual(self.windows(spawned), ["ha", "jf", "pf"])

    def test_skips_running_and_visible(self):
        # Фильмотека уже открыта (окно на столе 3), Фото уже готовы скрыто
        p, spawned, _ = self.make("medium", TILES, hidden=("pf",), windows=(3,))
        p.step()
        self.assertEqual(self.windows(spawned), ["rt_jellyfin_migrated"])

    def test_no_relaunch_loop(self):
        p, spawned, _ = self.make("medium", TILES)
        p.step()
        p.step()      # окна «закрылись» (hidden пуст), но повтор не раньше RELAUNCH
        self.assertEqual(len(self.windows(spawned)), 3)

    def test_low_memory_blocks_new_windows(self):
        p, spawned, _ = self.make("high", TILES, mem=1.2 * preload.GiB)
        p.step()
        self.assertEqual(self.windows(spawned), [])

    def test_very_low_memory_closes_least_important(self):
        p, _, stopped = self.make("high", TILES, hidden=("jf", "ck"), mem=0.5 * preload.GiB)
        p.step()
        self.assertEqual(stopped, ["ck"])

    def test_extra_hidden_closed(self):
        p, _, stopped = self.make("medium", TILES, hidden=("ha", "gone"), history=("jf", "pf", "ck"))
        p.step()
        self.assertEqual(sorted(stopped), ["gone", "ha"])

    def test_duplicate_of_visible_window_closed(self):
        p, spawned, stopped = self.make("medium", TILES, hidden=("jf",), windows=(3,))
        p.step()
        self.assertIn("jf", stopped)
        self.assertNotIn("jf", self.windows(spawned))

    def test_off_closes_all_hidden(self):
        p, spawned, stopped = self.make("off", TILES, hidden=("jf", "ha"))
        p.step()
        self.assertEqual(sorted(stopped), ["ha", "jf"])
        self.assertEqual(spawned, [])

    def test_configure_returns_plan(self):
        p, _, _ = self.make("off", [])
        res = p.configure("medium", TILES + ["junk"])
        self.assertTrue(res["ok"])
        self.assertEqual(res["level"], "medium")
        self.assertEqual(res["windows"], ["jf", "pf", "rt:jellyfin:migrated"])
        self.assertEqual(p.configure("bogus", None)["level"], "off")


class FakeJf:
    server = "http://jf:8096"

    def __init__(self):
        self.calls = []

    def image(self, path, params):
        self.calls.append((path, params))
        return b"jpeg", "image/jpeg"


class FakeImmich:
    server = "http://im:2283"

    def __init__(self):
        self.calls = []

    def thumbnail(self, asset_id, size):
        self.calls.append((asset_id, size))
        return b"jpeg", "image/jpeg"


class ImageKeysTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = ImageCache(Path(self.tmp.name))

    def test_warm_key_matches_window_request(self):
        poster = "/Items/abc/Images/Primary?tag=f00"
        # адрес, который строит страница (cinema/web/bridge.js → imageUrl), и разбор, как в cinema/app.py on_scheme
        u = urlparse("slimhub-cinema://img" + poster + "&" + POSTER_SIZE)
        from_window = unquote(u.path) + ("?" + u.query if u.query else "")
        self.assertEqual(image_path(poster, POSTER_SIZE), from_window)
        self.assertEqual(image_path("/Items/x/Images/Backdrop/0", BACKDROP_SIZE), "/Items/x/Images/Backdrop/0?" + BACKDROP_SIZE)

    def test_cinema_warm_then_window_hits_cache(self):
        c = FakeJf()
        path = image_path("/Items/abc/Images/Primary?tag=f00", POSTER_SIZE)
        self.assertTrue(cached_image(c, self.cache, path, load=False))
        self.assertEqual(c.calls, [("/Items/abc/Images/Primary", {"tag": "f00", "maxHeight": "600", "quality": "85"})])
        self.assertTrue(cached_image(c, self.cache, path, load=False))     # уже в кэше: без запроса
        self.assertEqual(cached_image(c, self.cache, path), (b"jpeg", "image/jpeg"))
        self.assertEqual(len(c.calls), 1)

    def test_photos_warm_then_window_hits_cache(self):
        c = FakeImmich()
        self.assertTrue(cached_thumb(c, self.cache, "a-1", "thumb", load=False))
        self.assertEqual(cached_thumb(c, self.cache, "a-1", "thumb"), (b"jpeg", "image/jpeg"))
        self.assertEqual(c.calls, [("a-1", "thumbnail")])

    def test_not_an_image(self):
        c = FakeJf()
        c.image = lambda p, q: (b"<html>", "text/html")
        self.assertIsNone(cached_image(c, self.cache, "/Items/a/Images/Primary?tag=1"))


class WarmTest(unittest.TestCase):
    def test_local_hosts(self):
        from slimhub.warm import is_local_host
        for h in ("localhost", "192.168.1.110", "10.0.0.2", "nas.local", "[::1]"):
            self.assertTrue(is_local_host(h), h)
        for h in ("example.org", "8.8.8.8", ""):
            self.assertFalse(is_local_host(h), h)

    def test_unreachable_url_is_not_error(self):
        from slimhub.warm import warm_url
        t = time.monotonic()
        self.assertFalse(warm_url("http://127.0.0.1:9/", timeout=2))
        self.assertLess(time.monotonic() - t, 5)


if __name__ == "__main__":
    unittest.main()
