"""Кнопка «Закрыть приложение» (Настройки → Пульт и ввод): пульт и клавиатура.

Клавиатура — всегда Win+Q (`bindsym $mod+q kill` в system/sway.conf): закрывает сразу. Кнопку пульта выбирает
пользователь, почти любую (keymap.quit_key_ok): «Назад», «Удалить», Esc, «Меню», медиа- и цветные кнопки, F1–F24…
Она закрывает программу **удержанием** (QUIT_HOLD_MS), а короткое нажатие программа получает как обычно, поэтому
та же кнопка может работать и для своего действия (короткое «Назад» — назад, удержание — закрыть).

Лаунчер клавиш чужих программ не видит, поэтому кнопку привязывает sway — на нажатие и на отпускание; обе привязки
сообщают о себе лаунчеру действием D-Bus (quitDown / quitUp), время считает лаунчер (outputs/menukey.Hold):

  ~/.config/slimhub/sway-keys.conf — строки bindsym; его подключает /etc/slimhub/sway.conf (include), так что
                                     привязка действует и после перезагрузки, ещё до лаунчера.

Отпустили раньше срока — лаунчер возвращает клавишу программе в фокусе (menukey.replay: sway на это время в режиме
slimhub-pass без привязок, клавишу печатает wtype). Удержали — закрывается окно в фокусе, кроме лаунчера (CRITERIA).
Если лаунчер не запущен, D-Bus не отвечает и кнопка сразу передаётся программе (та же замена через wtype).

  keysym(web_key) — имя клавиши sway для браузерного e.key или None
  sync(settings)  — привести привязку в соответствие с settings.json (keys; прежняя опция delHold переносится сюда)
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from slimhub import APP_ID, config, i18n, keymap

log = logging.getLogger(__name__)

QUIT_HOLD_MS = 1500          # сколько держать, чтобы закрыть: дольше, чем долгое нажатие «Выкл. звук» (650 мс)
PASS_MODE = "slimhub-pass"   # режим sway без привязок (system/sway.conf): в нём wtype печатает клавишу программе
DBUS = ("gdbus call --session --dest io.github.trpromin.slimhub --object-path /io/github/trpromin/slimhub "
        "--method org.freedesktop.Application.ActivateAction")

# Браузерное имя кнопки → keysym (xkbcommon). Буквы и цифры не привязываются (keymap.quit_key_ok).
KEYSYMS = {
    "Escape": "Escape", "Delete": "Delete", "Insert": "Insert", "End": "End", "PageUp": "Prior", "PageDown": "Next",
    "BrowserBack": "XF86Back", "GoBack": "XF86Back", "BrowserForward": "XF86Forward", "BrowserRefresh": "XF86Reload",
    "ContextMenu": "Menu",
    "MediaStop": "XF86AudioStop", "MediaPlayPause": "XF86AudioPlay", "MediaPlay": "XF86AudioPlay",
    "MediaPause": "XF86AudioPause", "MediaTrackNext": "XF86AudioNext", "MediaTrackPrevious": "XF86AudioPrev",
    "MediaRewind": "XF86AudioRewind", "MediaFastForward": "XF86AudioForward", "MediaRecord": "XF86AudioRecord",
    "BrowserHome": "XF86HomePage", "BrowserSearch": "XF86Search", "BrowserFavorites": "XF86Favorites",
    "ColorF0Red": "XF86Red", "ColorF1Green": "XF86Green", "ColorF2Yellow": "XF86Yellow", "ColorF3Blue": "XF86Blue",
    "Info": "XF86Info", "Guide": "XF86Guide", "ChannelUp": "XF86ChannelUp", "ChannelDown": "XF86ChannelDown",
    "Eject": "XF86Eject", "LaunchMail": "XF86Mail", "LaunchApplication1": "XF86MyComputer",
    "Pause": "Pause", "PrintScreen": "Print", "ScrollLock": "Scroll_Lock",
}
FKEY_RE = re.compile(r"^F([1-9]|1\d|2[0-4])$")
KEYSYM_RE = re.compile(r"^[A-Za-z0-9_]{1,40}$")
KEY_LINE_RE = re.compile(r"^# keysym: (\S+)$", re.M)
MODE_LINE = "# hold: 1"      # файл нового вида: привязка на удержание (старый закрывал по нажатию)

# Закрывает только окна не лаунчера (критерий с отрицанием); `kill` без критерия закрыл бы и лаунчер
CRITERIA = '[con_id=__focused__ app_id="^(?!%s$).*"]' % re.escape(APP_ID)


def keysym(web_key) -> str | None:
    if not isinstance(web_key, str) or not keymap.quit_key_ok(web_key):
        return None
    sym = KEYSYMS.get(web_key) or (web_key if FKEY_RE.match(web_key) else None)
    return sym if sym and KEYSYM_RE.match(sym) else None


def remote_key(settings: dict | None) -> str | None:
    """Кнопка пульта для «Закрыть приложение». Прежняя опция «Удержание «Удалить»» (delHold) — та же кнопка «Удалить»."""
    s = settings or {}
    keys = keymap.normalize(s.get("keys"))
    k = keys["quit"][0]
    if not k and s.get("delHold"):
        k = next((x for x in keys["del"] if x and keymap.quit_key_ok(x)), None)
    return k


def conf_path() -> Path:
    return config.config_dir() / "sway-keys.conf"


def pass_key(sym: str) -> str:
    """Отдать клавишу программе: sway без привязок, пока wtype её печатает (иначе привязка поймала бы её снова).
    Без «;» и «,»: sway делит по ним строку привязки на отдельные команды."""
    return f"swaymsg mode {PASS_MODE} >/dev/null && (wtype -k {sym} || true) && swaymsg mode default >/dev/null"


def bind_lines(sym: str) -> list[str]:
    """Действия D-Bus без параметров (`[]`) и без кавычек: привязка, поставленная на лету через `swaymsg`, теряет
    внутренние кавычки (см. outputs/menukey.bind_lines)."""
    return [f"bindsym --no-repeat --no-warn {sym} exec {DBUS} quitDown [] {{}} >/dev/null 2>&1 || ({pass_key(sym)})",
            f"bindsym --release --no-warn {sym} exec {DBUS} quitUp [] {{}} >/dev/null 2>&1"]


def conf_text(sym: str | None) -> str:
    head = ("# Создано лаунчером Slimhub (Настройки → Пульт и ввод → «Закрыть приложение»).\n"
            "# Не правьте вручную: файл перезаписывается при смене кнопки в лаунчере.\n")
    if not sym:
        return head
    return head + f"# keysym: {sym}\n{MODE_LINE}\n" + "".join(line + "\n" for line in bind_lines(sym))


def saved() -> tuple[str | None, bool]:
    """(кнопка, файл нового вида). Старый файл (закрытие по нажатию) нужно переписать, даже если кнопка та же."""
    try:
        text = conf_path().read_text(encoding="utf-8")
    except OSError:
        return None, False
    m = KEY_LINE_RE.search(text)
    sym = m.group(1) if m and KEYSYM_RE.match(m.group(1)) else None
    return sym, MODE_LINE in text.splitlines()


def saved_keysym() -> str | None:
    return saved()[0]


def _sway_ok() -> bool:
    return bool(os.environ.get("SWAYSOCK")) and shutil.which("swaymsg") is not None


def _swaymsg(cmd: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["swaymsg", cmd], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return p.returncode, (p.stderr or p.stdout)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def sync(settings: dict | None) -> dict:
    """Привязка кнопки пульта «Закрыть приложение» → sway и файл. Возвращает {ok, key?, error?}; ничего не меняет,
    если кнопка не изменилась."""
    web = remote_key(settings)
    sym = keysym(web) if web else None
    err = i18n.t("quitkey.err_unsupported") if web and not sym else None
    old, fresh = saved()
    if sym == old and (fresh or not sym) and err is None:
        return {"ok": True, "key": sym}
    if _sway_ok():
        if old:
            _swaymsg(f"unbindsym {old}")
            _swaymsg(f"unbindsym --release {old}")
        for line in bind_lines(sym) if sym else []:
            rc, msg = _swaymsg(line)
            if rc != 0:
                log.warning("swaymsg %s: %s", line, msg.strip()[:200])
                _swaymsg(f"unbindsym {sym}")
                _swaymsg(f"unbindsym --release {sym}")
                sym, err = None, i18n.t("quitkey.err_sway", reason=msg.strip()[:160] or "?")
                break
    try:
        _write(conf_path(), conf_text(sym))
    except OSError as e:
        return {"ok": False, "error": i18n.t("quitkey.err_save", reason=str(e)[:160])}
    return {"ok": err is None, "key": sym, **({"error": err} if err else {})}
