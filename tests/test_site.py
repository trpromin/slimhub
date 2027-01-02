"""Сайт проекта (site/): тексты на трёх языках полные, английский в index.html совпадает со словарём, всё лежит в репозитории."""
import html
import json
import re
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"


def read(name):
    return (SITE / name).read_text(encoding="utf-8")


def shape(value):
    """Строение без самих текстов: ключи, длины списков, номера плиток."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(v) for v in value]
    return "текст" if isinstance(value, str) else value


class TestSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = read("texts.js")
        cls.texts = json.loads(js[js.index("window.TEXTS =") + len("window.TEXTS ="):].strip().rstrip(";"))
        cls.page = read("index.html")

    def test_languages_are_complete(self):
        self.assertEqual(list(self.texts), ["en", "de", "ru"])
        for lang in ("de", "ru"):
            self.assertEqual(shape(self.texts[lang]), shape(self.texts["en"]), lang)

    def test_page_holds_english_texts(self):
        en = self.texts["en"]
        found = re.findall(r'data-t="(\w+)">([^<]*)<', self.page)
        self.assertGreater(len(found), 20)
        for key, text in found:
            self.assertEqual(html.unescape(text), en[key], key)
        for attr, key, text in re.findall(r'data-(label|alt)="(\w+)" (?:aria-label|alt)="([^"]*)"', self.page):
            self.assertEqual(html.unescape(text), en[key], f"{attr}: {key}")
        self.assertIn(f"<title>{en['title']}</title>", self.page)
        self.assertIn(f'name="description" content="{en["description"]}"', self.page)

    def test_files_exist_and_nothing_is_loaded_from_outside(self):
        used = re.findall(r'(?:src|data-src)="([^"]+)"|<link rel="(?:icon|apple-touch-icon|preload|stylesheet)" href="([^"]+)"', self.page)
        names = {a or b for a, b in used} | set(re.findall(r"url\(([^)]+)\)", read("style.css"))) | {"img/share.jpg", "img/weather.webp"}
        tiles = re.findall(r"^    \['(\w+)', 'M", read("site.js"), re.M)
        self.assertEqual(len(tiles), len(self.texts["en"]["tiles"]))
        names |= {f"img/{t}-{look}.webp" for t in tiles if t != "weather" for look in ("red", "blue", "teal")}
        for name in names:
            self.assertNotIn("//", name)
            self.assertTrue((SITE / name).is_file(), name)

    def test_privacy_policy_in_all_languages(self):
        page = read("privacy.html")
        parts = re.findall(r'<article class="policy" lang="(\w+)".*?</article>', page, re.S)
        self.assertEqual(parts, ["en", "de", "ru"])
        bodies = re.findall(r'<article class="policy".*?</article>', page, re.S)
        self.assertEqual(len({(b.count("<h2>"), b.count("<p>"), b.count("mailto:")) for b in bodies}), 1)
        self.assertIn('href="privacy.html"', self.page)
        for name in re.findall(r'(?:src|<link rel="(?:icon|stylesheet)" href)="([^"]+)"', page):
            self.assertTrue((SITE / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
