"""Привычные названия каналов. В базе iptv-org русские каналы записаны латиницей («Russia-1»), поэтому для главных
каналов — свои названия, порядок в списке (как в мультиплексах, остальные — по алфавиту) и слова для голосового поиска.
Здесь только названия: адресов потоков в проекте нет."""
from __future__ import annotations

# id iptv-org → (название, …другие слова, которыми канал называют вслух). Порядок строк — порядок в списке.
KNOWN: dict[str, tuple[str, ...]] = {
    "ChannelOne.ru": ("Первый канал", "первый", "орт"),
    "Russia1.ru": ("Россия 1", "россия", "ртр"),
    "MatchTV.ru": ("Матч ТВ", "матч"),
    "NTV.ru": ("НТВ",),
    "5TV.ru": ("Пятый канал", "пятый", "петербург 5"),
    "RussiaK.ru": ("Россия К", "россия культура", "культура"),
    "Russia24.ru": ("Россия 24", "вести 24"),
    "Carousel.ru": ("Карусель",),
    "OTR.ru": ("ОТР",),
    "TVCentr.ru": ("ТВ Центр", "твц"),
    "RENTV.ru": ("РЕН ТВ", "рен"),
    "Spas.ru": ("Спас",),
    "STS.ru": ("СТС",),
    "Domashniy.ru": ("Домашний",),
    "TV3.ru": ("ТВ-3", "тв три"),
    "Friday.ru": ("Пятница!", "пятница"),
    "Zvezda.ru": ("Звезда",),
    "Mir.ru": ("Мир",),
    "TNT.ru": ("ТНТ",),
    "MuzTV.ru": ("Муз-ТВ", "муз тв"),
    "Mir24.ru": ("Мир 24",),
    "RBKTV.ru": ("РБК",),
    "Moskva24.ru": ("Москва 24",),
    "Izvestia.ru": ("Известия",),
    "Che.ru": ("Че",),
    "Subbota.ru": ("Суббота!", "суббота"),
    "2x2.ru": ("2x2", "дважды два"),
    "U.ru": ("Ю",),
    "Solnce.ru": ("Солнце",),
    "O.ru": ("О!",),
    "TNT4.ru": ("ТНТ4", "тнт 4"),
    "360.ru": ("360°", "360"),
    "SanktPeterburg.ru": ("Санкт-Петербург",),
    "MoskvaDoveriye.ru": ("Москва. Доверие", "доверие"),
    "Nauka.ru": ("Наука",),
    "Nostalgia.ru": ("Ностальгия",),
    "Vremya.ru": ("Время",),
    "Telecafe.ru": ("Телекафе",),
    "Poehali.ru": ("Поехали!", "поехали"),
    "Domkino.ru": ("Дом кино",),
    "MatchPremier.ru": ("Матч Премьер",),
    "MatchStrana.ru": ("Матч! Страна", "матч страна"),
    "DumaTV.ru": ("Дума ТВ",),
    "VmesteRF.ru": ("Вместе-РФ",),
    "ShansonTV.ru": ("Шансон ТВ", "шансон"),
    "Okhotairybalka.ru": ("Охота и рыбалка",),
    "DasErste.de": ("Das Erste", "ard", "ард", "первый немецкий"),
    "ZDF.de": ("ZDF", "здф", "цдф"),
    "arte.de": ("arte", "арте"),
    "3sat.de": ("3sat",),
    "phoenix.de": ("phoenix", "феникс"),
    "tagesschau24.de": ("tagesschau24", "tagesschau"),
    "KiKA.de": ("KiKA", "кика"),
    "RTL.de": ("RTL", "ртл"),
    "Sat1.de": ("Sat.1", "sat eins"),
    "ProSieben.de": ("ProSieben", "pro sieben"),
}
ORDER = {cid: i for i, cid in enumerate(KNOWN)}


def title(cid: str, default: str) -> str:
    known = KNOWN.get(cid)
    return known[0] if known else default


def aliases(cid: str) -> tuple[str, ...]:
    return KNOWN.get(cid, ())
