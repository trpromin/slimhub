"""Фраза → команда. Шаблоны на трёх языках интерфейса и нечёткое сравнение: распознавание ошибается в отдельных
буквах («уралские пемени», «Найди все матеки»), поэтому точного совпадения слов не требуется.

parse(text, lang, tiles, people=…, albums=…, context=…) возвращает один из словарей:
  {"kind": "youtube", "query": …}            искать на YouTube
  {"kind": "cinema", "query": …}             искать в источниках Фильмотеки
                                             у обоих при «включи/запусти …» есть "play": True — найденное сразу
                                             запускается; «найди/покажи …» только показывает список
  {"kind": "music", "query": …, "play": b}   «Музыка»: найти (play — сразу включить найденное); пустой запрос — открыть
  {"kind": "photos", "person": {id, name} | None, "album": {id, name} | None, "year": 2019 | None, "query": …}
                                             «Фотографии»: снимки человека, альбом, год (можно вместе); query — что
                                             не узнано среди людей и альбомов Immich
  {"kind": "vpn", "action": "on" | "off" | "next" | "country", "place": …}
                                             VPN: включить, выключить, следующее избранное место, страна/город (place —
                                             как сказали; место ищет voice/vpnvoice.py)
  {"kind": "weather", "day": today|tomorrow|after|weekend|week|wd0…wd6, "topic": rain|snow|cold|warm|None}
                                             погода: экран прогноза с ответом на вопрос
  {"kind": "output", "what": audio|picture|auto, "word": …}   звук или изображение на выход («ресивер»)
  {"kind": "bt", "action": connect|scan, "type": speaker|headphones|…|None, "word": …}
                                             Bluetooth: известное устройство или поиск нового
  {"kind": "wifi", "action": "scan"}         поиск сетей Wi-Fi и подключение
  {"kind": "go", "target": "settings:wifi"}  открыть окно настроек
  {"kind": "go", "target": "tile:<id>"}      открыть ярлык главного экрана
  {"kind": "power" | "volume" | "media" | "dim" | "help" | "set" | "setting"}
                                             управление голосом (voice/control.py): питание телевизора и ресивера,
                                             громкость, пауза и треки, переключение настроек, открыть настройку
  {"kind": "suggest", "query": …, "ids": [настройки]}
                                             точной настройки нет: экран с похожими (voice/catalog.py)
  {"kind": "none"}                           пустая фраза
Язык интерфейса выбирает шаблоны; чужие слова команд тоже понимаются («find …» при русском интерфейсе).
context — где нажали кнопку микрофона: в «Музыке» ("music") фраза без явной команды ищется в музыке, в «Фотографиях»
("photos") — среди людей, альбомов и годов. people и albums — [{id, name}] из Immich (voice/photosindex.py).
Выключение и перезагрузка голосом не выполняются: «выключи сервер» открывает окно «Питание».
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from . import morph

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


# ---------- числа словами → цифрами ----------
# Распознавание пишет числа словами: «ноль ноль семь», «две тысячи девятнадцатого», «nineteen eighty four».
# В названиях — цифры («007: Координаты «Скайфолл»», «1984»), поэтому запрос сравнивается в обоих видах.
def _words(table: str) -> dict:
    out = {}
    for part in table.split(";"):
        v, ws = part.split(":")
        for w in ws.split():
            out[w] = int(v)
    return out


UNITS = _words("0:ноль нуль zero null oh;1:один одна одно one eins ein;2:два две two zwei;3:три three drei;"
               "4:четыре four vier;5:пять five fünf funf;6:шесть six sechs;7:семь seven sieben;8:восемь eight acht;"
               "9:девять nine neun")
TEENS = _words("10:десять ten zehn;11:одиннадцать eleven elf;12:двенадцать twelve zwölf zwolf;13:тринадцать thirteen dreizehn;"
               "14:четырнадцать fourteen vierzehn;15:пятнадцать fifteen fünfzehn;16:шестнадцать sixteen sechzehn;"
               "17:семнадцать seventeen siebzehn;18:восемнадцать eighteen achtzehn;19:девятнадцать nineteen neunzehn")
TENS = _words("20:двадцать twenty zwanzig;30:тридцать thirty dreißig dreissig;40:сорок forty vierzig;"
              "50:пятьдесят fifty fünfzig;60:шестьдесят sixty sechzig;70:семьдесят seventy siebzig;"
              "80:восемьдесят eighty achtzig;90:девяносто ninety neunzig")
HUNDREDS = _words("100:сто;200:двести;300:триста;400:четыреста;500:пятьсот;600:шестьсот;700:семьсот;800:восемьсот;"
                  "900:девятьсот")
HUNDRED = {"hundred", "hundert"}
THOUSAND = {"тысяча", "тысячи", "тысяч", "тысячу", "thousand", "tausend"}
# Порядковые («девятнадцатого года», «двадцать первом»): основа → число; длинные основы проверяются первыми
ORDINAL = sorted(_words(
    "1:перв;2:втор;3:трет;4:четверт четвёрт;5:пят;6:шест;7:седьм;8:восьм;9:девят;10:десят;11:одиннадцат;12:двенадцат;"
    "13:тринадцат;14:четырнадцат;15:пятнадцат;16:шестнадцат;17:семнадцат;18:восемнадцат;19:девятнадцат;20:двадцат;"
    "30:тридцат;40:сороков;50:пятидесят;60:шестидесят;70:семидесят;80:восьмидесят;90:девяност;100:сот;2000:двухтысячн;"
    "1000:тысячн").items(), key=lambda x: -len(x[0]))
ORD_END = re.compile(r"(?:ого|ому|ым|ом|ый|ий|ой|ая|ое|ую|ые|ых|ыми|ей)$")


def _num(word: str) -> tuple[str, int] | None:
    """Слово-число: (вид, значение); вид — unit | teen | ten | hundred | xhundred | thousand | ord."""
    for kind, table in (("unit", UNITS), ("teen", TEENS), ("ten", TENS), ("hundred", HUNDREDS)):
        if word in table:
            return kind, table[word]
    if word in HUNDRED:
        return "xhundred", 100
    if word in THOUSAND:
        return "thousand", 1000
    if ORD_END.search(word):
        for stem, v in ORDINAL:
            if word.startswith(stem) and len(word) - len(stem) <= 4:
                return "ord", v
    return None


def _value(run: list[tuple[str, int]]) -> str:
    """Числа подряд → цифры. Только цифры («ноль ноль семь») — склеиваются по одной; иначе — сложение с тысячами
    и сотнями, а «nineteen eighty four» (две пары) — как год."""
    if len(run) > 1 and all(k == "unit" for k, _ in run):
        return "".join(str(v) for _, v in run)
    total, cur = 0, 0
    for kind, v in run:
        if kind == "thousand":
            total += (cur or 1) * 1000
            cur = 0
        elif kind == "xhundred":
            cur = (cur or 1) * 100
        elif kind in ("teen", "ten", "ord") and 10 <= cur < 100 and (cur % 10 or kind == "teen" or cur >= 20 and v >= 10):
            cur = cur * 100 + v          # «nineteen eighty»: пара к паре — год
        else:
            cur += v
    return str(total + cur)


DOUBLE = {"двойной", "двойное", "double", "doppel", "doppelte"}      # «двойной ноль семь», «double oh seven»


def _join_digits(words: list[str]) -> list[str]:
    """Модель иногда пишет цифры сама, но по частям: «0 0 7», «00 7» → «007». Склеиваются подряд идущие цифровые слова,
    если первое начинается с нуля или это три и больше однозначных («брат 2» и «часть 3 из 5» не трогаем)."""
    out, i = [], 0
    while i < len(words):
        j = i
        while j < len(words) and words[j].isdigit():
            j += 1
        run = words[i:j]
        if len(run) >= 2 and (run[0].startswith("0") or (len(run) >= 3 and all(len(x) == 1 for x in run))):
            out.append("".join(run))
        else:
            out.extend(run)
        if j == i:
            out.append(words[i])
            j = i + 1
        i = j
    return out


def numbers_to_digits(text: str) -> str:
    """«агент ноль ноль семь» → «агент 007», «две тысячи девятнадцатого года» → «2019 года»; «0 0 7» → «007»."""
    out, run = [], []
    src = text.split()
    for k, w in enumerate(src):        # «двойной ноль» → «ноль ноль»
        if w.lower() in DOUBLE and k + 1 < len(src) and _num(src[k + 1].lower()) and _num(src[k + 1].lower())[0] == "unit":
            src[k] = src[k + 1]
    for w in src:
        n = _num(w.lower())
        if n and n[0] == "ord":
            run.append(n)
            out.append(_value(run))
            run = []
            continue
        if n:
            run.append(n)
            continue
        if run:
            out.append(_value(run))
            run = []
        out.append(w)
    if run:
        out.append(_value(run))
    return " ".join(_join_digits(out))


def score(query: str, title: str) -> float:
    """Насколько название подходит к запросу. Учитывает и строку целиком, и совпадение отдельных слов
    («любовь и колуби» → «Любовь и голуби», «джентльмены» → «Джентльмены удачи»). Слово в другом падеже
    («отца» — «Отец») засчитывается почти как точное: точное название остаётся первым."""
    q, t = key(query), key(title)
    if not q or not t:
        return 0.0
    whole = ratio(q.replace(" ", ""), t.replace(" ", ""))
    qw, tw = [[(key(w), w) for w in clean(x).split() if len(key(w)) > 1 or key(w).isdigit()] for x in (query, title)]
    if not qw or not tw:
        return whole

    def alike(x, y):
        r = ratio(x[0], y[0])
        return max(r, FORM) if r < FORM and morph.same(x[1], y[1]) else r

    def cover(xs, ys):
        total = sum(len(x) for x, _ in xs)
        return sum(len(x[0]) * (r if r >= 0.7 else 0) for x in xs for r in [max(alike(x, y) for y in ys)]) / total

    # Слова запроса важнее: лишние слова в названии («…: Часть вторая») не мешают, лишние в запросе — мешают больше
    words = 0.75 * cover(qw, tw) + 0.25 * cover(tw, qw)
    return max(whole, words)


FORM = 0.95         # то же слово в другом падеже
MATCH = 0.72        # ниже этого название к запросу не относится
NEAR = 0.6          # точного нет: до NEAR_MAX самых похожих («тихую гару» → «Тихая гавань»)
NEAR_MAX = 3


def rank(query: str, items: list[dict], limit: int = 60) -> list[dict]:
    """Подходящие элементы по убыванию похожести. Название — name (и originalName, если источник его отдаёт)."""
    out = []
    asked = {query, spoken_number(query), numbers_to_digits(query)}
    for i, it in enumerate(items):
        s = max(score(q, it.get(k) or "") for q in asked for k in ("name", "originalName"))
        if s >= NEAR:
            out.append((-s, i, it))
    out.sort(key=lambda x: x[:2])
    good = [x for x in out if -x[0] >= MATCH] or out[:NEAR_MAX]
    return [x[2] for x in good[:limit]]


# ---------- актёры и описание (Фильмотека) ----------
# «фильмы с Джонни Деппом», «где играет Том Хэнкс», «movies with Tom Hanks», «Filme mit Tom Hanks»
ACTOR_FILL = {"с", "со", "где", "играет", "играл", "играла", "снимался", "снималась", "в", "главной", "главных", "роли",
              "ролях", "актер", "актёр", "актриса", "актером", "актёром", "актрисой", "участием", "with", "starring", "actor",
              "actress", "featuring", "mit", "schauspieler", "schauspielerin", "der", "die", "dem", "in", "hauptrolle"}
# Служебные слова, которые не ищутся в описании: «фильм про акулу» → «акулу»
PLOT_STOP = {"про", "о", "об", "обо", "где", "как", "что", "который", "которая", "которые", "и", "в", "во", "на", "с",
             "со", "из", "за", "по", "для", "это", "фильм", "фильмы", "кино", "сериал", "мультфильм", "история",
             "about", "a", "an", "the", "of", "with", "and", "in", "on", "film", "movie", "series", "story", "where",
             "über", "ueber", "ein", "eine", "einen", "der", "die", "das", "und", "mit", "von", "im", "wo", "geschichte"}
ACTOR = 0.82        # похожесть имени актёра (целиком или по словам в падеже)
PLOT_SHARE = 0.66   # доля слов запроса, найденных в описании


def rank_actor(query: str, items: list[dict], limit: int = 60) -> tuple[str, list[dict]]:
    """Фильмы с актёром из запроса: (имя актёра, фильмы). Имена берутся из поля cast элементов."""
    rest = " ".join(w for w in clean(query).split() if w not in ACTOR_FILL)
    if not rest:
        return "", []
    names = {}
    for it in items:
        for n in it.get("cast") or []:
            if isinstance(n, str) and n:
                names.setdefault(n, {"id": n, "name": n})
    hit, s = best_name(rest, list(names.values()), ACTOR)
    if not hit:
        return "", []
    return hit["name"], [it for it in items if hit["name"] in (it.get("cast") or [])][:limit]


def rank_plot(query: str, items: list[dict], limit: int = 60) -> list[dict]:
    """Фильмы, в описании которых есть слова запроса (со склонениями: «акулу» — «акула»)."""
    words = [w for w in clean(query).split() if w not in PLOT_STOP and len(w) >= 3]
    if not words or (len(words) == 1 and len(words[0]) < 4):
        return []
    out = []
    for i, it in enumerate(items):
        text = it.get("overview") or ""
        if not text:
            continue
        ow = set(clean(text).split())
        hit = sum(1 for w in words if w in ow or any(_stem_like(w, o) for o in ow if o[:2] == w[:2]))
        share = hit / len(words)
        if share >= PLOT_SHARE:
            out.append((-share, i, it))
    out.sort(key=lambda x: x[:2])
    return [x[2] for x in out[:limit]]


# ---------- слова команд ----------
FIND = {
    "ru": ["найди", "найти", "найдём", "найдем", "отыщи", "покажи", "показать", "включи", "включить", "поищи", "ищи", "искать",
           "запусти", "поставь", "хочу посмотреть", "хочу глянуть", "хотим посмотреть", "хотел бы посмотреть", "хочу", "хотим",
           "посмотреть", "посмотрим", "глянем", "глянуть", "давай посмотрим", "давай глянем", "давай найдем", "давай", "поиск",
           "загрузи", "вызови", "выведи", "дай", "дайте", "можно", "а можно", "поищем", "что там с", "что за"],
    "en": ["find", "search for", "search", "look for", "show me", "show", "play", "watch", "i want to watch", "i want to see",
           "i would like to watch", "let's watch", "lets watch", "let's see", "put on", "pull up", "bring up", "give me", "can you find",
           "can you show me", "can i watch", "i want"],
    "de": ["suche nach", "suche", "such", "finde", "find", "zeige mir", "zeig mir", "zeige", "zeig", "spiele", "spiel",
           "ich möchte sehen", "ich will sehen", "ich möchte", "ich will", "lass uns schauen", "lass uns sehen", "starte",
           "mach an", "gib mir", "kannst du zeigen"],
}
OPEN = {
    "ru": ["открой", "открыть", "открой мне", "зайди в", "зайди на", "зайди к", "зайти в", "перейди в", "перейди на", "перейди к",
           "переключись на", "переходи в", "иди в", "покажи", "включи", "запусти", "запустить", "загрузи", "вызови", "выведи",
           "давай откроем", "хочу открыть", "хочу зайти в", "хочу в"],
    "en": ["open", "go to", "launch", "start", "show me", "show", "switch to", "take me to", "bring up", "pull up", "let's open",
           "i want to open", "i want to go to"],
    "de": ["öffne", "öffnen", "gehe zu", "geh zu", "gehe in", "geh in", "starte", "zeige", "zeig", "wechsle zu", "bring mich zu",
           "ich möchte öffnen", "mach auf"],
}
# Слова-связки в начале фразы, которые ничего не значат: «ну а покажи-ка мне…», «please could you open…»
FILLER = {
    "ru": ["ну", "а", "и", "так", "слушай", "слушайте", "эй", "алло", "вот", "тогда", "теперь", "давай уже", "пожалуйста", "будь добр",
           "будьте добры", "можешь", "можете", "ты можешь", "вы можете", "а ну", "ка", "мне", "нам", "нам бы", "мне бы", "бы", "сейчас",
           "срочно", "быстро", "кстати", "хочется", "нужно", "надо", "нужен", "нужна"],
    "en": ["ok", "okay", "hey", "so", "well", "now", "then", "and", "please", "could you", "can you", "would you", "will you", "just", "me",
           "us", "for me", "quickly"],
    "de": ["also", "ok", "okay", "hey", "bitte", "kannst du", "könntest du", "könnten sie", "kannst", "mal", "doch", "jetzt", "dann",
           "und", "mir", "uns", "schnell", "mal eben"],
}
TAIL_FILL = re.compile(r"\s+(?:пожалуйста|плиз|пжлст|please|bitte|для меня|для нас|for me|für mich)$")
CINEMA = {
    "ru": ["в фильмотеке", "в кинотеатре", "в кинотеке", "в медиатеке", "в кино теке", "в фильмо теке", "на сервере", "фильмотека",
           "фильмотеку", "кинотека", "кинотеку", "медиатека", "медиатеку", "из фильмотеки", "из кинотеки", "из медиатеки",
           "в нашей фильмотеке", "в нашей кинотеке", "в моей фильмотеке", "в моей кинотеке", "в моём кинотеатре",
           "в моем кинотеатре", "в своей кинотеке", "в своей фильмотеке", "с сервера"],
    "en": ["in the library", "in my library", "in the cinema", "in cinema", "on the server", "in the movie library",
           "in my movie library", "from the library", "from my library", "movie library", "media library", "film library"],
    "de": ["in der filmothek", "in der mediathek", "in der filmsammlung", "im kino", "auf dem server", "in meiner filmothek",
           "in meiner mediathek", "aus der filmothek", "aus der mediathek", "filmothek", "mediathek"],
}
PLACE = ("фильмотеке", "в фильмотеке", "кинотеатре", "кинотеке", "медиатеке", "filmothek", "mediathek")
PLACE_RE = re.compile(r"^(?:фильм[оа]|кино|медиа)т\w{2,}$")        # «фильмотека», «фильматики», «кинотеку», «медиатеку»
MISHEARD = re.compile(r"\bвсем? ?м?[ао]т[еэ]к\w*")     # так модель слышит «в фильмотеке»
PREP = ("в", "во", "на", "in", "der", "the")
# Без этих слов фраза в Фильмотеку не попадает (кроме названной самой Фильмотеки и микрофона, нажатого в ней)
FILM_RE = re.compile(
    r"(?<!\w)(?:(?:кино|мульт)?фильм(?:ы|а|ов|у|е|ом|ам|ами|ах)?|мультик(?:и|а|ов|у|ом|ам|ами|ах)?|кино|"
    r"сериал(?:ы|а|ов|у|е|ом|ам|ами|ах)?|movies?|films?|filme|filmen|cartoons?|series|serien?|tv shows?|"
    r"zeichentrickfilme?)(?!\w)")
# Группа «Кино» — музыка, хотя в названии слово «кино»
BAND_KINO = re.compile(r"(?<!\w)(?:(?:групп\w{0,3}|исполнител\w{1,3}|group|band|gruppe)\s+(?:кино|kino)|кино\s+групп\w{0,3})(?!\w)")
KIND = {
    "ru": ["кинофильм", "кинофильмы", "мультфильмы", "мультики", "фильм", "фильмы", "кино", "сериал", "сериалы", "мультфильм", "мультик", "мне", "пожалуйста"],
    "en": ["a movie", "a film", "the movie", "the film", "movie", "film", "a series", "the series", "series", "tv show", "please"],
    "de": ["einen film", "ein film", "den film", "der film", "film", "eine serie", "die serie", "serie", "bitte", "mir"],
}
# «фильм про агентов», «a movie about spies», «Film über Agenten»: слово «про» — не часть названия, а тема. «о» и «об» считаются
# предлогом только после слова «фильм/кино/сериал»: иначе это может быть начало названия («О, счастливчик!»)
TOPIC_RE = re.compile(r"^(про|о|об|обо|на тему|about|über|ueber|zum thema)\s+(\S.*)$")
TOPIC_SURE = {"про", "на тему", "about", "über", "ueber", "zum thema"}
# «фильмы с участием Тома Хэнкса», «где играет Том Хэнкс»: служебные слова перед именем актёра
CAST_LEAD = re.compile(r"^(?:(?:с участием|где играет|где играл|где играла|в главной роли|with|starring|mit)|(?:с|со|актера|актёра|актёром|актриса))\s+(\S.*)$")
YOUTUBE = r"(?:you\s?tube|ю\s?т[уьюа]+б\w*|ю\s?туб\w*|ют[юь]?б\w*|ютьюб\w*|jutub\w*|jutjub\w*|utube)"
YT_RE = re.compile(r"\b(?:(?:на|в|с|из|on|in|from|auf|bei|von|aus)\s+)?" + YOUTUBE + r"\b")

# «Музыка» и «Фотографии»: слова, по которым фраза относится к ним
MUSIC = {
    "ru": ["в яндекс музыке", "на яндекс музыке", "в яндексе музыке", "яндекс музыку", "яндекс музыка", "в музыке",
           "музыку", "музыка", "песню", "песни", "песня", "песенку", "трек", "треки", "композицию", "исполнителя",
           "группу", "группы", "радио"],
    "en": ["on yandex music", "in yandex music", "in music", "music", "the song", "song", "songs", "track", "tracks",
           "by the band", "the band", "artist", "radio"],
    "de": ["in yandex musik", "in der musik", "musik", "das lied", "lied", "lieder", "song", "songs", "titel",
           "die band", "band", "radio"],
}
PLAY = {
    "ru": ["включи", "включить", "включай", "включим", "давай включим", "хочу включить", "поставь", "поставить", "запусти",
           "запустить", "запускай", "воспроизведи", "воспроизвести", "сыграй", "играй", "послушать", "послушаем",
           "давай послушаем"],
    "en": ["play", "put on", "listen to", "start"],
    "de": ["spiele", "spiel", "spiel mal", "abspielen", "höre", "starte"],
}
PHOTOS = {
    "ru": ["фотографии", "фотографию", "фотографий", "фотографиями", "фотографиях", "фоточки", "фотки", "фотками", "фото",
           "снимки", "снимок", "снимков", "снимками", "картинки", "фотоальбом", "фотоальбома", "фотоальбоме", "фотоальбомы"],
    "en": ["photos", "photo", "pictures", "picture", "pics", "images", "photo album", "photo albums", "photoalbum"],
    "de": ["fotos", "foto", "bilder", "bild", "aufnahmen", "fotoalbum", "fotoalben"],
}
ALBUM = {
    "ru": ["из альбома", "в альбоме", "альбом", "альбома", "альбоме"],
    "en": ["from the album", "from album", "the album", "album"],
    "de": ["aus dem album", "im album", "das album", "album"],
}
# Служебные слова вокруг имени и года: «фото с Машей 2019 года», «photos of Anna from 2019», «Fotos mit Anna aus 2019»
PHOTO_FILL = {"с", "со", "где", "есть", "на", "которых", "которой", "котором", "мои", "мой", "наши", "все", "года", "год",
              "году", "годов", "в", "за", "из", "от", "про", "лет", "летом", "with", "of", "from", "in", "the", "my", "all",
              "year", "mit", "von", "aus", "dem", "der", "die", "im", "jahr", "jahres", "meine", "alle"}
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
PERSON = 0.74       # похожесть имени человека (склонения: «Машей» — «Маша»)
ALBUM_MATCH = 0.72  # похожесть названия альбома


def _has(text: str, table: dict, lang: str) -> list[str]:
    """Слова таблицы, которые есть во фразе (целыми словами), длинные первыми."""
    return [p for p in sorted({p for code in _order(lang) for p in table[code]}, key=len, reverse=True)
            if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text)]


def _cut(text: str, words: list[str]) -> str:
    for w in words:
        text = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", " ", text, count=1)
    return " ".join(text.split())


def _stem_like(word: str, name: str) -> bool:
    """«машей» — «маша», «анной» — «анна», «papa» — «papas»: общее начало почти во всё имя. Сначала буквы как есть
    (в key удвоенные схлопываются: «анна» → «ana»), потом латиницей — имя может быть записано другим алфавитом."""
    for a, b in ((clean(word), clean(name)), (key(word), key(name))):
        n = 0
        while n < min(len(a), len(b)) and a[n] == b[n]:
            n += 1
        if n >= 3 and n >= len(b) - 2 and len(a) - n <= 3:
            return True
    return False


def best_name(text: str, items: list[dict], level: float) -> tuple[dict | None, float]:
    """Самое похожее имя из [{id, name}]: целиком или по словам (имя из одного-двух слов внутри фразы)."""
    best, bs = None, 0.0
    words = text.split()
    for it in items or []:
        name = clean(str(it.get("name") or ""))
        if not name:
            continue
        s = similar(text, name)
        nw = name.split()
        for i in range(len(words)):
            win = words[i:i + len(nw)]
            s = max(s, similar(" ".join(win), name))
            # каждое слово имени в падеже: «с Анной Петровой» — «Анна Петрова»
            if len(win) == len(nw) and all(_stem_like(w, n) or similar(w, n) >= 0.85 for w, n in zip(win, nw)):
                s = max(s, 0.9)
            elif len(nw) > 1 and _stem_like(words[i], nw[0]):      # только имя, без фамилии: «где Анна»
                s = max(s, 0.85)
        # все значимые слова фразы есть в названии (со склонениями): «Швейцарии» — «Отпуск в Швейцарии»
        sig = [w for w in words if len(w) >= 4]
        if sig and len(sig) == len(words) and all(any(_stem_like(w, n) or similar(w, n) >= 0.85 for n in nw if len(n) >= 3) for w in sig):
            s = max(s, 0.84)
        if s > bs:
            best, bs = it, s
    return (best, bs) if bs >= level else (None, bs)


def parse_photos(phrase: str, lang: str, people: list[dict] | None, albums: list[dict] | None,
                 album_hint: bool = False) -> dict:
    digits = numbers_to_digits(phrase)          # «две тысячи девятнадцатого» → 2019
    m = YEAR_RE.search(digits)
    year = int(m.group(1)) if m else None
    text = YEAR_RE.sub(" ", digits if m else phrase)
    photo_words = _has(text, PHOTOS, lang)
    album_hint = album_hint or any("альбом" in w or "alb" in w for w in photo_words)      # «фотоальбом Отпуск»
    text = _cut(text, photo_words)
    album_words = _has(text, ALBUM, lang)
    album_hint = album_hint or bool(album_words)
    text = _cut(text, album_words)
    text, _ = _strip_lead(text, FIND, lang)
    text, _ = _strip_lead(text, OPEN, lang)
    rest = " ".join(w for w in text.split() if w not in PHOTO_FILL)
    person = album = None
    if rest:
        al, als = best_name(rest, albums, ALBUM_MATCH)
        pe, pes = best_name(rest, people, PERSON)
        if album_hint and al:
            album = al
        elif pe and (not al or pes >= als):
            person = pe
        elif al:
            album = al
    left = rest if rest and not person and not album else ""
    return {"kind": "photos", "person": {"id": person["id"], "name": person["name"]} if person else None,
            "album": {"id": album["id"], "name": album["name"]} if album else None, "year": year, "query": left}


def parse_music(phrase: str, lang: str) -> dict:
    words = _has(phrase, MUSIC, lang) + _has(phrase, ALBUM, lang)
    text = _cut(phrase, words)
    q, play = _strip_lead(text, PLAY, lang, fuzzy=False)
    if not play:
        q, found = _strip_lead(text, FIND, lang)
        if not found:
            q, _ = _strip_lead(text, OPEN, lang)
    q = re.sub(r"^(?:мне|пожалуйста|please|bitte|mir)\s+", "", q)
    return {"kind": "music", "query": q, "play": play}


# ---------- VPN ----------
# «переключи VPN», «смени страну на Германию», «включи впн», «отключи VPN», «VPN Франкфурт», «switch VPN to Germany»
VPN_RE = re.compile(r"(?<!\w)(?:vpn\w*|впн\w*|ви ?пи ?эн\w*|ви ?пи ?ен|вы ?пи ?эн|вэ ?пэ ?эн|вэпээн|веп ?эн|фпн|вп ?эн|v ?p ?n)(?!\w)")
VPN_ON = {
    "ru": ["включи", "включить", "включай", "подключи", "подключить", "подключайся", "запусти", "запустить", "соедини", "активируй"],
    "en": ["turn on", "switch on", "enable", "connect", "start", "activate"],
    "de": ["einschalten", "schalte ein", "schalt ein", "anschalten", "schalte an", "verbinde", "verbinden", "aktiviere", "starte"],
}
VPN_OFF = {
    "ru": ["выключи", "выключить", "отключи", "отключить", "отключай", "останови", "остановить", "деактивируй", "вырубай"],
    "en": ["turn off", "switch off", "disable", "disconnect", "stop", "deactivate"],
    "de": ["ausschalten", "schalte aus", "schalt aus", "abschalten", "schalte ab", "trenne", "trennen", "deaktiviere", "stoppe"],
}
VPN_SWITCH = {
    "ru": ["переключи", "переключить", "переключай", "смени", "сменить", "поменяй", "поменять", "измени", "изменить", "перекинь",
           "следующий", "следующая", "следующую", "следующее", "другой", "другая", "другую", "другое"],
    "en": ["switch", "change", "toggle", "swap", "next", "another"],
    "de": ["wechsle", "wechseln", "ändere", "ändern", "umschalten", "schalte um", "tausche", "nächste", "nächstes", "nächsten",
           "andere", "anderes", "anderen"],
}
VPN_WINDOW = {
    "ru": ["открой", "открыть", "покажи", "показать", "настройки", "настройка", "меню", "окно", "перейди", "зайди"],
    "en": ["open", "show", "settings", "menu", "window", "go"],
    "de": ["öffne", "öffnen", "zeige", "zeig", "einstellungen", "menü", "fenster"],
}
VPN_COUNTRY = {"страну", "страна", "страны", "стране", "страной", "country", "land", "location", "standort", "локацию", "локация"}
VPN_FILL = VPN_COUNTRY | {
    "место", "места", "местоположение", "сервер", "сервера", "на", "в", "во", "к", "по", "для", "мне", "нам", "пожалуйста", "новую",
    "новый", "снова", "еще", "опять", "обратно", "соединение", "подключение", "place", "server", "to", "in", "the", "my", "please",
    "a", "an", "new", "again", "back", "connection", "for", "nach", "auf", "zu", "ins", "den", "das", "die", "der", "dem", "bitte", "mir",
    "uns", "ein", "neues", "neue", "wieder", "zurück", "verbindung", "ort", "für", "и", "и", "ка"}


def parse_vpn(phrase: str, lang: str) -> dict | None:
    """Команда VPN: {"kind": "vpn", "action": on | off | next | country, "place": …}; «открой VPN» — окно настроек (go);
    None — фраза не про VPN."""
    switch = _has(phrase, VPN_SWITCH, lang)
    if not VPN_RE.search(phrase) and not (switch and set(phrase.split()) & VPN_COUNTRY):
        return None
    text = VPN_RE.sub(" ", phrase)
    words = {}
    for name, table in (("on", VPN_ON), ("off", VPN_OFF), ("switch", VPN_SWITCH), ("window", VPN_WINDOW)):
        found = _has(text, table, lang)
        words[name] = bool(found)
        text = _cut(text, found)
    place = " ".join(w for w in text.split() if w not in VPN_FILL)
    if words["off"] and not place:
        return {"kind": "vpn", "action": "off", "place": ""}
    if place:
        return {"kind": "vpn", "action": "country", "place": place}
    if words["switch"]:
        return {"kind": "vpn", "action": "next", "place": ""}
    if words["on"]:
        return {"kind": "vpn", "action": "on", "place": ""}
    return {"kind": "go", "target": "settings:vpn"}       # «открой настройки VPN», просто «VPN»

# ---------- устройства и погода ----------
# Голосовой помощник понимает и общие фразы: «что там на улице», «добавь сеть», «подключи колонку», «звук на ресивер».
# Исполняет команды экран (web/voice.js) командами лаунчера: выходы, Bluetooth, Wi-Fi, прогноз погоды.
WEATHER_RE = re.compile(
    r"погод\w*|на улиц\w*|за окном|зонт\w*|градус\w*|температур\w*|"
    r"(?:будет|пойд[её]т|ид[её]т)\s+(?:ли\s+)?(?:дожд\w*|сне[гж]\w*)|"
    r"(?:холодно|тепло|жарко|прохладно|морозно)\s+(?:ли\s+)?(?:сегодня|завтра|на улице|на выходных|вечером|утром)|"
    r"(?:сегодня|завтра|на выходных)\s+(?:будет\s+)?(?:холодно|тепло|жарко|дожд\w*|сне[гж]\w*)|"
    r"\bweather\b|\bforecast\b|\bumbrella\b|\bwill it (?:rain|snow)\b|\bhow (?:cold|warm|hot)\b|\btemperature\b|"
    r"\bwetter\b|\bregenschirm\b|\btemperatur\b|\bregnet es\b|\bwird es (?:regnen|schneien)\b|\bwie kalt\b|\bwie warm\b")
DAYS = {
    "today": r"сегодня|сейчас|today|now|heute|jetzt",
    "tomorrow": r"послезавтра|завтра|tomorrow|morgen",
    "weekend": r"выходн\w*|субботу и воскресенье|weekend|wochenende",
    "week": r"недел\w*|week|woche",
}
WEEKDAYS = [r"понедельник\w*|monday|montag", r"вторник\w*|tuesday|dienstag", r"сред[ауеы]|wednesday|mittwoch",
            r"четверг\w*|thursday|donnerstag", r"пятниц\w*|friday|freitag", r"суббот\w*|saturday|samstag",
            r"воскресень\w*|sunday|sonntag"]
TOPICS = {"rain": r"дожд\w*|зонт\w*|осадк\w*|rain\w*|umbrella|regen\w*", "snow": r"сне[гж]\w*|snow\w*|schnee\w*|schnei\w*",
          "cold": r"холод\w*|мороз\w*|прохлад\w*|одеться|cold|kalt", "warm": r"тепл\w*|жар\w*|warm|hot|heiß|heiss"}

WIFI_RE = re.compile(r"(?<!\w)(?:вай ?фа\w*|wi ?fi|wifi|wlan|сеть|сети|сетью|интернет\w*|network)(?!\w)")
BT_RE = re.compile(r"(?<!\w)(?:блют[уo][зс]\w*|bluetooth|по блют\w*)(?!\w)")
# Устройства Bluetooth по смыслу: слово → тип из bluetooth.py (KIND_BY_ICON)
BT_KINDS = {"speaker": r"колонк\w*|колонок|саундбар\w*|speaker\w*|lautsprecher|box", "headphones": r"наушник\w*|гарнитур\w*|уши|ушки|airpods|headphones?|earbuds|kopfhörer|headset",
            "pad": r"геймпад\w*|джойстик\w*|контроллер\w*|gamepad|controller", "kbd": r"клавиатур\w*|keyboard|tastatur",
            "mouse": r"мыш[ьк]\w*|mouse|maus", "phone": r"телефон\w*|смартфон\w*|phone|handy"}
CONNECT = r"подключ\w*|соедин\w*|connect|verbind\w*"
NEW = r"добав\w*|нов\w*|найди|найти|поищи|поиск|спарь|сопряж\w*|сопрячь|ещ[её] одн\w*|другую|другой|add|new|pair|find|search|hinzu\w*|neu\w*|such\w*|koppl\w*"
OUT_AUDIO = r"звук\w*|аудио|sound|audio|ton"   # «включи музыку на …» — это «Музыка» или YouTube, не выход
OUT_PICTURE = r"изображени\w*|картинк\w*|экран\w*|видео|picture|image|screen|bild"
OUT_VERB = r"выведи|вывести|выводи|переключи|переключить|перекинь|переведи|пусти|отправь|включи|output|switch|send|play|leite|schalte|gib"
PORT_RE = re.compile(r"(?<!\w)(hdmi|displayport|display port|dp|аш ди эм ай|хдми|эйч ди эм ай|дисплей ?порт|дп|ди пи)\s*(?:номер\s*)?(\d)(?!\d)")
OUT_PREP = r"на|через|в|to|on|through|via|auf|über|ueber"


def _find(pattern: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text))


MEDIA_WORDS = r"фильм\w*|кино|сериал\w*|мультфильм\w*|песн\w*|трек\w*|альбом\w*|youtube|ютуб\w*|movie|film|song|series|lied"
# «что будет на выходных», «что там завтра»: короткий вопрос о дне — тоже погода
WEATHER_SHORT = re.compile(r"^(?:а\s+)?что\s+(?:там\s+)?(?:будет\s+|с погодой\s+)?(?:на выходных|завтра|послезавтра|сегодня|вечером|утром)$")


def parse_weather(phrase: str) -> dict | None:
    if not (WEATHER_RE.search(phrase) or WEATHER_SHORT.match(phrase)) or _find(MEDIA_WORDS, phrase):
        return None
    day = next((k for k, p in DAYS.items() if _find(p, phrase)), None)
    if day == "tomorrow" and _find(r"послезавтра", phrase):
        day = "after"
    if day is None:
        wd = next((i for i, p in enumerate(WEEKDAYS) if _find(p, phrase)), None)
        day = f"wd{wd}" if wd is not None else None
    topic = next((k for k, p in TOPICS.items() if _find(p, phrase)), None)
    return {"kind": "weather", "day": day or "today", "topic": topic}


def _tail_word(phrase: str, after: str) -> str:
    """Слово после предлога «на/через…» в конце фразы: «звук на ресивер» → «ресивер»."""
    m = re.search(rf"(?<!\w)(?:{after})\s+(.+)$", phrase)
    if not m:
        return ""
    rest = re.sub(rf"^(?:{OUT_PREP})\s+", "", m.group(1))
    return " ".join(w for w in rest.split() if w not in ("мой", "мою", "моё", "мои", "моих", "наш", "нашу", "наши", "the", "my", "den", "die", "das", "meinen", "meine"))


def parse_devices(phrase: str, lang: str) -> dict | None:
    """Выходы звука и изображения, Bluetooth, Wi-Fi. None — фраза не про устройства."""
    if YT_RE.search(phrase):
        return None
    # «выведи звук на ресивер», «звук на колонку», «картинку на проектор», «выведи на телевизор»
    audio, picture = _find(OUT_AUDIO, phrase), _find(OUT_PICTURE, phrase)
    verb = _find(OUT_VERB, phrase)
    prep = re.search(rf"(?<!\w)(?:{OUT_PREP})\s+\S", phrase)
    # Просто назвали разъём: «переключи изображение HDMI 1», «переключи выход на DisplayPort 2», «звук hdmi 2»
    port = PORT_RE.search(numbers_to_digits(phrase))
    if port and (verb or audio or picture) and not _find(r"песн\w*|трек\w*|song|lied|альбом\w*|радио|фильм\w*|кино", phrase):
        kind = "dp" if re.match(r"d", port.group(1)) or port.group(1) in ("дп", "ди пи", "дисплей порт", "дисплейпорт") else "hdmi"
        word = ("DisplayPort " if kind == "dp" else "HDMI ") + port.group(2)
        return {"kind": "output", "what": "audio" if audio and not picture else "picture" if picture and not audio else "auto", "word": word}
    if (audio or picture) and prep and (verb or re.match(rf"^(?:{OUT_AUDIO}|{OUT_PICTURE})\s", phrase)):
        if not _find(r"песн\w*|трек\w*|song|lied|альбом\w*|радио", phrase):       # «включи музыку на …» без песни — тоже звук
            word = _tail_word(phrase, OUT_PREP)
            if word and not re.fullmatch(rf"(?:{OUT_AUDIO}|{OUT_PICTURE})", word):
                return {"kind": "output", "what": "picture" if picture and not audio else "audio", "word": word}
    if verb and prep and re.match(rf"^(?:{OUT_VERB})\s+(?:{OUT_PREP})\s", phrase):    # «выведи на телевизор»: что — по выходу
        return {"kind": "output", "what": "auto", "word": _tail_word(phrase, OUT_VERB)}
    # Bluetooth: новое устройство — поиск; известное — подключение (с вопросом, если подходят несколько)
    kinds = [k for k, p in BT_KINDS.items() if _find(p, phrase)]
    bt = bool(BT_RE.search(phrase))
    new = _find(NEW, phrase)
    if (bt or kinds or _find(r"устройств\w*|device|gerät", phrase)) and (new or _find(CONNECT, phrase)):
        if new and not (kinds and _find(CONNECT, phrase) and not _find(r"нов\w*|new|neu\w*|добав\w*|add|hinzu\w*", phrase)):
            return {"kind": "bt", "action": "scan", "type": kinds[0] if kinds else None}
        word = " ".join(w for w in re.sub(rf"(?<!\w)(?:{CONNECT}|по блют\w*|блют[уo][зс]\w*|bluetooth|к|ко|мне|мой|мою|мои|моих|наши|the|my|to|mit)(?!\w)", " ", phrase).split())
        return {"kind": "bt", "action": "connect", "type": kinds[0] if kinds else None, "word": word}
    # Wi-Fi: «добавь сеть», «подключись к вайфаю», «найди сети», «нет интернета, подключись»
    if WIFI_RE.search(phrase) and (new or _find(CONNECT + r"|подключись|смени|выбери|join|wechsel\w*", phrase)) \
            and not _find(r"открой|настройк\w*|open|settings|öffne|einstellung\w*", phrase):
        return {"kind": "wifi", "action": "scan"}
    return None


def _drop_filler(text: str, lang: str) -> str:
    """«ну а покажи мне …» → «покажи мне …»: пустые слова в начале убираются, только если за ними идёт команда
    (иначе «а зори здесь тихие» потеряло бы начало названия)."""
    rest = text
    for _ in range(3):
        nxt, hit = _strip_lead(rest, FILLER, lang, fuzzy=False)
        if not hit or not nxt:
            break
        rest = nxt
    if rest != text and any(_strip_lead(rest, t, lang, fuzzy=False)[1] for t in (FIND, OPEN, PLAY)):
        return rest
    return text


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
    "power": {"ru": ["питание", "выключи сервер", "выключить сервер", "перезагрузи сервер", "перезагрузка", "выключение", "выключи компьютер", "перезагрузи компьютер"],
              "en": ["power", "shut down", "shutdown", "restart the server", "turn off the server", "turn off the computer"],
              "de": ["ausschalten", "neustart", "server ausschalten", "server neu starten", "computer ausschalten"]},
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


def _spoken_yo(query: str, text: str) -> str:
    """Вернуть в запрос «ё», услышанную в словах: для сравнения она заменяется на «е», но источник может искать буквально."""
    words = re.findall(r"\w+", unicodedata.normalize("NFC", str(text or "")).lower())
    spelled = {w.replace("ё", "е"): w for w in words if "ё" in w}
    return " ".join(spelled.get(w, w) for w in query.split())


def _wants_play(phrase: str, lang: str) -> bool:
    """«включи/запусти …» — запустить найденное; «найди/покажи …» — показать список. Только точное слово: по похожему
    («колючие» ≈ «включи») ничего само не запускается."""
    return _strip_lead(phrase, PLAY, lang, fuzzy=False)[1]


# «выключить», «выключите» и «выключи» — одна команда: дальше разбору достаётся повелительная форма
INFINITIVE = {
    "включить": "включи", "выключить": "выключи", "отключить": "отключи", "подключить": "подключи",
    "переключить": "переключи", "запустить": "запусти", "остановить": "останови", "погасить": "погаси",
    "потушить": "потуши", "врубить": "вруби", "вырубить": "выруби", "разбудить": "разбуди", "усыпить": "усыпи",
    "поставить": "поставь", "показать": "покажи", "вернуть": "верни", "убрать": "убери", "скрыть": "скрой",
    "спрятать": "спрячь", "продолжить": "продолжи", "прибавить": "прибавь", "убавить": "убавь",
    "увеличить": "увеличь", "уменьшить": "уменьши",
    "включите": "включи", "выключите": "выключи", "отключите": "отключи", "подключите": "подключи",
    "переключите": "переключи", "запустите": "запусти", "остановите": "останови", "погасите": "погаси",
    "потушите": "потуши", "поставьте": "поставь", "покажите": "покажи", "верните": "верни", "уберите": "убери",
}


def _imperative(phrase: str) -> str:
    """Глагол команды стоит в начале или в конце («телевизор выключить»). В середине и в вопросе о настройке
    («где выключить подсказки», «подсказки как отключить») фраза не меняется."""
    from slimhub.voice import control
    words = phrase.split()
    words[0] = INFINITIVE.get(words[0], words[0])
    if not control.CUE.search(phrase):
        words[-1] = INFINITIVE.get(words[-1], words[-1])
    return " ".join(words)


def parse(text: str, lang: str = "ru", tiles: list[dict] | None = None, people: list[dict] | None = None,
          albums: list[dict] | None = None, context: str | None = None, channels: list[str] | None = None,
          devices: list[dict] | None = None, commands: dict | None = None, outputs: dict | None = None) -> dict:
    cmd = _parse(text, lang, tiles, people, albums, context, channels, devices, commands, outputs)
    if cmd["kind"] in ("cinema", "youtube", "music") and cmd.get("query"):
        cmd["query"] = _spoken_yo(cmd["query"], text)
    return cmd


def _parse(text: str, lang: str, tiles: list[dict] | None, people: list[dict] | None, albums: list[dict] | None,
           context: str | None, channels: list[str] | None, devices: list[dict] | None, commands: dict | None,
           outputs: dict | None) -> dict:
    phrase = clean(text, lang)
    if not phrase:
        return {"kind": "none"}
    while TAIL_FILL.search(phrase):         # «найди маяк пожалуйста»
        phrase = TAIL_FILL.sub("", phrase)
    phrase = _imperative(_drop_filler(phrase, lang))
    from slimhub.voice import control, devcmd, naming, tvintent      # все сами пользуются сравнением слов из этого модуля
    named = devices or []
    if cmd := naming.command(phrase, named):                 # «назови телевизор ящик», «удали имя торшер»
        return cmd
    if cmd := devcmd.command(phrase, named, commands):      # «включи подсветку телевизора»
        return cmd
    # название дал пользователь — оно важнее каналов и ярлыков; Bluetooth и выходы звука питанием не управляются
    if own := control.own_power(phrase, [d for d in named if ":" not in d["id"]]):
        return own
    if cmd := naming.action(phrase, named):
        return cmd
    vpn = parse_vpn(phrase, lang)
    if vpn:
        return vpn
    tv = tvintent.command(phrase, lang, context, channels)      # «включи телевидение», «канал …»
    if tv:
        return tv
    # «включи НТВ»: точное название канала; раньше выходов («switch to …») и неточного ярлыка («НТВ» ≈ «ТВ»)
    if (tv := tvintent.by_name(phrase, lang, channels)) and find_target(tv["channel"], lang, tiles)[1] < 0.99:
        return tv
    cmd = control.command(phrase)
    if cmd:
        return cmd
    if off := tvintent.off_by_name(phrase, channels):       # после устройств и настроек: «выключи Россию один»
        return off
    dev = parse_weather(phrase) or parse_devices(phrase, lang)
    if dev:
        # «включи на телевизоре свет сзади» — это не выход: названо устройство и незнакомая команда
        if dev.get("what") == "auto" and (cmd := devcmd.ask(phrase, named, commands)):
            return cmd
        return naming.resolve(dev, named, outputs)
    bare_photos = None     # «покажи фото» без условий: если это не окно и не ярлык — просто открыть «Фотографии»
    if not YT_RE.search(phrase):
        # «Фотографии»: слово «фото» или «альбом» с названием альбома Immich; в самих «Фотографиях» — любая фраза
        photo_words = _has(phrase, PHOTOS, lang)
        album_words = _has(phrase, ALBUM, lang)
        if photo_words or context == "photos" or (album_words and best_name(_cut(phrase, album_words), albums, ALBUM_MATCH)[0]):
            r = parse_photos(phrase, lang, people, albums)
            # «открой фотографии» — ни человека, ни альбома, ни года: это ярлык, а не отбор снимков
            if (photo_words or context == "photos" or r["album"]) and (r["person"] or r["album"] or r["year"] or r["query"]):
                return r
            if photo_words or context == "photos":
                bare_photos = r
        # «Музыка»: слова «песня», «музыка», «трек»…; в самой «Музыке» — любая фраза без другой явной команды
        band = BAND_KINO.search(phrase)
        film = band and FILM_RE.search(BAND_KINO.sub(" ", phrase))      # «фильм про группу кино» — всё-таки фильм
        if band and not film:
            return parse_music(BAND_KINO.sub("кино", phrase), lang)
        if not film and (_has(phrase, MUSIC, lang) or (album_words and not photo_words)):
            return parse_music(phrase, lang)
        if context == "music" and not _has(phrase, CINEMA, lang):
            target, s = find_target(_strip_lead(phrase, OPEN, lang)[0] or phrase, lang, tiles)
            if not (_strip_lead(phrase, OPEN, lang)[1] and s >= GO):
                return parse_music(phrase, lang)
    m = YT_RE.search(phrase)
    if m:
        rest = " ".join((phrase[:m.start()] + " " + phrase[m.end():]).split())
        q, found = _strip_lead(rest, FIND, lang)
        opened = _strip_lead(rest, OPEN, lang)[0] if not found else q
        q = q if found else opened
        # «на ютубе видео про …»: слово «видео» в начале ничего не уточняет
        q = re.sub(r"^(?:видео|ролики|ролик|videos?|clips?)\s+(?:про |о |об |about |über )?(?=\S)", "", q)
        q = re.sub(r"^(?:nach|for|про)\s+(?=\S)", "", q)
        play = {"play": True} if q and _wants_play(rest, lang) else {}
        return {"kind": "youtube", "query": q, **play}
    phrase, in_cinema = _strip_place(phrase, lang)
    if not in_cinema:
        hit = None if _find(MEDIA_WORDS, phrase) else control.search(phrase, lang)
        # Сначала фраза целиком: «выключи сервер» — это не «включи» + «сервер»
        target, s = find_target(phrase, lang, tiles)
        if s < GO_BARE:
            rest, opened = _strip_lead(phrase, OPEN, lang)
            target, s = find_target(rest or phrase, lang, tiles)
            if s < (GO if opened and rest else GO_BARE):
                target = ""
        # Окно и ярлык названы — они и открываются; настройка из каталога важнее, только когда спросили о настройке
        # и названа она точнее («настройки микрофона» — не «настройки системы»)
        if hit and hit["exact"] and (not target or hit["cue"] and hit["score"] > s + 0.02):
            return {"kind": "setting", "id": hit["exact"]}
        if target:
            return {"kind": "go", "target": target}
        if hit:
            return {"kind": "suggest", "query": hit["query"], "ids": hit["ids"]}
        if (m := re.match(rf"(?:{control.CHANGE_LEAD})\s+(.+)", phrase)):      # «смени …», а такой настройки нет — не искать фильм
            return {"kind": "suggest", "query": m.group(1), "ids": control.similar_ids(m.group(1))}
        if cmd := devcmd.ask(phrase, named, commands):      # устройство названо, команда незнакома — не фильм
            return cmd
        if cmd := naming.unknown(phrase):        # «выключи люстру» — это не поиск фильма «люстру»
            return cmd
    if bare_photos:
        return bare_photos
    if not in_cinema and context != "cinema" and (cmd := devcmd.bare(phrase, named, commands)):     # «подсветка»
        return cmd
    if context == "tv" and not in_cinema and (tv := tvintent.anything(phrase)):     # в «ТВ»: это название канала
        return tv
    if not (in_cinema or context == "cinema" or FILM_RE.search(phrase)):
        return {"kind": "none"}
    play = _wants_play(phrase, lang)
    q, found = _strip_lead(phrase, PLAY if play else FIND, lang)
    if not found:
        q, _ = _strip_lead(phrase, OPEN, lang)
    q0 = q
    q = _strip_kind(q, lang)
    had_kind = q != q0
    m = TOPIC_RE.match(q)
    if m and (had_kind or m.group(1) in TOPIC_SURE):
        q = morph.nominative(m.group(2), m.group(1))       # «про трех богатырей» → «три богатыря»: так в названии
    elif had_kind and (m := CAST_LEAD.match(q)):
        q = m.group(1)
    if re.search(r"(?<!\w)0\d+(?!\w)", numbers_to_digits(q)):     # «ноль ноль семь» → «007»: так называется фильм и так его ищет источник
        q = numbers_to_digits(q)
    if q in ("мне", "нам", "пожалуйста", "me", "please", "mir", "bitte"):        # «покажи мне кинотеку»: от запроса остались одни слова-связки
        q = ""
    return {"kind": "cinema", "query": q, **({"play": True} if play else {})} if q else {"kind": "go", "target": "tile:jf"} if in_cinema else {"kind": "none"}


# ---------- «возможно, вы имели в виду» ----------
# Команды, с которыми сравнивается нераспознанная фраза. Каждая должна разбираться (tests/test_voice_control.py)
EXAMPLES = {
    "ru": ["сделай громче", "сделай тише", "выключи звук", "включи звук", "пауза", "продолжи", "следующий трек",
           "включи музыку", "выключи музыку", "включи телевидение", "следующий канал", "выключи телевизор",
           "включи телевизор", "затемни экран", "какая погода сегодня", "переключи vpn", "что ты умеешь"],
    "en": ["volume up", "volume down", "mute", "unmute", "pause", "resume", "next track", "turn on the tv",
           "turn off the tv", "dim the screen", "what can you do"],
    "de": ["lauter", "leiser", "ton aus", "ton an", "pause", "weiter", "nächstes lied", "fernseher ausschalten",
           "fernseher einschalten", "was kannst du"],
}
ALIKE = 0.62        # похожесть фразы на команду
MAYBE = 3


def guess(text: str, lang: str = "ru") -> dict:
    """Что предложить, когда фраза не распознана: {"name": слова без глаголов, "phrases": [похожие команды],
    "ids": [похожие настройки]}. Искать нечего («включи», «ну давай», пустая фраза) — name пустое, а команды предлагаются
    всё равно: начинающиеся так же, иначе самые ходовые."""
    from slimhub.voice import control
    phrase = _imperative(_drop_filler(clean(text, lang), lang)) if clean(text, lang) else ""
    name = phrase
    for table in (PLAY, FIND, OPEN):
        name = _strip_lead(name, table, lang)[0] if name else name
    examples = EXAMPLES.get(lang, EXAMPLES["en"])
    if not name:
        same = [e for e in examples if phrase and e.startswith(phrase + " ")]
        return {"name": "", "phrases": (same or examples)[:MAYBE], "ids": []}
    def likeness(e: str) -> tuple[float, float]:
        # один общий глагол ничего не значит: «включи чайник» — не «включи звук», похожим должно быть и то, что после него
        _, _, rest = phrase.partition(" ")
        _, _, thing = e.partition(" ")
        whole = similar(phrase, e)
        return (min(whole, similar(rest, thing)) if rest and thing else whole), whole

    scored = sorted(((likeness(e), e) for e in examples), key=lambda x: x[0], reverse=True)
    return {"name": name, "phrases": [e for s, e in scored if s[0] >= ALIKE][:MAYBE], "ids": control.similar_ids(name)[:MAYBE]}


# ---------- подсказки модели ----------
def hotwords(lang: str, titles: list[str] | None = None, limit: int = 300, channels: list[str] | None = None,
             devices: list[str] | None = None) -> list[str]:
    """Слова, которые модель слышит охотнее: команды на языке интерфейса и названия из Фильмотеки.
    Сама модель язык определяет по звуку и отдельного параметра «язык» не имеет — подсказки его заменяют."""
    code = lang if lang in LANGS else "en"
    tube = {"ru": ["на ютубе", "Ютуб"], "en": ["on YouTube"], "de": ["auf YouTube"]}[code]
    cmds = FIND[code] + OPEN[code] + CINEMA[code] + tube + MUSIC[code] + PHOTOS[code] + ALBUM[code]
    cmds += VPN_ON[code] + VPN_OFF[code] + VPN_SWITCH[code] + ["VPN", "ВПН"] + [
        {"ru": "страну", "en": "country", "de": "Land"}[code], {"ru": "кинотека", "en": "movie library", "de": "Filmothek"}[code]]
    cmds += [p for t in SETTINGS.values() for p in t[code] if len(p) > 4]
    from slimhub.voice import catalog
    cmds += [p for t in list(catalog.ITEMS.values()) + list(catalog.TOPICS.values()) for p in t["words"][code][:2] if len(p) > 4]
    cmds += {"ru": ["телевизор", "монитор", "ресивер", "усилитель", "громче", "тише", "пауза", "настройки"],
             "en": ["television", "monitor", "receiver", "amplifier", "louder", "quieter", "pause", "settings"],
             "de": ["Fernseher", "Monitor", "Receiver", "Verstärker", "lauter", "leiser", "Pause", "Einstellungen"]}[code]
    cmds += {"ru": ["телевидение", "телеканал", "включи канал", "в избранное", "следующий канал"],
             "en": ["live TV", "TV channel", "favorites", "next channel"],
             "de": ["Fernsehen", "Sender", "Favoriten", "nächster Sender"]}[code]
    out = [w + " :3.0" for w in dict.fromkeys(cmds) if len(w) > 3 or w in ("VPN", "ВПН")]
    for d in devices or []:       # названия своих устройств (Broadlink)
        d = " ".join(re.sub(r"[^\w\s'-]", " ", str(d)).split())
        if d:
            out.append(d + " :3.0")
    for t in (titles or [])[:limit]:
        t = " ".join(re.sub(r"[^\w\s'-]", " ", str(t)).split())
        if 4 <= len(t) <= 60:
            out.append(t + " :2.5")
    for c in (channels or [])[:120]:        # названия каналов «ТВ»
        c = " ".join(re.sub(r"[^\w\s'-]", " ", str(c)).split())
        if 3 <= len(c) <= 40:
            out.append(c + " :2.5")
    return out
