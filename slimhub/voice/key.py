"""Кнопка «Голосовой поиск» (Настройки → Пульт и ввод) в любой программе: привязка в sway, как у «Закрыть приложение»
(quitkey.py). Действие D-Bus voice получает лаунчер; он сам переключает стол и показывает экран.

  ~/.config/slimhub/sway-voice.conf — строки bindsym, файл подключает /etc/slimhub/sway.conf.

Пультам с протоколом ATVV привязка не нужна: о нажатии сообщает демон микрофона (remote.py).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from slimhub import config, keymap, quitkey
from slimhub.outputs import sway_ok, swaymsg

log = logging.getLogger(__name__)

KEYS_RE = re.compile(r"^# keysyms: ?(.*)$", re.M)


def keysyms(settings: dict | None) -> list[str]:
    s = settings or {}
    if s.get("voice") is False:
        return []
    keys = keymap.normalize(s.get("keys"))
    # Кнопку, которую уже держит «Закрыть приложение», второй раз не привязываем: sway оставил бы только одну привязку
    taken = quitkey.keysym(quitkey.remote_key(s)) if quitkey.remote_key(s) else None
    out = []
    for k in keys["voice"]:
        sym = quitkey.keysym(k) if k else None
        if sym and sym != taken and sym not in out:
            out.append(sym)
    return out


def bind_line(sym: str) -> str:
    return f"bindsym --no-repeat --no-warn {sym} exec {quitkey.DBUS} voice [] {{}} >/dev/null 2>&1"


def conf_path() -> Path:
    return config.config_dir() / "sway-voice.conf"


def conf_text(syms: list[str]) -> str:
    return ("# Создано лаунчером Slimhub (Настройки → Пульт и ввод → «Голосовой поиск»).\n"
            "# Не правьте вручную: файл перезаписывается лаунчером.\n"
            f"# keysyms: {' '.join(syms)}\n") + "".join(bind_line(s) + "\n" for s in syms)


def saved() -> list[str] | None:
    try:
        m = KEYS_RE.search(conf_path().read_text(encoding="utf-8"))
    except OSError:
        return None
    return [s for s in (m.group(1).split() if m else []) if quitkey.KEYSYM_RE.match(s)]


def sync(settings: dict | None) -> dict:
    syms, old = keysyms(settings), saved()
    if syms == old:
        return {"ok": True, "keys": syms}
    if sway_ok():
        for s in old or []:
            if s not in syms:
                swaymsg(f"unbindsym {s}")
        for s in syms:
            if s not in (old or []):
                rc, msg = swaymsg(bind_line(s))
                if rc != 0:
                    log.warning("swaymsg %s: %s", s, msg.strip()[:200])
    try:
        quitkey._write(conf_path(), conf_text(syms))
    except OSError as e:
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "keys": syms}
