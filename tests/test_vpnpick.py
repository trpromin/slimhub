"""Быстрое меню VPN (slimhub/vpnpick.py): избранные места, текущее место, порядок строк. Нужен GTK (сервер)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from slimhub import vpnpick as vp
except (ImportError, ValueError):       # нет gi / GtkLayerShell (Windows, CI без GTK)
    vp = None

FAVS = [{"iso": "DE", "country": "Germany", "city": "Frankfurt", "connect": "Frankfurt", "label": "Германия, Frankfurt"},
        {"iso": "CH", "country": "Switzerland", "city": "Zurich", "connect": "Zurich", "label": "Швейцария, Zurich"},
        {"iso": "DE", "country": "Germany", "city": "Frankfurt", "connect": "Frankfurt"},     # повтор
        {"iso": "XX", "label": "без адреса"}, "мусор"]


@unittest.skipIf(vp is None, "нет GTK")
class TestVpnPick(unittest.TestCase):
    def test_favorites_are_cleaned(self):
        f = vp.favorites({"vpnFav": FAVS})
        self.assertEqual([x["connect"] for x in f], ["Frankfurt", "Zurich", "XX"])
        self.assertEqual(f[2]["label"], "без адреса")
        self.assertEqual(vp.favorites({}), [])

    def test_current_place_by_service_word(self):
        self.assertTrue(vp.is_current(FAVS[0], "FRANKFURT"))
        self.assertTrue(vp.is_current(FAVS[1], "switzerland"))
        self.assertFalse(vp.is_current(FAVS[1], "FRANKFURT"))
        self.assertFalse(vp.is_current(FAVS[0], None))

    def test_rows_and_first_choice(self):
        favs = vp.favorites({"vpnFav": FAVS[:2]})
        rows = vp.rows_for(favs, {"connected": True, "location": "FRANKFURT"})
        self.assertEqual([(r["kind"], r["on"]) for r in rows], [("vpn", True), ("vpn", False), ("off", False)])
        self.assertEqual(vp.first_choice(rows), 1)                 # сразу на следующем месте
        rows = vp.rows_for(favs, {"connected": True, "location": "ZURICH"})
        self.assertEqual(vp.first_choice(rows), 0)                 # после последнего — снова первое
        rows = vp.rows_for(favs, {"connected": False, "state": "disconnected"})
        self.assertEqual([r["kind"] for r in rows], ["vpn", "vpn"])   # выключен — строки «Выключить» нет
        self.assertEqual(vp.first_choice(rows), 0)
        self.assertEqual(vp.first_choice(vp.rows_for([], {"connected": True})), 0)


if __name__ == "__main__":
    unittest.main()
