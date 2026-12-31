"""«Фильмотека»: ТВ-оболочка для Jellyfin и других источников. Окно GTK4 + WebKitGTK 6.0, как у лаунчера.

    python3 -m slimhub.cinema [--windowed] [--dev] [--debug]

Интерфейс (cinema/web) отдаётся по схеме slimhub-cinema://app/…; общие файлы лаунчера (Preact, шрифты,
масштаб сцены) — slimhub-cinema://app/web/…, картинки источника — slimhub-cinema://img/<источник>/<путь>
(Python забирает их у источника, например у Jellyfin с токеном, и кэширует на диске).
Мост, как у лаунчера:
  JS → Python  webkit.messageHandlers.cinema.postMessage({id, cmd, args})
  Python → JS  window.cinema.reply(id, result) · window.cinema.push(type, data)
Команды списка источников — sources.py, команды каталога уходят текущему источнику (или args.source).
Источники и учётные записи: ~/.config/slimhub/cinema.json (адреса, токены Quick Connect), права 600.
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
from urllib.parse import unquote, urlparse

from slimhub import webkitenv  # noqa: E402

webkitenv.apply()    # без параллельной сборки мусора JavaScriptCore: иначе окно WebKit встаёт намертво (webkitenv.py)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__, config, i18n, keymap, preload, storages, watchdog, webshow  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402,F401 — ImageCache берут отсюда и Фотографии

from . import themes  # noqa: E402
from .player import Player  # noqa: E402
from .providers import ProviderError  # noqa: E402
from .sources import Sources  # noqa: E402

log = logging.getLogger("slimhub.cinema")

CINEMA_ID = APP_ID + ".cinema"
VOICE_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")   # голосовой поиск лаунчера поставлен: кнопка микрофона
SCHEME = "slimhub-cinema"
WEB_DIR = config.PKG_DIR / "cinema" / "web"
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}


# Команды Sources, которые выполняет источник (поиск, варианты потока): ProviderError(auth) → session_expired
SOURCE_CMDS = ("cmd_search", "cmd_streamOptions")


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


# Кнопки лаунчера, которые знает плеер: «Меню» — чтобы глушить её (у mpv своё контекстное меню)
PLAYER_KEYS = ("play", "rewind", "forward", "back", "menu")


class CinemaApp(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=CINEMA_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.args = args
        cfg = config.load_config()
        self.settings = config.load_settings() or {}
        i18n.set_language(os.environ.get("SLIMHUB_LANG") or self.settings.get("language") or cfg.get("language"))
        self.theme = self.settings.get("theme") if self.settings.get("theme") in themes.THEMES else themes.DEFAULT
        self.tile_border = bool(self.settings.get("tileBorder"))
        self.settings_mtime = self._settings_mtime()
        self.view = None
        self.window = None
        self.hidden = None      # скрытый старт (preload.HiddenStart), пока окно не показано
        self.watch = None       # проверка отрисовки после показа окна (webshow.ShowWatch)
        self.ready = False
        self.open_item = None   # что открыть, когда страница загрузится (--open, голосовой поиск)
        self.voice_pending = None   # запрос голосового поиска: Фильмотека открывается с ним в строке поиска (--voice)
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="cinema-cmd")
        self.img_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="cinema-img")
        self.sources = Sources(config.config_dir() / "cinema.json", __version__, lang=i18n.get_language(),
                               docker=(cfg.get("docker") or {}).get("socket"), runtipi=cfg.get("runtipi"))
        self.sources.on_event = self.push
        self.player = Player(self.on_player, lang=i18n.get_language(), theme=self.theme, keys=keymap.mpv_keys(self.settings, PLAYER_KEYS))
        self.images = ImageCache(config.cache_dir() / "cinema" / "img")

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
            self.push("activated", {})   # вход из лаунчера: интерфейс проверит, не обновилась ли медиатека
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
        ucm.register_script_message_handler("cinema", None)
        ucm.connect("script-message-received::cinema", self.on_message)
        self.ucm = ucm
        self.add_boot_script()
        view.connect("load-changed", self.on_load_changed)
        view.connect("decide-policy", self.on_decide_policy)
        view.connect("web-process-terminated", self.on_crash)
        self.page_guard = watchdog.page_guard(view, "Кинотеатр")    # страница не отвечает — перезапуск процесса WebKit
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="Кинотеатр")
        prepare_text_input(win)
        win.set_default_size(1280, 720)
        win.set_child(view)
        # Кнопка Menu пульта: без меню Cut/Copy/Paste в углу экрана (то же, что в лаунчере, app.py on_key_capture)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_capture)
        win.add_controller(keys)
        if not self.args.windowed:
            win.fullscreen()
        self.window = win
        self.watch = webshow.ShowWatch(view, win, "Кинотеатр")
        win.connect("notify::is-active", lambda w, _p: (self.poll_settings(), self.push("activated", {}), self.watch.shown()) if w.is_active()
                    else self.push("deactivated", {}))   # ушли к лаунчеру: следующая серия сама не запустится
        GLib.timeout_add_seconds(2, self.poll_settings)   # тема и «Рамка у ярлыков» из настроек лаунчера — на лету
        view.load_uri(SCHEME + "://app/index.html")
        if self.args.preload:
            # Скрытый старт («Улучшение быстродействия»): страница и медиатеки грузятся, окно не показывается.
            # Ярлык (SIGUSR2 от лаунчера) или обычный запуск вызывают activate — окно появляется на текущем столе.
            self.hidden = preload.HiddenStart(self.args.preload, self.activate)
            self.hidden.arm()
            return
        win.present()
        view.grab_focus()

    def on_key_capture(self, _c, kv, _kc, st):
        # Menu пульта в веб-страницу не доходит — передаём как событие «menu»: в кинотеатре это то же, что стрелка влево (к поиску и медиатекам)
        if kv == Gdk.KEY_Menu or (kv == Gdk.KEY_F10 and bool(st & Gdk.ModifierType.SHIFT_MASK)):
            self.push("menu", {})
            return True
        return False

    @staticmethod
    def _settings_mtime() -> int:
        try:
            return (config.config_dir() / "settings.json").stat().st_mtime_ns
        except OSError:
            return 0

    def add_boot_script(self):
        self.ucm.remove_all_scripts()
        self.ucm.add_script(WebKit.UserScript.new(
            "window.CINEMA_BOOT = " + _json(self.boot_data()) + ";",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

    def apply_language(self, st: dict):
        """Язык из переключателя лаунчера (settings.json): приложение живёт в фоне, поэтому подхватываем на лету."""
        if os.environ.get("SLIMHUB_LANG"):
            return
        lang = i18n.normalize(st.get("language"))
        if lang is None or lang == i18n.get_language():
            return
        if self.player.busy():
            self.settings_mtime = 0     # идёт воспроизведение: повторим проверку после него
            return
        i18n.set_language(lang)
        self.player.lang = lang
        self.sources.lang = lang
        self.add_boot_script()
        if self.view:
            self.view.reload()

    def poll_settings(self) -> bool:
        """Лаунчер пишет settings.json при каждом изменении; сменилась тема или рамка — обновляем окно и плеер без перезапуска."""
        mt = self._settings_mtime()
        if mt == self.settings_mtime:
            return True
        self.settings_mtime = mt
        st = config.load_settings()
        if st is None:      # файл как раз переписывается — проверим в следующий раз
            self.settings_mtime = 0
            return True
        self.settings = st
        self.apply_language(st)
        self.player.keys = keymap.mpv_keys(st)      # кнопки плеера из «Управления»: со следующего запуска mpv
        theme = st.get("theme") if st.get("theme") in themes.THEMES else themes.DEFAULT
        border = bool(st.get("tileBorder"))
        if theme != self.theme or border != self.tile_border:
            self.theme, self.tile_border = theme, border
            self.player.theme = theme       # со следующего запуска mpv
            self.push("look", {"theme": theme, "themeVars": themes.css_vars(theme), "tileBorder": border})
        return True

    def do_shutdown(self):
        self.player.stop()
        self.sources.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.img_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    def boot_data(self) -> dict:
        active = self.sources.active()
        return {"native": True, "version": __version__, "language": i18n.get_language(),
                "scaleMode": self.settings.get("scaleMode") or "adaptive",
                "theme": self.theme, "themeVars": themes.css_vars(self.theme), "tileBorder": self.tile_border,
                "account": active.account_public() if active else {"loggedIn": False},
                "sources": self.sources.summary(), "mpv": bool(shutil.which("mpv")), "storage": storages.installed(), "voice": VOICE_UNIT.exists()}

    # ---------- схема ----------
    def on_scheme(self, req):
        u = urlparse(req.get_uri())
        if u.netloc == "img":
            path = unquote(u.path) + ("?" + u.query if u.query else "")
            self.img_pool.submit(self.load_image, req, path)
            return
        try:
            rel = unquote(u.path).lstrip("/")
            if u.netloc != "app":
                raise FileNotFoundError(u.netloc)
            # «../../web/…» из cinema/web/index.html: общие файлы лаунчера (в браузере это путь к slimhub/web)
            base = config.WEB_DIR if rel.startswith("web/") else WEB_DIR
            if rel.startswith("web/"):
                rel = rel[4:]
            base = base.resolve()
            p = (base / rel).resolve()
            if not p.is_relative_to(base) or not p.is_file():
                raise FileNotFoundError(str(p))
            data = p.read_bytes()
            self.finish(req, data, MIME.get(p.suffix.lower(), "application/octet-stream"))
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", req.get_uri(), e)
            self.fail(req)

    def finish(self, req, data: bytes, mime: str):
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        req.finish(stream, len(data), mime)

    def fail(self, req):
        req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", int(Gio.IOErrorEnum.NOT_FOUND)))

    def load_image(self, req, path: str):
        """В пуле потоков: картинка источника или из кэша; ответ WebKit — в главном потоке.
        path: /<id источника>/<путь картинки у источника>?<параметры>."""
        res = None
        sid, _, rest = path.lstrip("/").partition("/")
        prov = self.sources.instances.get(sid)
        if prov is not None and rest:
            rest = "/" + rest
            k = self.images.key(prov.image_key(), rest)
            res = self.images.get(k)
            if res is None:
                try:
                    p, _, q = rest.partition("?")
                    params = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
                    got = prov.image(p, params)
                    if got and got[0] and str(got[1]).startswith("image/"):
                        res = (got[0], got[1])
                        self.images.put(k, *res)
                except ProviderError as e:
                    log.debug("картинка %s: %s", path, e)
                except Exception as e:  # noqa: BLE001 — ошибка модуля источника
                    log.warning("картинка %s: %s", path, e)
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
            if self.open_item:
                self.push("openItem", self.open_item)
                self.open_item = None
            if self.voice_pending:
                self.push("voiceText", self.voice_pending)
                self.voice_pending = None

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
                self.js("window.cinema&&window.cinema.push(" + _json(kind) + "," + _json(data) + ")")
            return False
        GLib.idle_add(do)

    def reply(self, mid, result):
        self.js("window.cinema&&window.cinema.reply(" + _json(mid) + "," + _json(result) + ")")
        return False

    def on_message(self, ucm, value):
        try:
            msg = json.loads(value.to_json(0))
            mid, cmd, args = msg.get("id"), msg.get("cmd"), msg.get("args") or {}
        except (ValueError, AttributeError):
            return
        args = args if isinstance(args, dict) else {}
        name = "cmd_" + str(cmd)
        own = getattr(self, name, None) or getattr(self.sources, name, None)

        def run():
            log.debug("команда %s %s", cmd, args)
            prov = None
            try:
                if own is not None:
                    if name in SOURCE_CMDS:      # идут через Sources, но отказ во входе относится к источнику
                        prov = self.sources.get(args.get("source") if isinstance(args.get("source"), str) else None)
                    res = own(args)
                else:
                    # команды каталога — источнику: указанному (args.source) или текущему
                    prov = self.sources.get(args.get("source") if isinstance(args.get("source"), str) else None)
                    handler = getattr(prov, name, None)
                    res = handler(args) if handler is not None else {"ok": False, "code": "unknown_command"}
            except ProviderError as e:
                if e.code == "auth" and prov is not None:
                    prov.session_expired()
                res = {"ok": False, "code": e.code, "error": str(e)[:200]}
            except Exception as e:  # noqa: BLE001
                log.exception("Команда %s", cmd)
                res = {"ok": False, "code": "internal", "error": str(e)[:200]}
            GLib.idle_add(self.reply, mid, res)

        self.pool.submit(run)

    # ---------- команды, которым нужно окно или плеер ----------
    def cmd_play(self, a):
        try:
            return self.sources.play(self.player, a)
        except ProviderError as e:
            if e.code == "auth":
                self.sources.get(a.get("source") if isinstance(a.get("source"), str) else None).session_expired()
            raise

    def on_player(self, kind, data):
        self.push(kind, data)
        GLib.idle_add(lambda: (self.window and self.window.present(), False)[1])

    def show_item(self, text: str):
        """Открыть фильм или сериал: {source, id} (голосовой поиск лаунчера). Идущее видео останавливается: его окно
        закрыло бы карточку, а место просмотра источник уже знает."""
        item = parse_open(text)
        if item is None:
            return
        if self.player.busy():
            self.player.stop()
        if self.ready:
            self.push("openItem", item)
        else:
            self.open_item = item

    def cmd_voice(self, a):
        """Кнопка микрофона: слушает лаунчер (как кнопка микрофона на пульте); фраза вернётся поиском в этой программе."""
        if not shutil.which("gdbus"):
            return {"ok": False, "code": "internal"}
        subprocess.Popen(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                          "--method", "org.freedesktop.Application.ActivateAction", "voice", "[]", "{}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"ok": True}

    def show_voice(self, text: str):
        """Голосовой поиск лаунчера: открыть Фильмотеку со строкой поиска, в которой уже стоит запрос ({"q": …})."""
        d = parse_voice(text)
        if d is None:
            return
        if self.player.busy():
            self.player.stop()
        if self.ready:
            self.push("voiceText", d)
        else:
            self.voice_pending = d

    def cmd_openStorages(self, a):
        """«Добавить хранилище»: мастер «Медиатека из хранилища» в лаунчере (вход в облако там же, по QR-коду).
        Фильмотека остаётся в фоне; в конце мастера кнопка «Открыть Фильмотеку» возвращает сюда."""
        if shutil.which("swaymsg"):
            subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
        if shutil.which("gdbus"):
            subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path",
                            "/" + APP_ID.replace(".", "/"), "--method", "org.freedesktop.Application.ActivateAction",
                            "storages", "[]", "{}"], capture_output=True, timeout=5)
        return {"ok": True}

    def cmd_home(self, a):
        """Back на главном экране Фильмотеки: к лаунчеру, Фильмотека остаётся в фоне (как Home)."""
        if shutil.which("swaymsg"):
            subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
        if shutil.which("gdbus"):
            subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path",
                            "/" + APP_ID.replace(".", "/"), "--method", "org.freedesktop.Application.ActivateAction",
                            "home", "[]", "{}"], capture_output=True, timeout=5)
        return {"ok": True}


def parse_open(text) -> dict | None:
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not all(isinstance(d.get(k), str) and d[k] for k in ("source", "id")):
        return None
    return {"source": d["source"], "id": d["id"]}


def parse_voice(text) -> dict | None:
    """--voice / действие voiceText: {"q": "запрос", "play": b} → то же (play — только когда просили включить);
    пустое и испорченное — None."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    q = d.get("q") if isinstance(d, dict) else None
    if not isinstance(q, str) or not q.strip():
        return None
    return {"q": q.strip()[:200], **({"play": True} if d.get("play") is True else {})}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-cinema", description="Фильмотека Slimhub — ТВ-оболочка для Jellyfin и других источников")
    p.add_argument("--windowed", action="store_true", help="обычное окно вместо полноэкранного")
    p.add_argument("--dev", action="store_true", help="инструменты разработчика WebKit")
    p.add_argument("--debug", action="store_true", help="подробный журнал")
    p.add_argument("--version", action="version", version="slimhub-cinema " + __version__)
    p.add_argument("--preload", metavar="KEY", help="скрытый старт для быстрого открытия (лаунчер, slimhub/preload.py)")
    p.add_argument("--open", metavar="JSON", help="открыть карточку: {\"source\": …, \"id\": …} (голосовой поиск)")
    p.add_argument("--voice", metavar="JSON", help="голосовой поиск лаунчера: {\"q\": запрос} — открыть с запросом в строке поиска")
    args = p.parse_args(argv)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format=fmt)
    # Из лаунчера вывод программы никуда не идёт: журнал пишется ещё и в файл (до 2 × 1 МБ).
    try:
        from logging.handlers import RotatingFileHandler
        config.state_dir().mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(config.state_dir() / "cinema.log", maxBytes=2 ** 20, backupCount=1, encoding="utf-8")
        fh.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(fh)
    except OSError:
        pass
    GLib.set_prgname(CINEMA_ID)
    GLib.set_application_name("Кинотеатр")
    app = CinemaApp(args)
    if args.preload:
        # Уже запущены — не трогаем: обычный запуск показал бы окно той копии поверх лаунчера.
        app.register(None)
        if app.get_is_remote():
            return 0
    open_act = Gio.SimpleAction.new("openItem", GLib.VariantType.new("s"))
    open_act.connect("activate", lambda _a, v: app.show_item(v.get_string()))
    app.add_action(open_act)
    voice_act = Gio.SimpleAction.new("voiceText", GLib.VariantType.new("s"))
    voice_act.connect("activate", lambda _a, v: app.show_voice(v.get_string()))
    app.add_action(voice_act)
    if args.voice:
        app.register(None)
        if app.get_is_remote():
            app.activate_action("voiceText", GLib.Variant("s", args.voice))
            app.activate()
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.voice_pending = parse_voice(args.voice)
    if args.open:
        app.register(None)
        if app.get_is_remote():     # уже запущена: передать ей и показать окно
            app.activate_action("openItem", GLib.Variant("s", args.open))
            app.activate()
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.open_item = parse_open(args.open)
    # Сторожок (watchdog.py): зависший процесс закрывается сам; mpv плеера — дочерний, закрывается вместе с ним
    watchdog.start("cinema", enabled=not args.dev, kill_children=True)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
