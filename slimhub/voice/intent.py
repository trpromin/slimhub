"""Фраза → команда. Шаблоны на трёх языках интерфейса и нечёткое сравнение: распознавание ошибается в отдельных
буквах («уралские пемени», «Найди все матеки»), поэтому точного совпадения слов не требуется.

parse(text, lang, tiles) возвращает один из словарей:
  {"kind": "youtube", "query": …}            искать на YouTube
  {"kind": "cinema", "query": …}             искать в источниках Фильмотеки
  {"kind": "go", "target": "settings:wifi"}  открыть окно настроек
  {"kind": "go", "target": "tile:<id>"}      открыть ярлык главного экрана
  {"kind": "none"}                           пустая фраза
Язык интерфейса выбирает шаблоны; чужие слова команд тоже понимаются («find …» при русском интерфейсе).
Выключение и перезагрузка голосом не выполняются: «выключи сервер» открывает окно «Питание».
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

LANGS = ("ru", "en", "de")

# ---------- нормализация и сравнение ----------
CYR = dict(zip("абвгдезийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "z", "i", "i", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "h",
                "c", "ch", "sh", "sh", "", "y", "", "e", "yu", "ya"]))
CYR.update({"ж": "zh", "ё": "e", "і": "i", "ї": "i", "є": "e", "ґ": "g", "ў": "u"})
UKR = str.maketrans({"і": "и", "ї": "и", "є": "е", "ґ": "г", "І": "И", "Ї": "И", "Є": "Е", "Ґ": "Г"})


def clean(text: str, lang: str = "") -> str:
    """Строчные буквы, без знаков препинания, один пробел между словами. При русском интерфейсе украинские буквы,
    которые модель иногда вставляет в русскую речь, заменяются русскими."""
    text = str(text or "")
    if lang == "ru":
        text = text.translate(UKR)
    text = unicodedata.normalize("NFC", text).lower().replace("ё", "е")
    return " ".join(re.sub(r"[^\w\s]|_", " ", text).split())


def key(text: str) -> str:
    """Общий вид для сравнения: латиница без диакритики, чтобы «интерстеллар» совпадал с Interstellar."""
    s = "".join(CYR.get(c, c) for c in clean(text))
    s = "".join(c for c in unicodedata.normalize("NFKD", s.replace("ß", "ss")) if not unicodedata.combining(c))
    return re.sub(r"(.)\1", r"\1", s)


def ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    m = SequenceMatcher(None, a, b, autojunk=False)
    return m.ratio() if m.real_quick_ratio() >= 0.5 and m.quick_ratio() >= 0.5 else 0.0


def similar(a: str, b: str) -> float:
    """Похожесть двух строк 0…1 без учёта пробелов."""
    return ratio(key(a).replace(" ", ""), key(b).replace(" ", ""))


NUMBERS = {w: str(i + 2) for i, ws in enumerate([
    ("два", "two", "zwei"), ("три", "three", "drei"), ("четыре", "four", "vier"), ("пять", "five", "fünf"),
    ("шесть", "six", "sechs"), ("семь", "seven", "sieben"), ("восемь", "eight", "acht")]) for w in ws}


def spoken_number(query: str) -> str:
    """«брат два» → «брат 2»: число в конце названия произносят словом."""
    head, _, last = query.rpartition(" ")
    return f"{head} {NUMBERS[last.lower()]}" if head and last.lower() in NUMBERS else query


def score(query: str, title: str) -> float:
    """Насколько название подходит к запросу. Учитывает и строку целиком, и совпадение отдельных слов
    («любовь и колуби» → «Любовь и голуби», «джентльмены» → «Джентльмены удачи»)."""
    q, t = key(query), key(title)
    if not q or not t:
        return 0.0
    whole = ratio(q.replace(" ", ""), t.replace(" ", ""))
    qw, tw = [w for w in q.split() if len(w) > 1 or w.isdigit()], [w for w in t.split() if len(w) > 1 or w.isdigit()]
    if not qw or not tw:
        return whole

    def cover(xs, ys):
        total = sum(len(x) for x in xs)
        return sum(len(x) * (r if r >= 0.7 else 0) for x in xs for r in [max(ratio(x, y) for y in ys)]) / total

    # Слова запроса важнее: лишние слова в названии («…: Часть вторая») не мешают, лишние в запросе — мешают больше
    words = 0.75 * cover(qw, tw) + 0.25 * cover(tw, qw)
    return max(whole, words)


MATCH = 0.72        # ниже этого название к запросу не относится
NEAR = 0.6          # точного нет: до NEAR_MAX самых похожих («тихую гару» → «Тихая гавань»)
NEAR_MAX = 3


def rank(query: str, items: list[dict], limit: int = 60) -> list[dict]:
    """Подходящие элементы по убыванию похожести. Название — name (и originalName, если источник его отдаёт)."""
    out = []
    asked = {query, spoken_number(query)}
    for i, it in enumerate(items):
        s = max(score(q, it.get(k) or "") for q in asked for k in ("name", "originalName"))
        if s >= NEAR:
            out.append((-s, i, it))
    out.sort(key=lambda x: x[:2])
    good = [x for x in out if -x[0] >= MATCH] or out[:NEAR_MAX]
    return [x[2] for x in good[:limit]]


# ---------- слова команд ----------
FIND = {
    "ru": ["найди", "найти", "покажи", "показать", "включи", "включить", "поищи", "ищи", "искать", "запусти", "поставь",
           "хочу посмотреть", "хочу", "посмотреть", "давай посмотрим", "давай", "поиск"],
    "en": ["find", "search for", "search", "look for", "show me", "show", "play", "watch", "i want to watch", "put on"],
    "de": ["suche nach", "suche", "such", "finde", "find", "zeige mir", "zeig mir", "zeige", "zeig", "spiele", "spiel",
           "ich möchte sehen", "ich will sehen", "starte"],
}
OPEN = {
    "ru": ["открой", "открыть", "зайди в", "перейди в", "перейди к", "покажи", "включи", "запусти"],
    "en": ["open", "go to", "launch", "start", "show me", "show"],
    "de": ["öffne", "öffnen", "gehe zu", "geh zu", "starte", "zeige", "zeig"],
}
CINEMA = {
    "ru": ["в фильмотеке", "в кинотеатре", "в кинотеке", "в медиатеке", "на сервере", "фильмотека"],
    "en": ["in the library", "in my library", "in the cinema", "in cinema", "on the server"],
    "de": ["in der filmothek", "in der mediathek", "in der filmsammlung", "im kino", "auf dem server"],
}
PLACE = ("фильмотеке", "в фильмотеке", "кинотеатре", "медиатеке", "filmothek", "mediathek")
PLACE_RE = re.compile(r"^фильм[оа]т\w{2,}$")        # «фильмотека», «фильматики»
MISHEARD = re.compile(r"\bвсем? ?м?[ао]т[еэ]к\w*")     # так модель слышит «в фильмотеке»
PREP = ("в", "во", "на", "in", "der", "the")
KIND = {
    "ru": ["фильм", "фильмы", "кино", "сериал", "сериалы", "мультфильм", "мультик", "мне", "пожалуйста"],
    "en": ["the movie", "movie", "film", "the series", "series", "tv show", "please"],
    "de": ["den film", "der film", "film", "die serie", "serie", "bitte", "mir"],
}
YOUTUBE = r"(?:you\s?tube|ю\s?т[уьюа]+б\w*|ю\s?туб\w*|ют[юь]?б\w*|ютьюб\w*|jutub\w*|jutjub\w*|utube)"
YT_RE = re.compile(r"\b(?:(?:на|в|с|из|on|in|from|auf|bei|von|aus)\s+)?" + YOUTUBE + r"\b")

# Окна лаунчера: что открыть (web/voice.js, go) и как это называют. Порядок не важен: выбирается самое похожее.
SETTINGS = {
    "sound": {"ru": ["настройки звука", "звук", "выходы", "настройки выходов", "выход звука"],
              "en": ["sound settings", "sound", "audio settings", "outputs"],
              "de": ["toneinstellungen", "ton", "klang", "audioeinstellungen", "ausgänge"]},
    "screen": {"ru": ["настройки экрана", "экран", "оформление", "тема", "заставка", "обои", "затемнение"],
               "en": ["screen settings", "screen", "appearance", "theme", "wallpaper"],
               "de": ["bildschirmeinstellungen", "bildschirm", "darstellung", "hintergrundbild", "design"]},
    "keys": {"ru": ["настройки кнопок", "кнопки", "пульт", "настройки пульта", "управление"],
             "en": ["button settings", "buttons", "remote", "remote control"],
             "de": ["tasten", "tasteneinstellungen", "fernbedienung"]},
    "region": {"ru": ["регион", "дата и время", "часовой пояс", "часы", "настройки времени", "настройки погоды", "погода"],
               "en": ["region", "date and time", "time zone", "clock", "weather"],
               "de": ["region", "datum und uhrzeit", "zeitzone", "uhr", "wetter"]},
    "tiles": {"ru": ["ярлыки", "настройки ярлыков"], "en": ["tiles", "shortcuts"], "de": ["kacheln", "verknüpfungen"]},
    "system": {"ru": ["настройки", "система", "настройки системы", "состояние сервера", "меню"],
               "en": ["settings", "system", "system settings", "server status"],
               "de": ["einstellungen", "system", "systemeinstellungen", "serverstatus"]},
    "wifi": {"ru": ["вай фай", "вайфай", "wi fi", "wifi", "сети wi fi", "беспроводная сеть", "настройки сети"],
             "en": ["wi fi", "wifi", "wireless", "network settings"], "de": ["wlan", "wi fi", "wifi", "netzwerkeinstellungen"]},
    "bluetooth": {"ru": ["блютуз", "блютус", "bluetooth", "наушники"], "en": ["bluetooth"], "de": ["bluetooth"]},
    "vpn": {"ru": ["впн", "vpn", "ви пи эн", "страна впн"], "en": ["vpn"], "de": ["vpn"]},
    "raid": {"ru": ["диски", "диски и рейд", "рейд", "raid", "жесткие диски"], "en": ["disks", "drives", "raid"],
             "de": ["festplatten", "laufwerke", "raid"]},
    "backup": {"ru": ["резервные копии", "резервное копирование", "бэкап"], "en": ["backups", "backup"],
               "de": ["sicherungen", "datensicherung", "backup"]},
    "shares": {"ru": ["сетевые папки", "общие папки"], "en": ["network folders", "shared folders"],
               "de": ["netzwerkordner", "freigaben"]},
    "files": {"ru": ["файлы", "загрузки", "флешка", "usb диск"], "en": ["files", "downloads", "usb drive"],
              "de": ["dateien", "downloads", "usb stick"]},
    "storage": {"ru": ["хранилища", "облака", "облачные хранилища"], "en": ["storages", "cloud storage"],
                "de": ["speicherorte", "cloudspeicher"]},
    "language": {"ru": ["язык", "язык интерфейса", "настройки языка"], "en": ["language", "interface language"],
                 "de": ["sprache", "oberflächensprache"]},
    "containers": {"ru": ["контейнеры", "докер"], "en": ["containers", "docker"], "de": ["container", "docker"]},
    "power": {"ru": ["питание", "выключи сервер", "выключить сервер", "перезагрузи сервер", "перезагрузка", "выключение"],
              "en": ["power", "shut down", "shutdown", "restart the server", "turn off the server"],
              "de": ["ausschalten", "neustart", "server ausschalten", "server neu starten"]},
    "mic": {"ru": ["проверка микрофона", "проверь микрофон", "голосовой поиск"],
            "en": ["microphone check", "check the microphone", "voice search"],
            "de": ["mikrofontest", "mikrofon prüfen", "sprachsuche"]},
    "home": {"ru": ["главный экран", "домой"], "en": ["home screen", "home"], "de": ["startbildschirm", "startseite"]},
}
GO = 0.8            # похожесть названия окна, если фраза начинается с «открой»
GO_BARE = 0.88      # без «открой» фраза должна почти совпасть: иначе это поиск


def _order(lang: str) -> list[str]:
    return [lang] + [x for x in LANGS if x != lang] if lang in LANGS else list(LANGS)


def _strip_lead(text: str, table: dict, lang: str, fuzzy: bool = True) -> tuple[str, bool]:
    """Убрать слово команды в начале фразы. Одно искажённое слово («колючи») узнаётся по похожести."""
    words = text.split()
    phrases = [p for code in _order(lang) for p in table[code]]
    for p in sorted(phrases, key=len, reverse=True):
        if text == p or text.startswith(p + " "):
            return text[len(p):].strip(), True
    if fuzzy and words and len(words[0]) >= 4:
        for p in phrases:
            if " " not in p and len(p) >= 4 and similar(words[0], p) >= 0.8:
                return " ".join(words[1:]), True
    return text, False


def _strip_place(text: str, lang: str) -> tuple[str, bool]:
    for p in sorted((p for code in _order(lang) for p in CINEMA[code]), key=len, reverse=True):
        if re.search(rf"\b{re.escape(p)}\b", text):
            return " ".join(re.sub(rf"\b{re.escape(p)}\b", " ", text, count=1).split()), True
    # «фильматики», «все матеки»: слово места узнаётся по похожести, вместе с предлогом перед ним
    m = MISHEARD.search(text)
    if m and text != m.group():
        return " ".join((text[:m.start()] + text[m.end():]).split()), True
    words = text.split()
    for i in range(len(words)):
        for n in (1, 2):
            part = "".join(words[i:i + n])
            if len(words) > n and len(part) >= 7 and (n == 1 and PLACE_RE.match(part) or any(similar(part, p) >= (0.75 if n == 1 else 0.82) for p in PLACE)):
                a = i - 1 if i and words[i - 1] in PREP else i
                return " ".join(words[:a] + words[i + n:]), True
    return text, False


def _strip_kind(text: str, lang: str) -> str:
    """«фильм Маяк» → «маяк». Слово остаётся, если кроме него ничего нет."""
    while True:
        rest, hit = _strip_lead(text, KIND, lang, fuzzy=False)
        if not hit or not rest:
            return text
        text = rest


def find_target(text: str, lang: str, tiles: list[dict] | None = None) -> tuple[str, float]:
    """Самое похожее окно или ярлык: (target, похожесть)."""
    best = ("", 0.0)
    for name, table in SETTINGS.items():
        for i, code in enumerate(_order(lang)):
            for p in table[code]:
                s = similar(text, p) - (0.02 if i else 0)       # при равенстве — язык интерфейса
                if s > best[1]:
                    best = ("settings:" + name, s)
    for t in tiles or []:
        for n in (t.get("name"), t.get("sub")):
            s = similar(text, n or "")
            if s > best[1] + 1e-9:
                best = ("tile:" + str(t.get("id")), s)
    return best


def parse(text: str, lang: str = "ru", tiles: list[dict] | None = None) -> dict:
    phrase = clean(text, lang)
    if not phrase:
        return {"kind": "none"}
    m = YT_RE.search(phrase)
    if m:
        rest = " ".join((phrase[:m.start()] + " " + phrase[m.end():]).split())
        q, found = _strip_lead(rest, FIND, lang)
        opened = _strip_lead(rest, OPEN, lang)[0] if not found else q
        q = q if found else opened
        # «на ютубе видео про …»: слово «видео» в начале ничего не уточняет
        q = re.sub(r"^(?:видео|ролики|ролик|videos?|clips?)\s+(?:про |о |об |about |über )?(?=\S)", "", q)
        q = re.sub(r"^(?:nach|for|про)\s+(?=\S)", "", q)
        return {"kind": "youtube", "query": q}
    phrase, in_cinema = _strip_place(phrase, lang)
    if not in_cinema:
        # Сначала фраза целиком: «выключи сервер» — это не «включи» + «сервер»
        target, s = find_target(phrase, lang, tiles)
        if s >= GO_BARE:
            return {"kind": "go", "target": target}
        rest, opened = _strip_lead(phrase, OPEN, lang)
        target, s = find_target(rest or phrase, lang, tiles)
        if s >= (GO if opened and rest else GO_BARE):
            return {"kind": "go", "target": target}
    q, found = _strip_lead(phrase, FIND, lang)
    if not found:
        q, _ = _strip_lead(phrase, OPEN, lang)
    q = _strip_kind(q, lang)
    return {"kind": "cinema", "query": q} if q else {"kind": "go", "target": "tile:jf"} if in_cinema else {"kind": "none"}


# ---------- подсказки модели ----------
def hotwords(lang: str, titles: list[str] | None = None, limit: int = 300) -> list[str]:
    """Слова, которые модель слышит охотнее: команды на языке интерфейса и названия из Фильмотеки.
    Сама модель язык определяет по звуку и отдельного параметра «язык» не имеет — подсказки его заменяют."""
    code = lang if lang in LANGS else "en"
    tube = {"ru": ["на ютубе", "Ютуб"], "en": ["on YouTube"], "de": ["auf YouTube"]}[code]
    cmds = FIND[code] + OPEN[code] + CINEMA[code] + tube
    cmds += [p for t in SETTINGS.values() for p in t[code] if len(p) > 4]
    out = [w + " :3.0" for w in dict.fromkeys(cmds) if len(w) > 3]
    for t in (titles or [])[:limit]:
        t = " ".join(re.sub(r"[^\w\s'-]", " ", str(t)).split())
        if 4 <= len(t) <= 60:
            out.append(t + " :2.5")
    return out
