"""Свои команды устройств свободной фразой: «включи подсветку телевизора», «телевизор, подсветка».

  {"kind": "ircmd", "device": id, "cmd": id, "on": bool | None, "name": устройство, "title": команда}
  {"kind": "ircmd_ask", "device": id, "said": незнакомые слова, "on": …, "name": …, "items": [{id, name}]}

Важны только ключевые слова: устройство и название команды — в любом порядке, в любых падежах; глагол и служебные слова
не обязательны. Команду пользователь называет как хочет, поэтому из её названия тоже убираются устройство и глагол:
«Подсветка телевизора», «Включить подсветку», «Подсветка вкл/выкл» — всё это «подсветка».
"""
from __future__ import annotations

import re

from slimhub import devnames
from slimhub.voice import control, intent

ON = {"включи", "включить", "включай", "включите", "влючи", "вруби", "врубить", "зажги", "зажгите", "запусти", "активируй",
      "вкл", "включение", "on", "an", "ein", "enable", "einschalten", "anschalten", "anmachen"}
OFF = {"выключи", "выключить", "выключай", "выключите", "вылючи", "погаси", "погасить", "погасите", "потуши", "потушить",
       "отключи", "отключить", "отключай", "отключите", "выруби", "вырубить", "убери", "убрать", "выкл", "выключение",
       "off", "aus", "disable", "ausschalten", "abschalten", "ausmachen"}
FILL = control.DEVICE_FILL | {
    "поставь", "переключи", "сделай", "нажми", "на", "у", "в", "к", "для", "turn", "switch", "set", "press", "to",
    "of", "at", "for", "schalte", "schalt", "mach", "stelle", "drücke", "auf", "am", "im", "vom", "des"}
CLOSE_LEN = 6       # короче — одна другая буква уже может быть другим словом


