"""«Музыка»: ТВ-оболочка для музыкальных сервисов. Окно GTK4 + WebKitGTK 6.0, как у лаунчера, Фильмотеки и Фотографий.

    python3 -m slimhub.music [--windowed] [--dev] [--debug]
    python3 -m slimhub.music --check [--type yandex]      проверка сервиса в терминале, без окна (check.py)

Интерфейс (music/web) отдаётся по схеме slimhub-music://app/…; общие файлы лаунчера (шрифты, масштаб сцены, QR) —
slimhub-music://app/web/…, обложки — slimhub-music://img/<профиль>/<обложка>?s=200|400 (Python берёт их у сервиса
и кэширует на диске). Мост, как у лаунчера:
  JS → Python  webkit.messageHandlers.music.postMessage({id, cmd, args})
  Python → JS  window.music.reply(id, result) · window.music.push(type, data)
Звук играет mpv без окна (player.py), поэтому музыка продолжается, когда открыта другая программа. Команды снаружи —
действия D-Bus toggle, pause, next, prev, yield (remote.py): их присылают лаунчер, Фильмотека и sway (mediakeys.py).
Другая программа начала звучать — музыка на паузе (others.py). Что играет, лаунчер узнаёт из файла (now.py).
Профили: ~/.config/slimhub/music.json (токены, права 600), последняя очередь: ~/.local/state/slimhub/music-queue.json.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# Отрисовка WebKit без DMA-BUF и GTK через OpenGL, а не Vulkan: на встроенной графике Intel под Wayland окно «Музыки»
# время от времени замерзало. Задаётся до загрузки GTK; процессы WebKit наследуют окружение. Своё значение в окружении
# (для проверки) имеет приоритет.
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
os.environ.setdefault("GSK_RENDERER", "ngl")
# Без параллельной сборки мусора JavaScriptCore: в WebKitGTK 2.52.6 главный поток окна вставал в JSC::Heap::acquireAccessSlow,
# пока поток сборщика ждал блокировку аллокатора, — «Музыка» замерзала при запуске избранного (watchdog.log 27.12.2026),
# так же раньше зависала Фильмотека (см. watchdog.py)
os.environ.setdefault("JSC_useConcurrentGC", "0")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__, config, i18n, keymap, preload, watchdog, webshow  # noqa: E402
from slimhub.cinema import themes  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402

from . import now, remote  # noqa: E402
from .mediakeys import MediaKeys  # noqa: E402
from .others import OtherAudio  # noqa: E402
from .providers import DEFAULT_TYPE, ProviderError  # noqa: E402
from .service import Music  # noqa: E402

log = logging.getLogger("slimhub.music")

# Мультимедийные кнопки пульта в WebKit не доходят (как в webapp.py) — ловим их в GTK и передаём странице.
# GTK 4 называет их без приставки XF86; на всякий случай берём оба вида.
MEDIA_GDK = {"AudioPlay": "MediaPlayPause", "AudioPause": "MediaPause", "AudioStop": "MediaStop",
             "AudioRewind": "MediaRewind", "AudioForward": "MediaFastForward",
             "AudioNext": "MediaTrackNext", "AudioPrev": "MediaTrackPrevious"}
MEDIA_GDK.update({"XF86" + k: v for k, v in list(MEDIA_GDK.items())})

MUSIC_ID = remote.MUSIC_ID
# Голосовой поиск лаунчера поставлен (install.sh без --no-voice) — тогда в «Музыке» есть кнопка микрофона
VOICE_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")
SCHEME = "slimhub-music"
WEB_DIR = config.PKG_DIR / "music" / "web"
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


class MusicApp(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=MUSIC_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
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
        self.voice_pending = None   # команда голосового поиска лаунчера до загрузки страницы (--voice)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="music-cmd")
        self.img_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="music-img")
        self.music = Music(config.config_dir() / "music.json", config.state_dir() / "music-queue.json", __version__,
                           lang=i18n.get_language(), cache_dir=config.cache_dir() / "music" / "data")
        self.music.on_event = self.on_music
        self.now_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="music-now")
        self.others = OtherAudio(lambda _name: self.music.yield_())
        self.keys = MediaKeys(lambda: self.settings)
        self.images = ImageCache(config.cache_dir() / "music" / "img", limit_mb=200)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.pool.submit(self.music.warm)       # избранное и соединение с сервисом — заранее
        for name in remote.ACTIONS:             # команды лаунчера и Фильмотеки (remote.py)
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda a, _v: self.pool.submit(self.on_remote, a.get_name()))
            self.add_action(act)
        # Голосовой поиск лаунчера: {"q": запрос, "play": включить найденное} (slimhub/voice/service.py)
        act = Gio.SimpleAction.new("voiceText", GLib.VariantType.new("s"))
        act.connect("activate", lambda _a, v: self.voice_text(v.get_string()))
        self.add_action(act)

    def voice_text(self, text: str):
        d = parse_voice(text)
        if d is None:
            return
        log.info("голосовой поиск: %s", "включить" if d["play"] else "найти")
        if self.ready:
            self.push("voiceText", d)
        else:
            self.voice_pending = d

    def on_remote(self, name: str):
        log.info("команда снаружи: %s", name)
        try:
            {"pause": self.music.pause, "yield": self.music.yield_}.get(name, lambda: getattr(self.music, "cmd_" + name)({}))()
        except Exception:  # noqa: BLE001
            log.exception("команда %s", name)

    def on_music(self, kind: str, data):
        """События ядра. Секунды — только видимому окну: в фоне страница всё равно не рисуется."""
        if kind == "pos" and not (self.window and self.window.is_active()):
            return
        self.push(kind, data)
        if kind == "state":
            try:
                self.now_pool.submit(self.publish)
            except RuntimeError:
                pass                             # приложение закрывается

    def publish(self):
        """Состояние изменилось: кнопки пульта, слежение за чужим звуком и файл для лаунчера. По одному, в своём потоке."""
        try:
            st = self.music.state()
            self.others.watch(st["held"])
            self.keys.hold(st["held"])
            t = st["track"]
            key = self.cover_key(t["p"], t["cover"], 200) if t and t["cover"] else ""
            now.write(st, key if key and self.images.has(key) else "")
            if key and st["held"] and not self.images.has(key) and self.cover(t["p"], t["cover"], 200):
                now.write(self.music.state(), key if self.music.current() == t else "")
        except Exception:  # noqa: BLE001 — музыка важнее виджета
            log.exception("что играет")

    # ---------- обложки ----------
    def cover_key(self, pid: str, cover: str, px: int) -> str:
        return self.images.key(pid, f"{cover}?{px}")

    def cover(self, pid: str, cover: str, px: int):
        """Обложка из кэша или от сервиса: (данные, тип) или None. Вызывать не из главного потока."""
        try:
            k = self.cover_key(pid, cover, px)
            res = self.images.get(k)
            if res is None and cover:
                res = self.music.image(pid, cover, px)
                if res:
                    self.images.put(k, *res)
            return res
        except ProviderError as e:
            log.debug("обложка: %s", e)
        except Exception:  # noqa: BLE001 — ошибка модуля: вместо обложки останется заливка
            log.exception("обложка")
        return None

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
        ucm.register_script_message_handler("music", None)
        ucm.connect("script-message-received::music", self.on_message)
        self.ucm = ucm
        self.add_boot_script()
        view.connect("load-changed", self.on_load_changed)
        view.connect("decide-policy", self.on_decide_policy)
        view.connect("web-process-terminated", self.on_crash)
        self.page_guard = watchdog.page_guard(view, "Музыка")   # страница не отвечает — перезапуск процесса WebKit
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="Музыка")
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
        self.watch = webshow.ShowWatch(view, win, "Музыка")
        win.connect("notify::is-active", lambda w, _p: (self.poll_settings(), self.push("activated", {}), self.watch.shown()) if w.is_active() else None)
        GLib.timeout_add_seconds(2, self.poll_settings)
        view.load_uri(SCHEME + "://app/index.html")
        if self.args.preload:
            # Скрытый старт («Улучшение быстродействия»): страница и библиотека грузятся, окно не показывается.
            # Ярлык (SIGUSR1 от лаунчера) или обычный запуск вызывают activate — окно появляется на текущем столе.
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
            # автоповтор при удержании не передаём: иначе Пуск включал бы и выключал музыку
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
            "window.MUSIC_BOOT = " + _json(self.boot_data()) + ";",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

    def apply_language(self, st: dict):
        """Язык из переключателя лаунчера (settings.json): приложение живёт в фоне, поэтому подхватываем на лету."""
        if os.environ.get("SLIMHUB_LANG"):
            return
        lang = i18n.normalize(st.get("language"))
        if lang is None or lang == i18n.get_language():
            return
        i18n.set_language(lang)
        self.music.set_language(lang)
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
        self.music.close()
        self.now_pool.shutdown(wait=False, cancel_futures=True)
        self.others.watch(False)
        self.keys.close()
        now.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.img_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    def boot_data(self) -> dict:
        return {"native": True, "version": __version__, "language": i18n.get_language(),
                "scaleMode": self.settings.get("scaleMode") or "adaptive",
                "theme": self.theme, "themeVars": themes.css_vars(self.theme), "profiles": self.music.summary(), "state": self.music.state(),
                "voice": VOICE_UNIT.exists(),    # голосовой поиск лаунчера установлен: кнопка микрофона (команда voice)
                "keys": {a: v for a, v in keymap.normalize(self.settings.get("keys")).items() if a in ("play", "rewind", "forward")}}

    # ---------- схема ----------
    def on_scheme(self, req):
        u = urlparse(req.get_uri())
        if u.netloc == "img":
            pid, _, cover = u.path.lstrip("/").partition("/")
            self.img_pool.submit(self.load_image, req, unquote(pid), unquote(cover), parse_qs(u.query).get("s", ["200"])[0])
            return
        try:
            rel = unquote(u.path).lstrip("/")
            if u.netloc != "app":
                raise FileNotFoundError(u.netloc)
            # «../../web/…» из music/web/index.html: общие файлы лаунчера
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

    def load_image(self, req, pid: str, cover: str, size: str):
        """В пуле потоков: обложка из кэша или от сервиса; ответ WebKit — в главном потоке."""
        res = self.cover(pid, cover, 400 if size == "400" else 200)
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
            if self.voice_pending:      # страница сама дождётся входа и библиотеки (app.js, voiceText)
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
                self.js("window.music&&window.music.push(" + _json(kind) + "," + _json(data) + ")")
            return False
        GLib.idle_add(do)

    def reply(self, mid, result):
        self.js("window.music&&window.music.reply(" + _json(mid) + "," + _json(result) + ")")
        return False

    def on_message(self, ucm, value):
        try:
            msg = json.loads(value.to_json(0))
            mid, cmd, args = msg.get("id"), msg.get("cmd"), msg.get("args") or {}
        except (ValueError, AttributeError):
            return
        handler = getattr(self, "cmd_" + str(cmd), None) or getattr(self.music, "cmd_" + str(cmd), None)
        if handler is None:
            GLib.idle_add(self.reply, mid, {"ok": False, "code": "unknown_command"})
            return

        def run():
            log.debug("команда %s", cmd)      # аргументы не пишем: в них бывают адреса и идентификаторы
            try:
                res = handler(args if isinstance(args, dict) else {})
            except ProviderError as e:
                log.warning("команда %s: %s %s", cmd, e.code, e)
                res = {"ok": False, "code": e.code, "error": str(e)[:200]}
            except Exception as e:  # noqa: BLE001
                log.exception("Команда %s", cmd)
                res = {"ok": False, "code": "internal", "error": str(e)[:200]}
            GLib.idle_add(self.reply, mid, res)

        self.pool.submit(run)

    def cmd_voice(self, a):
        """Кнопка микрофона в «Музыке»: слушает лаунчер (как кнопка микрофона на пульте); фраза вернётся сюда поиском,
        потому что микрофон нажали в «Музыке» (контекст music в slimhub/voice/service.py)."""
        if not shutil.which("gdbus"):
            return {"ok": False, "code": "internal"}
        subprocess.Popen(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                          "--method", "org.freedesktop.Application.ActivateAction", "voice", "[]", "{}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"ok": True}

    def cmd_launcher(self, a):
        """Back на первом экране «Музыки»: к лаунчеру, приложение остаётся в фоне (как Home)."""
        if shutil.which("swaymsg"):
            subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
        if shutil.which("gdbus"):
            subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path",
                            "/" + APP_ID.replace(".", "/"), "--method", "org.freedesktop.Application.ActivateAction",
                            "home", "[]", "{}"], capture_output=True, timeout=5)
        return {"ok": True}


def parse_voice(text) -> dict | None:
    """--voice / действие voiceText: {"q": "…", "play": true} → {text, play}; испорченное — None."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("q", ""), str):
        return None
    return {"text": " ".join(d.get("q", "").split())[:200], "play": bool(d.get("play"))}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-music", description="Музыка Slimhub — ТВ-оболочка для музыкальных сервисов")
    p.add_argument("--windowed", action="store_true", help="обычное окно вместо полноэкранного")
    p.add_argument("--dev", action="store_true", help="инструменты разработчика WebKit")
    p.add_argument("--debug", action="store_true", help="подробный журнал")
    p.add_argument("--check", action="store_true", help="проверить сервис в терминале: вход, подборки, адрес трека")
    p.add_argument("--type", default=DEFAULT_TYPE, help="тип сервиса для --check (заводской: %(default)s)")
    p.add_argument("--version", action="version", version="slimhub-music " + __version__)
    p.add_argument("--preload", metavar="KEY", help="скрытый старт для быстрого открытия (лаунчер, slimhub/preload.py)")
    p.add_argument("--voice", metavar="JSON", help="голосовой поиск лаунчера: {\"q\": запрос, \"play\": включить найденное}")
    args = p.parse_args(argv)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format=fmt)
    if args.check:
        from .check import run
        i18n.set_language(os.environ.get("SLIMHUB_LANG") or (config.load_settings() or {}).get("language")
                          or config.load_config().get("language"))
        return run(args.type)
    try:
        from logging.handlers import RotatingFileHandler
        config.state_dir().mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(config.state_dir() / "music.log", maxBytes=2 ** 20, backupCount=1, encoding="utf-8")
        fh.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(fh)
    except OSError:
        pass
    GLib.set_prgname(MUSIC_ID)
    GLib.set_application_name("Музыка")
    app = MusicApp(args)
    if args.preload:
        # Уже запущены — не трогаем: обычный запуск показал бы окно той копии поверх лаунчера.
        app.register(None)
        if app.get_is_remote():
            return 0
    if args.voice:
        app.register(None)
        if app.get_is_remote():     # уже запущена: передать ей и показать окно
            app.activate_action("voiceText", GLib.Variant("s", args.voice))
            app.activate()
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.voice_pending = parse_voice(args.voice)
    watchdog.start("music", enabled=not args.dev)      # сторожок (watchdog.py): зависший процесс закрывается сам
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
