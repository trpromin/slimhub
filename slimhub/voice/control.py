"""Управление голосом и поиск по настройкам. Вызывается из intent.parse, словарь настроек — voice/catalog.py.

command() — точные команды: фраза целиком совпадает с образцом, поэтому названия фильмов сюда не попадают
(«Тихая гавань» — не «тише»):
  {"kind": "power", "devices": ["tv" | "monitor" | "receiver" | "screen" | "all"], "on": b}
  {"kind": "volume", "action": "up" | "down" | "mute" | "unmute" | "set", "value": n, "step": n}
  {"kind": "media", "action": "pause" | "play" | "next" | "prev"}
  {"kind": "media", "action": "stop", "what": "all" | "music" | "video" | "tv"}      «выключи», «выключи тв»
  {"kind": "dim"} · {"kind": "help"}
  {"kind": "set", "id": настройка, "value": …}       переключить или выбрать значение
  {"kind": "setting", "id": настройка}               открыть настройку на этом элементе
search() — вопрос о настройке («настройки электропитания», «где выключить подсказки»): точное совпадение открывается
сразу, иначе экран предлагает похожие ({"kind": "suggest"}).
"""
from __future__ import annotations

import re

from slimhub.voice import catalog, intent

EXACT = 0.86        # настройка названа точно
CLEAR = 0.03        # на столько лучшая должна обгонять следующую
TOPIC = 0.84        # похожесть слова темы
NEAR = 0.66         # «похожее» на экране предложений
NEAR_MORE = 0.78    # когда тема узнана, остальное добавляется только близкое
LIMIT = 6
BARE_LEN = 8        # без слова «настройки» короткая фраза — это поиск фильма, а не настройка


def _full(pattern: str, text: str) -> re.Match | None:
    return re.fullmatch(pattern, text)


def _words(text: str) -> str:
    return " ".join(text.split())


# ---------- включить / выключить ----------
ON_LEAD = r"включи|включить|влючи|влючить|включай|вруби|разбуди|turn on|switch on|power on|wake up|enable|aktiviere"
OFF_LEAD = (r"выключи|выключить|вылючи|вылючить|выключай|отключи|отключить|отключай|погаси|потуши|выруби|усыпи|"
            r"turn off|switch off|power off|shut off|disable|deaktiviere")
SHOW_LEAD = r"покажи|показывай|верни|show"
HIDE_LEAD = r"убери|скрой|спрячь|убрать|скрыть|hide|verstecke"
SPLIT = re.compile(r"(?:schalte|schalt|mach|mache|blende|turn|switch|power)\s+(.+?)\s+(ein|an|on|aus|off)")
TAIL = re.compile(r"(.+?)\s+(включи|включить|влючи|влючить|выключи|выключить|вылючи|вылючить|отключи|on|off|an|aus|ein|einschalten|anschalten|anmachen|"
                  r"ausschalten|ausmachen|abschalten|ausblenden|einblenden)")
TAIL_ON = {"включи", "включить", "влючи", "влючить", "on", "an", "ein", "einschalten", "anschalten", "anmachen", "einblenden"}


def onoff(phrase: str, shows: bool = False) -> tuple[bool | None, str]:
    """«выключи X», «schalte X ein», «X off» → (включить?, X). shows — понимать и «покажи / убери X»."""
    on = ON_LEAD + ("|" + SHOW_LEAD if shows else "")
    off = OFF_LEAD + ("|" + HIDE_LEAD if shows else "")
    if m := _full(rf"(?:{off})\s+(.+)", phrase):
        return False, m.group(1)
    if m := _full(rf"(?:{on})\s+(.+)", phrase):
        return True, m.group(1)
    if m := SPLIT.fullmatch(phrase):
        return m.group(2) in TAIL_ON, m.group(1)
    if m := TAIL.fullmatch(phrase):
        return m.group(2) in TAIL_ON, m.group(1)
    return None, phrase


