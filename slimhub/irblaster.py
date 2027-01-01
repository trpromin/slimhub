"""ИК-пульт Broadlink RM4 mini по локальной сети: запись кнопок пульта, отправка и свои устройства пользователя.

Всё хранится в broadlink.json рядом с settings.json, а не в нём: настройки интерфейс переписывает целиком, а своё
устройство сервер запоминает сразу, как только ему дали название, — ещё без записанных кнопок.

  {"host": "192.168.1.50",
   "devices": {"tv": {"mode": "one", "codes": {"power": "26…"}, "on": false},
               "c1a2b3c4": {"name": "Вентилятор", "mode": "two", "codes": {"on": "26…", "off": "26…"}}}}

mode «one» — на пульте одна кнопка питания: сервер помнит состояние ("on") и не шлёт сигнал, если устройство уже
в нужном. mode «two» — отдельные кнопки включения и выключения. Свои команды устройства — "commands":
[{"id": "k…", "name": "Подсветка", "phrases": ["амбилайт"], "two": false, "codes": {"power": "26…"}}].
Записанное мастером сначала держится в памяти и
попадает в файл по save(): отменённый мастер не портит прежние кнопки.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
import time

from slimhub import config

log = logging.getLogger(__name__)

BUILTIN = ("tv", "monitor", "receiver")
MODES = {"one": ("power",), "two": ("on", "off")}
BUTTONS = ("power", "on", "off")
# Кнопки своей команды, пока она записывается: одна общая или пара «включить / выключить»
CMD_BUTTONS = ("cmd", "cmd_on", "cmd_off")
ALL_BUTTONS = BUTTONS + CMD_BUTTONS
COMMANDS_MAX, PHRASES_MAX, TIMES_MAX = 40, 8, 8
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.\-]{0,252}[A-Za-z0-9])?$")
ID_RE = re.compile(r"^c[0-9a-f]{8}$")
NAME_MAX, DEVICES_MAX = 40, 32
LEARN_SECONDS, DISCOVER_SECONDS = 20, 5       # вместе с поиском пульта — меньше 30 с, что интерфейс ждёт ответа

_lock = threading.RLock()                   # файл и записанное мастером
_send_lock = threading.Lock()               # RM4 mini один: команды по очереди
_staged: dict[tuple[str, str], str] = {}    # (устройство, кнопка) → код, ещё не сохранённый
_learning: threading.Event | None = None    # отмена идущей записи


class Error(Exception):
    """code — что показать на экране (web/voice.js, POWER_ERR; web/app/broadlink.js)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


# ---------------- хранение ----------------
def _path():
    return config.config_dir() / "broadlink.json"


def _load() -> dict:
    data = config._read_json(_path())
    data = data if isinstance(data, dict) else {}
    devices = data.get("devices")
    return {"host": str(data.get("host") or ""),
            "devices": {k: v for k, v in devices.items() if isinstance(v, dict)} if isinstance(devices, dict) else {}}


def _save(data: dict) -> None:
    config._write_json_atomic(_path(), data)


def _known(data: dict, device: str) -> bool:
    return device in BUILTIN or (bool(ID_RE.match(device)) and device in data["devices"])


def is_custom(device: str) -> bool:
    return bool(ID_RE.match(device)) and device in _load()["devices"]


def custom() -> list[dict]:
    """Свои устройства [{id, name}] — и без записанных кнопок: голос узнаёт их сразу."""
    return [{"id": k, "name": str(v.get("name") or "")} for k, v in _load()["devices"].items()
            if ID_RE.match(k) and v.get("name")]


def ready_custom() -> list[str]:
    """Свои устройства с записанными кнопками — ими можно управлять вместе со всеми («выключи всё»)."""
    data = _load()
    return [c["id"] for c in custom() if _ready(data["devices"][c["id"]])]


def name_of(device: str) -> str:
    return str((_load()["devices"].get(device) or {}).get("name") or "")


def _ready(entry: dict) -> bool:
    codes = entry.get("codes") or {}
    need = MODES.get(entry.get("mode") or "")
    return bool(need) and all(codes.get(b) for b in need)


