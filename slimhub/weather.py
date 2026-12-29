"""Погода от Open-Meteo (без ключа API). Город → координаты через геокодер Open-Meteo, кэш в памяти."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from typing import Callable

from slimhub import __version__, i18n

log = logging.getLogger(__name__)

UA = "Slimhub/" + __version__ + " (+https://github.com/trpromin/slimhub)"
_geo_cache: dict[str, tuple[float, float, str]] = {}

# Коды WMO → (ключ перевода, иконка). https://open-meteo.com/en/docs
WMO = {
    0: ("weather.clear", "clear"), 1: ("weather.mainly_clear", "partly"), 2: ("weather.partly_cloudy", "partly"),
    3: ("weather.cloudy", "cloud"),
    45: ("weather.fog", "fog"), 48: ("weather.rime_fog", "fog"),
    51: ("weather.drizzle", "rain"), 53: ("weather.drizzle", "rain"), 55: ("weather.heavy_drizzle", "rain"),
    56: ("weather.freezing_drizzle", "rain"), 57: ("weather.freezing_drizzle", "rain"),
    61: ("weather.light_rain", "rain"), 63: ("weather.rain", "rain"), 65: ("weather.heavy_rain", "rain"),
    66: ("weather.freezing_rain", "rain"), 67: ("weather.freezing_rain", "rain"),
    71: ("weather.light_snow", "snow"), 73: ("weather.snow", "snow"), 75: ("weather.heavy_snow", "snow"),
    77: ("weather.snow_grains", "snow"),
    80: ("weather.rain_showers", "rain"), 81: ("weather.rain_showers", "rain"),
    82: ("weather.violent_rain_showers", "rain"),
    85: ("weather.snow_showers", "snow"), 86: ("weather.heavy_snow_showers", "snow"),
    95: ("weather.thunderstorm", "storm"), 96: ("weather.thunderstorm_hail", "storm"),
    99: ("weather.thunderstorm_hail", "storm"),
}


def _get(url: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def geocode(city: str) -> tuple[float, float, str] | None:
    key = i18n.get_language() + ":" + city.strip().lower()
    if key in _geo_cache:
        return _geo_cache[key]
    q = urllib.parse.urlencode({"name": city.strip(), "count": 1, "language": i18n.get_language(), "format": "json"})
    data = _get("https://geocoding-api.open-meteo.com/v1/search?" + q)
    res = (data.get("results") or [None])[0]
    if not res:
        return None
    val = (res["latitude"], res["longitude"], res.get("name") or city)
    _geo_cache[key] = val
    return val


def timezone(city: str) -> str:
    """Часовой пояс города («Москва» → «Europe/Moscow»); "" — город не найден или нет сети."""
    q = urllib.parse.urlencode({"name": city.strip(), "count": 1, "language": i18n.get_language(), "format": "json"})
    try:
        res = (_get("https://geocoding-api.open-meteo.com/v1/search?" + q).get("results") or [None])[0]
    except Exception:  # noqa: BLE001 — без сети в поле останется сказанное
        return ""
    return str((res or {}).get("timezone") or "")


def current(city: str, units: str = "C") -> dict:
    try:
        geo = geocode(city)
        if not geo:
            return {"ok": False, "error": i18n.t("weather.city_not_found", city=city)}
        lat, lon, name = geo
        q = {"latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code", "timezone": "auto"}
        if units == "F":
            q["temperature_unit"] = "fahrenheit"
        data = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q))
        cur = data["current"]
        code = int(cur.get("weather_code", 3))
        text_key, icon = WMO.get(code, ("", "cloud"))
        text = i18n.t(text_key) if text_key else ""
        return {"ok": True, "temp": cur["temperature_2m"], "code": code, "text": text, "icon": icon, "city": name}
    except (OSError, ValueError, KeyError) as e:
        return {"ok": False, "error": i18n.t("weather.no_connection") if isinstance(e, OSError)
                else i18n.t("weather.data_error")}


def forecast(city: str, units: str = "C") -> dict:
    """Прогноз для экрана голосового помощника: сейчас (ощущается, ветер, влажность), 12 часов и 7 дней.
    Время — местное время города (timezone=auto): часы — «ЧЧ», дни — дата ISO, день недели считает интерфейс."""
    try:
        geo = geocode(city)
        if not geo:
            return {"ok": False, "error": i18n.t("weather.city_not_found", city=city)}
        lat, lon, name = geo
        q = {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7, "wind_speed_unit": "ms",
             "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
             "hourly": "temperature_2m,weather_code,precipitation_probability",
             "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}
        if units == "F":
            q["temperature_unit"] = "fahrenheit"
        data = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q))
        return {"ok": True, "city": name, **parse_forecast(data)}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"ok": False, "error": i18n.t("weather.no_connection") if isinstance(e, OSError)
                else i18n.t("weather.data_error")}


def _wmo(code) -> tuple[str, str]:
    key, icon = WMO.get(int(code if code is not None else 3), ("", "cloud"))
    return (i18n.t(key) if key else ""), icon


def parse_forecast(data: dict) -> dict:
    cur = data["current"]
    text, icon = _wmo(cur.get("weather_code"))
    now = {"t": round(cur["temperature_2m"]), "feels": round(cur.get("apparent_temperature", cur["temperature_2m"])),
           "wind": round(cur.get("wind_speed_10m") or 0), "hum": round(cur.get("relative_humidity_2m") or 0), "text": text,
           "icon": icon, "time": cur.get("time") or ""}
    h = data["hourly"]
    start = next((i for i, t in enumerate(h["time"]) if t >= (now["time"] or "")[:13]), 0)
    hours = []
    for i in range(start, min(start + 12, len(h["time"]))):
        hours.append({"h": h["time"][i][11:13], "t": round(h["temperature_2m"][i]), "icon": _wmo(h["weather_code"][i])[1],
                      "p": int(h["precipitation_probability"][i] or 0)})
    d = data["daily"]
    days = []
    for i, day in enumerate(d["time"]):
        t, ic = _wmo(d["weather_code"][i])
        days.append({"date": day, "text": t, "icon": ic, "lo": round(d["temperature_2m_min"][i]), "hi": round(d["temperature_2m_max"][i]),
                     "p": int(d["precipitation_probability_max"][i] or 0)})
    return {"now": now, "hours": hours, "days": days}


class WeatherFeed(threading.Thread):
    """Фоновая загрузка погоды, которая не зависит от того, готов ли интерфейс.

    Почему отдельный поток, а не запрос из интерфейса:
      · стартует вместе с приложением, до создания окна и загрузки страницы, поэтому к моменту показа лаунчера
        погода часто уже есть;
      · при сбое (сеть после загрузки сервера поднимается не сразу, DNS, сбой Open-Meteo) повторяет попытки
        с нарастающей паузой, а не ждёт следующего обновления через 30 минут;
      · последнее удачное значение хранится на диске: сразу после запуска показывается оно (не старше STALE_MAX),
        а свежее приходит следом;
      · если обновление не удалось, а старое значение есть, оно остаётся на экране.
    Результат уходит через publish(dict) в формате current(), плюс cached/age для значения с диска.
    """

    RETRY = (3, 6, 12, 24, 48, 60)   # паузы после неудачных попыток, с; дальше каждые 60 с
    REFRESH = 30 * 60                # обновление после успеха, с
    STALE_MAX = 6 * 3600             # значение с диска старше показывать нельзя
    MIN_GAP = 2.0                    # повторный запрос того же города при сбое не чаще, с

    def __init__(self, publish: Callable[[dict], None], cache_path, fetch: Callable[[str, str], dict] = None,
                 retry=None, refresh=None, min_gap=None, clock: Callable[[], float] = time.time):
        super().__init__(daemon=True, name="slimhub-weather")
        self.publish = publish
        self.cache_path = cache_path
        self.fetch = fetch or current
        self.retry = tuple(retry) if retry is not None else self.RETRY
        self.refresh = refresh if refresh is not None else self.REFRESH
        self.min_gap = self.MIN_GAP if min_gap is None else min_gap
        self.last_try = 0.0
        self.clock = clock
        self.target: tuple[str, str] | None = None
        self.good: dict | None = None      # последний удачный результат для текущей цели
        self.failing = False
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop_ev = threading.Event()

    # ---- цель: город и единицы ----
    @staticmethod
    def _norm(city: str, units: str) -> tuple[str, str]:
        return (city or "").strip(), "F" if units == "F" else "C"

    def set_target(self, city: str, units: str = "C") -> None:
        """Город или единицы заданы или изменены. Тот же город: повтор запроса только если сейчас сбой."""
        tgt = self._norm(city, units)
        with self.lock:
            changed = tgt != self.target
            if changed:
                self.target = tgt
                self.good = None
                self.failing = False
            # Тот же город при сбое: интерфейс при старте просит погоду сразу после нас, лишний мгновенный повтор не нужен.
            if changed or (self.failing and self.clock() - self.last_try >= self.min_gap):
                self.wake.set()

    def stop(self) -> None:
        self.stop_ev.set()
        self.wake.set()

    # ---- кэш на диске ----
    def _load_cache(self, tgt) -> dict | None:
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                c = json.load(f)
            age = self.clock() - float(c["time"])
            if ((c["city"].lower(), c["units"]) == (tgt[0].lower(), tgt[1]) and 0 <= age <= self.STALE_MAX
                    and c.get("lang") in (None, i18n.get_language()) and c["data"].get("ok")):
                return {**c["data"], "cached": True, "age": int(age)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return None

    def _save_cache(self, tgt, data: dict) -> None:
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            tmp = str(self.cache_path) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"city": tgt[0], "units": tgt[1], "lang": i18n.get_language(), "time": self.clock(),
                           "data": data}, f, ensure_ascii=False)
            os.replace(tmp, self.cache_path)
        except OSError as e:
            log.warning("кэш погоды не записан: %s", e)

    # ---- цикл ----
    def run(self) -> None:
        shown_target = None
        attempts = 0
        while not self.stop_ev.is_set():
            with self.lock:
                tgt = self.target
            if not tgt or not tgt[0]:                      # город не задан: ждём
                self.wake.wait(); self.wake.clear()
                continue
            self.wake.clear()
            if tgt != shown_target:
                shown_target, attempts = tgt, 0
                cached = self._load_cache(tgt)
                if cached:
                    with self.lock:
                        self.good = cached
                    self.publish(cached)                    # сразу: пока идёт запрос, видно прошлое значение
            self.last_try = self.clock()
            res = self.fetch(tgt[0], tgt[1])
            with self.lock:
                if tgt != self.target:                     # пока шёл запрос, город сменили: результат устарел
                    continue
                if res.get("ok"):
                    self.good, self.failing = res, False
                else:
                    self.failing = True
                good = self.good
            if res.get("ok"):
                self._save_cache(tgt, res)
                self.publish(res)
                attempts = 0
                pause = self.refresh
            else:
                log.warning("погода: %s", res.get("error"))
                if good is None and attempts == 0:         # показать нечего: интерфейс узнает об ошибке и не ждёт зря
                    self.publish(res)
                pause = self.retry[min(attempts, len(self.retry) - 1)]
                attempts += 1
            self.wake.wait(pause)
