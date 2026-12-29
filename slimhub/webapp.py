"""Отдельное окно без панелей для URL-ярлыков в режиме «Отдельное окно».

    python3 -m slimhub.webapp --title "Home Assistant" http://localhost:8123

Куки и вход сохраняются в ~/.local/share/slimhub/webapp. Самоподписанные сертификаты
принимаются только для адресов домашней сети (localhost, 192.168.x.x, 10.x, 172.16–31.x, *.local, *.lan).

Пуск/пауза и треки (кнопки «Пуск/пауза», «Перемотка назад/вперёд» из Управления и мультимедийные кнопки пульта)
управляют плеером сайта — kioskmedia.js (Яндекс Музыка, Spotify и сайты с Media Session).

Масштаб страниц (по умолчанию 175 %) и управление с пульта (стрелки по ссылкам и кнопкам, OK — нажать) —
config.json → kiosk.zoom, kiosk.remote.

«Назад» (кнопки из Настройки → Пульт и ввод, а также Esc и «Назад» пульта, пока они не отданы другому действию):
предыдущая страница, а с первой — на главный экран; окно остаётся в фоне. Backspace и буквы «назад» здесь не
работают, даже если назначены: они нужны для набора текста на страницах.

Удержание «Меню» (кнопки из Настройки → Пульт и ввод) — быстрое меню избранных мест VPN поверх окна (лаунчер открывает
его по действию D-Bus vpnPicker, slimhub/vpnpick.py). Короткое нажатие странице не передаётся, как и раньше
(у WebKit на ней только контекстное меню).

--preload <ключ> — скрытый старт («Улучшение быстродействия», preload.py): страница грузится без звука, окно
появляется по SIGUSR1 от лаунчера, когда нажат ярлык.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from slimhub import webkitenv  # noqa: E402

webkitenv.apply()    # без параллельной сборки мусора JavaScriptCore: иначе окно WebKit встаёт намертво (webkitenv.py)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, keymap, preload, watchdog  # noqa: E402
from slimhub.warm import is_local_host  # noqa: E402
from slimhub.config import cache_dir, data_dir, load_config, load_settings  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.cinema import themes  # noqa: E402


NAV_JS = Path(__file__).with_name("kiosknav.js")
MEDIA_JS = Path(__file__).with_name("kioskmedia.js")
MENU_REARM_S = 2.0   # после срабатывания удержание снова работает через столько (или после отпускания)
MENU_HOLD_MS = 650   # удержание «Меню» — быстрое меню VPN (как в плеере, slimhub-osc.lua, и долгое «Выкл. звук»)

# Имя клавиши GDK → e.key браузера (как их хранит «Управление»)
GDK_TO_WEB = {"Escape": "Escape", "Back": "BrowserBack", "BackSpace": "Backspace", "Delete": "Delete",
              "Menu": "ContextMenu", "Home": "Home", "XF86Back": "BrowserBack",
              # мультимедийные клавиши: GTK называет их без приставки XF86 (AudioPlay, AudioNext…)
              "AudioPlay": "MediaPlayPause", "AudioPause": "MediaPause", "AudioStop": "MediaStop",
              "AudioNext": "MediaTrackNext", "AudioPrev": "MediaTrackPrevious",
              "AudioRewind": "MediaRewind", "AudioForward": "MediaFastForward"}


def media_keys(settings: dict | None) -> dict[str, str]:
    """e.key → команда плеера сайта (toggle / next / prev): кнопки «Пуск/пауза», «Перемотка назад/вперёд»
    из Управления и мультимедийные кнопки пульта. Буквы не берём: они нужны для набора текста."""
    keys = keymap.normalize((settings or {}).get("keys"))
    out = {"MediaPlayPause": "toggle", "MediaPlay": "toggle", "MediaPause": "toggle",
           "MediaTrackNext": "next", "MediaTrackPrevious": "prev"}
    for act, cmd in (("play", "toggle"), ("forward", "next"), ("rewind", "prev")):
        for k in keys[act]:
            if k and len(k) > 1:
                out[k] = cmd
    return out


def back_keys(settings: dict | None) -> set[str]:
    """Кнопки «назад» для окна: назначенные + Esc и «Назад» пульта, пока они не у другого действия; без Backspace и букв."""
    keys = keymap.normalize((settings or {}).get("keys"))
    held = {k for a, v in keys.items() if a != "back" for k in v if k}
    out = {k for k in keys["back"] if k} | {k for k in ("Escape", "BrowserBack") if k not in held}
    return {k for k in out if k != "Backspace" and len(k) > 1}


def menu_keys(settings: dict | None) -> set[str]:
    """Кнопки «Меню» (e.key) для удержания; буквы не берём — они нужны для набора текста."""
    keys = keymap.normalize((settings or {}).get("keys"))
    return {k for k in keys["menu"] if k and len(k) > 1} | {"ContextMenu"}


def _activate(action: str) -> None:
    """Действие лаунчера через D-Bus (как Home из sway), без ожидания ответа."""
    if shutil.which("gdbus"):
        subprocess.Popen(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                          "--method", "org.freedesktop.Application.ActivateAction", action, "[]", "{}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def go_home():
    """К лаунчеру (стол 1), как Home: окно остаётся в фоне."""
    if shutil.which("swaymsg"):
        subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
    if shutil.which("gdbus"):
        subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                        "--method", "org.freedesktop.Application.ActivateAction", "home", "[]", "{}"],
                       capture_output=True, timeout=5)


class WebApp(Gtk.Application):
    def __init__(self, url: str, title: str, windowed: bool, preload_key: str | None = None):
        super().__init__(application_id=APP_ID + ".webapp", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.url, self.title, self.windowed = url, title, windowed
        self.preload_key = preload_key
        self.hidden = None      # скрытый старт (preload.HiddenStart), пока окно не показано

    def do_activate(self):
        session = WebKit.NetworkSession.new(str(data_dir() / "webapp"), str(cache_dir() / "webapp"))
        session.get_cookie_manager().set_persistent_storage(
            str(data_dir() / "webapp" / "cookies.sqlite"), WebKit.CookiePersistentStorage.SQLITE)
        view = WebKit.WebView(network_session=session)
        settings, kiosk = load_settings() or {}, load_config().get("kiosk") or {}
        try:
            view.set_zoom_level(min(3.0, max(0.5, float(kiosk.get("zoom", 1.75)))))   # масштаб страниц, 1.75 = 175 %
        except (TypeError, ValueError):
            view.set_zoom_level(1.75)
        if kiosk.get("remote", True):
            # Удержание OK на странице (kiosknav.js) — быстрое меню VPN лаунчера
            ucm0 = view.get_user_content_manager()
            ucm0.connect("script-message-received::slimhub", self.on_page_message)
            ucm0.register_script_message_handler("slimhub", None)
            # Управление с пульта (kiosknav.js): стрелки ходят по ссылкам, кнопкам и полям, OK нажимает;
            # выбранный элемент обведён цветом темы лаунчера, даже если сайт прячет обводку фокуса.
            ucm = view.get_user_content_manager()
            ucm.add_script(WebKit.UserScript.new(
                NAV_JS.read_text(encoding="utf-8"), WebKit.UserContentInjectedFrames.TOP_FRAME,
                WebKit.UserScriptInjectionTime.END, None, None))
            acc = themes.get(settings.get("theme"))["acc"]
            css = (f"a:focus,button:focus,input:focus,select:focus,textarea:focus,[tabindex]:focus,[role=button]:focus,"
                   f"[contenteditable]:focus{{outline:3px solid {acc}!important;outline-offset:2px!important}}")
            ucm.add_style_sheet(WebKit.UserStyleSheet.new(
                css, WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserStyleLevel.USER, None, None))
        rgba = Gdk.RGBA()
        rgba.parse("#000000")
        view.set_background_color(rgba)
        view.connect("load-failed-with-tls-errors", self.on_tls, session)
        # Сторожок страницы (watchdog.py): у киоска нет своего обработчика падения WebKit — он перезагрузит страницу сам
        self.page_guard = watchdog.page_guard(view, self.title, reload_on_crash=True)
        win = Gtk.ApplicationWindow(application=self, title=self.title)
        prepare_text_input(win)   # экранная клавиатура slimhub-osk (imfix.py)
        win.set_default_size(1280, 720)
        win.set_child(view)
        self.view, self.back, self.media = view, back_keys(settings), media_keys(settings)
        self.menu, self.menu_timer, self.menu_fired = menu_keys(settings), None, 0.0
        # Пуск/пауза и треки с пульта на музыкальных сайтах (kioskmedia.js): до скриптов сайта, чтобы перехватить
        # регистрацию Media Session. Воспроизведение по кнопке пульта — без требования «жеста» на странице.
        view.get_user_content_manager().add_script(WebKit.UserScript.new(
            MEDIA_JS.read_text(encoding="utf-8"), WebKit.UserContentInjectedFrames.TOP_FRAME,
            WebKit.UserScriptInjectionTime.START, None, None))
        view.get_settings().set_property("media-playback-requires-user-gesture", False)
        # Сайты-приложения (Runtipi) при открытии сами переходят со стартовой страницы дальше (/ → /login) и оставляют
        # её в истории; вернуться на неё — белый экран. Такую стартовую страницу «Назад» пропускает.
        self.acted, self.start_redirects = False, False
        view.connect("notify::uri", self.on_uri)
        click = Gtk.GestureClick()
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_: setattr(self, "acted", True))
        win.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)   # раньше страницы: она не перехватит «назад»
        keys.connect("key-pressed", self.on_key)
        keys.connect("key-released", self.on_key_up)
        win.add_controller(keys)
        if not self.windowed:
            win.fullscreen()
        self.win = win
        if self.preload_key:
            # Скрытый старт («Улучшение быстродействия»): страница грузится, окно не показывается. Звук и
            # автовоспроизведение выключены, пока окно скрыто: музыкальный сайт не заиграет сам.
            view.set_is_muted(True)
            view.get_settings().set_property("media-playback-requires-user-gesture", True)
            self.hidden = preload.HiddenStart(self.preload_key, self.reveal)
            self.hidden.arm()
            view.load_uri(self.url)
            return
        view.load_uri(self.url)
        win.present()

    def reveal(self):
        """Нажат ярлык (SIGUSR1 от лаунчера): показать готовое окно на текущем столе."""
        if not self.hidden:
            return
        stale = self.hidden.stale()
        self.hidden.done()
        self.hidden = None
        self.view.set_is_muted(False)
        self.view.get_settings().set_property("media-playback-requires-user-gesture", False)
        if stale and not self.acted:
            self.view.reload()      # страница ждала дольше 30 минут — данные на ней могли устареть
        self.win.present()

    def on_uri(self, view, _pspec):
        # Адрес сменился, а пользователь ещё ничего не нажимал — это переадресация самой стартовой страницы
        if not self.acted and view.get_back_forward_list().get_back_item() is not None:
            self.start_redirects = True

    def back_target_ok(self) -> bool:
        """Есть ли куда вернуться: предыдущая страница, кроме стартовой, которая сама переадресовала дальше."""
        bf = self.view.get_back_forward_list()
        if bf.get_back_item() is None:
            return False
        return not (self.start_redirects and len(bf.get_back_list()) == 1)

    @staticmethod
    def web_key(keyval) -> str:
        name = Gdk.keyval_name(keyval) or ""
        return GDK_TO_WEB.get(name) or (name if name[:1] == "F" and name[1:].isdigit() else "")

    def on_page_message(self, _ucm, value):
        """Сообщение от kiosknav.js: только «vpnPicker» — быстрое меню VPN."""
        try:
            msg = value.to_string()
        except (AttributeError, TypeError):
            return
        if msg == "vpnPicker" and time.monotonic() - self.menu_fired > MENU_REARM_S:
            self.menu_fired = time.monotonic()
            _activate("vpnPicker")

    def on_key_up(self, _ctrl, keyval, _keycode, _state):
        if self.web_key(keyval) not in self.menu:
            return
        self.menu_fired = 0.0
        if self.menu_timer:                  # отпустили раньше срока — ничего
            GLib.source_remove(self.menu_timer)
            self.menu_timer = None

    def _menu_held(self):
        self.menu_timer = None
        self.menu_fired = time.monotonic()
        _activate("vpnPicker")
        return False

    def on_key(self, _ctrl, keyval, _keycode, _state):
        self.acted = True
        web = self.web_key(keyval)
        if web in self.menu:
            # повторы при удержании не перезапускают отсчёт; пока меню открывается (оно забирает клавиатуру
            # не сразу), повторы не открывают его второй раз — иначе второе срабатывание закрыло бы его
            if not self.menu_timer and time.monotonic() - self.menu_fired > MENU_REARM_S:
                self.menu_timer = GLib.timeout_add(MENU_HOLD_MS, self._menu_held)
            return True
        if web in self.media:
            self.view.evaluate_javascript(f"window.__slimhubMedia && window.__slimhubMedia('{self.media[web]}')",
                                          -1, None, None, None, None, None)
            return True
        if not web or web not in self.back:
            return False
        if self.back_target_ok():
            self.view.go_back()
        else:
            go_home()
        return True

    def on_tls(self, view, failing_uri, certificate, errors, session):
        host = urlparse(failing_uri).hostname or ""
        if is_local_host(host):
            session.allow_tls_certificate_for_host(certificate, host)
            view.load_uri(failing_uri)
            return True
        return False


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-webapp")
    p.add_argument("url")
    p.add_argument("--title", default="Slimhub")
    p.add_argument("--windowed", action="store_true", help="не на весь экран")
    p.add_argument("--preload", metavar="KEY", help="скрытый старт для быстрого открытия (лаунчер, slimhub/preload.py)")
    a = p.parse_args(argv)
    GLib.set_prgname(APP_ID + ".webapp")
    watchdog.start("webapp")        # зависший процесс закрывается сам; скрытое окно поднимет «Улучшение быстродействия»
    return WebApp(a.url, a.title, a.windowed, a.preload).run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