# ---------- питание телевизора, монитора, ресивера ----------
DEVICES = [     # порядок важен: «домашний кинотеатр» и «всю технику» — раньше отдельных слов
    ("all", r"всю технику|всю аппаратуру|все устройства|домашний кинотеатр|все|"
            r"all (?:the |my )?devices|alle (?:meine )?geräte|sämtliche geräte|home theat(?:er|re)|everything|heimkino|alles"),
    ("tv", r"телевизор\w{0,2}|тел[еи]к(?:а|у|е|ом)?|тв|проектор\w{0,2}|tv|television|telly|projector|fernseher|beamer"),
    ("monitor", r"монитор\w{0,2}|monitor"),
    ("receiver", r"(?:av\s+|а\s?в\s+)?(?:рес{1,2}ивер\w{0,2}|receiver)|усилител\w{1,2}|саундбар\w{0,2}|amplifier|amp|avr|soundbar|verstärker"),
    ("screen", r"экран\w?|дисплей|screen|display|bildschirm"),
]
DEVICE_FILL = {"мне", "мой", "мою", "наш", "нашу", "и", "the", "my", "our", "and", "den", "die", "das", "der", "meinen",
               "meine", "und", "пожалуйста", "please", "bitte", "тоже", "сейчас"}


def _devices(text: str) -> list[str]:
    """Слова устройств без остатка: «телевизор и ресивер» → ["tv", "receiver"]; есть другие слова — []."""
    found, rest = [], text
    for name, pattern in DEVICES:
        rest, n = re.subn(rf"(?<!\w)(?:{pattern})(?!\w)", " ", rest)
        if n:
            found.append(name)
    if any(w not in DEVICE_FILL for w in rest.split()):
        return []
    return ["all"] if "all" in found else found


def _same_word(said: str, name: str) -> bool:
    """«лампу» — это «Лампа»: падеж и одна ослышанная буква не мешают; цифры должны совпасть («свет 1» и «свет 2»)."""
    if said == name:
        return True
    if said.isdigit() or name.isdigit() or min(len(said), len(name)) < 4:
        return False
    return _same(said, name) or (abs(len(said) - len(name)) <= 1 and said[:-1] == name[:len(said) - 1])


def _own(text: str, devices: list[dict]) -> tuple[list[str], str]:
    """Свои устройства, названные во фразе, и слова, которые остались."""
    words, found = intent.numbers_to_digits(text).split(), []
    named = [(intent.numbers_to_digits(intent.clean(d.get("name") or "")).split(), d["id"]) for d in devices]
    for name, id_ in sorted(named, key=lambda x: -len(x[0])):      # «свет на кухне» раньше, чем «свет»
        n = len(name)
        for i in range(len(words) - n + 1) if n else ():
            if all(_same_word(words[i + k], name[k]) for k in range(n)):
                if id_ not in found:        # «выключи лампу торшер»: два имени одного устройства
                    found.append(id_)
                del words[i:i + n]
                break
    return found, " ".join(words)


def reserved_name(words: str) -> bool:
    """Название, которое уже что-то значит в голосовых командах: своему устройству такое не дать."""
    # «усилитель», «проектор» свободны: имя, данное пользователем, разбирается раньше общих слов
    return _devices(words) in (["all"], ["screen"]) or words in ("сервер", "звук", "vpn", "впн", "server", "sound", "ton")


def own_power(phrase: str, devices: list[dict] | None) -> dict | None:
    """«включи вентилятор», «выключи телевизор и вентилятор» — названо хотя бы одно своё устройство."""
    if not devices:
        return None
    on, rest = onoff(phrase)
    if on is None:
        return None
    found, rest = _own(rest, devices)
    if not found:
        return None
    others = [d for d in _devices(rest) if d not in found]
    if not others and any(w not in DEVICE_FILL for w in rest.split()):
        return None
    names = {}
    for d in devices:                       # на экране — главное (первое) имя
        if d["id"] in found:
            names.setdefault(d["id"], d["name"])
    return {"kind": "power", "devices": others + found, "names": names, "on": on}


