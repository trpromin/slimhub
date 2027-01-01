"""Голосовые команды про имена устройств и команды устройствам по этим именам. Вызывается из intent.parse.

  {"kind": "names", "op": "add" | "change" | "remove", "id": устройство | "", "at": номер имени | None,
   "name": новое имя | "", "unknown": нераспознанное название | ""}
  {"kind": "bt", "action": "connect" | "disconnect", "mac": …}     «подключи басы», «выключи колонку на кухне»
  {"kind": "output", "what": "audio", "word": …, "id": выход}      «включи оптику»
  {"kind": "unknown_device", "word": …}                            «выключи люстру»: такого устройства нет

devices — devnames.voice(): по записи на каждое имя {id, name, sys}.
"""
from __future__ import annotations

import re

from slimhub.voice import control, intent

ADD = (r"(?:дай(?:те)?|дать|добавь|добавить|задай|задать)\s+(?:(?:ещ[её] одно|новое|второе|другое)\s+)?(?:имя|название|прозвище)|"
       r"назови|назвать|add (?:a )?name(?: to| for)?|give (?:a )?name to|name|nenne|benenne|gib (?:einen )?namen")
CHANGE = (r"(?:смени|сменить|поменяй|поменять|измени|изменить)\s+(?:имя|название)|переименуй|переименовать|"
          r"rename|change (?:the )?name(?: of)?|umbenennen|ändere (?:den )?namen(?: von)?")
REMOVE = (r"(?:удали|удалить|убери|убрать|забудь|сотри)\s+(?:все\s+)?(?:имя|имена|название)|"
          r"(?:delete|remove|forget) (?:the )?name(?: of| from)?|(?:lösche|entferne) (?:den )?namen(?: von)?")
FORMS = (("remove", REMOVE), ("change", CHANGE), ("add", ADD))
GENERIC = re.compile(r"(?:(?:для|у|от|the|a|das|dem|den)\s+)?(?:устройств\w*|девайс\w*|device|gerät\w*)(?!\w)")
PREP = re.compile(r"^(?:(?:для|у|с|со|от|к|the|my|of|for|to|from|das|die|den|dem|von)\s+)+")
JOIN = re.compile(r"^(?:(?:в|на|как|to|as|in|zu)\s+)+")
CONNECT = r"подключи(?:ть)?|connect|verbinde"
DISCONNECT = r"отсоедини(?:ть)?|disconnect|trenne"


def match(words: list[str], devices: list[dict]) -> dict | None:
    """Самое длинное название в начале фразы: {id, at (номер своего имени или None), len}."""
    best, count = None, {}
    for d in devices:
        at = None
        if not d.get("sys"):
            at = count.get(d["id"], 0)
            count[d["id"]] = at + 1
        name = intent.numbers_to_digits(intent.clean(d.get("name") or "")).split()
        n = len(name)
        if n and n <= len(words) and (not best or n > best["len"]) \
                and all(control._same_word(words[i], name[i]) for i in range(n)):
            best = {"id": d["id"], "at": at, "len": n}
    for dev, pattern in control.DEVICES:        # «телевизор», «телику», «ресивера»
        if dev in ("tv", "monitor", "receiver"):
            m = re.match(rf"(?:{pattern})(?!\w)", " ".join(words))
            if m and (not best or len(m.group(0).split()) > best["len"]):
                best = {"id": dev, "at": None, "len": len(m.group(0).split())}
    return best


def command(phrase: str, devices: list[dict]) -> dict | None:
    """«назови телевизор ящик», «дай имя устройству», «удали имя торшер». None — фраза не про имена."""
    for op, verbs in FORMS:
        m = re.match(rf"(?:{verbs})(?!\w)\s*", phrase)
        if m:
            break
    else:
        return None
    verb, rest = m.group(0).strip(), PREP.sub("", phrase[m.end():])
    generic = GENERIC.match(rest)
    if generic:
        rest = PREP.sub("", rest[generic.end():].strip())
    words = intent.numbers_to_digits(rest).split()
    hit = match(words, devices) if words else None
    if verb == "name" and not (hit or generic):      # «name of the rose» — название фильма, а не команда
        return None
    tail = " ".join(words[hit["len"]:] if hit else words)
    tail = JOIN.sub("", PREP.sub("", tail) if not hit else tail).strip()
    name = tail[:1].upper() + tail[1:]
    unknown = ""
    if not hit and words and not generic:            # назвали то, чего нет: спросим, о каком устройстве речь
        unknown, name = rest, ""
    return {"kind": "names", "op": op, "id": hit["id"] if hit else "", "at": hit["at"] if hit else None,
            "name": "" if op == "remove" else name, "unknown": unknown}


def action(phrase: str, devices: list[dict]) -> dict | None:
    """«включи / выключи / подключи <имя>» для Bluetooth и выходов звука: название должно совпасть целиком."""
    on, rest = control.onoff(phrase)
    if on is None:
        if m := re.match(rf"(?:{CONNECT})\s+(.+)", phrase):
            on, rest = True, m.group(1)
        elif m := re.match(rf"(?:{DISCONNECT})\s+(.+)", phrase):
            on, rest = False, m.group(1)
        else:
            return None
    words = intent.numbers_to_digits(rest).split()
    hit = match(words, devices) if words else None
    if not hit or hit["len"] != len(words):
        return None
    kind, _, ref = hit["id"].partition(":")
    if kind == "bt":
        return {"kind": "bt", "action": "connect" if on else "disconnect", "type": None, "word": rest, "mac": ref}
    if kind == "out" and on:
        return {"kind": "output", "what": "audio", "word": rest, "id": ref}
    return None


def resolve(cmd: dict, devices: list[dict], outputs: dict | None = None) -> dict:
    """«звук на усилитель» — выход, закреплённый за устройством; «звук на басы»: свой выход узнаётся по имени, колонка Bluetooth — по штатному названию."""
    if cmd.get("kind") not in ("output", "bt") or not cmd.get("word"):
        return cmd
    words = intent.numbers_to_digits(cmd["word"]).split()
    hit = match(words, devices)
    if not hit or hit["len"] != len(words):
        return cmd
    target = (outputs or {}).get(hit["id"])
    if target and cmd["kind"] == "output":
        if target.startswith("bt:"):
            return {"kind": "bt", "action": "connect", "type": None, "word": cmd["word"], "mac": target[3:]}
        return dict(cmd, id=target)
    kind, _, ref = hit["id"].partition(":")
    if cmd["kind"] == "output" and kind == "out":
        return dict(cmd, id=ref)
    if kind == "bt":
        sys = next((d["name"] for d in devices if d["id"] == hit["id"] and d.get("sys")), "")
        if cmd["kind"] == "bt":
            return dict(cmd, mac=ref)
        return dict(cmd, word=sys or cmd["word"])
    return cmd


def unknown(phrase: str) -> dict | None:
    """«Выключи X», а X — не устройство, не настройка и не то, что играет. Фильм с таким названием искать не надо."""
    on, rest = control.onoff(phrase)
    return {"kind": "unknown_device", "word": rest} if on is False else None
