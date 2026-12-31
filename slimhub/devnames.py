"""Имена устройств для голосовых команд: «назови телевизор ящик», «переименуй лампу в торшер», «удали имя ящик».

Имён у устройства может быть несколько, первое — главное: оно показывается на экранах. Штатное название («Телевизор»,
«JBL Flip 6») работает всегда. У своих ИК-устройств штатного нет: главное имя хранит irblaster.py, остальные — здесь.

id устройства: tv | monitor | receiver | c… (своё ИК) | bt:АДРЕС | out:ВЫХОД_ЗВУКА.
Файл device-names.json: {"names": {id: [имя]}, "sys": {id: {name, kind}}} — штатные названия Bluetooth и выходов
запоминаются вместе с именем: голосовая команда не должна ждать опроса Bluetooth и PipeWire.
"""
from __future__ import annotations

import logging
import threading

from slimhub import config, irblaster

log = logging.getLogger(__name__)

BUILTIN = {"tv": ("Телевизор", "tv"), "monitor": ("Монитор", "tv"), "receiver": ("Ресивер", "av")}
NAME_MAX, NAMES_MAX = 40, 5
RESERVED = ("устройство", "device", "gerät", "отмена", "cancel", "abbrechen")
BT_ICON = {"headphones": "head", "speaker": "speaker", "pad": "pad", "phone": "phone", "kbd": "kbd",
           "mouse": "mouse", "tv": "tv"}

_lock = threading.RLock()


class Error(Exception):
    """code — что показать на экране (web/app/names.js, ERRORS); owner — у кого такое имя уже есть."""

    def __init__(self, code: str, owner: str = ""):
        super().__init__(code)
        self.code, self.owner = code, owner


def _path():
    return config.config_dir() / "device-names.json"


def _load() -> dict:
    data = config._read_json(_path())
    data = data if isinstance(data, dict) else {}
    names, sys = data.get("names"), data.get("sys")
    return {"names": {k: [str(n) for n in v if n] for k, v in names.items() if isinstance(v, list)}
            if isinstance(names, dict) else {},
            "sys": {k: v for k, v in sys.items() if isinstance(v, dict)} if isinstance(sys, dict) else {}}


def key(name: str) -> str:
    """Имя для сравнения: как его слышит голосовой помощник."""
    from slimhub.voice import intent
    return intent.numbers_to_digits(intent.clean(str(name))).replace("ё", "е")


def known() -> list[dict]:
    """Устройства без обращения к железу: встроенные, свои ИК и те, которым уже дали имя.
    [{id, sys, names, kind, icon, own}]"""
    data = _load()
    out = [{"id": i, "sys": sys, "names": data["names"].get(i, []), "kind": "cec", "icon": icon, "own": False}
           for i, (sys, icon) in BUILTIN.items()]
    for d in irblaster.custom():
        extra = [n for n in data["names"].get(d["id"], []) if key(n) != key(d["name"])]
        out.append({"id": d["id"], "sys": "", "names": [d["name"]] + extra, "kind": "ir", "icon": "input", "own": True})
    for i, info in data["sys"].items():
        if data["names"].get(i):
            out.append({"id": i, "sys": str(info.get("name") or ""), "names": data["names"][i],
                        "kind": "bt" if i.startswith("bt:") else "out", "icon": str(info.get("icon") or "other"),
                        "own": False})
    return out


def _live() -> list[dict]:
    """Подключаемые устройства, которые есть сейчас: сопряжённые по Bluetooth и выходы звука (без HDMI и DisplayPort —
    это сами телевизор, монитор или ресивер)."""
    from slimhub import bluetooth, outputs
    out = []
    try:
        for d in bluetooth.devices(False).get("devices") or []:
            if d.get("paired"):
                out.append({"id": "bt:" + d["mac"], "sys": d.get("name") or d["mac"], "kind": "bt",
                            "icon": BT_ICON.get(d.get("kind"), "other")})
    except Exception:  # noqa: BLE001 — без Bluetooth остальные устройства всё равно называются
        log.exception("имена устройств: Bluetooth")
    try:
        for r in outputs.snapshot().get("rows") or []:
            if r.get("audioOk") and not r.get("connector") and r.get("kind") != "bt" and not r.get("absent"):
                out.append({"id": "out:" + r["id"], "sys": r.get("label") or r["id"], "kind": "out",
                            "icon": r.get("kind") or "other"})
    except Exception:  # noqa: BLE001
        log.exception("имена устройств: выходы звука")
    return out


def listing() -> list[dict]:
    """Всё для окна «Имена устройств»."""
    out = known()
    have = {d["id"] for d in out}
    out += [dict(d, names=[], own=False) for d in _live() if d["id"] not in have]
    return out


def voice() -> list[dict]:
    """Для разбора фраз: по записи на каждое имя [{id, name, sys}]. Свои имена идут раньше штатного, по порядку."""
    out = []
    for d in known():
        out += [{"id": d["id"], "name": n, "sys": False} for n in d["names"]]
        if d["sys"] and d["kind"] != "cec":         # слова «телевизор», «ресивер» разбор знает сам
            out.append({"id": d["id"], "name": d["sys"], "sys": True})
    return out


def title(device: dict) -> str:
    return (device["names"] or [device["sys"]])[0]


def _check(devices: list[dict], device: str, name: str) -> str:
    from slimhub.voice import control
    words = key(name)
    if not words:
        raise Error("name_empty")
    if control.reserved_name(words) or words in RESERVED:
        raise Error("name_reserved")
    for d in devices:
        if d["id"] != device and words in [key(n) for n in d["names"] + [d["sys"]] if n]:
            raise Error("name_dup", title(d))
    return name


def set_names(device: str, names: list) -> None:
    """Заменить список имён устройства целиком: порядок — от главного."""
    with _lock:
        devices = listing()
        d = next((x for x in devices if x["id"] == device), None)
        if d is None:
            raise Error("name_unknown")
        clean, seen = [], set()
        for n in names:
            n = " ".join(str(n or "").split())[:NAME_MAX]
            _check(devices, device, n)
            if key(n) not in seen:
                seen.add(key(n))
                clean.append(n)
        if len(clean) > NAMES_MAX:
            raise Error("name_many")
        if d["own"] and not clean:
            raise Error("name_last")
        data = _load()
        if d["own"]:
            if clean[0] != d["names"][0]:
                irblaster.rename(device, clean[0])
            clean = clean[1:]
        if clean:
            data["names"][device] = clean
            if d["kind"] in ("bt", "out"):
                data["sys"][device] = {"name": d["sys"], "icon": d["icon"]}
        else:
            data["names"].pop(device, None)
            data["sys"].pop(device, None)
        config._write_json_atomic(_path(), data)


def forget(device: str) -> None:
    with _lock:
        data = _load()
        if data["names"].pop(device, None) is not None:
            data["sys"].pop(device, None)
            config._write_json_atomic(_path(), data)


def taken(name: str, own: str = "") -> bool:
    """Занято ли имя другим устройством (проверка при добавлении своего ИК-устройства)."""
    words = key(name)
    return any(d["id"] != own and words in [key(n) for n in d["names"]] for d in known())


def find(text: str) -> str:
    """Устройство по сказанному названию (ответ на «Какому устройству?»). Не узнано — пустая строка."""
    from slimhub.voice import naming
    words = key(text).split()
    hit = naming.match(words, voice() + [{"id": d["id"], "name": d["sys"], "sys": True} for d in _live()])
    return hit["id"] if hit and hit["len"] == len(words) else ""
