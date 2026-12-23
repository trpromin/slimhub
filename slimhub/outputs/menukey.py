"""Удержание кнопки «Выключить звук» в любом приложении: окно быстрого выбора выхода звука.

Лаунчер не видит клавиш чужих программ, поэтому кнопки «Выкл. звук» (Настройки → Кнопки, обе: пульт и клавиатура,
только медиаклавиши XF86…, а не буква «m») привязывает sway — на нажатие и на отпускание. Обе привязки сообщают о себе
лаунчеру действием D-Bus (muteDown / muteUp, как Home и питание в system/sway.conf):

  ~/.config/slimhub/sway-menu.conf — строки bindsym; файл подключает /etc/slimhub/sway.conf (include),
                                     привязка действует и после перезагрузки.

Лаунчер (`Hold`) считает время: отпустили раньше 650 мс — обычное нажатие, звук включается/выключается;
удержали — окно выбора звука (звук при этом не переключается).
Настройка «Долгое нажатие «Выкл. звук»» выключена — привязка только на нажатие, кнопка работает как раньше.

Так же устроено удержание кнопки «Удалить» (Настройки → Кнопки → «Закрытие программ», по умолчанию выключено): привязки
delDown0/delUp0 и delDown1/delUp1 (по слоту кнопки — пульт и клавиатура). Отпустили раньше 1,5 с — клавишу получает
программа в фокусе (sway на это время в режиме slimhub-pass без привязок, клавишу печатает wtype); удержали — закрывается
окно в фокусе, кроме лаунчера (как «Закрыть приложение», quitkey.CRITERIA).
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
PASS_MODE = "slimhub-pass"
DEL_HOLD_MS = 1500                                   # закрыть программу удержанием «Удалить»: дольше, чем выбор звука
KEY_LINE_RE = re.compile(r"^# keysyms: ?(.*)$", re.M)
DEL_LINE_RE = re.compile(r"^# delkeys: ?(.*)$", re.M)
LONG_LINE_RE = re.compile(r"^# long: ?([01])$", re.M)


def del_on(settings: dict | None) -> bool:
    return bool((settings or {}).get("delHold"))


def delkeys(settings: dict | None) -> list[tuple[int, str]]:
    """Кнопки «Удалить» (слот 0 — пульт, слот 1 — клавиатура) → [(слот, клавиша sway)]. Пусто, пока опция выключена.
    Backspace не привязывается: удержание в поле ввода стирает текст, а не закрывает программу."""
    if not del_on(settings):
        return []
    out = []
    for slot, k in enumerate(keymap.normalize((settings or {}).get("keys"))["del"]):
        sym = "Delete" if k == "Delete" else quitkey.keysym(k) if k else None
        if sym and all(sym != x[1] for x in out):
            out.append((slot, sym))
    return out


def del_lines(slot: int, sym: str) -> list[str]:
    return [f"bindsym --no-repeat {sym} exec {DBUS} delDown{slot} [] {{}} >/dev/null 2>&1",
            f"bindsym --release {sym} exec {DBUS} delUp{slot} [] {{}} >/dev/null 2>&1"]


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


def conf_text(syms: list[str], long: bool = True, dels: list[tuple[int, str]] | None = None) -> str:
    dels = dels or []
    head = ("# Создано лаунчером Slimhub (Настройки → Выходы → «Долгое нажатие «Выкл. звук»», Кнопки → «Закрытие программ»).\n"
            "# Не правьте вручную: файл перезаписывается лаунчером.\n"
            f"# keysyms: {' '.join(syms)}\n"
            f"# long: {1 if long else 0}\n"
            f"# delkeys: {' '.join(f'{i}:{s}' for i, s in dels)}\n")
    return (head + "".join(line + "\n" for s in syms for line in bind_lines(s, long))
            + "".join(line + "\n" for i, s in dels for line in del_lines(i, s)))


def conf_path() -> Path:
    return config.config_dir() / "sway-menu.conf"


def saved() -> tuple[list[str], bool | None, list[tuple[int, str]]]:
    """Кнопки, режим и кнопки «Удалить» из записанного файла. Файл старого вида (без строки long) даёт режим None."""
    try:
        text = conf_path().read_text(encoding="utf-8")
    except OSError:
        return [], None, []
    m, ml, md = KEY_LINE_RE.search(text), LONG_LINE_RE.search(text), DEL_LINE_RE.search(text)
    dels = []
    for part in (md.group(1).split() if md else []):
        slot, _, sym = part.partition(":")
        if slot in ("0", "1") and quitkey.KEYSYM_RE.match(sym):
            dels.append((int(slot), sym))
    return ([s for s in (m.group(1).split() if m else []) if quitkey.KEYSYM_RE.match(s)],
            (ml.group(1) == "1" if ml else None), dels)


def sync(settings: dict | None) -> dict:
    syms, long, dels = keysyms(settings), long_on(settings), delkeys(settings)
    old, old_long, old_dels = saved()
    if syms == old and long == old_long and dels == old_dels and conf_path().exists():
        return {"ok": True, "keys": syms}
    if sway_ok():
        for s in old + [x[1] for x in old_dels]:
            swaymsg(f"unbindsym {s}")
            swaymsg(f"unbindsym --release {s}")
        lines = [ln for s in syms for ln in bind_lines(s, long)] + [ln for i, s in dels for ln in del_lines(i, s)]
        for line in lines:
            rc, msg = swaymsg(line)
            if rc != 0:
                log.warning("swaymsg %s: %s", line, msg.strip()[:200])
    try:
        quitkey._write(conf_path(), conf_text(syms, long, dels))
    except OSError as e:
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "keys": syms, "del": [x[1] for x in dels]}


def replay(sym: str) -> None:
    """Короткое нажатие «Удалить»: вернуть клавишу программе в фокусе. Пока wtype печатает, sway в режиме без привязок."""
    if not sway_ok() or not shutil.which("wtype"):
        log.warning("wtype не найден: короткое нажатие «Удалить» не передано программе")
        return
    swaymsg(f"mode {PASS_MODE}")
    try:
        subprocess.run(["wtype", "-k", sym], timeout=3, stdin=subprocess.DEVNULL, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("wtype: %s", e)
    finally:
        swaymsg("mode default")


def close_focused() -> None:
    """Удержали «Удалить»: закрыть окно в фокусе (программу или киоск). Лаунчер критерий не затрагивает."""
    if sway_ok():
        rc, msg = swaymsg(f"{quitkey.CRITERIA} kill")
        if rc != 0:
            log.warning("закрытие окна: %s", msg.strip()[:200])


def close_focused_async() -> None:
    threading.Thread(target=close_focused, daemon=True).start()


def replay_async(sym: str) -> None:
    threading.Thread(target=replay, args=(sym,), daemon=True).start()


class Hold:
    """Отсчёт удержания кнопки в лаунчере (звук, «Удалить»). Методы вызываются в главном цикле GLib."""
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