def power(phrase: str) -> dict | None:
    on, rest = onoff(phrase)
    if on is None:
        return None
    devices = _devices(rest)
    return {"kind": "power", "devices": devices, "on": on} if devices else None


# ---------- громкость ----------
SMALL = r"чуть чуть|чуть|немного|немножко|слегка|a bit|a little|slightly|etwas|ein bisschen|ein wenig"
BIG = r"намного|сильно|гораздо|значительно|much|a lot|viel|deutlich"
VOL_NOUN = r"(?:звук|звука|громкость|громкости)"
VOL_UP = (rf"(?:сделай\s+)?(?:{VOL_NOUN}\s+)?(?:по)?громче(?:\s+звук)?|(?:прибавь|прибавить|увеличь|увеличить)(?:\s+{VOL_NOUN})?|"
          rf"(?:добавь|подними)\s+{VOL_NOUN}|(?:make it\s+)?louder|volume up|turn (?:it|the volume|the sound) up|turn up the (?:volume|sound)|"
          r"(?:increase|raise) (?:the )?volume|(?:mach\s+(?:es\s+)?)?lauter|(?:die\s+)?lautstärke (?:erhöhen|hoch|rauf)")
VOL_DOWN = (rf"(?:сделай\s+)?(?:{VOL_NOUN}\s+)?(?:по)?тише(?:\s+звук)?|(?:убавь|убавить|уменьши|уменьшить)(?:\s+{VOL_NOUN})?|"
            rf"приглуши\s+{VOL_NOUN}|(?:make it\s+)?quieter|volume down|turn (?:it|the volume|the sound) down|turn down the (?:volume|sound)|"
            r"(?:decrease|lower) (?:the )?volume|(?:mach\s+(?:es\s+)?)?leiser|(?:die\s+)?lautstärke (?:verringern|runter)")
MUTE = (r"(?:выключи|отключи|убери|выруби)\s+звук|без звука|замолчи|mute(?:\s+(?:the\s+)?(?:sound|tv))?|sound off|"
        r"(?:turn|switch) (?:the\s+)?(?:sound|volume) off|(?:turn|switch) off the (?:sound|volume)|"
        r"ton aus|stumm(?:schalten)?|(?:schalte|schalt|mach) (?:den\s+)?ton aus")
UNMUTE = (r"(?:включи|верни)\s+звук|unmute|sound on|(?:turn|switch) (?:the\s+)?(?:sound|volume) on|"
          r"(?:turn|switch) on the sound|ton (?:an|ein)|(?:schalte|schalt|mach) (?:den\s+)?ton (?:an|ein)")
VOL_SET = (r"(?:(?:сделай|поставь|установи|set|stelle|setze)\s+)?(?:the\s+|die\s+)?(?:громкость|звук|volume|lautstärke)"
           r"(?:\s+(?:на|to|at|auf))?\s+(\d{1,3})(?:\s+(?:процент\w*|percent|prozent))?")


def volume(phrase: str) -> dict | None:
    if m := _full(VOL_SET, intent.numbers_to_digits(phrase)):
        return {"kind": "volume", "action": "set", "value": min(100, int(m.group(1))), "step": 0}
    step, text = 10, phrase
    for value, pattern in ((5, SMALL), (20, BIG)):
        text, n = re.subn(rf"(?<!\w)(?:{pattern})(?!\w)", " ", text)
        if n:
            step = value
    text = _words(re.sub(r"(?<!\w)(?:еще|noch)(?!\w)", " ", text))
    for action, pattern in (("mute", MUTE), ("unmute", UNMUTE), ("up", VOL_UP), ("down", VOL_DOWN)):
        if _full(pattern, text):
            return {"kind": "volume", "action": action, "value": None, "step": step}
    return None


