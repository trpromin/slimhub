"""Что сказали про «ТВ»: включить телевидение или канал, переключить, выключить, показать список, избранное.
«Выключить» — то же действие «стоп», что у фильма и музыки: {"kind": "media", "action": "stop", "what": "tv"}.

command() разбирает фразы, где телевидение названо («включи телевидение», «канал Россия один», «live TV»,
«schalte den Sender um»), — до команд устройствам: «включи телевизор» остаётся питанием телевизора по HDMI-CEC.
by_name() — фраза без слова о телевидении, но с названием канала («включи НТВ»): после окон и ярлыков,
перед поиском фильма. Обе возвращают {"kind": "tv", "action": …} для slimhub-tv --voice или None.
"""
from __future__ import annotations

import re

from slimhub.voice import intent

CHANNEL = (r"теле ?канал\w*|тв[ -]?канал\w*|канал(?:а|у|ы|ов|ом|е|ам|ами|ах)?|channels?|"
           r"(?:fernseh|tv[ -]?)?(?:sender[ns]?|kanal(?:s)?|kanäle)|fernseh(?:sender|kanal)\w*")
MARK = (r"(?:tv|television) (?:channels?|programm?es?|broadcasts?)|live[ -]?(?:tv|television|fernsehen)|live broadcasts?|"
        r"теле ?(?:видени|вещани|передач|трансляц|программ)\w*|тв[ -]?(?:передач|программ|трансляц|шоу)\w*|"
        r"прям(?:ой|ого|ому|ым|ом) эфир\w*|по (?:телевизору|телеку|телику|тв|ящику)|"
        r"(?:(?:по)?смотр\w*|гля(?:нуть|нем|ну)) (?:телевизор|телек|телик|тв)|"
        r"on (?:the )?(?:tv|television)|watch(?:ing)? (?:the )?(?:tv|television)|"
        r"(?:im )?fernsehen|fernsehprogramm\w*|im fernseher|"
        + CHANNEL)
# Это не про телеканалы, даже если рядом «канал»
NOT_TV = r"hdmi|vpn|впн|аудио\w*|звук\w*|громкост\w*|audio|sound|volume|lautstärke|связи|wi ?fi|wlan"
FILMS = r"фильм\w*|сериал\w*|мультфильм\w*|песн\w*|трек\w*|альбом\w*|movies?|films?|songs?|series"
ABOUT = r"про|об|about|über"

FAV = r"избранн\w*|favou?rites?|favoriten|lieblings\w*"
ADD = r"добав\w*|сохран\w*|запомн\w*|занеси|запиши|закрепи\w*|назначь|повесь|add|save|assign|speicher\w*|füge|hinzu\w*|merke?"
REMOVE = r"убер\w*|убра\w*|удали\w*|выкинь|исключи\w*|сними|remove|delete|unassign|entferne?n?|lösche?n?"
NEXT = r"следующ\w*|дальше|вперед|next|nächste\w*|weiter"
PREV = r"предыдущ\w*|прошл\w*|назад|previous|vorherige\w*|zurück"
SWITCH = r"переключ\w*|смени\w*|поменяй|листай|switch|change|wechs[el]+l?n?|umschalten|zappen?"
OFF = (r"выключ\w*|выруб\w*|отключ\w*|останов\w*|закрой|закрыть|стоп|хватит|убери|turn off|switch off|shut off|stop|close|"
       r"ausschalten|ausmachen|stoppe?n?|schlie(?:ß|ss)en?|beende\w*")
ON = (r"включ\w*|запуст\w*|запусти|поставь|переключ\w*|turn on|switch on|switch to|put on|play|watch|start|"
      r"schalt\w*|mach|starte|einschalten|anschalten|anmachen|(?:по)?смотр\w*|хочу|хотим|гля(?:нуть|нем|ну)")
SHOW = r"открой|открыть|покажи|показать|найди|найти|выведи|перейди|зайди|open|show|go to|find|öffne\w*|zeig\w*|geh\w*|suche?"
NAME_ON = r"включи|включить|переключи|переключить|поставь|turn on|switch to|put on|play|watch|schalte?|mach"   # перед названием
COMPOUND = re.compile(r"\b(sport|nachrichten|kinder|musik|doku)(sender[ns]?|kanal\w*|kanäle)\b")

