"""Свои команды устройств свободной фразой: «включи подсветку телевизора», «телевизор, подсветка».

  {"kind": "ircmd", "device": id, "cmd": id, "on": bool | None, "name": устройство, "title": команда}
  {"kind": "ircmd_ask", "device": id, "said": незнакомые слова, "on": …, "name": …, "items": [{id, name}]}

Устройство и название команды — в любом порядке, в любых падежах; глагол и служебные слова не важны.
"""
from __future__ import annotations

import re

from slimhub import devnames
from slimhub.voice import control, intent

ON = {"включи", "включить", "включай", "зажги", "запусти", "on", "an", "ein", "einschalten", "anmachen"}
OFF = {"выключи", "выключить", "выключай", "погаси", "отключи", "off", "aus", "ausschalten", "ausmachen"}
FILL = control.DEVICE_FILL | {
    "поставь", "переключи", "сделай", "нажми", "на", "у", "в", "к", "для", "turn", "switch", "set", "press", "to",
    "of", "at", "for", "schalte", "schalt", "mach", "stelle", "drücke", "auf", "am", "im", "vom", "des"}


def _same(said: str, name: str) -> bool:
    """Падеж и одна пропущенная или лишняя буква («посветку») не мешают."""
    if control._same_word(said, name):
        return True
    long, short = (said, name) if len(said) > len(name) else (name, said)
    if len(short) < 6 or len(long) - len(short) != 1:
        return False
    return any(control._same_word(long[:i] + long[i + 1:], short) for i in range(len(long)))


def _split(phrase: str, devices: list[dict], commands: dict) -> tuple[bool | None, list[str], list[str], bool]:
    """(включить?, названные устройства, остальные слова, фраза начата с устройства)."""
    words = intent.numbers_to_digits(phrase).split()
    on = False if set(words) & OFF else True if set(words) & ON else None
    words = [w for w in words if w not in ON | OFF]
    mine = [d for d in devices if ":" not in d["id"]]
    found, rest = control._own(" ".join(words), mine)
    if not found:                                   # «телевизор», «ресивера» — без своих имён
        # телевизора без своего имени среди devices нет — слово «телевизор» всё равно о нём, раз есть команды
        listed = {d["id"] for d in mine} | set(commands)
        for slot, pattern in control.DEVICES:
            if slot in listed and (m := re.search(rf"(?<!\w)(?:{pattern})(?!\w)", rest)):
                found.append(slot)
                rest = rest[:m.start()] + rest[m.end():]
    left = [w for w in rest.split() if w not in FILL]
    first = bool(found) and bool(words) and bool(left) and words[0] != left[0]
    return on, found, left, first


def _title(devices: list[dict], device: str) -> str:
    own = next((d["name"] for d in devices if d["id"] == device), "")
    return own or devnames.BUILTIN.get(device, ("",))[0]


def _matches(left: list[str], cmd: dict) -> bool:
    for text in [cmd["name"], *(cmd.get("phrases") or [])]:
        words = [w for w in intent.numbers_to_digits(intent.clean(text)).split() if w not in FILL | ON | OFF]
        if words and len(words) == len(left) and all(any(_same(s, w) for s in left) for w in words):
            return True
    return False


def command(phrase: str, devices: list[dict], commands: dict | None) -> dict | None:
    """Названа известная команда."""
    if not commands:
        return None
    on, found, left, _first = _split(phrase, devices, commands)
    if not left:
        return None
    # без устройства — только с глаголом и не про фильмы и музыку: «включи кино» остаётся фильмотекой
    if not found and (on is None or intent._find(intent.MEDIA_WORDS, phrase)):
        return None
    hits = [(d, c) for d in (found or commands) for c in commands.get(d) or [] if _matches(left, c)]
    if len(hits) != 1:
        return None
    device, cmd = hits[0]
    return {"kind": "ircmd", "device": device, "cmd": cmd["id"], "on": on,
            "name": _title(devices, device), "title": cmd["name"]}


def ask(phrase: str, devices: list[dict], commands: dict | None) -> dict | None:
    """Устройство названо, а команда незнакома: спросить, что сделать, и запомнить фразу."""
    if not commands or intent._find(intent.MEDIA_WORDS, phrase):
        return None
    on, found, left, first = _split(phrase, devices, commands or {})
    if len(found) != 1 or not left or not commands.get(found[0]) or (on is None and not first):
        return None
    return {"kind": "ircmd_ask", "device": found[0], "said": " ".join(left), "on": on,
            "name": _title(devices, found[0]),
            "items": [{"id": c["id"], "name": c["name"]} for c in commands[found[0]]]}