# ---------- воспроизведение ----------
MEDIA = {
    "pause": (r"пауза|(?:поставь\s+)?на паузу|стоп|(?:останови|остановить)(?:\s+(?:видео|фильм|музыку|песню|воспроизведение))?|"
              r"pause(?:\s+(?:the\s+)?(?:video|movie|music|song))?|"
              r"stop(?:\s+(?:the\s+)?(?:video|movie|music|playback|song))?|"
              r"(?:pausiere|stopp|anhalten)(?:\s+(?:das\s+|die\s+|den\s+)?(?:video|musik|lied|film))?"),
    "play": (r"(?:продолжи|продолжай|продолжить)(?:\s+(?:видео|фильм|музыку|песню|воспроизведение))?|играй дальше|сними с паузы|"
             r"resume(?:\s+(?:playing|the movie|the video|the music))?|continue(?: playing)?|unpause|weiter(?:spielen)?|fortsetzen"),
    "next": (r"следующ\w+\s+(?:трек|песн\w+|композиц\w+)|переключи (?:трек|песню)|next (?:track|song)|"
             r"nächste[rns]?\s+(?:lied|titel|song|stück)"),
    "prev": (r"предыдущ\w+\s+(?:трек|песн\w+|композиц\w+)|previous (?:track|song)|vorherige[rns]?\s+(?:lied|titel|song|stück)"),
}
# ---------- выключить то, что играет ----------
# «Выключи», «выключи это / музыку / фильм / тв» — воспроизведение или трансляция заканчиваются (не пауза).
# Сам телевизор гасят «выключи телевизор» и «выключи телек», сервер — окно «Питание».
STOP_WHAT = {
    "music": r"музыку|песню|трек|радио|(?:the )?(?:music|song)|(?:die )?musik|(?:das )?lied",
    "video": (r"фильм|кино|видео|сериал|серию|мультик|мультфильм|ролик|ютуб|youtube|(?:the )?(?:video|movie|film)|"
              r"(?:den )?film|(?:das )?video|(?:die )?serie"),
    "tv": r"телевидение|телеканалы?|канал|трансляцию|(?:прямой )?эфир|(?:теле)?передачу|(?:the )?(?:channel|broadcast)",
    "all": (r"это|эту|этот|его|ее|её|воспроизведение|плеер|it|this|that|(?:the )?(?:playback|player|stream)|"
            r"das|es|(?:die )?wiedergabe"),
}
_WHAT = "|".join(STOP_WHAT.values())
STOP_FORMS = (
    rf"(?:выключи|выключить|выключай|отключи|отключить|выруби)(?:\s+(?:{_WHAT}|тв|tv))?",     # «tv» — только по-русски:
    rf"(?:turn|switch|shut) off(?:\s+({_WHAT}))?",                                          # «turn off the TV» — прибор
    rf"(?:turn|switch|shut)\s+({_WHAT})\s+off",
    rf"(?:schalte?|mach)(?:\s+({_WHAT}))?\s+aus",
    rf"(?:({_WHAT})\s+)?(?:ausmachen|abschalten)",     # одно «ausschalten» — окно «Питание»
    rf"({_WHAT})\s+(?:aus|ausschalten)",
)


def stop(phrase: str) -> dict | None:
    for pattern in STOP_FORMS:
        if not (m := _full(pattern, phrase)):
            continue
        noun = m.group(1) if m.re.groups else phrase.partition(" ")[2]
        what = next((k for k, p in STOP_WHAT.items() if _full(p, noun or "")), "tv" if noun in ("тв", "tv") else "all")
        return {"kind": "media", "action": "stop", "what": what}
    return None


