"""Долгое нажатие «Меню» в любом приложении: окно выбора выхода звука.

Лаунчер не видит клавиш чужих программ, поэтому кнопки «Меню» (Настройки → Управление, обе: пульт и клавиатура)
привязывает sway — на нажатие и на отпускание. Обе привязки сообщают о себе лаунчеру действием D-Bus
(menuDown / menuUp, как Home и питание в system/sway.conf):

  ~/.config/slimhub/sway-menu.conf — строки bindsym; файл подключает /etc/slimhub/sway.conf (include),
                                     привязка действует и после перезагрузки.

Лаунчер (`Hold`) считает время: отпустили раньше 650 мс — обычное нажатие, оно возвращается программе в фокусе
(sway на это время в режиме slimhub-pass без привязок, клавишу печатает wtype); удержали — окно выбора звука.
Настройка «Долгое нажатие «Меню»» выключена — файл без привязок, кнопка работает как раньше.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from slimhub import config, keymap, quitkey
from slimhub.outputs import HOLD_MS, sway_ok, swaymsg

log = logging.getLogger(__name__)

PASS_MODE = "slimhub-pass"
DBUS = ("gdbus call --session --dest io.github.trpromin.slimhub --object-path /io/github/trpromin/slimhub "
        "--method org.freedesktop.Application.ActivateAction")
KEY_LINE_RE = re.compile(r"^# keysyms: ?(.*)$", re.M)


def keysyms(settings: dict | None) -> list[str]:
    """Кнопки «Меню» из настроек → имена клавиш sway (без повторов). Выключено — пустой список."""
    st = settings or {}
    if st.get("outLongMenu", True) is False:
        return []
    out = []
    for k in keymap.normalize(st.get("keys"))["menu"]:
        sym = quitkey.keysym(k) if k else None
        if sym and sym not in out:
            out.append(sym)
    return out


def bind_lines(sym: str) -> list[str]:
    return [f"bindsym --no-repeat {sym} exec {DBUS} menuDown \"[<'{sym}'>]\" {{}}",
            f"bindsym --release {sym} exec {DBUS} menuUp \"[<'{sym}'>]\" {{}}"]


def conf_text(syms: list[str]) -> str:
    head = ("# Создано лаунчером Slimhub (Настройки → Выходы → «Долгое нажатие «Меню»»).\n"
            "# Не правьте вручную: файл перезаписывается лаунчером.\n"
            f"# keysyms: {' '.join(syms)}\n")
    return head + "".join(line + "\n" for s in syms for line in bind_lines(s))


def conf_path() -> Path:
    return config.config_dir() / "sway-menu.conf"


def saved() -> list[str]:
    try:
        m = KEY_LINE_RE.search(conf_path().read_text(encoding="utf-8"))
    except OSError:
        return []
    return [s for s in (m.group(1).split() if m else []) if quitkey.KEYSYM_RE.match(s)]


def sync(settings: dict | None) -> dict:
    syms = keysyms(settings)
    old = saved()
    if syms == old and conf_path().exists():
        return {"ok": True, "keys": syms}
    if sway_ok():
        for s in old:
            swaymsg(f"unbindsym {s}")
            swaymsg(f"unbindsym --release {s}")
        for s in syms:
            for line in bind_lines(s):
                rc, msg = swaymsg(line)
                if rc != 0:
                    log.warning("swaymsg %s: %s", line, msg.strip()[:200])
    try:
        quitkey._write(conf_path(), conf_text(syms))
    except OSError as e:
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "keys": syms}


def replay(sym: str) -> None:
    """Короткое нажатие: вернуть клавишу программе в фокусе. Пока wtype печатает, sway в режиме без привязок."""
    if not sway_ok() or not shutil.which("wtype"):
        log.warning("wtype не найден: короткое нажатие «Меню» не передано программе")
        return
    swaymsg(f"mode {PASS_MODE}")
    try:
        subprocess.run(["wtype", "-k", sym], timeout=3, stdin=subprocess.DEVNULL, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("wtype: %s", e)
    finally:
        swaymsg("mode default")


class Hold:
    """Отсчёт удержания «Меню» в лаунчере. Методы вызываются в главном цикле GLib."""

    def __init__(self, glib, on_long):
        self.GLib = glib
        self.on_long = on_long
        self.timer = None
        self.sym = None
        self.long = False

    def down(self, sym: str) -> None:
        if self.timer:          # повтор нажатия без отпускания
            return
        self.sym, self.long = sym, False
        self.timer = self.GLib.timeout_add(HOLD_MS, self._fire)

    def _fire(self):
        self.timer = None
        self.long = True
        self.on_long()
        return False

    def up(self, sym: str) -> None:
        if self.timer:
            self.GLib.source_remove(self.timer)
            self.timer = None
            threading.Thread(target=replay, args=(sym or self.sym,), daemon=True).start()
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
