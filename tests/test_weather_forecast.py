"""Прогноз Open-Meteo для экрана голосового помощника (weather.parse_forecast): без сети."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from slimhub import i18n, weather  # noqa: E402

DATA = {
    "current": {"time": "2026-12-28T14:30", "temperature_2m": 4.4, "apparent_temperature": 0.6, "weather_code": 3,
                "wind_speed_10m": 5.2, "relative_humidity_2m": 81.7},
    "hourly": {"time": [f"2026-12-28T{h:02d}:00" for h in range(24)] + [f"2026-12-29T{h:02d}:00" for h in range(24)],
               "temperature_2m": [float(h % 7) for h in range(48)], "weather_code": [61] * 48,
               "precipitation_probability": [h * 2 for h in range(48)]},
    "daily": {"time": ["2026-12-28", "2026-12-29", "2026-12-30"], "weather_code": [3, 63, 71],
              "temperature_2m_max": [5.4, 6.1, 0.5], "temperature_2m_min": [1.2, 2.0, -3.4],
              "precipitation_probability_max": [40, 80, None]},
}


class ForecastTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")

    def test_parse(self):
        f = weather.parse_forecast(DATA)
        self.assertEqual(f["now"], {"t": 4, "feels": 1, "wind": 5, "hum": 82, "text": i18n.t("weather.cloudy"), "icon": "cloud", "time": "2026-12-28T14:30"})
        self.assertEqual(len(f["hours"]), 12)
        self.assertEqual(f["hours"][0]["h"], "14")                     # с текущего часа
        self.assertEqual(f["hours"][-1]["h"], "01")
        self.assertEqual(f["hours"][0]["icon"], "rain")
        self.assertEqual([d["date"] for d in f["days"]], ["2026-12-28", "2026-12-29", "2026-12-30"])
        self.assertEqual((f["days"][1]["lo"], f["days"][1]["hi"], f["days"][1]["p"], f["days"][1]["icon"]), (2, 6, 80, "rain"))
        self.assertEqual((f["days"][2]["p"], f["days"][2]["icon"]), (0, "snow"))   # нет вероятности — 0


if __name__ == "__main__":
    unittest.main()