DIM = r"(?:затемни|приглуши)\s+экран|dim (?:the\s+)?screen|bildschirm abdunkeln|(?:verdunkle|dimme) den bildschirm"
HELP = (r"что (?:ты )?(?:умеешь|можешь|знаешь)(?: делать)?|что (?:мне )?можно (?:сказать|говорить|спросить)|список команд|голосовые команды|"
        r"какие есть команды|какие (?:у тебя )?(?:команды|возможности)|чем (?:ты )?(?:можешь|умеешь) (?:мне )?помочь|с чем (?:ты )?(?:можешь )?помо\w+|"
        r"(?:мне )?нужна помощь|(?:мне )?нужна (?:твоя )?подсказка|помоги(?: мне)?|помощь|помогите|справка|подскажи(?: мне)?|"
        r"что (?:ты )?(?:ещё|еще) (?:умеешь|можешь)|как (?:тобой|с тобой) (?:пользоваться|работать)|как (?:тебя|ты) (?:использовать|работаешь)|"
        r"расскажи (?:мне )?(?:что|чем) (?:ты )?(?:умеешь|можешь|полезен)|покажи (?:что ты умеешь|команды|возможности)|"
        r"what can (?:you do|i say|i ask)|what do you know|how can you help(?: me)?|(?:i )?need help|help(?: me)?|voice commands|show (?:me )?(?:the )?commands|"
        r"was kannst du(?: alles)?|was kann ich sagen|wie kannst du (?:mir )?helfen|(?:ich )?brauche hilfe|hilf(?:e)?(?: mir)?|hilfe|sprachbefehle")


# ---------- переключатели и значения ----------
def _same(a: str, b: str) -> bool:
    return a == b or intent._stem_like(a, b) or intent._stem_like(b, a) or intent.ratio(intent.key(a), intent.key(b)) >= 0.85


def _score(subject: str, word: str) -> float:
    """Похожесть фразы на название настройки: целиком или по словам в любых падежах и порядке."""
    s = intent.similar(subject, word)
    a = [w for w in intent.clean(subject).split() if len(w) >= 2 or w.isdigit()]
    b = [w for w in intent.clean(word).split() if len(w) >= 2 or w.isdigit()]
    if not a or not b:
        return s
    hit = sum(1 for w in a if any(_same(w, x) for x in b))
    if hit == len(a) == len(b):
        return max(s, 0.92)
    if hit == len(a):
        return max(s, 0.62 + 0.2 * hit / len(b))        # названа часть настройки: «выключение» — это и экран, и сервер
    return max(s, 0.45 + 0.3 * hit / max(len(a), len(b))) if hit else s


def _best(subject: str, entry: dict, title: str = "") -> float:
    words = [w for ws in entry["words"].values() for w in ws] + ([title] if title else [])
    return max(_score(subject, _words(CUE.sub(" ", intent.clean(w))) or w) for w in words)


def _rank(subject: str, kinds: tuple = ()) -> list[tuple[float, str]]:
    out = [(_best(subject, it, it["title"]), id_) for id_, it in catalog.ITEMS.items() if not kinds or it["kind"] in kinds]
    return sorted(out, key=lambda x: -x[0])


def _named(subject: str, kinds: tuple) -> str | None:
    """Настройка, названная точно и однозначно."""
    ranked = _rank(subject, kinds)
    if ranked and ranked[0][0] >= EXACT and (len(ranked) < 2 or ranked[0][0] - ranked[1][0] >= CLEAR):
        return ranked[0][1]
    return None


COLORS = {"red": r"красн\w+|red|rot\w{0,2}", "teal": r"бирюзов\w+|teal|turquoise|türkis\w*", "blue": r"син\w{1,3}|blue|blau\w{0,2}"}
LAYOUTS = {"list": r"списком|список|list|liste", "grid": r"сеткой|сетка|сетку|grid|raster|gitter",
           "carousel": r"каруселью|карусель|carousel|karussell"}
LANGUAGES = {"en": r"английск\w+|english|englisch", "ru": r"русск\w+|russian|russisch", "de": r"немецк\w+|german|deutsch"}
UNIT_WORDS = {"F": r"фаренгейт\w*|fahrenheit", "C": r"цельси\w*|celsius"}


def _which(table: dict, text: str):
    hits = [k for k, p in table.items() if intent._find(p, text)]
    return hits[0] if len(hits) == 1 else None


def _seconds(text: str) -> int | None:
    """«через 15 минут», «после получаса», «in 2 hours» → секунды."""
    text = intent.numbers_to_digits(text)
    if intent._find(r"полчаса|получаса|half an hour|halben? stunde", text):
        return 1800
    if m := re.search(r"(?<!\w)(?:через|после|after|in|nach)\s+(?:(\d+|a|an|one|einer?|одну?)\s+)?"
                      r"(минут\w*|мин|час\w{0,2}|minutes?|minuten?|hours?|stunden?)(?!\w)", text):
        n = int(m.group(1)) if m.group(1) and m.group(1).isdigit() else 1
        return n * (3600 if m.group(2).startswith(("час", "hour", "stunde")) else 60)
    return None


