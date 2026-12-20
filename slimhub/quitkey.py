"""Кнопка «Закрыть приложение» (Настройки → Управление): пульт и клавиатура.

Клавиатура — всегда Win+Q (`bindsym $mod+q kill` в system/sway.conf). Кнопку пульта выбирает пользователь; закрывать
окна умеет только sway, а лаунчер клавиши чужих программ не видит, поэтому здесь для неё делается привязка sway:

  ~/.config/slimhub/sway-keys.conf   — одна строка bindsym; её подключает /etc/slimhub/sway.conf (include),
                                       так что привязка действует и после перезагрузки, ещё до лаунчера.

Привязка применяется сразу (`swaymsg unbindsym … ; bindsym …`). Окно лаунчера не закрывается: критерий
`app_id` исключает его, нажатие на главном экране ничего не делает.

  keysym(web_key) — имя клавиши sway для браузерного e.key или None
  sync(keys)      — привести привязку в соответствие с настройкой keys из settings.json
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

# Браузерное имя кнопки → keysym (xkbcommon). Буквы и цифры не привязываются: такая привязка сломала бы набор текста.
KEYSYMS = {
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

# Закрывает только окна не лаунчера (критерий с отрицанием); `kill` без критерия закрыл бы и лаунчер
CRITERIA = '[con_id=__focused__ app_id="^(?!%s$).*"]' % re.escape(APP_ID)


def keysym(web_key) -> str | None:
    if not isinstance(web_key, str) or not keymap.quit_key_ok(web_key):
        return None
    sym = KEYSYMS.get(web_key) or (web_key if FKEY_RE.match(web_key) else None)
    return sym if sym and KEYSYM_RE.match(sym) else None


def conf_path() -> Path:
    return config.config_dir() / "sway-keys.conf"


def bind_command(sym: str) -> str:
    return f"bindsym --no-repeat {sym} {CRITERIA} kill"


def conf_text(sym: str | None) -> str:
    head = ("# Создано лаунчером Slimhub (Настройки → Управление → «Закрыть приложение»).\n"
            "# Не правьте вручную: файл перезаписывается при смене кнопки в лаунчере.\n")
    if not sym:
        return head
    return head + f"# keysym: {sym}\n{bind_command(sym)}\n"


def saved_keysym() -> str | None:
    try:
        m = KEY_LINE_RE.search(conf_path().read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1) if m and KEYSYM_RE.match(m.group(1)) else None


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


def sync(keys_setting) -> dict:
    """Привязка кнопки пульта «Закрыть приложение» → sway и файл. Возвращает {ok, key?, error?}; ничего не меняет,
    если кнопка не изменилась."""
    web = keymap.normalize(keys_setting)["quit"][0]
    sym = keysym(web) if web else None
    if web and not sym:
        err = i18n.t("quitkey.err_unsupported")
    else:
        err = None
    old = saved_keysym()
    if sym == old and err is None:
        return {"ok": True, "key": sym}
    if _sway_ok():
        if old:
            _swaymsg(f"unbindsym {old}")
        if sym:
            rc, msg = _swaymsg(bind_command(sym))
            if rc != 0:
                log.warning("swaymsg bindsym %s: %s", sym, msg.strip())
                sym, err = None, i18n.t("quitkey.err_sway", reason=msg.strip()[:160] or "?")
    try:
        _write(conf_path(), conf_text(sym))
    except OSError as e:
        return {"ok": False, "error": i18n.t("quitkey.err_save", reason=str(e)[:160])}
    return {"ok": err is None, "key": sym, **({"error": err} if err else {})}
