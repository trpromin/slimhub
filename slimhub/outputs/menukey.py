"""Удержание кнопки «Выключить звук» в любом приложении: окно быстрого выбора выхода звука.

Лаунчер не видит клавиш чужих программ, поэтому кнопки «Выкл. звук» (Настройки → Кнопки, обе: пульт и клавиатура,
только медиаклавиши XF86…, а не буква «m») привязывает sway — на нажатие и на отпускание. Обе привязки сообщают о себе
лаунчеру действием D-Bus (muteDown / muteUp, как Home и питание в system/sway.conf):

  ~/.config/slimhub/sway-menu.conf — строки bindsym; файл подключает /etc/slimhub/sway.conf (include),
                                     привязка действует и после перезагрузки.

Лаунчер (`Hold`) считает время: отпустили раньше 650 мс — обычное нажатие, звук включается/выключается;
удержали — окно выбора звука (звук при этом не переключается).
Настройка «Долгое нажатие «Выкл. звук»» выключена — привязка только на нажатие, кнопка работает как раньше.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from slimhub import config, keymap, quitkey
from slimhub.outputs import HOLD_MS, sway_ok, swaymsg

log = logging.getLogger(__name__)

DBUS = ("gdbus call --session --dest io.github.trpromin.slimhub --object-path /io/github/trpromin/slimhub "
        "--method org.freedesktop.Application.ActivateAction")
MUTE_KEYSYMS = {"AudioVolumeMute": "XF86AudioMute"}   # имя в настройках → клавиша sway; остальные не привязываем
KEY_LINE_RE = re.compile(r"^# keysyms: ?(.*)$", re.M)
LONG_LINE_RE = re.compile(r"^# long: ?([01])$", re.M)


def long_on(settings: dict | None) -> bool:
    return (settings or {}).get("outLongMenu", True) is not False


def keysyms(settings: dict | None) -> list[str]:
    """Кнопки «Выкл. звук» из настроек → имена медиаклавиш sway (XF86…, без повторов). Букву «m» sway не привязывает:
    она нужна приложениям для ввода, лаунчер ловит её сам."""
    out = []
    for k in keymap.normalize((settings or {}).get("keys"))["mute"]:
        sym = MUTE_KEYSYMS.get(k)
        if sym and sym not in out:
            out.append(sym)
    return out


def bind_lines(sym: str, long: bool = True) -> list[str]:
    """Действия D-Bus без параметров (`[]`) и без кавычек: привязка, поставленная через `swaymsg` на лету, теряет
    внутренние кавычки (`"[<'F2'>]"` превращалось в перенаправление ввода из файла F2 и кнопка переставала работать)."""
    if not long:    # удержание выключено: обычное переключение звука на нажатие
        return [f"bindsym --no-repeat {sym} exec {DBUS} muteToggle [] {{}} >/dev/null 2>&1 "
                "|| wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"]
    return [f"bindsym --no-repeat {sym} exec {DBUS} muteDown [] {{}} >/dev/null 2>&1 "
            "|| wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
            f"bindsym --release {sym} exec {DBUS} muteUp [] {{}} >/dev/null 2>&1"]


def conf_text(syms: list[str], long: bool = True) -> str:
    head = ("# Создано лаунчером Slimhub (Настройки → Выходы → «Долгое нажатие «Выкл. звук»»).\n"
            "# Не правьте вручную: файл перезаписывается лаунчером.\n"
            f"# keysyms: {' '.join(syms)}\n"
            f"# long: {1 if long else 0}\n")
    return head + "".join(line + "\n" for s in syms for line in bind_lines(s, long))


def conf_path() -> Path:
    return config.config_dir() / "sway-menu.conf"


def saved() -> tuple[list[str], bool | None]:
    """Кнопки и режим из записанного файла. Файл старого вида (кнопки «Меню», без строки long) даёт режим None."""
    try:
        text = conf_path().read_text(encoding="utf-8")
    except OSError:
        return [], None
    m, ml = KEY_LINE_RE.search(text), LONG_LINE_RE.search(text)
    return [s for s in (m.group(1).split() if m else []) if quitkey.KEYSYM_RE.match(s)], (ml.group(1) == "1" if ml else None)


def sync(settings: dict | None) -> dict:
    syms, long = keysyms(settings), long_on(settings)
    old, old_long = saved()
    if syms == old and long == old_long and conf_path().exists():
        return {"ok": True, "keys": syms}
    if sway_ok():
        for s in old:
            swaymsg(f"unbindsym {s}")
            swaymsg(f"unbindsym --release {s}")
        for s in syms:
            for line in bind_lines(s, long):
                rc, msg = swaymsg(line)
                if rc != 0:
                    log.warning("swaymsg %s: %s", line, msg.strip()[:200])
    try:
        quitkey._write(conf_path(), conf_text(syms, long))
    except OSError as e:
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "keys": syms}


class Hold:
    """Отсчёт удержания «Выкл. звук» в лаунчере. Методы вызываются в главном цикле GLib."""

    def __init__(self, glib, on_long, on_short):
        self.GLib = glib
        self.on_long = on_long
        self.on_short = on_short
        self.timer = None
        self.sym = None
        self.long = False

    def down(self, sym: str | None = None) -> None:
        if self.timer:          # повтор нажатия без отпускания
            return
        self.sym, self.long = sym, False
        self.timer = self.GLib.timeout_add(HOLD_MS, self._fire)

    def _fire(self):
        self.timer = None
        self.long = True
        self.on_long()
        return False

    def up(self, sym: str | None = None) -> None:
        if self.timer:          # отпустили раньше срока — обычное нажатие
            self.GLib.source_remove(self.timer)
            self.timer = None
            self.on_short()
        self.long = False


class Picker:
    """Процесс окна выбора звука (python -m slimhub.outputs picker): один; повторное долгое нажатие его закрывает."""
    proc: subprocess.Popen | None = None

    @classmethod
    def toggle(cls) -> None:
        if cls.proc and cls.proc.poll() is None:
            cls.proc.terminate()
            cls.proc = None
            return
        try:
            cls.proc = subprocess.Popen([sys.executable, "-P", "-m", "slimhub.outputs", "picker"], env=os.environ.copy(),
                                        stdin=subprocess.DEVNULL)
        except OSError as e:
            log.warning("окно выбора звука: %s", e)
