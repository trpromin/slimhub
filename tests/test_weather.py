"""Тесты WeatherFeed: повторы при сбое, кэш на диске, смена города. Запуск: python3 -m unittest discover -s tests"""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import weather  # noqa: E402

OK = {"ok": True, "temp": 3.0, "code": 3, "text": "облачно", "icon": "cloud", "city": "Берлин"}
FAIL = {"ok": False, "error": "нет связи с Open-Meteo"}


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FeedCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "weather.json"
        self.published = []
        self.calls = []
        self.feeds = []

    def tearDown(self):
        for f in self.feeds:
            f.stop()
        self.tmp.cleanup()

    def feed(self, results, **kw):
        """results: список ответов fetch по порядку; последний повторяется."""
        results = list(results)

        def fetch(city, units):
            self.calls.append((city, units))
            return results.pop(0) if len(results) > 1 else results[0]

        kw.setdefault("retry", (0.02,))
        kw.setdefault("refresh", 60)
        f = weather.WeatherFeed(self.published.append, self.cache, fetch=fetch, **kw)
        self.feeds.append(f)
        return f


class TestFeed(FeedCase):
    def test_publishes_and_caches(self):
        f = self.feed([OK])
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: self.published))
        self.assertEqual(self.published[0]["temp"], 3.0)
        saved = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual((saved["city"], saved["units"]), ("Берлин", "C"))

    def test_retries_after_failure_and_reports_error_once(self):
        f = self.feed([FAIL, FAIL, OK])
        f.set_target("Берлин")
        f.start()
        self.assertTrue(wait_for(lambda: any(p.get("ok") for p in self.published)))
        self.assertEqual(len(self.calls), 3)
        errors = [p for p in self.published if not p.get("ok")]
        self.assertEqual(len(errors), 1, "ошибка сообщается один раз, не на каждую попытку")
        self.assertFalse(self.published[0]["ok"], "сначала интерфейс узнаёт, что данных пока нет")

    def test_fresh_cache_is_shown_before_network(self):
        self.cache.write_text(json.dumps({"city": "Берлин", "units": "C", "time": time.time() - 600, "data": OK}), encoding="utf-8")
        gate = threading.Event()
        results = []

        def slow(city, units):
            gate.wait(2)
            return OK

        f = weather.WeatherFeed(self.published.append, self.cache, fetch=slow, retry=(0.02,), refresh=60)
        self.feeds.append(f)
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: self.published), "значение с диска показано, пока запрос не вернулся")
        first = self.published[0]
        self.assertTrue(first["cached"])
        self.assertTrue(590 <= first["age"] <= 700)
        gate.set()
        self.assertTrue(wait_for(lambda: len(self.published) >= 2))
        self.assertNotIn("cached", self.published[1])

    def test_stale_cache_is_ignored(self):
        old = time.time() - weather.WeatherFeed.STALE_MAX - 60
        self.cache.write_text(json.dumps({"city": "Берлин", "units": "C", "time": old, "data": OK}), encoding="utf-8")
        f = self.feed([FAIL])
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: self.published))
        self.assertFalse(self.published[0]["ok"], "старое значение не выдаётся за текущее")

    def test_cache_for_other_city_or_units_is_ignored(self):
        self.cache.write_text(json.dumps({"city": "Москва", "units": "C", "time": time.time(), "data": OK}), encoding="utf-8")
        f = self.feed([FAIL])
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: self.published))
        self.assertFalse(self.published[0]["ok"])

    def test_failed_refresh_keeps_good_value_on_screen(self):
        f = self.feed([OK, FAIL, FAIL], refresh=0.03)
        f.set_target("Берлин")
        f.start()
        self.assertTrue(wait_for(lambda: len(self.calls) >= 3))
        time.sleep(0.1)
        self.assertTrue(all(p["ok"] for p in self.published), "сбой обновления не затирает показанную погоду")

    def test_target_change_refetches(self):
        f = self.feed([OK])
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: len(self.calls) == 1))
        f.set_target("Москва", "F")
        self.assertTrue(wait_for(lambda: ("Москва", "F") in self.calls))

    def test_same_target_does_not_refetch(self):
        f = self.feed([OK])
        f.set_target("Берлин", "C")
        f.start()
        self.assertTrue(wait_for(lambda: len(self.calls) == 1))
        f.set_target("  Берлин ", "C")
        time.sleep(0.15)
        self.assertEqual(len(self.calls), 1)

    def test_same_target_while_failing_retries_now(self):
        f = self.feed([FAIL, OK], retry=(30,), min_gap=0.05)
        f.set_target("Берлин")
        f.start()
        self.assertTrue(wait_for(lambda: len(self.calls) == 1))
        time.sleep(0.1)
        f.set_target("Берлин")          # пользователь или интерфейс снова просит: не ждать 30 с
        self.assertTrue(wait_for(lambda: any(p.get("ok") for p in self.published)))

    def test_same_target_right_after_failure_is_not_retried_at_once(self):
        f = self.feed([FAIL, OK], retry=(30,), min_gap=5)
        f.set_target("Берлин")
        f.start()
        self.assertTrue(wait_for(lambda: len(self.calls) == 1))
        f.set_target("Берлин")          # просьба сразу после неудачи (как при старте интерфейса): без мгновенного повтора
        time.sleep(0.15)
        self.assertEqual(len(self.calls), 1)

    def test_no_city_no_request(self):
        f = self.feed([OK])
        f.set_target("   ")
        f.start()
        time.sleep(0.1)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
