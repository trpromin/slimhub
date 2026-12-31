"""Кнопки пульта «Пуск/пауза» и перемотки управляют музыкой из любой программы.

Чужих клавиш «Музыка» не видит, поэтому их привязывает sway — но только пока они действительно её: музыка играет или
недавно поставлена на паузу (service.held) и программа в фокусе не распоряжается ими сама (OWN). В остальное время
привязок нет, и кнопки достаются программе, как обычно. Так что видео в браузере, которое прервало музыку, дальше
управляется этими же кнопками, а в самой «Музыке» и на главном экране лаунчера работают их собственные обработчики.

Привязываются только мультимедийные клавиши XF86Audio…: стандартные и выбранные в Настройки → Пульт и ввод (пуск/пауза,
перемотка). Буквы и F-клавиши не трогаем: программам они нужны. Кнопка «Закрыть приложение» (quitkey.py) остаётся за ней.
Команда идёт в «Музыку» действием D-Bus; не ответила (упала) — клавишу получает программа в фокусе.
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading

from slimhub import APP_ID, keymap, quitkey

from . import remote

log = logging.getLogger(__name__)

# Окна, которым эти кнопки нужны самим: лаунчер и «Музыка» управляют музыкой без sway, в плеере mpv — фильм,
# в «Фотографиях» — слайдшоу и соседний альбом (если там не включена «Музыка поверх фото»).
PHOTOS_ID = APP_ID + ".photos"
OWN = {APP_ID, remote.MUSIC_ID, PHOTOS_ID, APP_ID + ".tv", "mpv"}
ACTS = {"play": "toggle", "rewind": "prev", "forward": "next"}


def bindings(settings: dict | None, skip: str | None = None) -> dict[str, str]:
    """keysym → действие «Музыки»."""
    out = {k: v for k, v in remote.MEDIA.items() if k.startswith("XF86")}
    keys = keymap.normalize((settings or {}).get("keys"))
    for act, cmd in ACTS.items():
        for k in keys[act]:
            sym = quitkey.KEYSYMS.get(k) if k else None
            if sym and sym.startswith("XF86Audio"):
                out[sym] = cmd
    out.pop(skip, None)
    return out


def bind_line(sym: str, action: str) -> str:
    return (f"bindsym --no-repeat --no-warn {sym} exec touch $XDG_RUNTIME_DIR/{remote.STAMP} && {' '.join(remote.argv(action))} >/dev/null 2>&1 "
            f"|| ({quitkey.pass_key(sym)})")


def focused_app(tree) -> str:
    """app_id окна в фокусе (у программ X11 — класс); пустой стол — ''."""
    if not isinstance(tree, dict):
        return ""
    if tree.get("focused"):
        return tree.get("app_id") or (tree.get("window_properties") or {}).get("class") or ""
    for n in (tree.get("nodes") or []) + (tree.get("floating_nodes") or []):
        r = focused_app(n)
        if r:
            return r
    return ""


class MediaKeys:
    def __init__(self, settings=lambda: None, run=None):
        self.settings = settings
        self.run = run or quitkey._swaymsg
        self.lock = threading.Lock()
        self.held = False
        self.app = ""
        self.bound: dict[str, str] = {}
        self.watcher: subprocess.Popen | None = None
        self.closed = False

    def hold(self, on: bool):
        """Музыка взяла или отпустила кнопки."""
        if on and self.watcher is None and not self.closed and quitkey._sway_ok():
            self._watch()
        with self.lock:
            self.held = on
            self._sync()

    def focus(self, app: str):
        with self.lock:
            self.app = app
            self._sync()

    def resync(self):
        """Сменилась настройка «Музыка поверх фото»."""
        with self.lock:
            self._sync()

    def _sync(self):
        own = self.app in OWN and not (self.app == PHOTOS_ID and remote.music_over_photos())
        want = bindings(self.settings(), quitkey.saved_keysym()) if self.held and not own else {}
        if want == self.bound:
            return
        for sym in self.bound:
            self.run(f"unbindsym {sym}")
        for sym, action in want.items():
            rc, msg = self.run(bind_line(sym, action))
            if rc != 0:
                log.warning("sway: %s: %s", sym, msg.strip()[:160])
        self.bound = want

    # ---------- фокус ----------
    def _watch(self):
        try:
            self.watcher = subprocess.Popen(["swaymsg", "-m", "-r", "-t", "subscribe", '["window","workspace"]'],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError as e:
            log.warning("sway: %s", e)
            return
        self._ask()
        threading.Thread(target=self._read, args=(self.watcher,), daemon=True, name="music-keys").start()

    def _ask(self):
        try:
            out = subprocess.run(["swaymsg", "-r", "-t", "get_tree"], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
            app = focused_app(json.loads(out.stdout))
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            log.debug("фокус: %s", e)
            return
        if app != self.app:
            self.focus(app)

    def _read(self, p: subprocess.Popen):
        for line in p.stdout:
            try:
                if json.loads(line).get("change") in ("focus", "close", "empty"):
                    self._ask()
            except ValueError:
                continue
        p.wait()
        self.watcher = None

    def close(self):
        self.closed = True
        self.hold(False)
        if self.watcher is not None:
            self.watcher.terminate()


def release():
    """Снять привязки за «Музыку», которая закрылась не сама (зовёт лаунчер)."""
    if quitkey._sway_ok() and shutil.which("swaymsg"):
        for sym in remote.MEDIA:
            if sym.startswith("XF86") and sym != quitkey.saved_keysym():
                quitkey._swaymsg(f"unbindsym {sym}")
