"""Удержание кнопки «Выключить звук» в любом приложении: окно быстрого выбора выхода звука.

Лаунчер не видит клавиш чужих программ, поэтому кнопки «Выкл. звук» (Настройки → Пульт и ввод, обе: пульт и клавиатура,
только медиаклавиши XF86…, а не буква «m») привязывает sway — на нажатие и на отпускание. Обе привязки сообщают о себе
лаунчеру действием D-Bus (muteDown / muteUp, как Home и питание в system/sway.conf):

  ~/.config/slimhub/sway-menu.conf — строки bindsym; файл подключает /etc/slimhub/sway.conf (include),
                                     привязка действует и после перезагрузки.

Лаунчер (`Hold`) считает время: отпустили раньше 650 мс — обычное нажатие, звук включается/выключается;
удержали — окно выбора звука (звук при этом не переключается).
Настройка «Долгое нажатие «Выкл. звук»» выключена — привязка только на нажатие, кнопка работает как раньше.

Тем же отсчётом (Hold) и функциями replay / close_focused пользуется кнопка пульта «Закрыть приложение» (quitkey.py):
отпустили раньше срока — клавишу получает программа, удержали — окно в фокусе закрывается.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from slimhub import config, keymap, quitkey
from slimhub.outputs import HOLD_MS, sway_ok, swaymsg

log = logging.getLogger(__name__)

DBUS = ("gdbus call --session --dest io.github.trpromin.slimhub --object-path /io/github/trpromin/slimhub "
        "--method org.freedesktop.Application.ActivateAction")
MUTE_KEYSYMS = {"AudioVolumeMute": "XF86AudioMute"}   # имя в настройках → клавиша sway; остальные не привязываем
PASS_MODE = quitkey.PASS_MODE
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
    внутренние кавычки (`"[<'F2'>]"` превращалось в перенаправление ввода из файла F2 и кнопка переставала работать).
    `--no-warn`: файл намеренно перекрывает привязку из /etc/slimhub/sway.conf, без флага sway при запуске
    показывает над окнами swaynag «There are errors in your config file» (Overwriting binding)."""
    if not long:    # удержание выключено: обычное переключение звука на нажатие
        return [f"bindsym --no-repeat --no-warn {sym} exec {DBUS} muteToggle [] {{}} >/dev/null 2>&1 "
                "|| wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"]
    return [f"bindsym --no-repeat --no-warn {sym} exec {DBUS} muteDown [] {{}} >/dev/null 2>&1 "
            "|| wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
            f"bindsym --release --no-warn {sym} exec {DBUS} muteUp [] {{}} >/dev/null 2>&1"]


def conf_text(syms: list[str], long: bool = True) -> str:
    head = ("# Создано лаунчером Slimhub (Настройки → Изображение и звук → «Долгое нажатие «Выкл. звук»»).\n"
            "# Не правьте вручную: файл перезаписывается лаунчером.\n"
            f"# keysyms: {' '.join(syms)}\n"
            f"# long: {1 if long else 0}\n")
    return head + "".join(line + "\n" for s in syms for line in bind_lines(s, long))


def conf_path() -> Path:
    return config.config_dir() / "sway-menu.conf"


DEL_LINE_RE = re.compile(r"^# delkeys: ?(.*)$", re.M)     # прежние привязки «Удалить» (теперь это quitkey.py)


def saved() -> tuple[list[str], bool | None, list[str]]:
    """Кнопки, режим и прежние кнопки «Удалить» из записанного файла. Файл старого вида (без строки long) — режим None."""
    try:
        text = conf_path().read_text(encoding="utf-8")
    except OSError:
        return [], None, []
    m, ml, md = KEY_LINE_RE.search(text), LONG_LINE_RE.search(text), DEL_LINE_RE.search(text)
    dels = [p.partition(":")[2] for p in (md.group(1).split() if md else [])]
    return ([s for s in (m.group(1).split() if m else []) if quitkey.KEYSYM_RE.match(s)],
            (ml.group(1) == "1" if ml else None), [s for s in dels if quitkey.KEYSYM_RE.match(s)])


