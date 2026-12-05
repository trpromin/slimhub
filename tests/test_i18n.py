"""Тесты ядра мультиязычности и локализованных сообщений. Запуск: python3 -m unittest discover -s tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import actions, apps, docker, i18n, storage  # noqa: E402

LOCALES = Path(__file__).resolve().parents[1] / "slimhub" / "locales"


class I18nCase(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")

    def tearDown(self):
        i18n.set_language("ru")

    def load(self, lang):
        with (LOCALES / f"{lang}.json").open(encoding="utf-8") as f:
            return json.load(f)


class TestCatalog(I18nCase):
    def test_catalogues_have_same_keys(self):
        ru = set(self.load("ru"))
        for lang in ("en", "de"):
            self.assertEqual(set(self.load(lang)), ru, f"каталог {lang} расходится с ru")
        self.assertTrue(ru)

    def test_no_empty_translations(self):
        for lang in i18n.LANGUAGES:
            for key, value in self.load(lang).items():
                self.assertTrue(value.strip(), f"пустой перевод {lang}:{key}")

    def test_known_keys(self):
        self.assertEqual(i18n.t("weather.cloudy"), "облачно")
        i18n.set_language("en")
        self.assertEqual(i18n.t("weather.cloudy"), "cloudy")
        i18n.set_language("de")
        self.assertEqual(i18n.t("weather.cloudy"), "bewölkt")

    def test_unknown_key_falls_back_to_key(self):
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")
        self.assertEqual(i18n.tr("en", "no.such.key"), "no.such.key")

    def test_formatting(self):
        i18n.set_language("en")
        self.assertEqual(i18n.t("storage.disks_count", count=3), "drives: 3")

    def test_missing_placeholder_does_not_crash(self):
        self.assertEqual(i18n.t("weather.city_not_found"), "город «{city}» не найден")


class TestLanguage(I18nCase):
    def test_normalize(self):
        self.assertEqual(i18n.normalize("en_US.UTF-8"), "en")
        self.assertEqual(i18n.normalize("DE"), "de")
        self.assertIsNone(i18n.normalize("auto"))
        self.assertIsNone(i18n.normalize("xx"))

    def test_config_default_language(self):
        from slimhub import config
        self.assertEqual(config.DEFAULT_CONFIG["language"], "en")

    def test_set_language_and_names(self):
        self.assertEqual(i18n.DEFAULT_LANGUAGE, "en")
        self.assertEqual(i18n.set_language("en"), "en")
        self.assertEqual(i18n.get_language(), "en")
        self.assertEqual(i18n.language_name("de"), "Deutsch")
        self.assertEqual(i18n.set_language("xx"), "en")
        self.assertEqual(i18n.get_language(), "en")
        self.assertEqual(i18n.t("weather.cloudy"), "cloudy")

    def test_plural_categories(self):
        self.assertEqual(i18n.plural_category(1, "ru"), "one")
        self.assertEqual(i18n.plural_category(2, "ru"), "few")
        self.assertEqual(i18n.plural_category(5, "ru"), "many")
        self.assertEqual(i18n.plural_category(21, "ru"), "one")
        self.assertEqual(i18n.plural_category(11, "ru"), "many")
        self.assertEqual(i18n.plural_category(1, "en"), "one")
        self.assertEqual(i18n.plural_category(2, "en"), "other")
        self.assertEqual(i18n.plural_category(1, "de"), "one")

    def test_tn_falls_back_to_plain_key(self):
        self.assertEqual(i18n.tn("storage.disks_count", 2, count=2), "дисков: 2")

    def test_decimal_separator(self):
        self.assertEqual(i18n.decimal_separator("ru"), ",")
        self.assertEqual(i18n.decimal_separator("de"), ",")
        self.assertEqual(i18n.decimal_separator("en"), ".")


class TestLocalizedCore(I18nCase):
    def test_storage(self):
        self.assertEqual(storage.human_disk(1_000_204_886_016), "1 ТБ")
        i18n.set_language("en")
        self.assertEqual(storage.human_disk(1_500_000_000_000), "1.5 TB")
        self.assertEqual(storage.describe("ZFS mirror", 2, [], "tank"), "ZFS mirror, drives: 2 · tank")
        i18n.set_language("de")
        self.assertEqual(storage.human_disk(1_500_000_000_000), "1,5 TB")
        self.assertEqual(storage.describe("ZFS mirror", 2, [], "tank"), "ZFS mirror, Datenträger: 2 · tank")

    def test_docker_uptime(self):
        i18n.set_language("en")
        self.assertEqual(docker._uptime("Up 3 days"), "3 d")
        self.assertEqual(docker._uptime("Up 40 seconds"), "<1 min")
        i18n.set_language("de")
        self.assertEqual(docker._uptime("Up 5 hours"), "5 Std")

    def test_actions(self):
        i18n.set_language("en")
        r = actions.open_tile({"kind": "url", "target": "ftp://x"}, {})
        self.assertFalse(r["ok"])
        self.assertIn("http://", r["error"])
        self.assertIn("start", r["error"])

    def test_apps_use_current_language(self):
        text = ("[Desktop Entry]\nType=Application\nName=Video Player\nName[ru]=Видеоплеер\n"
                "Name[de]=Videoplayer\nExec=mpv\nCategories=AudioVideo;\n")
        i18n.set_language("de")
        self.assertEqual(apps.parse_desktop(text)["name"], "Videoplayer")
        i18n.set_language("en")
        self.assertEqual(apps.parse_desktop(text)["name"], "Video Player")


if __name__ == "__main__":
    unittest.main()
