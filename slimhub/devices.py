"""Список устройств пользователя: что заведено, какого типа и к какому выходу подключено.

Три «аппаратных» места — tv, monitor, receiver — управляются по CEC, DDC/CI, сети или Broadlink (devpower.py). Второе
устройство того же типа и «другое» — свои ИК-устройства (id c…, irblaster.py): только кнопки пульта.

Файл devices.json: {"list": [id], "types": {id: тип}, "outputs": {id: "id выхода" | "bt:АДРЕС"}}.
Имена хранит devnames.py, коды пульта и свои команды — irblaster.py.
Пока файла нет (обновление с прежней версии), список собирается из того, что уже настроено; иначе — только монитор.
"""
from __future__ import annotations

import threading

from slimhub import config, irblaster

SLOTS = ("tv", "monitor", "receiver")
TYPES = ("tv", "monitor", "receiver", "other")

_lock = threading.RLock()


def _path():
    return config.config_dir() / "devices.json"


def _configured(slot: str) -> bool:
    """Настраивали ли устройство в прежней версии."""
    from slimhub import devpower
    entry = irblaster._load()["devices"].get(slot) or {}
    names = config._read_json(config.config_dir() / "device-names.json")
    names = names.get("names") if isinstance(names, dict) else None
    return bool(devpower.device_settings(slot) or devpower.commands(slot) or entry
                or (isinstance(names, dict) and names.get(slot))
                or (slot != "monitor" and devpower.cec_device()))


def _load() -> dict:
    data = config._read_json(_path())
    if not isinstance(data, dict) or not isinstance(data.get("list"), list):
        own = [d["id"] for d in irblaster.custom()]
        return {"list": [s for s in SLOTS if s == "monitor" or _configured(s)] + own, "types": {}, "outputs": {}}
    return {"list": [str(x) for x in data["list"]],
            "types": data.get("types") if isinstance(data.get("types"), dict) else {},
            "outputs": data.get("outputs") if isinstance(data.get("outputs"), dict) else {}}


def _save(data: dict) -> None:
    config._write_json_atomic(_path(), data)


def listed() -> list[str]:
    """id заведённых устройств по порядку; свои ИК-устройства без записи в списке тоже считаются."""
    data = _load()
    own = [d["id"] for d in irblaster.custom()]
    out = [i for i in data["list"] if i in SLOTS or i in own]
    return list(dict.fromkeys(out + own))


def type_of(device: str) -> str:
    return device if device in SLOTS else str(_load()["types"].get(device) or "other")


def add(kind: str, name: str) -> str:
    """Завести устройство. Возвращает id: свободное аппаратное место своего типа, иначе новое ИК-устройство."""
    from slimhub import devnames
    if kind not in TYPES:
        raise devnames.Error("name_unknown")
    name = " ".join(str(name or "").split())[:devnames.NAME_MAX]
    with _lock:
        data = _load()
        if kind in SLOTS and kind not in data["list"]:
            devnames.check_new(name, kind)
            data["list"].append(kind)
            _save(data)
            devnames.put(kind, [name])
            return kind
        device = irblaster.add(name)
        data = _load()
        data["types"][device] = kind
        if device not in data["list"]:
            data["list"].append(device)
        _save(data)
    return device


def remove(device: str) -> None:
    """Убрать устройство вместе с именами, записанными кнопками и командами."""
    from slimhub import devnames
    with _lock:
        data = _load()
        data["list"] = [i for i in data["list"] if i != device]
        data["types"].pop(device, None)
        data["outputs"].pop(device, None)
        _save(data)
        devnames.forget(device)
        irblaster.remove(device)


def outputs_map() -> dict:
    """{устройство: выход звука}, только для заведённых."""
    have = set(listed())
    return {k: str(v) for k, v in _load()["outputs"].items() if k in have and v}


def set_output(device: str, output: str) -> None:
    """Закрепить выход звука (id строки «Выходов» или bt:АДРЕС); пустая строка — открепить."""
    with _lock:
        data = _load()
        if device not in listed():
            return
        data["list"] = listed()
        for other, value in list(data["outputs"].items()):
            if value == output:         # выход может быть только у одного устройства
                del data["outputs"][other]
        if output:
            data["outputs"][device] = str(output)[:200]
        else:
            data["outputs"].pop(device, None)
        _save(data)