FILL = set("""мне нам по на в во из для пожалуйста какой какую какое какие нибудь то что чтонибудь любой любую любое этот эту это
тот мой мои список все всё просто там давай давайте есть идет идёт сейчас номер
the a an some any on to of in my this that all please list now is what
mir uns den das die der dem ein eine einen diesen dieser dieses im auf zu an um aus mal mein meine meinen bitte jetzt läuft was""".split())
CATEGORIES = (
    ("news", r"новост\w*|news|nachrichten\w*"),
    ("kids", r"детск\w*|детей|мульт\w*|kids?|children|cartoons?|kinder\w*"),
    ("sport", r"спорт\w*|sports?\w*"),
    ("music", r"музык\w*|music|musik\w*"),
    ("edu", r"познавательн\w*|документальн\w*|documentar\w*|doku\w*|wissen\w*"),
    ("general", r"общи[ей]|general|allgemein\w*"),
)
_NUM = r"(?P<%s>\w+)"
BUTTON = (rf"(?:на|под) (?:кнопк[уе]|цифр[уе]|клавиш[уе]|номер\w*) {_NUM % 'a'}|на {_NUM % 'b'} (?:кнопку|цифру|клавишу)|"
          rf"под {_NUM % 'c'} номером|(?:on |to )?(?:button|key|number) {_NUM % 'd'}|"
          rf"(?:auf )?(?:die )?(?:taste|knopf|nummer) {_NUM % 'e'}")


STOP = {"kind": "media", "action": "stop", "what": "tv"}


def _has(pattern: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text))