def _commands(entry: dict) -> list[dict]:
    items = entry.get("commands")
    return [c for c in items if isinstance(c, dict) and c.get("id") and c.get("name")] if isinstance(items, list) else []


def _brief(cmd: dict) -> dict:
    return {"id": cmd["id"], "name": cmd["name"], "phrases": list(cmd.get("phrases") or []), "two": bool(cmd.get("two")),
            "before": bool(cmd.get("before")), "times": list(cmd.get("times") or [])}


def _view(entry: dict) -> dict:
    return {"ready": _ready(entry), "mode": entry.get("mode") or "", "on": entry.get("on"),
            "commands": [_brief(c) for c in _commands(entry)]}


def commands() -> dict:
    """{устройство: [команды без кодов]} — для разбора фраз."""
    return {d: [_brief(c) for c in _commands(e)] for d, e in _load()["devices"].items() if _commands(e)}


def status() -> dict:
    data = _load()
    return {"ok": True, "installed": _library() is not None, "host": data["host"],
            "devices": {d: _view(data["devices"].get(d) or {}) for d in BUILTIN},
            "custom": [dict(c, **_view(data["devices"][c["id"]])) for c in custom()]}


# ---------------- свои устройства ----------------
def _key(name: str) -> str:
    return " ".join(str(name).lower().replace("ё", "е").split())


def _checked_name(data: dict, name: str, own: str = "") -> str:
    from slimhub import devnames
    from slimhub.voice import control, intent
    name = " ".join(str(name or "").split())[:NAME_MAX]
    words = intent.clean(name)
    if not words:
        raise Error("bl_name")
    if control.reserved_name(words):        # «звук», «сервер», «всё» уже что-то значат в голосовых командах
        raise Error("bl_reserved")
    if any(k != own and _key(intent.clean(v.get("name") or "")) == _key(words) for k, v in data["devices"].items()):
        raise Error("bl_dup")
    if devnames.taken(name, own):
        raise Error("bl_dup")
    return name


def add(name: str) -> str:
    with _lock:
        data = _load()
        name = _checked_name(data, name)
        if len(custom()) >= DEVICES_MAX:
            raise Error("bl_many")
        device = "c" + secrets.token_hex(4)
        data["devices"][device] = {"name": name}
        _save(data)
    return device


def rename(device: str, name: str) -> None:
    with _lock:
        data = _load()
        if not (ID_RE.match(device) and device in data["devices"]):
            raise Error("bl_unknown")
        data["devices"][device]["name"] = _checked_name(data, name, device)
        _save(data)


def remove(device: str) -> None:
    with _lock:
        data = _load()
        if data["devices"].pop(device, None) is not None:
            _save(data)
        for button in ALL_BUTTONS:
            _staged.pop((device, button), None)


# ---------------- Broadlink ----------------
def _library():
    try:
        import broadlink
    except ImportError:
        return None
    return broadlink


def _lib():
    lib = _library()
    if lib is None:
        raise Error("no_lib")
    return lib


def _hello(lib, host: str):
    try:
        return lib.hello(host, timeout=4)
    except Exception as e:  # noqa: BLE001 — BroadlinkException, OSError: по этому адресу никого
        raise Error("bl_none", str(e)) from e


def _discover(lib) -> list:
    try:
        found = lib.discover(timeout=DISCOVER_SECONDS)
    except Exception as e:  # noqa: BLE001
        raise Error("bl_none", str(e)) from e
    return [d for d in found if hasattr(d, "enter_learning")]      # розетки и датчики Broadlink не подходят


def _auth(dev):
    if getattr(dev, "is_locked", False):
        raise Error("bl_locked")
    try:
        dev.auth()
    except Exception as e:  # noqa: BLE001
        raise Error("bl_locked", str(e)) from e
    return dev


def _remember_host(host: str) -> None:
    with _lock:
        data = _load()
        if data["host"] != host:
            data["host"] = host
            _save(data)


def _connect():
    """Найденный раньше пульт; роутер выдал ему другой адрес — ищем в сети заново."""
    lib, host = _lib(), _load()["host"]
    if host:
        try:
            return _auth(_hello(lib, host))
        except Error as e:
            if e.code != "bl_none":
                raise
    found = _discover(lib)
    if not found:
        raise Error("bl_none")
    dev = _auth(found[0])
    _remember_host(dev.host[0])
    return dev


