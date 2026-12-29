"""Страны «ТВ»: код списка iptv-org и название на трёх языках. «xx» — каналы своей ссылки без страны."""
from __future__ import annotations

DEFAULT = "ru"
OTHER = "xx"      # показывается, только если в своей ссылке есть каналы без страны

COUNTRIES = (
    ("ru", "Россия", "Russia", "Russland"), ("de", "Германия", "Germany", "Deutschland"),
    ("at", "Австрия", "Austria", "Österreich"), ("ch", "Швейцария", "Switzerland", "Schweiz"),
    ("kz", "Казахстан", "Kazakhstan", "Kasachstan"), ("ua", "Украина", "Ukraine", "Ukraine"),
    ("by", "Беларусь", "Belarus", "Belarus"), ("pl", "Польша", "Poland", "Polen"),
    ("fr", "Франция", "France", "Frankreich"), ("it", "Италия", "Italy", "Italien"),
    ("es", "Испания", "Spain", "Spanien"), ("uk", "Великобритания", "United Kingdom", "Großbritannien"),
    ("nl", "Нидерланды", "Netherlands", "Niederlande"), ("cz", "Чехия", "Czechia", "Tschechien"),
    ("tr", "Турция", "Turkey", "Türkei"), ("gr", "Греция", "Greece", "Griechenland"),
    ("lv", "Латвия", "Latvia", "Lettland"), ("lt", "Литва", "Lithuania", "Litauen"),
    ("us", "США", "USA", "USA"),
)
CODES = tuple(c[0] for c in COUNTRIES)


def name(code: str, lang: str = "ru") -> str:
    i = {"ru": 1, "en": 2, "de": 3}.get(lang, 2)
    if code == OTHER:
        return ("Без страны", "No country", "Ohne Land")[i - 1]
    return next((c[i] for c in COUNTRIES if c[0] == code), code.upper())


def listing(lang: str, other: bool = False) -> list[dict]:
    codes = CODES + ((OTHER,) if other else ())
    return [{"code": c, "name": name(c, lang)} for c in codes]
