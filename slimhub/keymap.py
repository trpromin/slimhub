"""Кнопки управления (Настройки → Пульт и ввод): пульт и клавиатура.

Лаунчер хранит их в settings.json (ключ keys): у каждого действия две кнопки — пульт и клавиатура,
значение — e.key нажатой клавиши (ArrowUp, F2, MediaPlayPause; буквы строчные), null — не назначена.
Те же заводские значения лежат в slimhub/web/keys.js; tests/test_keys.py следит, чтобы они совпадали.

Плеер Фильмотеки (mpv) не знает про браузерные имена клавиш, поэтому отсюда же берётся перевод в имена mpv:
пуск/пауза, перемотка и «назад» работают на тех кнопках, которые выбраны в настройках.
"""
from __future__ import annotations

DEFAULT_KEYS: dict[str, list[str | None]] = {
    "up": ["ArrowUp", None], "down": ["ArrowDown", None], "left": ["ArrowLeft", None], "right": ["ArrowRight", None],
    "ok": ["Enter", None], "back": ["Escape", "BrowserBack"], "home": ["Home", None], "menu": ["F2", "ContextMenu"],
    "volUp": ["AudioVolumeUp", "+"], "volDown": ["AudioVolumeDown", "-"], "mute": ["AudioVolumeMute", "m"],
    "play": ["MediaPlayPause", "p"], "rewind": ["MediaRewind", "j"], "forward": ["MediaFastForward", "l"],
    "mouseL": [None, None], "mouseR": [None, None], "del": [None, "Delete"], "containers": [None, None],
    "voice": ["BrowserSearch", None],
    "power": ["PowerOff", None], "quit": [None, "Super+q"],
}

# «Закрыть приложение»: кнопка клавиатуры всегда Win+Q (её держит sway), кнопка пульта — почти любая: она закрывает
# удержанием, а короткое нажатие доходит до программы (quitkey.py). Не годятся (как QUIT_BLOCKED в keys.js): буквы и
# цифры, Backspace, Tab и стрелки — их держат, чтобы стирать, набирать и листать (удержание закрыло бы программу), Home,
# громкость, «Выкл. звук» и питание — их уже привязал sway.
WIN_Q = DEFAULT_KEYS["quit"][1]
QUIT_BLOCKED = ("Backspace", "Tab", "Home", "Enter", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
                "Power", "PowerOff", "XF86PowerOff", "AudioVolumeUp", "AudioVolumeDown", "AudioVolumeMute", WIN_Q)


def quit_key_ok(k: str | None) -> bool:
    return not k or (len(k) > 1 and k not in QUIT_BLOCKED)

POWER_KEY_MODES = ("menu", "off", "none")

# Стрелки и OK не переназначаются, а их кнопки нельзя отдать другому действию (как в keys.js)
FIXED = ("up", "down", "left", "right", "ok")
RESERVED = ("ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter")

# Встроенные кнопки «назад» (как FALLBACK в keys.js): работают, пока не назначены другому действию
BACK_FALLBACK = ("Escape", "BrowserBack", "GoBack")

# Браузерное имя клавиши → имя клавиши mpv (input.conf)
WEB_TO_MPV = {
    "ArrowUp": "UP", "ArrowDown": "DOWN", "ArrowLeft": "LEFT", "ArrowRight": "RIGHT",
    "Enter": "ENTER", "Escape": "ESC", "Backspace": "BS", " ": "SPACE", "Delete": "DEL", "Tab": "TAB",
    "Home": "HOME", "End": "END", "PageUp": "PGUP", "PageDown": "PGDWN", "Insert": "INS",
    "MediaPlayPause": "PLAYPAUSE", "MediaPlay": "PLAY", "MediaPause": "PAUSE",
    "MediaRewind": "REWIND", "MediaFastForward": "FORWARD", "MediaStop": "STOP",
    "MediaTrackNext": "NEXT", "MediaTrackPrevious": "PREV",
    "AudioVolumeUp": "VOLUME_UP", "AudioVolumeDown": "VOLUME_DOWN", "AudioVolumeMute": "MUTE",
    "BrowserBack": "GO_BACK", "GoBack": "GO_BACK", "ContextMenu": "MENU",   # в mpv нет имени BACK, только GO_BACK
}


def normalize(raw) -> dict[str, list[str | None]]:
    """Сохранённые кнопки → полный набор: чего нет или испорчено — заводские, лишнее отбрасывается."""
    out = {a: list(v) for a, v in DEFAULT_KEYS.items()}
    if not isinstance(raw, dict):
        return out
    for act in DEFAULT_KEYS:
        v = raw.get(act)
        if act in FIXED or not isinstance(v, list):
            continue
        slots: list[str | None] = []
        for i in range(2):
            k = v[i] if i < len(v) else None
            if isinstance(k, str) and 0 < len(k) <= 32:
                k = k.lower() if len(k) == 1 else k
            else:
                k = None
            slots.append(None if k in RESERVED else k)
        out[act] = slots
    for act in out:
        if act != "quit":
            out[act] = [None if k == WIN_Q else k for k in out[act]]
    if not quit_key_ok(out["quit"][0]):
        out["quit"][0] = None
    out["quit"][1] = WIN_Q
    return out


def mpv_name(web_key: str | None) -> str | None:
    """Имя клавиши mpv для браузерного e.key или None, если для такой клавиши имени нет."""
    if not web_key:
        return None
    if web_key in WEB_TO_MPV:
        return WEB_TO_MPV[web_key]
    if len(web_key) == 1 and web_key.isprintable():
        return web_key
    if web_key[0] == "F" and web_key[1:].isdigit() and 1 <= int(web_key[1:]) <= 12:
        return web_key
    return None


def mpv_keys(settings: dict | None, actions=("play", "rewind", "forward", "back")) -> dict[str, list[str]]:
    """Кнопки плеера из settings.json: действие → список имён клавиш mpv (пустой — привязок нет)."""
    keys = normalize((settings or {}).get("keys"))
    out: dict[str, list[str]] = {}
    for act in actions:
        web = list(keys[act])
        if act == "back":
            # Как в лаунчере (keys.js, FALLBACK): Esc и «Назад» пульта работают как «назад», пока их не отдали другому действию
            held = {mpv_name(k) for a, v in keys.items() if a != "back" for k in v}
            web += [k for k in BACK_FALLBACK if mpv_name(k) not in held]
        names = [n for n in (mpv_name(k) for k in web) if n]
        out[act] = list(dict.fromkeys(names))
    return out


def power_mode(settings: dict | None) -> str:
    """Что делает кнопка питания: menu — окно «Питание», off — выключение с подтверждением, none — ничего."""
    m = (settings or {}).get("powerKey")
    return m if m in POWER_KEY_MODES else "menu"
