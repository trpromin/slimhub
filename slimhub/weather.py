"""Погода от Open-Meteo (без ключа API). Город → координаты через геокодер Open-Meteo, кэш в памяти."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

from slimhub import __version__

UA = "Slimhub/" + __version__ + " (+https://github.com/trpromin/slimhub)"
_geo_cache: dict[str, tuple[float, float, str]] = {}

# Коды WMO → (текст, иконка). https://open-meteo.com/en/docs
WMO = {
    0: ("ясно", "clear"), 1: ("малооблачно", "partly"), 2: ("переменная облачность", "partly"), 3: ("облачно", "cloud"),
    45: ("туман", "fog"), 48: ("изморозь", "fog"),
    51: ("морось", "rain"), 53: ("морось", "rain"), 55: ("сильная морось", "rain"),
    56: ("ледяная морось", "rain"), 57: ("ледяная морось", "rain"),
    61: ("небольшой дождь", "rain"), 63: ("дождь", "rain"), 65: ("ливень", "rain"),
    66: ("ледяной дождь", "rain"), 67: ("ледяной дождь", "rain"),
    71: ("небольшой снег", "snow"), 73: ("снег", "snow"), 75: ("сильный снег", "snow"), 77: ("снежная крупа", "snow"),
    80: ("ливень", "rain"), 81: ("ливень", "rain"), 82: ("сильный ливень", "rain"),
    85: ("снегопад", "snow"), 86: ("сильный снегопад", "snow"),
    95: ("гроза", "storm"), 96: ("гроза с градом", "storm"), 99: ("гроза с градом", "storm"),
}


def _get(url: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def geocode(city: str) -> tuple[float, float, str] | None:
    key = city.strip().lower()
    if key in _geo_cache:
        return _geo_cache[key]
    q = urllib.parse.urlencode({"name": city.strip(), "count": 1, "language": "ru", "format": "json"})
    data = _get("https://geocoding-api.open-meteo.com/v1/search?" + q)
    res = (data.get("results") or [None])[0]
    if not res:
        return None
    val = (res["latitude"], res["longitude"], res.get("name") or city)
    _geo_cache[key] = val
    return val


def current(city: str, units: str = "C") -> dict:
    try:
        geo = geocode(city)
        if not geo:
            return {"ok": False, "error": "город «" + city + "» не найден"}
        lat, lon, name = geo
        q = {"latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code", "timezone": "auto"}
        if units == "F":
            q["temperature_unit"] = "fahrenheit"
        data = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q))
        cur = data["current"]
        code = int(cur.get("weather_code", 3))
        text, icon = WMO.get(code, ("", "cloud"))
        return {"ok": True, "temp": cur["temperature_2m"], "code": code, "text": text, "icon": icon, "city": name}
    except (OSError, ValueError, KeyError) as e:
        return {"ok": False, "error": "нет связи с Open-Meteo" if isinstance(e, OSError) else "ошибка данных"}