def _value(id_: str, value):
    """Значение из списка настройки — переключить; другого в списке нет — открыть настройку, выберет человек."""
    values = [v for v, _ in catalog.ITEMS[id_].get("values") or []]
    return {"kind": "set", "id": id_, "value": value} if value in values else {"kind": "setting", "id": id_}


def choice(phrase: str) -> dict | None:
    """«гаси экран через 30 минут», «тема синяя», «меню списком», «язык английский»."""
    if len(phrase.split()) > 8 or intent._find(intent.MEDIA_WORDS, phrase):
        return None
    screen = intent._find(r"экран\w?|screen|bildschirm|display", phrase)
    never = intent._find(r"не|никогда|never|don t|do not|nie|nicht", phrase)
    if intent._find(r"затемняй|затемнять|затемни|затемнение|dim|abdunkeln|verdunkeln", phrase):
        sec = _seconds(phrase)
        if sec is not None:
            return _value("av.dim", sec)
        return _value("av.dim", 0) if never else None
    if screen and intent._find(r"гаси|гасить|погаси|выключай|выключать|выключи|отключай|отключи|turn off|switch off|ausschalten|schalte", phrase):
        sec = _seconds(phrase)
        if sec is not None:
            return _value("av.screenOff", sec)
        if never and intent._find(r"гаси|гасить|выключай|выключать|отключай|turn off|switch off|ausschalten", phrase):
            return _value("av.screenOff", 0)
        return None
    if intent._find(r"тем[ауые]|theme|thema|farbschema", phrase) and (color := _which(COLORS, phrase)):
        return _value("home.theme", color)
    if intent._find(r"меню|menu|menü", phrase) and (layout := _which(LAYOUTS, phrase)):
        return _value("home.layout", layout)
    if intent._find(r"язык\w?|language|sprache", phrase) and (lang := _which(LANGUAGES, phrase)):
        return {"kind": "set", "id": "system.lang", "value": lang}
    if intent._find(r"градус\w*|единиц\w* температуры|temperature units|temperatureinheit|degrees|grad", phrase) \
            and (unit := _which(UNIT_WORDS, phrase)):
        return _value("system.units", unit)
    if m := re.search(r"(?<!\w)(12|24)\s*(?:х\s+)?(?:час\w*\s+формат|hour (?:clock|format)|stunden\s?format)", intent.numbers_to_digits(phrase)):
        return {"kind": "set", "id": "system.h24", "value": m.group(1) == "24"}
    return None


ARTICLES = re.compile(r"^(?:the|den|die|das)\s+")


def toggle(phrase: str) -> dict | None:
    """«включи подсказки», «убери строку состояния», «секунды на часах off»."""
    on, rest = onoff(phrase, shows=True)
    if on is None:
        return None
    id_ = _named(ARTICLES.sub("", rest), ("toggle",))
    return {"kind": "set", "id": id_, "value": on} if id_ else None


CHANGE_LEAD = r"смени|сменить|поменяй|поменять|измени|изменить|change|ändere|wechsle"


def change(phrase: str) -> dict | None:
    """«смени тему», «измени город» — без значения: открыть настройку на этом элементе."""
    if not (m := _full(rf"(?:{CHANGE_LEAD})\s+(.+)", phrase)):
        return None
    id_ = _named(m.group(1), ())
    return {"kind": "setting", "id": id_} if id_ else None