def find(host: str = "") -> str:
    """Найти пульт (по адресу или поиском в сети) и запомнить адрес."""
    host = str(host or "").strip()
    if not host:
        return _connect().host[0]
    if not HOST_RE.match(host):
        raise Error("bl_none")
    _auth(_hello(_lib(), host))
    _remember_host(host)
    return host


def learn(device: str, button: str) -> None:
    """Ждать нажатия кнопки пульта. Новая запись или cancel() прерывают прежнюю."""
    global _learning
    if button not in ALL_BUTTONS or not _known(_load(), device):
        raise Error("bl_unknown")
    stop = threading.Event()
    with _lock:
        if _learning:
            _learning.set()
        _learning = stop
        _staged.pop((device, button), None)
    with _send_lock:
        dev = _connect()
        try:
            dev.enter_learning()
        except Exception as e:  # noqa: BLE001
            raise Error("bl_none", str(e)) from e
    end = time.monotonic() + LEARN_SECONDS
    while time.monotonic() < end:
        if stop.wait(1):
            raise Error("bl_cancel")
        try:
            data = dev.check_data()
        except Exception:  # noqa: BLE001 — сигнала пока нет
            continue
        if data:
            with _lock:
                _staged[(device, button)] = data.hex()
            return
    raise Error("bl_timeout")


def cancel() -> None:
    with _lock:
        if _learning:
            _learning.set()


def _transmit(code: str) -> None:
    with _send_lock:
        dev = _connect()
        try:
            dev.send_data(bytes.fromhex(code))
        except Exception as e:  # noqa: BLE001
            raise Error("bl_none", str(e)) from e


def send(device: str, button: str) -> None:
    """Проверка в мастере и «Отправить сигнал питания»: запомненное состояние не меняется."""
    with _lock:
        code = _staged.get((device, button)) or ((_load()["devices"].get(device) or {}).get("codes") or {}).get(button)
    if not code:
        raise Error("no_codes")
    _transmit(code)


def save(device: str, mode: str, on: bool | None = None) -> None:
    with _lock:
        data = _load()
        if mode not in MODES or not _known(data, device):
            raise Error("bl_unknown")
        entry = data["devices"].get(device) or {}
        old = entry.get("codes") or {}
        codes = {b: _staged.get((device, b)) or old.get(b) for b in MODES[mode]}
        if not all(codes.values()):
            raise Error("no_codes")
        entry = {**{k: entry[k] for k in ("name", "commands") if entry.get(k)}, "mode": mode, "codes": codes}
        if mode == "one":
            entry["on"] = bool(on)
        data["devices"][device] = entry
        _save(data)
        for button in BUTTONS:
            _staged.pop((device, button), None)


def ready(device: str) -> bool:
    """Записаны ли кнопки питания."""
    return _ready(_load()["devices"].get(device) or {})


def last_on(device: str) -> bool | None:
    """Что кнопками делали в последний раз; None — ещё не делали."""
    return (_load()["devices"].get(device) or {}).get("on")


def power(device: str, on: bool, named: bool = False) -> None:
    """Включить или выключить записанными кнопками. named — устройство назвал сам пользователь."""
    entry = _load()["devices"].get(device) or {}
    if not _ready(entry):
        raise Error("no_codes")
    if entry["mode"] == "one":
        # единственная кнопка переключает: повторный сигнал дал бы обратное. Но устройство могли включить его пультом,
        # и тогда память неверна — названному пользователем верим ему и шлём сигнал
        if entry.get("on") is bool(on) and not named:
            return
        _transmit(entry["codes"]["power"])
    else:
        _transmit(entry["codes"]["on" if on else "off"])
    with _lock:
        data = _load()
        if device in data["devices"]:
            data["devices"][device]["on"] = bool(on)
            _save(data)


# ---------------- свои команды ----------------
def _command(entry: dict, cmd: str) -> dict:
    found = next((c for c in _commands(entry) if c["id"] == cmd), None)
    if found is None:
        raise Error("cmd_unknown")
    return found


