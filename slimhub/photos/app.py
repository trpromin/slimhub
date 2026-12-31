"""«Фотографии»: ТВ-оболочка для Immich. Окно GTK4 + WebKitGTK 6.0, как у лаунчера и Фильмотеки.

    python3 -m slimhub.photos [--windowed] [--dev] [--debug]

Интерфейс (photos/web) отдаётся по схеме slimhub-photos://app/…; общие файлы лаунчера (шрифты, масштаб сцены) —
slimhub-photos://app/web/…, снимки Immich — slimhub-photos://img/<id>?s=thumb|preview (Python забирает их с токеном
и кэширует на диске). Мост, как у лаунчера:
  JS → Python  webkit.messageHandlers.photos.postMessage({id, cmd, args})
  Python → JS  window.photos.reply(id, result) · window.photos.push(type, data)
Учётная запись: ~/.config/slimhub/photos.json (адрес сервера, токен сеанса), права 600.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, unquote, urlparse

from slimhub import webkitenv  # noqa: E402

webkitenv.apply()    # без параллельной сборки мусора JavaScriptCore: иначе окно WebKit встаёт намертво (webkitenv.py)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__, config, i18n, keymap, preload, watchdog, webshow  # noqa: E402
from slimhub.cinema import themes  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402
from slimhub.music import remote as music_remote  # noqa: E402

from . import immich as im  # noqa: E402
from .service import SIZES, Library, cached_thumb  # noqa: E402

log = logging.getLogger("slimhub.photos")

# Мультимедийные кнопки пульта в WebKit не доходят (как в webapp.py) — ловим их в GTK и передаём странице.
# GTK 4 называет их без приставки XF86; на всякий случай берём оба вида.
MEDIA_GDK = {"AudioPlay": "MediaPlayPause", "AudioPause": "MediaPause", "AudioStop": "MediaStop",
             "AudioRewind": "MediaRewind", "AudioForward": "MediaFastForward",
             "AudioNext": "MediaTrackNext", "AudioPrev": "MediaTrackPrevious"}
MEDIA_GDK.update({"XF86" + k: v for k, v in list(MEDIA_GDK.items())})

PHOTOS_ID = APP_ID + ".photos"
VOICE_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")   # голосовой поиск лаунчера поставлен: кнопка микрофона
SCHEME = "slimhub-photos"
WEB_DIR = config.PKG_DIR / "photos" / "web"
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


class PhotosApp(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=PHOTOS_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.args = args
        cfg = config.load_config()
        self.settings = config.load_settings() or {}
        i18n.set_language(os.environ.get("SLIMHUB_LANG") or self.settings.get("language") or cfg.get("language"))
        self.theme = self.settings.get("theme") if self.settings.get("theme") in themes.THEMES else themes.DEFAULT
        self.settings_mtime = self._settings_mtime()
        self.view = None
        self.window = None
        self.hidden = None      # скрытый старт (preload.HiddenStart), пока окно не показано
        self.watch = None       # проверка отрисовки после показа окна (webshow.ShowWatch)
        self.ready = False
        self.open_pending = None    # отбор снимков голосовым поиском лаунчера до загрузки страницы (--open)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="photos-cmd")
        self.img_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="photos-img")
        self.lib = Library(config.config_dir() / "photos.json", docker=(cfg.get("docker") or {}).get("socket"),
                           runtipi=cfg.get("runtipi"))
        self.lib.on_event = self.push
        self.images = ImageCache(config.cache_dir() / "photos" / "img", limit_mb=600)

    # ---------- окно ----------
    def do_activate(self):
        if self.window:
            first = self.hidden is not None
            if first:
                self.hidden.done()     # окно из скрытого старта показывается впервые
                self.hidden = None
            self.window.present()
            if first:
                self.view.grab_focus()
            self.watch.shown()     # после фона страница должна снова отрисоваться, иначе — белый экран
            self.push("activated", {})
            return
        webshow.dark_background()   # пока страница не отрисовала кадр, фон окна тёмный, а не белый
        ctx = WebKit.WebContext.get_default()
        ctx.register_uri_scheme(SCHEME, self.on_scheme)
        sec = ctx.get_security_manager()
        sec.register_uri_scheme_as_secure(SCHEME)
        sec.register_uri_scheme_as_cors_enabled(SCHEME)

        view = WebKit.WebView()
        self.view = view
        rgba = Gdk.RGBA()
        rgba.parse("#0B0F14")
        view.set_background_color(rgba)
        s = view.get_settings()
        s.set_enable_developer_extras(bool(self.args.dev))
        s.set_enable_back_forward_navigation_gestures(False)
        s.set_enable_write_console_messages_to_stdout(bool(self.args.dev))
        ucm = view.get_user_content_manager()
        ucm.register_script_message_handler("photos", None)
        ucm.connect("script-message-received::photos", self.on_message)
        self.ucm = ucm
        self.add_boot_script()
        view.connect("load-changed", self.on_load_changed)
        view.connect("decide-policy", self.on_decide_policy)
        view.connect("web-process-terminated", self.on_crash)
        self.page_guard = watchdog.page_guard(view, "Фотографии")   # страница не отвечает — перезапуск процесса WebKit
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="Фотографии")
        prepare_text_input(win)
        win.set_default_size(1280, 720)
        win.set_child(view)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_capture)
        keys.connect("key-released", self.on_key_release)
        win.add_controller(keys)
        if not self.args.windowed:
            win.fullscreen()
        self.window = win
        self.watch = webshow.ShowWatch(view, win, "Фотографии")
        win.connect("notify::is-active", lambda w, _p: (self.poll_settings(), self.push("activated", {}), self.watch.shown()) if w.is_active() else None)
        GLib.timeout_add_seconds(2, self.poll_settings)
        view.load_uri(SCHEME + "://app/index.html")
        if self.args.preload:
            # Скрытый старт («Улучшение быстродействия»): страница и библиотека грузятся, окно не показывается.
            # Ярлык (SIGUSR2 от лаунчера) или обычный запуск вызывают activate — окно появляется на текущем столе.
            self.hidden = preload.HiddenStart(self.args.preload, self.activate)
            self.hidden.arm()
            return
        win.present()
        view.grab_focus()

    def on_key_capture(self, _c, kv, _kc, st):
        # Menu пульта в веб-страницу не доходит — передаём событием «menu» (в интерфейсе это шестерёнка)
        if kv == Gdk.KEY_Menu or (kv == Gdk.KEY_F10 and bool(st & Gdk.ModifierType.SHIFT_MASK)):
            self.push("menu", {})
            return True
        web = MEDIA_GDK.get(Gdk.keyval_name(kv) or "")
        if web:
            # автоповтор при удержании не передаём: иначе Пуск включал бы и выключал слайдшоу (мигание)
            held = getattr(self, "media_held", None)
            if held is None:
                held = self.media_held = set()
            if kv not in held:
                held.add(kv)
                log.info("мультимедийная кнопка %s → %s", Gdk.keyval_name(kv), web)
                self.push("mediakey", {"key": web})
            return True
        return False

    def on_key_release(self, _c, kv, _kc, _st):
        held = getattr(self, "media_held", None)
        if held:
            held.discard(kv)

    @staticmethod
    def _settings_mtime() -> int:
        try:
            return (config.config_dir() / "settings.json").stat().st_mtime_ns
        except OSError:
            return 0

    def add_boot_script(self):
        self.ucm.remove_all_scripts()
        self.ucm.add_script(WebKit.UserScript.new(
            "window.PHOTOS_BOOT = " + _json(self.boot_data()) + ";",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

    def apply_language(self, st: dict):
        """Язык из переключателя лаунчера (settings.json): приложение живёт в фоне, поэтому подхватываем на лету."""
        if os.environ.get("SLIMHUB_LANG"):
            return
        lang = i18n.normalize(st.get("language"))
        if lang is None or lang == i18n.get_language():
            return
        i18n.set_language(lang)
        self.add_boot_script()
        if self.view:
            self.view.reload()

    def poll_settings(self) -> bool:
        """Тема из настроек лаунчера применяется на лету."""
        mt = self._settings_mtime()
        if mt == self.settings_mtime:
            return True
        self.settings_mtime = mt
        st = config.load_settings()
        if st is None:
            self.settings_mtime = 0
            return True
        self.settings = st
        self.apply_language(st)
        self.push("keys", {a: v for a, v in keymap.normalize(st.get("keys")).items() if a in ("play", "rewind", "forward")})
        theme = st.get("theme") if st.get("theme") in themes.THEMES else themes.DEFAULT
        if theme != self.theme:
            self.theme = theme
            self.push("look", {"theme": theme, "themeVars": themes.css_vars(theme)})
        return True

    def do_shutdown(self):
        self.lib.cancel_pair()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.img_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    def boot_data(self) -> dict:
        return {"native": True, "version": __version__, "language": i18n.get_language(),
                "scaleMode": self.settings.get("scaleMode") or "adaptive",
                "theme": self.theme, "themeVars": themes.css_vars(self.theme), "account": self.lib.account_public(), "voice": VOICE_UNIT.exists(),
                "musicKeys": music_remote.music_over_photos(),
                "keys": {a: v for a, v in keymap.normalize(self.settings.get("keys")).items() if a in ("play", "rewind", "forward")}}

    # ---------- схема ----------
    def on_scheme(self, req):
        u = urlparse(req.get_uri())
        if u.netloc == "img":
            self.img_pool.submit(self.load_image, req, unquote(u.path).lstrip("/"), parse_qs(u.query).get("s", ["thumb"])[0])
            return
        try:
            rel = unquote(u.path).lstrip("/")
            if u.netloc != "app":
                raise FileNotFoundError(u.netloc)
            # «../../web/…» из photos/web/index.html: общие файлы лаунчера
            base = config.WEB_DIR if rel.startswith("web/") else WEB_DIR
            if rel.startswith("web/"):
                rel = rel[4:]
            base = base.resolve()
            p = (base / rel).resolve()
            if not p.is_relative_to(base) or not p.is_file():
                raise FileNotFoundError(str(p))
            self.finish(req, p.read_bytes(), MIME.get(p.suffix.lower(), "application/octet-stream"))
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", req.get_uri(), e)
            self.fail(req)

    def finish(self, req, data: bytes, mime: str):
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        req.finish(stream, len(data), mime)

    def fail(self, req):
        req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", int(Gio.IOErrorEnum.NOT_FOUND)))

    def load_image(self, req, asset_id: str, size: str):
        """В пуле потоков: снимок с сервера (с токеном) или из кэша; ответ WebKit — в главном потоке."""
        res = None
        client = self.lib.client
        if client is not None and size in SIZES and asset_id.replace("-", "").isalnum():
            try:
                res = cached_thumb(client, self.images, asset_id, size)
            except im.ImmichError as e:
                log.debug("снимок %s: %s", asset_id, e)
                if e.code == "auth":
                    self.lib.session_expired()
        GLib.idle_add(lambda: (self.finish(req, *res) if res else self.fail(req), False)[1])

    def on_decide_policy(self, view, decision, dtype):
        if dtype == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if not uri.startswith(SCHEME + "://"):
                decision.ignore()
                return True
        elif dtype == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False

    def on_load_changed(self, view, event):
        if event == WebKit.LoadEvent.FINISHED:
            self.ready = True
            if self.open_pending:       # страница сама дождётся входа и библиотеки (app.js, openFilter)
                self.push("openFilter", self.open_pending)
                self.open_pending = None

    def open_filter(self, text: str):
        """Голосовой поиск лаунчера: снимки человека, альбом, год ({person, name, album, albumName, year})."""
        f = parse_open(text)
        if f is None:
            return
        log.info("голосовой поиск: %s", ", ".join(k for k in ("person", "album", "year") if f.get(k)))
        if self.ready:
            self.push("openFilter", f)
        else:
            self.open_pending = f

    def on_crash(self, view, reason):
        log.error("Процесс WebKit завершился (%s), перезагружаю страницу", reason)
        self.ready = False
        GLib.timeout_add_seconds(1, lambda: (view.reload(), False)[1])

    # ---------- мост ----------
    def js(self, code: str):
        if self.view is not None:
            self.view.evaluate_javascript(code, -1, None, None, None, None, None)

    def push(self, kind: str, data):
        def do():
            if self.ready:
                self.js("window.photos&&window.photos.push(" + _json(kind) + "," + _json(data) + ")")
            return False
        GLib.idle_add(do)

    def reply(self, mid, result):
        self.js("window.photos&&window.photos.reply(" + _json(mid) + "," + _json(result) + ")")
        return False

    def on_message(self, ucm, value):
        try:
            msg = json.loads(value.to_json(0))
            mid, cmd, args = msg.get("id"), msg.get("cmd"), msg.get("args") or {}
        except (ValueError, AttributeError):
            return
        handler = getattr(self, "cmd_" + str(cmd), None) or getattr(self.lib, "cmd_" + str(cmd), None)
        if handler is None:
            GLib.idle_add(self.reply, mid, {"ok": False, "code": "unknown_command"})
            return

        def run():
            log.debug("команда %s", cmd)      # аргументы не пишем: в них бывают адреса и идентификаторы
            try:
                res = handler(args if isinstance(args, dict) else {})
            except im.ImmichError as e:
                if e.code == "auth":
                    self.lib.session_expired()
                res = {"ok": False, "code": e.code, "error": str(e)[:200]}
            except Exception as e:  # noqa: BLE001
                log.exception("Команда %s", cmd)
                res = {"ok": False, "code": "internal", "error": str(e)[:200]}
            GLib.idle_add(self.reply, mid, res)

        self.pool.submit(run)

    def cmd_voice(self, a):
        """Кнопка микрофона: слушает лаунчер (как кнопка микрофона на пульте); фраза вернётся поиском в этой программе."""
        if not shutil.which("gdbus"):
            return {"ok": False, "code": "internal"}
        subprocess.Popen(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                          "--method", "org.freedesktop.Application.ActivateAction", "voice", "[]", "{}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"ok": True}

    def cmd_musicKeys(self, a):
        """«Музыка поверх фото»: сохранить и сказать «Музыке» перепривязать кнопки пульта."""
        music_remote.set_music_over_photos(a.get("on") is True)
        music_remote.send("keys")
        GLib.idle_add(lambda: (self.add_boot_script(), False)[1])     # перезагрузка страницы увидит новое значение
        return {"ok": True}

    def cmd_home(self, a):
        """Back на главном экране «Фотографий»: к лаунчеру, приложение остаётся в фоне (как Home)."""
        if shutil.which("swaymsg"):
            subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
        if shutil.which("gdbus"):
            subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path",
                            "/" + APP_ID.replace(".", "/"), "--method", "org.freedesktop.Application.ActivateAction",
                            "home", "[]", "{}"], capture_output=True, timeout=5)
        return {"ok": True}


def parse_open(text) -> dict | None:
    """--open / действие openFilter: проверенный словарь отбора или None."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    out = {k: str(d[k])[:200] for k in ("person", "name", "album", "albumName") if isinstance(d.get(k), str) and d[k]}
    if isinstance(d.get("year"), int) and 1900 <= d["year"] <= 2100:
        out["year"] = d["year"]
    return out if any(k in out for k in ("person", "album", "year")) else None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-photos", description="Фотографии Slimhub — ТВ-оболочка для Immich")
    p.add_argument("--windowed", action="store_true", help="обычное окно вместо полноэкранного")
    p.add_argument("--dev", action="store_true", help="инструменты разработчика WebKit")
    p.add_argument("--debug", action="store_true", help="подробный журнал")
    p.add_argument("--version", action="version", version="slimhub-photos " + __version__)
    p.add_argument("--preload", metavar="KEY", help="скрытый старт для быстрого открытия (лаунчер, slimhub/preload.py)")
    p.add_argument("--open", metavar="JSON", help="голосовой поиск лаунчера: {\"person\", \"album\", \"year\"} — открыть отобранные снимки")
    args = p.parse_args(argv)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format=fmt)
    try:
        from logging.handlers import RotatingFileHandler
        config.state_dir().mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(config.state_dir() / "photos.log", maxBytes=2 ** 20, backupCount=1, encoding="utf-8")
        fh.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(fh)
    except OSError:
        pass
    GLib.set_prgname(PHOTOS_ID)
    GLib.set_application_name("Фотографии")
    app = PhotosApp(args)
    if args.preload:
        # Уже запущены — не трогаем: обычный запуск показал бы окно той копии поверх лаунчера.
        app.register(None)
        if app.get_is_remote():
            return 0
    open_act = Gio.SimpleAction.new("openFilter", GLib.VariantType.new("s"))
    open_act.connect("activate", lambda _a, v: app.open_filter(v.get_string()))
    app.add_action(open_act)
    if args.open:
        app.register(None)
        if app.get_is_remote():     # уже запущена: передать ей и показать окно
            app.activate_action("openFilter", GLib.Variant("s", args.open))
            app.activate()
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.open_pending = parse_open(args.open)
    watchdog.start("photos", enabled=not args.dev)      # сторожок (watchdog.py): зависший процесс закрывается сам
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
