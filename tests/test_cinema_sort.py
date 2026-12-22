"""Фильмотека: сортировка и фильтр списка (slimhub/cinema/web/sort.js, нужен node) и выбор следующей серии.
Запуск: python3 -m unittest tests.test_cinema_sort -v"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub.cinema.providers import Provider, ProviderError, next_episode  # noqa: E402

SORT_JS = ROOT / "slimhub" / "cinema" / "web" / "sort.js"
ITEMS = [
    {"id": "a", "name": "Арка", "year": 2020, "rating": 7.1, "added": "2026-01-05", "played": True, "genres": ["Драма"]},
    {"id": "b", "name": "Берег", "year": None, "rating": None, "added": "2026-03-01", "played": False,
     "genres": ["Драма"], "genresAll": ["Драма", "Комедия", "Семейный", "Вестерн"]},
    {"id": "c", "name": "Весна", "year": 2024, "rating": 8.2, "added": "2026-02-01", "played": False, "genres": ["Комедия"]},
    {"id": "d", "name": "Гроза", "year": 2020, "rating": 6.0, "added": "", "played": False, "genres": []},
]


def js(expr):
    code = f"require({json.dumps(str(SORT_JS))});const S=globalThis.CinemaSort,I={json.dumps(ITEMS)};" \
           f"process.stdout.write(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def order(**prefs):
    return "".join(js(f"S.arrange(I,{json.dumps(prefs)}).map(x=>x.id)"))


@unittest.skipUnless(shutil.which("node"), "нет node")
class SortTest(unittest.TestCase):
    def test_name_keeps_source_order(self):
        self.assertEqual(order(), "abcd")
        self.assertEqual(order(by="name", desc=True), "dcba")

    def test_missing_values_last_and_ties_by_name(self):
        self.assertEqual(order(by="year"), "adcb")
        self.assertEqual(order(by="year", desc=True), "cadb")
        self.assertEqual(order(by="rating", desc=True), "cadb")
        self.assertEqual(order(by="added", desc=True), "bcad")

    def test_filter(self):
        self.assertEqual(order(unplayed=True), "bcd")
        self.assertEqual(order(genre="Вестерн"), "b")       # жанр за пределами первых трёх
        self.assertEqual(order(genre="Драма", unplayed=True), "b")

    def test_source_list_not_changed(self):
        self.assertEqual("".join(js("(S.arrange(I,{desc:true}),S.arrange(I,{by:'year'}),I.map(x=>x.id))")), "abcd")

    def test_only_available_keys(self):
        self.assertEqual(js("S.keys(I)"), ["name", "year", "added", "rating"])
        self.assertEqual(js("S.keys([{name:'x',year:null,rating:null}])"), ["name"])
        self.assertEqual(len(js("S.genres(I)")), 4)


class NextEpisodeTest(unittest.TestCase):
    EPS = [{"id": "s1", "season": 0}, {"id": "a", "season": 1}, {"id": "s2", "season": 0},
           {"id": "b", "season": 1}, {"id": "c", "season": 2}]

    def next(self, i):
        e = next_episode(self.EPS, i)
        return e and e["id"]

    def test_order(self):
        self.assertEqual(self.next("a"), "b")       # спецвыпуск между сериями пропущен
        self.assertEqual(self.next("b"), "c")
        self.assertEqual(self.next("s1"), "s2")
        self.assertIsNone(self.next("s2"))
        self.assertIsNone(self.next("c"))
        self.assertIsNone(self.next("нет"))

    def test_module_gets_it_from_episodes(self):
        eps = self.EPS

        class Mod(Provider):
            def cmd_episodes(self, a):
                return {"ok": True, "episodes": eps}

        self.assertEqual(Mod({}).cmd_nextEpisode({"id": "a", "seriesId": "x"})["item"]["id"], "b")
        with self.assertRaises(ProviderError):
            Provider({}).cmd_nextEpisode({"id": "a", "seriesId": "x"})


if __name__ == "__main__":
    unittest.main()