def _phrase(entry: dict, text: str, own: str) -> str:
    """Название или синоним команды: не пустое и не занятое другой командой этого устройства."""
    from slimhub.voice import intent
    text = " ".join(str(text or "").split())[:NAME_MAX]
    words = intent.clean(text)
    if not words:
        raise Error("cmd_name")
    for c in _commands(entry):
        if c["id"] != own and _key(words) in [_key(intent.clean(x)) for x in [c["name"], *(c.get("phrases") or [])]]:
            raise Error("cmd_dup")
    return text


def command_check(device: str, name: str, cmd: str = "") -> None:
    """Проверить название до записи кнопок."""
    data = _load()
    if not _known(data, device):
        raise Error("bl_unknown")
    _phrase(data["devices"].get(device) or {}, name, cmd)


def command_save(device: str, name: str, two: bool, cmd: str = "") -> str:
    """Сохранить записанное мастером: новую команду или заново записанную прежнюю."""
    with _lock:
        data = _load()
        if not _known(data, device):
            raise Error("bl_unknown")
        entry = data["devices"].get(device) or {}
        items = _commands(entry)
        old = _command(entry, cmd) if cmd else None
        need = (("on", "cmd_on"), ("off", "cmd_off")) if two else (("power", "cmd"),)
        codes = {key: _staged.get((device, button)) for key, button in need}
        if not all(codes.values()):
            raise Error("no_codes")
        if old is None:
            if len(items) >= COMMANDS_MAX:
                raise Error("cmd_many")
            old = {"id": "k" + secrets.token_hex(4), "name": _phrase(entry, name, ""), "phrases": []}
            items.append(old)
        old.update(two=bool(two), codes=codes)
        entry["commands"] = items
        data["devices"][device] = entry
        _save(data)
        for button in CMD_BUTTONS:
            _staged.pop((device, button), None)
    return old["id"]


def _times(value: list) -> list[dict]:
    """Расписание команды: [{h, m, days: 0 (пн) … 6 (вс), on: включить/выключить, ifOn: только если устройство включено}]."""
    number = lambda v, top: type(v) is int and 0 <= v < top
    out = []
    for t in value:
        days = t.get("days") if isinstance(t, dict) else None
        if not (isinstance(days, list) and days and all(number(d, 7) for d in days) and number(t.get("h"), 24)
                and number(t.get("m"), 60)):
            raise Error("cmd_time")
        out.append({"h": t["h"], "m": t["m"], "days": sorted(set(days)), "on": t.get("on") is not False,
                    "ifOn": t.get("ifOn") is True})
    if len(out) > TIMES_MAX:
        raise Error("cmd_many")
    return out


def command_edit(device: str, cmd: str, name: str | None = None, phrases: list | None = None,
                 before: bool | None = None, times: list | None = None) -> None:
    with _lock:
        data = _load()
        entry = data["devices"].get(device) or {}
        found = _command(entry, cmd)
        if name is not None:
            found["name"] = _phrase(entry, name, cmd)
        if phrases is not None:
            clean = [_phrase(entry, p, cmd) for p in phrases]
            if len(clean) > PHRASES_MAX:
                raise Error("cmd_many")
            found["phrases"] = list(dict.fromkeys(clean))
        if before is not None:
            found["before"] = before
        if times is not None:
            found["times"] = _times(times)
        _save(data)


def command_remove(device: str, cmd: str) -> None:
    with _lock:
        data = _load()
        entry = data["devices"].get(device) or {}
        _command(entry, cmd)
        entry["commands"] = [c for c in _commands(entry) if c["id"] != cmd]
        _save(data)


def command_send(device: str, cmd: str, on: bool | None = None) -> None:
    """Одна кнопка — переключатель: сигнал тот же и на «включи», и на «выключи»."""
    found = _command(_load()["devices"].get(device) or {}, cmd)
    codes = found.get("codes") or {}
    code = codes.get("off" if on is False else "on") if found.get("two") else codes.get("power")
    if not code:
        raise Error("no_codes")
    _transmit(code)