def command(phrase: str) -> dict | None:
    """Точная команда управления или None. phrase — уже очищенная фраза (intent.clean)."""
    if found := stop(phrase):       # раньше YouTube и устройств: «выключи ютуб», «выключи тв»
        return found
    if intent.YT_RE.search(phrase):
        return None
    if _full(HELP, phrase):
        return {"kind": "help"}
    if _full(DIM, phrase):
        return {"kind": "dim"}
    if _full(rf"(?:{CHANGE_LEAD})(?:\s+(?:настройк\w*|параметр\w*|setting\w*|einstellung\w*))?", phrase):
        return {"kind": "suggest", "query": "", "ids": []}      # «смени», «смени настройку» без чего — спросить, что именно
    for action, pattern in MEDIA.items():
        if _full(pattern, phrase):
            return {"kind": "media", "action": action}
    return volume(phrase) or power(phrase) or choice(phrase) or toggle(phrase) or change(phrase)


# ---------- поиск по настройкам ----------
CUE = re.compile(
    r"(?<!\w)(?:настройк\w*|настройки|настроить|настрой|настраива\w*|параметр\w*|опции|"
    r"(?:где|как)(?: мне)?(?: можно)? (?:найти|изменить|поменять|включить|выключить|отключить|сменить|задать|убрать|увеличить|уменьшить)|"
    r"settings?|options|preferences|configure|set up|setup|(?:where|how)(?: do| can| to)?(?: i| you)? (?:change|set|find|turn|disable|enable|adjust)|"
    r"einstellung\w*|einstellen|konfigurieren|(?:wo|wie) (?:kann|finde|ändere|stelle) ich)(?!\w)")
COMPOUND = re.compile(r"(\w{4,}?)s?(einstellung\w*)")       # «energieeinstellungen» → «energie einstellungen»
STOP = {"смени", "сменить", "поменяй", "поменять", "измени", "изменить", "change", "wechsle", "ändern", "ändere", "для", "по", "в", "во", "на", "про", "мне", "а", "ли", "где", "как", "можно", "тут", "здесь", "у", "меня", "к",
        "the", "for", "of", "to", "my", "a", "an", "is", "are", "on", "off",
        "die", "der", "den", "das", "für", "zum", "zur", "ich", "von", "man"}


def subject(phrase: str, lang: str) -> tuple[str, bool]:
    """О чём спрашивают и было ли слово «настройки» (или «где включить», «как настроить»)."""
    text = COMPOUND.sub(r"\1 \2", phrase)
    text, n = CUE.subn(" ", text)
    text = _words(text)
    text, _ = intent._strip_lead(text, intent.FIND, lang, fuzzy=False)
    text, opened = intent._strip_lead(text, intent.OPEN, lang, fuzzy=False)
    return " ".join(w for w in text.split() if w not in STOP), bool(n)


def search(phrase: str, lang: str) -> dict | None:
    """{"exact": id | None, "score": …, "ids": [похожие], "query": о чём спросили, "cue": …} или None — фраза не
    про настройки. Без слова «настройки» фраза должна почти совпасть и быть не короткой."""
    text, cue = subject(phrase, lang)
    if not text:
        return None
    ranked = _rank(text)
    top, best = ranked[0]
    exact = best if top >= EXACT and top - ranked[1][0] >= CLEAR else None
    topics = sorted(((_best(text, t), tid) for tid, t in catalog.TOPICS.items()), reverse=True)
    topic, tscore = (topics[0][1], topics[0][0]) if topics and topics[0][0] >= TOPIC else (None, 0.0)
    if not cue:
        if len(text) < BARE_LEN or max(top if exact else 0.0, tscore if tscore >= 0.9 else 0.0) < EXACT:
            return None
    ids = [exact] if exact else []
    if topic:
        ids += catalog.TOPICS[topic]["items"]
    ids += [id_ for s, id_ in ranked if s >= (NEAR_MORE if topic else NEAR)]
    return {"exact": exact, "score": top if exact else 0.0, "ids": list(dict.fromkeys(ids))[:LIMIT + 2 if topic else LIMIT],
            "query": text, "cue": cue}


def similar_ids(text: str) -> list[str]:
    """Настройки, чьи названия похожи на слова (для «смени …», когда точной нет)."""
    return [id_ for sc, id_ in _rank(text) if sc >= NEAR][:LIMIT]