def _drop(pattern: str, text: str) -> str:
    return " ".join(re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", " ", text).split())


def _digit(word: str) -> str:
    d = intent.numbers_to_digits(word or "")
    return d if re.fullmatch(r"[1-9]", d) else ""


def _button(text: str) -> tuple[str, str]:
    """(цифра, фраза без «на кнопку три»)."""
    for m in re.finditer(rf"(?<!\w)(?:{BUTTON})(?!\w)", text):
        d = _digit(next((v for v in m.groupdict().values() if v), ""))
        if d:
            return d, " ".join((text[:m.start()] + " " + text[m.end():]).split())
    return "", text


def _rest(text: str, *patterns: str) -> str:
    """Что осталось от фразы после слов команды: название канала (или пусто)."""
    for p in (MARK, FAV, *patterns, ON, SHOW):
        text = _drop(p, text)
    return " ".join(w for w in text.replace("-нибудь", "").split() if w not in FILL)


def _tv(action: str, **kw) -> dict:
    return {"kind": "tv", "action": action, **{k: v for k, v in kw.items() if v not in ("", None)}}


def command(phrase: str, lang: str = "ru", context: str | None = None, channels: list[str] | None = None) -> dict | None:
    """Команда «ТВ» из фразы, где названо телевидение, канал или избранное каналы; в самом «ТВ» (context "tv") —
    ещё «следующий», «добавь в избранное» и тому подобное без этих слов."""
    from slimhub.voice import control      # control сам пользуется сравнением слов из intent
    phrase = COMPOUND.sub(r"\1 \2", phrase)        # «Sportsender» → «sport sender»
    if intent.YT_RE.search(phrase) or _has(NOT_TV, phrase) or intent.WIFI_RE.search(phrase) or intent.BT_RE.search(phrase):
        return None
    # «включи тв» — это телеканалы, «выключи тв» заканчивает трансляцию (control.stop);
    # «включи телевизор», «выключи телевизор», «turn on the TV» — питание телевизора
    power = control.power(phrase)
    if power:
        if power["devices"] == ["tv"] and power["on"] and _has(r"тв|tv", phrase) and _has(r"включи\w*|запусти\w*", phrase):
            return _tv("open", play=True)
        return None
    if re.fullmatch(r"(?:(?:открой|открыть|покажи|запусти|перейди в|зайди в) )?(?:тв|tv)|(?:открой|открыть) (?:телевизор|телек|телик)", phrase):
        return _tv("open", play=_has(r"запусти", phrase))
    marked, channel = _has(MARK, phrase), _has(CHANNEL, phrase)
    # «фильм про телевидение», «включи фильм „Прямой эфир“» — речь о фильме: его слово стоит раньше телевидения
    first = re.search(rf"(?<!\w)(?:{MARK})(?!\w)", phrase)
    film = re.search(rf"(?<!\w)(?:{FILMS}|{ABOUT})(?!\w)", phrase)
    if film and (not first or film.start() < first.start()):
        return None
    if not channel and intent.WEATHER_RE.search(phrase):
        return None
    if control.CUE.search(phrase):          # «настройки каналов», «где включить …»
        return None
    inside = context == "tv"

    digit, text = _button(phrase)
    fav, add, remove = _has(FAV, text), _has(ADD, text), _has(REMOVE, text)
    if (fav and (add or remove)) or (digit and (add or remove or _has(r"поставь", text))):
        name = _rest(text, ADD, REMOVE, FAV)
        if marked or inside or (name and _exact(name, channels)):
            return _tv("unfav" if remove else "fav", channel=name, digit=digit)
        return None

    if not (marked or inside or fav):
        return None
    name = _rest(text, NEXT, PREV, SWITCH, OFF, ADD, REMOVE)
    if not name and (marked or inside):
        if _has(NEXT, text):
            return _tv("next")
        if _has(PREV, text):
            return _tv("prev")
        if marked and _has(SWITCH, text):
            return _tv("next")
    if (marked and (_has(OFF, text) or re.search(r"(?:schalt|mach)\w* .*\baus$", text))) or (inside and not name and _has(OFF, text)
                                                                                            and not _has(r"стоп|stop", text)):
        return dict(STOP)
    if fav and not name:
        return _tv("show", tab="fav") if marked or inside else None
    if not marked:
        return None         # в самом «ТВ» одно название — позже, после окон и ярлыков (by_name)

    if (m := re.search(rf"(?<!\w)(?:{CHANNEL}|программ\w*) (?:номер|number|nummer) (\w+)", text)) and _digit(m.group(1)):
        return _tv("open", digit=_digit(m.group(1)), play=True)
    words = name.split()
    cats = [next((c for c, p in CATEGORIES if re.fullmatch(p, w)), None) for w in words]
    if words and all(cats):
        return _tv("show", tab="all", category=cats[0])
    if digit and not name:
        return _tv("open", digit=digit, play=True)
    return _tv("open", channel=name, play=bool(name) or _has(ON, phrase))


def _exact(name: str, channels: list[str] | None) -> bool:
    """Названо ли точно одно из известных названий («россию один» — «Россия 1»)."""
    if not channels:
        return False
    from slimhub.tv import match
    q = {v for v in match.variants(name) if len(v) > 2 and not v.isdigit()}
    return any(q & match.variants(c) for c in channels)


def by_name(phrase: str, lang: str = "ru", channels: list[str] | None = None) -> dict | None:
    """«включи НТВ», «switch to ZDF», «mach ZDF an» — без слова о телевидении: только точное название из
    скачанного списка каналов. Устройства, погода, фильмы и одноимённые окна и ярлыки важнее."""
    from slimhub.voice import control
    m = re.match(rf"(?:{NAME_ON})\s+(.+?)(?:\s+(?:ein|an|on|um))?$", phrase)
    if not m or intent.YT_RE.search(phrase) or intent.WEATHER_RE.search(phrase) or _has(FILMS, phrase) or control.power(phrase):
        return None
    name = m.group(1)
    return _tv("open", channel=name, play=True) if _exact(name, channels) else None


def off_by_name(phrase: str, channels: list[str] | None = None) -> dict | None:
    """«выключи Россию один», «schalte ZDF aus» — канал назван без слова о телевидении: трансляция заканчивается."""
    m = (re.match(r"(?:выключи|выключить|отключи|выруби|turn off|switch off)\s+(.+)$", phrase)
         or re.match(r"(?:schalte?|mach)\s+(.+?)\s+aus$", phrase))
    return dict(STOP) if m and _exact(m.group(1), channels) else None


def anything(phrase: str) -> dict | None:
    """В самом «ТВ» фраза без других команд — это название канала."""
    if _has(FILMS, phrase) or _has(OFF, phrase):
        return None
    name = _rest(phrase)
    return _tv("open", channel=name, play=True) if name else None