def sync(settings: dict | None) -> dict:
    syms, long = keysyms(settings), long_on(settings)
    old, old_long, old_dels = saved()
    if syms == old and long == old_long and not old_dels and conf_path().exists():
        return {"ok": True, "keys": syms}
    if sway_ok():
        for s in old + old_dels:
            swaymsg(f"unbindsym {s}")
            swaymsg(f"unbindsym --release {s}")
        for line in [ln for s in syms for ln in bind_lines(s, long)]:
            rc, msg = swaymsg(line)
            if rc != 0:
                log.warning("swaymsg %s: %s", line, msg.strip()[:200])
    try:
        quitkey._write(conf_path(), conf_text(syms, long))
    except OSError as e:
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "keys": syms}


def replay(sym: str) -> None:
    """Короткое нажатие кнопки «Закрыть приложение»: вернуть клавишу программе в фокусе. Пока wtype печатает, sway в
    режиме без привязок."""
    if not sway_ok() or not shutil.which("wtype"):
        log.warning("wtype не найден: короткое нажатие не передано программе")
        return
    swaymsg(f"mode {PASS_MODE}")
    try:
        subprocess.run(["wtype", "-k", sym], timeout=3, stdin=subprocess.DEVNULL, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("wtype: %s", e)
    finally:
        swaymsg("mode default")


def close_focused() -> None:
    """Удержали «Закрыть приложение»: закрыть окно в фокусе (программу или киоск). Лаунчер критерий не затрагивает."""
    if sway_ok():
        rc, msg = swaymsg(f"{quitkey.CRITERIA} kill")
        if rc != 0:
            log.warning("закрытие окна: %s", msg.strip()[:200])


def close_focused_async() -> None:
    threading.Thread(target=close_focused, daemon=True).start()


def replay_async(sym: str) -> None:
    threading.Thread(target=replay, args=(sym,), daemon=True).start()


class Hold:
    """Отсчёт удержания кнопки в лаунчере («Выкл. звук», «Закрыть приложение»). Методы вызываются в главном цикле GLib."""
    LATE_S = 0.25      # «отпускание», пришедшее раньше своего «нажатия» (sway запускает два gdbus без порядка)

    def __init__(self, glib, on_long, on_short, ms: int = HOLD_MS):
        self.GLib = glib
        self.on_long = on_long
        self.on_short = on_short
        self.ms = ms
        self.timer = None
        self.sym = None
        self.long = False
        self.orphan_up = 0.0

    def down(self, sym: str | None = None) -> None:
        if self.timer:          # повтор нажатия без отпускания
            return
        if time.monotonic() - self.orphan_up < self.LATE_S:   # быстрое касание: «отпускание» уже пришло — не считаем
            self.orphan_up = 0.0
            self.on_short()
            return
        self.sym, self.long = sym, False
        self.timer = self.GLib.timeout_add(self.ms, self._fire)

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
        elif not self.long:
            self.orphan_up = time.monotonic()
        self.long = False


class Picker:
    """Процесс окна выбора звука (python -m slimhub.outputs picker): один; повторное долгое нажатие его закрывает."""
    proc: subprocess.Popen | None = None
    ARGS = ("slimhub.outputs", "picker")
    WHAT = "окно выбора звука"

    @classmethod
    def toggle(cls) -> None:
        if cls.proc and cls.proc.poll() is None:
            cls.proc.terminate()
            cls.proc = None
            return
        try:
            cls.proc = subprocess.Popen([sys.executable, "-P", "-m", *cls.ARGS], env=os.environ.copy(),
                                        stdin=subprocess.DEVNULL)
        except OSError as e:
            log.warning("%s: %s", cls.WHAT, e)


class VpnPicker(Picker):
    """Быстрое меню VPN (python -m slimhub.vpnpick): долгое «Меню» в киоске и плеере."""
    proc: subprocess.Popen | None = None
    ARGS = ("slimhub.vpnpick",)
    WHAT = "быстрое меню VPN"
    opened = 0.0
    GUARD_S = 1.5       # повторный вызов сразу после открытия (повтор клавиши в киоске или плеере) меню не закрывает

    @classmethod
    def toggle(cls) -> None:
        if cls.proc and cls.proc.poll() is None and time.monotonic() - cls.opened < cls.GUARD_S:
            return
        super().toggle()
        if cls.proc:
            cls.opened = time.monotonic()
