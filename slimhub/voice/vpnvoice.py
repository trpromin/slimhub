"""VPN голосом: какое место назвали («переключи страну на Германию», «впн Франкфурт») и какое следующее по списку.

Чистые функции без GTK и сети: тесты — tests/test_voice.py. Выполняет переключение voice/service.py (slimhub.vpn.switch).
Названия стран: первые три — как называют на русском, немецком и английском (по ним подписывается результат),
дальше — другие названия и разговорные («Голландия», «Штаты»). Склонения узнаются: «в Германию», «на Кипре».
"""
from __future__ import annotations

from . import intent

# ISO → названия. Порядок: ru | de | en | …
COUNTRIES = {
    "AE": "ОАЭ|Vereinigte Arabische Emirate|United Arab Emirates|Эмираты|Emirates|Дубай|Dubai",
    "AM": "Армения|Armenien|Armenia",
    "AR": "Аргентина|Argentinien|Argentina",
    "AT": "Австрия|Österreich|Austria|Osterreich",
    "AU": "Австралия|Australien|Australia",
    "BE": "Бельгия|Belgien|Belgium",
    "BG": "Болгария|Bulgarien|Bulgaria",
    "BR": "Бразилия|Brasilien|Brazil",
    "CA": "Канада|Kanada|Canada",
    "CH": "Швейцария|Schweiz|Switzerland",
    "CL": "Чили|Chile|Chile",
    "CO": "Колумбия|Kolumbien|Colombia",
    "CY": "Кипр|Zypern|Cyprus",
    "CZ": "Чехия|Tschechien|Czechia|Czech Republic",
    "DE": "Германия|Deutschland|Germany|Германию",
    "DK": "Дания|Dänemark|Denmark|Danemark",
    "EE": "Эстония|Estland|Estonia",
    "EG": "Египет|Ägypten|Egypt|Agypten",
    "ES": "Испания|Spanien|Spain",
    "FI": "Финляндия|Finnland|Finland",
    "FR": "Франция|Frankreich|France",
    "GB": "Великобритания|Vereinigtes Königreich|United Kingdom|Англия|Британия|England|Britain|Großbritannien|Grossbritannien|Лондон|London",
    "GE": "Грузия|Georgien|Georgia",
    "GR": "Греция|Griechenland|Greece",
    "HK": "Гонконг|Hongkong|Hong Kong",
    "HR": "Хорватия|Kroatien|Croatia",
    "HU": "Венгрия|Ungarn|Hungary",
    "ID": "Индонезия|Indonesien|Indonesia",
    "IE": "Ирландия|Irland|Ireland",
    "IL": "Израиль|Israel|Israel",
    "IN": "Индия|Indien|India",
    "IS": "Исландия|Island|Iceland",
    "IT": "Италия|Italien|Italy",
    "JP": "Япония|Japan|Japan",
    "KR": "Южная Корея|Südkorea|South Korea|Корея|Korea|Sudkorea",
    "KZ": "Казахстан|Kasachstan|Kazakhstan",
    "LT": "Литва|Litauen|Lithuania",
    "LU": "Люксембург|Luxemburg|Luxembourg",
    "LV": "Латвия|Lettland|Latvia",
    "MD": "Молдова|Moldawien|Moldova|Молдавия",
    "MX": "Мексика|Mexiko|Mexico",
    "MY": "Малайзия|Malaysia|Malaysia",
    "NL": "Нидерланды|Niederlande|Netherlands|Голландия|Holland|Амстердам|Amsterdam",
    "NO": "Норвегия|Norwegen|Norway",
    "NZ": "Новая Зеландия|Neuseeland|New Zealand",
    "PH": "Филиппины|Philippinen|Philippines",
    "PL": "Польша|Polen|Poland",
    "PT": "Португалия|Portugal|Portugal",
    "RO": "Румыния|Rumänien|Romania|Rumanien",
    "RS": "Сербия|Serbien|Serbia",
    "SE": "Швеция|Schweden|Sweden",
    "SG": "Сингапур|Singapur|Singapore",
    "SI": "Словения|Slowenien|Slovenia",
    "SK": "Словакия|Slowakei|Slovakia",
    "TH": "Таиланд|Thailand|Thailand|Тайланд",
    "TR": "Турция|Türkei|Turkey|Turkiye|Turkei",
    "TW": "Тайвань|Taiwan|Taiwan",
    "UA": "Украина|Ukraine|Ukraine",
    "US": "США|USA|United States|Америка|Штаты|Соединённые Штаты|Amerika|Vereinigte Staaten|America|Нью-Йорк|New York",
    "VN": "Вьетнам|Vietnam|Vietnam",
    "ZA": "ЮАР|Südafrika|South Africa|Sudafrika",
}
LEVEL = 0.8
LANG_AT = {"ru": 0, "de": 1, "en": 2}