def _one_edit(a: str, b: str) -> bool:
    """Отличаются не больше чем одной буквой: заменённой, пропущенной или лишней."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:]


def _same(said: str, name: str) -> bool:
    """Падеж и одна ослышанная буква («посветку», «подцветку») не мешают."""
    if control._same_word(said, name):
        return True
    if min(len(said), len(name)) < CLOSE_LEN or any(c.isdigit() for c in said + name):
        return False
    return _one_edit(said, name) or _one_edit(said[:-1], name[:-1])


def _pattern(device: str, name: str = "") -> str:
    """Привычные слова об устройстве: своё «Телевизор в зале» — тоже «телевизор» и «телик»."""
    for slot, pattern in control.DEVICES:
        if slot in devnames.BUILTIN and (slot == device or re.search(rf"(?<!\w)(?:{pattern})(?!\w)", intent.clean(name))):
            return pattern
    return ""


def _name_words(name: str) -> list[str]:
    return [w for w in intent.numbers_to_digits(intent.clean(name)).split() if w not in FILL]


def _find_devices(text: str, mine: list[dict], commands: dict) -> tuple[list[str], str, bool]:
    """(устройства, остальные слова, названо ли точно). Сначала полные имена, потом привычные слова и части имён."""
    found, rest = control._own(text, mine)
    if found:
        return found, rest, True
    # телевизора без своего имени среди devices нет — слово «телевизор» всё равно о нём, раз есть команды
    listed = {d["id"] for d in mine} | set(commands)
    for slot, pattern in control.DEVICES:
        if slot in listed and (m := re.search(rf"(?<!\w)(?:{pattern})(?!\w)", rest)):
            found.append(slot)
            rest = rest[:m.start()] + rest[m.end():]
    if found:
        return found, rest, True
    # «подсветка телевизора», а устройство названо «Телевизор в зале»
    best, words = 0, text.split()
    for d in mine:
        if d["id"] not in commands:
            continue
        name, pattern = _name_words(d["name"]), _pattern("", d["name"])
        hit = {w for w in words if w not in FILL and (pattern and re.fullmatch(pattern, w)
                                                      or any(len(n) >= 4 and control._same_word(w, n) for n in name))}
        if hit and len(hit) >= best:
            if len(hit) > best:
                found = []
            best = len(hit)
            if d["id"] not in found:
                found.append(d["id"])
            rest = " ".join(w for w in words if w not in hit)
    return found, rest, False


def _split(phrase: str, devices: list[dict], commands: dict) -> tuple[bool | None, list[str], list[str], bool, bool]:
    """(включить?, названные устройства, остальные слова, фраза начата с устройства, устройство названо точно)."""
    words = intent.numbers_to_digits(phrase).split()
    on = False if set(words) & OFF else True if set(words) & ON else None
    words = [w for w in words if w not in ON | OFF]
    found, rest, sure = _find_devices(" ".join(words), [d for d in devices if ":" not in d["id"]], commands)
    left = [w for w in rest.split() if w not in FILL]
    first = bool(found) and bool(words) and bool(left) and words[0] != left[0]
    return on, found, left, first, sure


def _title(devices: list[dict], device: str) -> str:
    own = next((d["name"] for d in devices if d["id"] == device), "")
    return own or devnames.BUILTIN.get(device, ("",))[0]


def _key_words(text: str, device: str, names: list[str]) -> tuple[list[str], bool | None]:
    """Ключевые слова названия команды (без глагола и устройства) и что она делает: True — включает, False — выключает."""
    words = intent.numbers_to_digits(intent.clean(text)).split()
    on, off = bool(set(words) & ON), bool(set(words) & OFF)
    words = [w for w in words if w not in FILL | ON | OFF]
    for name in names + [""]:
        pattern, own = _pattern(device, name), _name_words(name)
        rest = [w for w in words if not (pattern and re.fullmatch(pattern, w)) and not any(control._same_word(w, n) for n in own)]
        words = rest or words           # «Телевизор» — название команды целиком: оставить
    return words, None if on == off else on


def _level(left: list[str], words: list[str], sure: bool) -> int | None:
    """Насколько точно названа команда: 0 — те же слова, 1 — с ослышкой, 2 — часть названия (устройство названо)."""
    if not words:
        return None
    if len(words) == len(left) and all(any(control._same_word(s, w) for s in left) for w in words):
        return 0
    if len(words) == len(left) and all(any(_same(s, w) for s in left) for w in words):
        return 1
    if _same("".join(left), "".join(words)):        # «под светку»
        return 1
    return 2 if sure and all(any(_same(s, w) for w in words) for s in left) else None


def _hits(on: bool | None, found: list[str], left: list[str], sure: bool, devices: list[dict],
          commands: dict) -> list[tuple[str, dict]]:
    """Самые подходящие команды: сначала точность названия, потом смысл («Выключить подсветку» — для «выключи»)."""
    best, out = None, []
    for device in found or commands:
        names = [d["name"] for d in devices if d["id"] == device]
        for cmd in commands.get(device) or []:
            ranks = []
            for text in [cmd["name"], *(cmd.get("phrases") or [])]:
                words, does = _key_words(text, device, names)
                level = _level(left, words, sure)
                if level is not None:
                    ranks.append((level, 0 if does is on else 1 if does is None or on is None else 2))
            if not ranks:
                continue
            rank = min(ranks)
            if best is None or rank < best:
                best, out = rank, []
            if rank == best:
                out.append((device, cmd))
    return out


def _run(on: bool | None, hit: tuple[str, dict], devices: list[dict]) -> dict:
    device, cmd = hit
    return {"kind": "ircmd", "device": device, "cmd": cmd["id"], "on": on,
            "name": _title(devices, device), "title": cmd["name"]}


def command(phrase: str, devices: list[dict], commands: dict | None) -> dict | None:
    """Названа известная команда."""
    if not commands:
        return None
    on, found, left, _first, sure = _split(phrase, devices, commands)
    if not left:
        return None
    # без устройства — только с глаголом и не про фильмы и музыку: «включи кино» остаётся фильмотекой
    if not found and (on is None or intent._find(intent.MEDIA_WORDS, phrase)):
        return None
    hits = _hits(on, found, left, sure, devices, commands)
    return _run(on, hits[0], devices) if len(hits) == 1 else None


def bare(phrase: str, devices: list[dict], commands: dict | None) -> dict | None:
    """Одно название команды, без глагола и устройства: «подсветка». Вызывается, когда фраза больше ничего не значит."""
    left = [w for w in intent.numbers_to_digits(phrase).split() if w not in FILL]
    if not commands or not left:
        return None
    hits = [h for h in _hits(None, [], left, False, devices, commands)
            if any(_level(left, _key_words(t, h[0], [])[0], False) == 0 for t in [h[1]["name"], *(h[1].get("phrases") or [])])]
    return _run(None, hits[0], devices) if len(hits) == 1 else None


def ask(phrase: str, devices: list[dict], commands: dict | None) -> dict | None:
    """Устройство названо, а команда незнакома или подходят несколько: спросить, что сделать, и запомнить фразу."""
    if not commands or intent._find(intent.MEDIA_WORDS, phrase):
        return None
    on, found, left, first, sure = _split(phrase, devices, commands)
    if len(found) != 1 or not sure or not left or not commands.get(found[0]):
        return None
    several = [c for _, c in _hits(on, found, left, sure, devices, commands)]
    if on is None and not first and not several:
        return None
    return {"kind": "ircmd_ask", "device": found[0], "said": " ".join(left), "on": on,
            "name": _title(devices, found[0]),
            "items": [{"id": c["id"], "name": c["name"]} for c in several or commands[found[0]]]}