def _aliases() -> list[dict]:
    return [{"id": iso, "name": n} for iso, names in COUNTRIES.items() for n in names.split("|")]


def country_name(iso: str, lang: str = "ru", fallback: str = "") -> str:
    names = COUNTRIES.get((iso or "").upper())
    return names.split("|")[LANG_AT.get(lang, 2)] if names else fallback or iso


def favorites(settings: dict) -> list[dict]:
    """Избранные места из настроек лаунчера (settings.json → vpnFav), как в vpnpick.favorites: только с адресом подключения."""
    out, seen = [], set()
    for f in (settings or {}).get("vpnFav") or []:
        if not isinstance(f, dict):
            continue
        conn = f.get("connect") or f.get("city") or f.get("iso")
        key = (f.get("iso") or "", f.get("city") or "")
        if not isinstance(conn, str) or not conn or key in seen:
            continue
        seen.add(key)
        out.append({"iso": (f.get("iso") or "").upper(), "city": f.get("city") or "", "country": f.get("country") or "",
                    "connect": conn})
    return out


def is_current(place: dict, location: str | None) -> bool:
    """Служба называет место словом из «Connected to FRANKFURT…»: город, иногда страна или код."""
    n = (location or "").strip().casefold()
    return bool(n) and any(n == str(place.get(k) or "").casefold() for k in ("city", "connect", "country", "iso"))


def next_place(favs: list[dict], location: str | None) -> dict | None:
    """Следующее избранное место после текущего (по кругу); текущего нет в списке — первое. Одно-единственное и оно текущее — None."""
    if not favs:
        return None
    cur = next((i for i, f in enumerate(favs) if is_current(f, location)), -1)
    nxt = favs[(cur + 1) % len(favs)]
    return None if cur >= 0 and nxt is favs[cur] else nxt


def find_place(text: str, lang: str, favs: list[dict] | None = None, locations: list[dict] | None = None) -> dict | None:
    """Место по сказанному названию: {"connect", "name"} или None. Сначала город (избранный или из списка службы), потом страна;
    у страны берётся избранное место в ней, иначе просто страна — служба выберет ближайший сервер."""
    text = intent.clean(text, lang)
    if not text:
        return None
    pool = [*(favs or []), *(locations or [])]
    cities = [{"id": i, "name": p["city"]} for i, p in enumerate(pool) if p.get("city")]
    city, cs = intent.best_name(text, cities, LEVEL)
    iso, ks = intent.best_name(text, _aliases(), LEVEL)
    if city and (not iso or cs > ks + 1e-9):
        p = pool[city["id"]]
        return {"connect": p.get("connect") or p["city"], "name": p["city"], "iso": p.get("iso") or ""}
    if iso:
        code = iso["id"]
        fav = next((f for f in favs or [] if f.get("iso") == code), None)
        # без списка службы страна принимается по таблице; со списком — только если такая страна у службы есть
        if locations and not fav and not any((p.get("iso") or "").upper() == code for p in locations):
            return None
        return {"connect": fav["connect"] if fav else code, "name": country_name(code, lang), "iso": code}
    # название страны по-английски из списка службы (редкие страны вне таблицы)
    names = [{"id": i, "name": p["country"]} for i, p in enumerate(pool) if p.get("country")]
    hit, _ = intent.best_name(text, names, LEVEL)
    if hit:
        p = pool[hit["id"]]
        return {"connect": p.get("iso") or p["country"], "name": p["country"], "iso": p.get("iso") or ""}
    return None
