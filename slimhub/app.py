"""Главное окно Slimhub: GTK4 + WebKitGTK 6.0.

Интерфейс (slimhub/web) отдаётся по собственной схеме slimhub://app/…, свои обои — slimhub://wallpaper/….
Мост с JavaScript:
  JS → Python  webkit.messageHandlers.slimhub.postMessage({id, cmd, args})
  Python → JS  window.slimhub.reply(id, result) · window.slimhub.push(type, data)
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import mimetypes
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse

from slimhub import webkitenv  # noqa: E402

webkitenv.apply()    # без параллельной сборки мусора JavaScriptCore: иначе окно WebKit встаёт намертво (webkitenv.py)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402
from slimhub import devices as device_list, devnames, actions, apps, backup, bluetooth, cecprefs, config, devpower, docker, files, i18n, irblaster, irschedule, keymap, outputs, pointers, power, preload, quitkey, raid, raidctl, shares, sinkvol, smart, stats, storage, storages, sysclock, tipiip, vpn, watchdog, weather, wifi, xkb  # noqa: E402
from slimhub.music import mediakeys as music_keys, now as music_now, remote as music_remote  # noqa: E402
from slimhub.outputs import menukey, volume  # noqa: E402
from slimhub.voice import catalog as voice_catalog, key as voicekey, service as voiceservice, setup_log as voice_setup_log  # noqa: E402

log = logging.getLogger("slimhub")

MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2",
        ".json": "application/json", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp", ".avif": "image/avif", ".gif": "image/gif"}


def _json(data) -> str:
    # ensure_ascii: безопасная вставка в JS-код;  /  экранируются автоматически.
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


class Collector(threading.Thread):
    """Фоновый сбор живых данных. Каждый источник опрашивается со своим интервалом."""

    def __init__(self, app: "SlimhubApp"):
        super().__init__(daemon=True, name="slimhub-collector")
        self.app = app
        self.cfg = app.cfg
        self.stop_ev = threading.Event()
        self.kick_ev = threading.Event()
        self.paused = threading.Event()  # экран завершения: опросы остановлены, пока команда питания не ушла
        self.cpu = stats.CpuMeter()
        ecfg = self.cfg.get("energy") or {}
        self.energy_on = bool(ecfg.get("enabled", True))
        self.energy = power.EnergyMeter(ecfg, config.state_dir() / "energy.json")   # и при выключенном подсчёте: список накопителей
        self.next = {}
        self.cache = {"inet": False, "vpn": vpn.unknown_state(), "raid": {}, "smart": None, "storage": {"kind": "none"},
                      "wifi": wifi.unknown_state(), "bt": bluetooth.unknown_state()}

    def due(self, key: str, every: float, now: float) -> bool:
        if now >= self.next.get(key, 0):
            self.next[key] = now + every
            return True
        return False

    def kick(self, *keys: str):
        """Обновить указанные источники немедленно (например, после переключения VPN)."""
        for k in keys or ("stats", "containers", "vpn", "internet", "storage", "raid", "wifi", "bt"):
            self.next[k] = 0
        self.kick_ev.set()

    def run(self):
        iv = self.cfg["intervals"]
        while not self.stop_ev.is_set():
            if self.paused.is_set():
                self.kick_ev.wait(0.5)
                self.kick_ev.clear()
                continue
            now = time.monotonic()
            try:
                if self.due("internet", iv["internet"], now):
                    self.cache["inet"] = stats.internet(self.cfg["network"]["check_hosts"])
                if self.due("vpn", iv["vpn"], now):
                    self.cache["vpn"] = vpn.status(self.cfg["vpn"])
                if self.due("wifi", iv.get("wifi", 10), now):
                    self.cache["wifi"] = wifi.state()
                if self.due("bt", iv.get("bluetooth", 10), now):
                    self.cache["bt"] = bluetooth.state()
                if self.due("raid", iv["raid"], now):
                    self.cache["raid"] = raid.hint(self.cfg["raid"])
                    self.cache["smart"] = smart.summary()
                    self.cache["tipiIp"] = tipiip.summary()
                if self.due("storage", max(iv["stats"], 15), now):
                    self.cache["storage"] = storage.storage_info(self.cfg["storage"])
                if self.due("usb", iv["stats"], now):
                    files.WATCH.tick(self.cfg.get("files") or {}, self.app.pool.submit)
                if self.due("stores", 15, now) and storages.installed():
                    storages.ADDING.tick({}, self.app.pool.submit)
                if self.due("stats", iv["stats"], now):
                    st = self.cache["storage"]
                    cpu = self.cpu.percent()
                    energy = self.energy.sample(cpu)
                    self.app.push("stats", {
                        "cpu": cpu,
                        "cpuTemp": stats.cpu_temp(),
                        "ram": stats.memory(),
                        "sys": stats.disk("/"),
                        "storage": {k: v for k, v in st.items() if k != "describe"},
                        "lan": stats.lan(),
                        "inet": self.cache["inet"],
                        "vpn": self.cache["vpn"],
                        "wifi": self.cache["wifi"],
                        "bt": self.cache["bt"],
                        "raid": self.cache["raid"],
                        "smart": self.cache["smart"],
                        "tipiIp": self.cache.get("tipiIp"),
                        "backup": backup.hint(),
                        "shares": shares.hint(),
                        "files": files.WATCH.hint(),
                        "stores": storages.hint() if storages.installed() else None,
                        "energy": energy if self.energy_on else None,
                        "voice": voiceservice.hint(),
                        # Часовой пояс сервера: часы лаунчера считают время в нём (смена пояса — без перезапуска)
                        "tz": sysclock.current_tz(),
                    })
                if self.due("containers", iv["containers"], now):
                    self.app.push("containers", docker.containers(self.cfg["docker"]["socket"], self.cfg.get("runtipi")))
            except Exception:  # noqa: BLE001 — сбор данных не должен ронять лаунчер
                log.exception("Ошибка сбора данных")
            self.kick_ev.wait(0.5)
            self.kick_ev.clear()


class SlimhubApp(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.args = args
        self.cfg = config.load_config()
        # Приоритет: SLIMHUB_LANG → язык, выбранный в настройках интерфейса → config.json
        saved_lang = (config.load_settings() or {}).get("language")
        i18n.set_language(os.environ.get("SLIMHUB_LANG") or saved_lang or self.cfg.get("language"))
        self.view: WebKit.WebView | None = None
        self.ready = False
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="slimhub-cmd")
        self.media_held: set[int] = set()     # нажатые мультимедийные кнопки (on_key_capture)
        self.media_last = (0, 0)              # последняя обработанная: клавиша и время события
        self.img_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="slimhub-img")     # снимки окна «Файлы»
        files.PLAY.push = self.push_event
        self.idle = actions.IdleManager(self.cfg["idle"])
        # Удержание «Выкл. звук» в любой программе (sway → D-Bus muteDown/muteUp): окно выбора выхода звука,
        # короткое нажатие — включить/выключить звук
        self.menu_hold = menukey.Hold(GLib, menukey.Picker.toggle, lambda: volume.change_async("mute"))
        # Кнопка пульта «Закрыть приложение» (sway → D-Bus quitDown/quitUp): удержание закрывает программу в фокусе,
        # короткое нажатие возвращается программе (quitkey.py)
        self.quit_hold = menukey.Hold(GLib, menukey.close_focused_async, self.quit_short, ms=quitkey.QUIT_HOLD_MS)
        # Смена картинки в настройках ждёт подтверждения, иначе откат (защита от потери картинки)
        self.out_rollback = None        # id таймера GLib
        self.out_rollback_prev = None   # прежний список выходов с картинкой
        # Голосовой поиск (slimhub/voice): кнопка микрофона, запись, распознавание, поиск
        self.voice = voiceservice.Voice(self.push_event, wake=self.wake_screen)
        self.voice_images = None
        self.collector = Collector(self)
        # «Улучшение быстродействия»: прогрев и скрытые окна. Уровень и ярлыки присылает интерфейс (команда preload).
        self.preloader = preload.Preloader(preload.Usage(config.state_dir() / "usage.json"))
        self.window = None
        # Последние значения живых данных: страница, загрузившаяся позже (или перезагрузившаяся после сбоя WebKit),
        # получает их сразу, а не ждёт следующего опроса.
        self.last: dict = {}
        # Погода грузится в своём потоке с самого старта приложения, раньше окна и страницы.
        self.weather_feed = weather.WeatherFeed(lambda d: self.push("weather", d), config.cache_dir() / "weather.json")
        st = config.load_settings() or {}
        if isinstance(st.get("city"), str) and st["city"].strip():
            self.weather_feed.set_target(st["city"], st.get("units") or "C")

    # ---------- окно ----------
    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.weather_feed.start()  # первым делом: запрос идёт, пока создаётся окно и грузится страница
        ctx = WebKit.WebContext.get_default()
        ctx.register_uri_scheme("slimhub", self.on_scheme)
        sec = ctx.get_security_manager()
        sec.register_uri_scheme_as_secure("slimhub")
        sec.register_uri_scheme_as_cors_enabled("slimhub")

        view = WebKit.WebView()
        self.view = view
        rgba = Gdk.RGBA()
        rgba.parse("#000000")
        view.set_background_color(rgba)
        s = view.get_settings()
        s.set_enable_developer_extras(bool(self.args.dev))
        s.set_enable_back_forward_navigation_gestures(False)
        s.set_javascript_can_access_clipboard(False)
        s.set_enable_write_console_messages_to_stdout(bool(self.args.dev))

        ucm = view.get_user_content_manager()
        ucm.register_script_message_handler("slimhub", None)
        ucm.connect("script-message-received::slimhub", self.on_message)
        ucm.add_script(WebKit.UserScript.new(
            "window.SLIMHUB_BOOT = " + _json(self.boot_data()) + ";",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

        view.connect("load-changed", self.on_load_changed)
        view.connect("decide-policy", self.on_decide_policy)
        view.connect("web-process-terminated", self.on_crash)
        self.page_guard = watchdog.page_guard(view, "Slimhub")      # страница не отвечает — перезапуск процесса WebKit
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="Slimhub")
        prepare_text_input(win)   # экранная клавиатура slimhub-osk (imfix.py)
        win.set_default_size(1280, 720)
        win.set_child(view)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_capture)
        # отпускание — чтобы автоповтор мультимедийной кнопки не считался новым нажатием
        keys.connect("key-released", self.on_key_release)
        win.add_controller(keys)
        if not self.args.windowed:
            win.fullscreen()
        self.window = win
        view.load_uri("slimhub://app/index.html")
        win.present()
        view.grab_focus()
        self.collector.start()
        self.voice.start()
        self.start_bt_agent()
        self.watch_music()
        self.watch_schedule()
        threading.Thread(target=self.watch_outputs, name="slimhub-outputs", daemon=True).start()

    # Выходы изображения: при старте и при каждом подключении или отключении выхода картинка ставится на свои места;
    # нет выхода с картинкой — картинка на первом подключённом (защита 4). Экран при этом не будится.
    def watch_outputs(self):
        if not outputs.sway_ok():
            return
        try:
            outputs.apply(power=False)
        except Exception:  # noqa: BLE001
            log.exception("выходы: применить при старте")
        timer = [None]

        def changed():
            timer[0] = None
            def run():
                try:
                    outputs.apply(power=False)
                    self.push("outputs", outputs.snapshot())
                except Exception:  # noqa: BLE001
                    log.exception("выходы")
            self.pool.submit(run)
            return False

        def schedule():
            if timer[0]:
                GLib.source_remove(timer[0])
            timer[0] = GLib.timeout_add(1500, changed)
            return False

        while True:
            try:
                p = subprocess.Popen(["swaymsg", "-m", "-r", "-t", "subscribe", '["output"]'], stdout=subprocess.PIPE,
                                     stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                return
            for _line in p.stdout:
                GLib.idle_add(schedule)
            p.wait()
            if self.collector.stop_ev.wait(5):
                return

    # Расписание команд пульта (irschedule.py): идёт, пока работает лаунчер
    def watch_schedule(self):
        def tick():
            self.pool.submit(irschedule.tick)
            return True
        GLib.timeout_add_seconds(irschedule.EVERY, tick)

    # Что играет в «Музыке» (music/now.py): виджет рядом с погодой и строка на затемнённом экране
    def watch_music(self):
        def changed(*_):
            self.push("music", music_now.read())

        def gone(*_):
            # «Музыка» закрылась, в том числе аварийно: убрать виджет и вернуть кнопки пульта программам
            music_now.clear()
            changed()
            self.pool.submit(music_keys.release)

        self.music_file = Gio.File.new_for_path(str(music_now.path())).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.music_file.connect("changed", changed)
        self.music_name = Gio.bus_watch_name(Gio.BusType.SESSION, music_remote.MUSIC_ID, Gio.BusNameWatcherFlags.NONE, None, gone)
        changed()

    # Постоянный агент BlueZ: сопряжение, которое начинает само устройство (телефон-пульт, клавиатура),
    # показывается окном «Разрешить / Отклонить». Без адаптера Bluetooth агент не нужен.
    def start_bt_agent(self):
        self.bt_agent = None
        if not bluetooth.adapters():
            return
        try:
            from slimhub import bt_agent
            agent = bt_agent.Agent(lambda req: self.push("btReq", {"req": req}))
            if agent.start():
                self.bt_agent = agent
        except Exception:  # noqa: BLE001 — без агента лаунчер работает, только запросы от устройств отклоняются
            log.exception("Bluetooth: агент не запущен")

    # Кнопка Menu пульта (CEC «Setup Menu» → KEY_COMPOSE → Menu): GTK/WebKit по ней показывал меню
    # Cut/Copy/Paste/Undo/Redo/Select All в углу экрана и включал экранную клавиатуру, хотя страница клавишу уже
    # обработала и событие contextmenu в странице не приходит. Забираем клавишу на уровне окна, до WebKit.
    def on_key_release(self, _ctl, keyval, _keycode, _state):
        self.media_held.discard(keyval)

    def on_key_capture(self, ctl, keyval, _keycode, state):
        if keyval == Gdk.KEY_Menu:
            self.push("menukey", {})   # лаунчер сам открывает настройки (по настройке «Управление → Меню»)
            return True
        if keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK:
            return True
        # «Пуск/пауза» и перемотка на главном экране управляют музыкой, которая играет в фоне (music/remote.py)
        act = music_remote.MEDIA.get(Gdk.keyval_name(keyval) or "")
        # Нажатие, которое страница не обработала, WebKit возвращает в GTK ещё раз, иногда уже после отпускания: у такого
        # повтора то же время события. Автоповтор при удержании тоже не считается.
        when = ctl.get_current_event_time()
        if act and keyval not in self.media_held and (keyval, when) != self.media_last:
            self.media_held.add(keyval)
            self.media_last = (keyval, when)
            music_remote.mark_key()      # погашенный экран эта кнопка не будит
            music_remote.send(act)
        return False

    def do_shutdown(self):
        if getattr(self, "bt_agent", None):
            self.bt_agent.set_visible(False)   # окно «Bluetooth» могло остаться открытым
        self.collector.stop_ev.set()
        self.voice.shutdown()
        self.preloader.stop()      # скрытые окна живут в своих scope systemd: новая копия лаунчера найдёт их по pid-файлам
        if self.collector.energy_on:
            self.collector.energy.save()   # накопленные кВт·ч не теряются при перезапуске лаунчера
        self.weather_feed.stop()
        self.idle.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    def boot_data(self) -> dict:
        st = storage.storage_info(self.cfg["storage"])
        return {
            "native": True,
            "version": __version__,
            "language": i18n.get_language(),
            "languages": [{"code": c, "name": i18n.language_name(c)} for c in i18n.LANGUAGES],
            "restarted": actions.consume_restart(),  # перезапуск из лаунчера: приветствие скажет об этом
            "settings": config.load_settings(),
            "wallpapers": config.list_wallpapers(),
            "sysinfo": {"host": socket.gethostname(), "os": stats.os_name(), "ip": stats.local_ip(),
                        "storage": st.get("describe") if st.get("kind") != "none" else None},
            "config": {"browserWorkspace": int(self.cfg["browser"]["workspace"])},
            "tz": sysclock.current_tz(),
            # Диалог «?» у AdGuard VPN: реальные команды входа и пользователь службы.
            "vpnHelp": {"serviceUser": self.cfg["vpn"].get("service_user") or "slimhub-vpn",
                        "login": self.cfg["vpn"].get("login_command") or "sudo slimhub-vpn-cli login",
                        "status": self.cfg["vpn"].get("status_command") or "sudo slimhub-vpn-cli status",
                        "sshUser": getpass.getuser(), "host": socket.gethostname()},
        }

    # ---------- схема slimhub:// ----------
    def on_scheme(self, req: WebKit.URISchemeRequest):
        try:
            u = urlparse(req.get_uri())
            if u.netloc == "files":
                self.img_pool.submit(self.load_photo, req, u.path, u.query)
                return
            if u.netloc == "voice":        # картинка результата поиска: ключ в кэше Фильмотеки (voice/search.py)
                k = u.path.lstrip("/")
                if self.voice_images is None:
                    self.voice_images = ImageCache(config.cache_dir() / "cinema" / "img")
                got = self.voice_images.get(k) if len(k) == 40 and k.isalnum() else None
                if got is None:
                    raise FileNotFoundError(k)
                req.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(got[0])), len(got[0]), got[1])
                return
            if u.netloc == "music":            # обложка из кэша «Музыки»
                name = u.path.lstrip("/")
                if not music_now.COVER_RE.match(name):
                    raise FileNotFoundError(name)
                p = config.cache_dir() / "music" / "img" / name
                data = p.read_bytes()
                req.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data), p.with_name(name + ".t").read_text())
                return
            bases = {"app": config.WEB_DIR, "wallpaper": config.wallpaper_dir()}
            base = bases.get(u.netloc)
            if base is None:
                raise FileNotFoundError(u.netloc)
            base = base.resolve()
            path = (base / unquote(u.path).lstrip("/")).resolve()
            if not path.is_relative_to(base) or not path.is_file():
                raise FileNotFoundError(str(path))
            data = path.read_bytes()
            mime = MIME.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
            req.finish(stream, len(data), mime)
        except Exception as e:  # noqa: BLE001
            log.warning("slimhub:// %s: %s", req.get_uri(), e)
            req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", int(Gio.IOErrorEnum.NOT_FOUND)))

    def load_photo(self, req, path: str, query: str):
        """Снимок для окна «Файлы»: slimhub://files/<место>/<папка>/<файл>?<размер>. В пуле потоков; ответ — в главном."""
        res = None
        try:
            place, *parts = [unquote(p) for p in path.lstrip("/").split("/")]
            res = files.image(place, parts, max(64, min(3840, int(query or 320))))
        except Exception as e:  # noqa: BLE001 — нечитаемый снимок: на его месте останется значок
            log.debug("снимок %s: %s", path, e)

        def done():
            if res:
                req.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(res[0])), len(res[0]), res[1])
            else:
                req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", int(Gio.IOErrorEnum.NOT_FOUND)))
            return False
        GLib.idle_add(done)

    def on_decide_policy(self, view, decision, dtype):
        # Лаунчер никогда не уходит со своей страницы. Внешние ссылки открываются в браузере.
        if dtype == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if not uri.startswith("slimhub://"):
                decision.ignore()
                if uri.startswith(("http://", "https://")):
                    actions.open_tile({"kind": "url", "mode": "tab", "target": uri}, self.cfg["browser"])
                return True
        elif dtype == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False

    def on_load_changed(self, view, event):
        if event == WebKit.LoadEvent.FINISHED:
            self.ready = True
            # Всё, что пришло, пока страница грузилась (погода, а при перезагрузке и остальное), отдаём сразу.
            for kind, data in list(self.last.items()):
                self.js("window.slimhub&&window.slimhub.push(" + _json(kind) + "," + _json(data) + ")")
            self.collector.kick()

    def on_crash(self, view, reason):
        log.error("Процесс WebKit завершился (%s), перезагружаю страницу", reason)
        self.ready = False
        GLib.timeout_add_seconds(1, lambda: (view.reload(), False)[1])

    # ---------- мост ----------
    def js(self, code: str):
        if self.view is not None:
            self.view.evaluate_javascript(code, -1, None, None, None, None, None)

    def push(self, kind: str, data):
        """Потокобезопасная отправка данных в интерфейс."""
        def do():
            self.last[kind] = data
            if self.ready:
                self.js("window.slimhub&&window.slimhub.push(" + _json(kind) + "," + _json(data) + ")")
            return False
        GLib.idle_add(do)

    def push_event(self, kind: str, data):
        """Разовое событие: не запоминается и после перезагрузки страницы не повторяется."""
        GLib.idle_add(lambda: (self.ready and self.js("window.slimhub&&window.slimhub.push(" + _json(kind) + "," + _json(data) + ")"),
                               False)[1])

    def reply(self, mid, result):
        self.js("window.slimhub&&window.slimhub.reply(" + _json(mid) + "," + _json(result) + ")")
        return False

    def on_message(self, ucm, value):
        try:
            msg = json.loads(value.to_json(0))
            mid, cmd, args = msg.get("id"), msg.get("cmd"), msg.get("args") or {}
        except (ValueError, AttributeError):
            log.warning("Непонятное сообщение от интерфейса")
            return
        handler = getattr(self, "cmd_" + str(cmd), None)
        if handler is None:
            GLib.idle_add(self.reply, mid, {"ok": False, "error": i18n.t("error.unknown_command", cmd=str(cmd))})
            return

        def run():
            try:
                res = handler(args)
            except Exception as e:  # noqa: BLE001
                log.exception("Команда %s", cmd)
                res = {"ok": False, "error": str(e)[:200]}
            GLib.idle_add(self.reply, mid, res)

        self.pool.submit(run)

    # ---------- команды из интерфейса ----------
    def cmd_saveSettings(self, a):
        config.save_settings(a)
        # Кнопка пульта «Закрыть приложение» — привязка sway (quitkey.py); ошибку покажет интерфейс.
        # Удержание «Выкл. звук» — привязки sway на эти кнопки (outputs/menukey.py).
        return {"ok": True, "quit": quitkey.sync(a), "menu": menukey.sync(a), "pointers": pointers.sync(a), 
                "voice": voicekey.sync(a if voiceservice.installed() else {"voice": False}),
                "cec": cecprefs.sync(a)}

    def quit_short(self) -> None:
        sym = quitkey.saved_keysym()
        if sym:
            menukey.replay_async(sym)

    def cmd_pointers(self, a):
        """Список указателей (мышь, аэромышь пульта) для Настройки → Пульт и ввод → «Аэромышь»."""
        return {"ok": True, "devices": pointers.devices()}

    # ---------- выходы (Настройки → Изображение и звук) ----------
    def cmd_devPower(self, a):
        """Включить или выключить телевизор, монитор, ресивер («screen» — гашение экранов, «all» — всё, чем есть как)."""
        names = [str(x) for x in a.get("devices") or [] if isinstance(x, str)]
        res = [devpower.switch(d, bool(a.get("on")), named="all" not in names) for d in devpower.targets(names)]
        return {"ok": bool(res) and all(r["ok"] for r in res), "results": res}

    def cmd_devPowerToggle(self, a):
        """Кнопка питания, когда в настройке выбраны устройства: переключить только их."""
        res = devpower.toggle([str(x) for x in a.get("devices") or [] if isinstance(x, str)])
        return {"ok": bool(res) and all(r["ok"] for r in res), "on": bool(res) and res[0]["on"], "results": res}

    def cmd_devPowerStatus(self, a):
        return devpower.status()

    # ---------- Broadlink RM4 mini и свои устройства (Настройки → Пульт и ввод) ----------
    def _ir(self, action, *args):
        try:
            value = action(*args)
        except irblaster.Error as e:
            return {"ok": False, "code": e.code}
        return dict(irblaster.status(), **({"value": value} if value else {}))

    def cmd_irStatus(self, a):
        return irblaster.status()

    def cmd_irFind(self, a):
        return self._ir(irblaster.find, str(a.get("host") or ""))

    def cmd_irLearn(self, a):
        return self._ir(irblaster.learn, str(a.get("device") or ""), str(a.get("button") or ""))

    def cmd_irCancel(self, a):
        return self._ir(irblaster.cancel)

    def cmd_irSend(self, a):
        return self._ir(irblaster.send, str(a.get("device") or ""), str(a.get("button") or ""))

    def cmd_irSave(self, a):
        return self._ir(irblaster.save, str(a.get("device") or ""), str(a.get("mode") or ""), a.get("on") is True)

    # ---------- имена устройств для голоса (Настройки → Пульт и ввод → «Имена устройств») ----------
    def cmd_devNames(self, a):
        """action: list (по умолчанию) | set {device, names} | add {type, name} | remove {device} |
        output {device, output} | find {text} — ответ на «Какому устройству?»."""
        action = a.get("action") or "list"
        if action == "find":
            return {"ok": True, "device": devnames.find(str(a.get("text") or ""))}
        if action in ("add", "remove", "output"):
            try:
                if action == "add":
                    device = device_list.add(str(a.get("type") or ""), str(a.get("name") or ""))
                    return {"ok": True, "device": device, "devices": devnames.listing()}
                if action == "remove":
                    device_list.remove(str(a.get("device") or ""))
                else:
                    device_list.set_output(str(a.get("device") or ""), str(a.get("output") or ""))
            except devnames.Error as e:
                return {"ok": False, "code": e.code, "owner": e.owner}
            except irblaster.Error as e:
                return {"ok": False, "code": e.code}
        if action == "set":
            names = a.get("names")
            if not isinstance(names, list):
                return {"ok": False, "code": "name_unknown"}
            try:
                devnames.set_names(str(a.get("device") or ""), names)
            except devnames.Error as e:
                return {"ok": False, "code": e.code, "owner": e.owner}
            except irblaster.Error as e:
                return {"ok": False, "code": e.code}
        return {"ok": True, "devices": devnames.listing()}

    # свои команды устройства
    def cmd_irCmdCheck(self, a):
        return self._ir(irblaster.command_check, str(a.get("device") or ""), str(a.get("name") or ""), str(a.get("cmd") or ""))

    def cmd_irCmdSave(self, a):
        return self._ir(irblaster.command_save, str(a.get("device") or ""), str(a.get("name") or ""),
                        a.get("two") is True, str(a.get("cmd") or ""))

    def cmd_irCmdEdit(self, a):
        name, phrases, before, times = a.get("name"), a.get("phrases"), a.get("before"), a.get("times")
        return self._ir(irblaster.command_edit, str(a.get("device") or ""), str(a.get("cmd") or ""),
                        str(name) if name is not None else None, phrases if isinstance(phrases, list) else None,
                        before if isinstance(before, bool) else None, times if isinstance(times, list) else None)

    def cmd_irCmdRemove(self, a):
        return self._ir(irblaster.command_remove, str(a.get("device") or ""), str(a.get("cmd") or ""))

    def cmd_irCmdSend(self, a):
        on = a.get("on")
        return self._ir(irblaster.command_send, str(a.get("device") or ""), str(a.get("cmd") or ""),
                        on if isinstance(on, bool) else None)

    def cmd_outputs(self, a):
        return {**outputs.snapshot(), "pending": self.out_rollback is not None}

    def cmd_outputsAudio(self, a):
        return outputs.set_audio(str(a.get("id") or ""))

    def cmd_outputsPicture(self, a):
        """Новые выходы с картинкой. confirm — ждать подтверждения 15 с, иначе вернуть прежние (защита 2)."""
        names = [x for x in (a.get("picture") or []) if isinstance(x, str)]
        old = outputs.effective_picture(outputs.video_outputs(), outputs.load_picture())
        res = outputs.set_picture(names)
        if not res.get("ok"):
            return res
        if a.get("confirm"):
            def arm():
                self.cancel_out_rollback()
                if self.out_rollback_prev is None:     # вторая смена до ответа: откат всё равно к самым первым
                    self.out_rollback_prev = old
                self.out_rollback = GLib.timeout_add_seconds(15, self.out_rollback_fire)
                return False
            GLib.idle_add(arm)
        return {**res, **outputs.snapshot()}

    def cancel_out_rollback(self):
        if self.out_rollback:
            GLib.source_remove(self.out_rollback)
        self.out_rollback = None

    def out_rollback_fire(self):
        self.out_rollback = None
        prev, self.out_rollback_prev = self.out_rollback_prev, None
        if prev:
            def run():
                outputs.set_picture(prev)
                self.push("outputs", {**outputs.snapshot(), "reverted": True})
            self.pool.submit(run)
        return False

    def cmd_outputsConfirm(self, a):
        """Ответ на «Применить настройки?»: keep — оставить, иначе сразу откатить."""
        keep = bool(a.get("keep"))
        def do():
            if self.out_rollback:
                self.cancel_out_rollback()
                if keep:
                    self.out_rollback_prev = None
                else:
                    self.out_rollback_fire()
            return False
        GLib.idle_add(do)
        return {"ok": True}

    def cmd_setLanguage(self, a):
        """Переключатель языка в настройках: сообщения ядра (ошибки, погода) сразу на новом языке."""
        code = i18n.normalize(a.get("language"))
        if code is None:
            return {"ok": False, "error": i18n.t("error.bad_language")}
        i18n.set_language(code)
        return {"ok": True, "language": code}

    def cmd_open(self, a):
        tile = a.get("tile") or {}
        res = actions.open_tile(tile, self.cfg["browser"], reveal=preload.reveal)
        if res.get("ok"):
            self.preloader.opened(tile)    # частота и давность запусков: какие приложения готовить заранее
        return res

    def cmd_preload(self, a):
        """«Улучшение быстродействия»: {level: off|low|medium|high|max, tiles: [ярлыки главного экрана]}."""
        return self.preloader.configure(a.get("level"), a.get("tiles"))

    def cmd_listApps(self, a):
        return {"ok": True, "apps": apps.installed_apps()}

    def cmd_power(self, a):
        action = a.get("action")
        if action == "relaunch":
            GLib.idle_add(lambda: (actions.power("relaunch", self.cfg["power"]), False)[1])
            return {"ok": True}
        return actions.power(action, self.cfg["power"])

    def cmd_musicKey(self, a):
        """Управление фоновой музыкой на затемнённом экране: toggle | next | prev (D-Bus «Музыки», music/remote.py)."""
        act = a.get("action")
        if act not in ("toggle", "next", "prev"):
            return {"ok": False}
        music_remote.mark_key()
        return {"ok": music_remote.send(act)}

    def cmd_volume(self, a):
        """Кнопки громкости из настроек «Кнопки»: up | down | mute | get → уровень и «без звука».
        Изменение громкости показывает плашку сверху экрана (outputs/osd.py), как кнопки громкости в других программах."""
        act = a.get("action")
        return actions.volume(act) if act == "get" else volume.change(act)

    # --- экран завершения: этапы подготовки (JS вызывает их перед командой power) ---
    def cmd_closeApps(self, a):
        """Закрыть окна программ (кроме лаунчера), чтобы они сохранили данные до выключения."""
        return actions.close_app_windows((APP_ID,))

    def cmd_stopBackground(self, a):
        """Остановить фоновые опросы и таймер выключения экрана."""
        self.collector.paused.set()
        self.idle.stop()
        self.preloader.pause()     # скрытые окна закрываются: в них нет ничего, что нужно сохранить
        if self.collector.energy_on:
            self.collector.energy.save()
        return {"ok": True}

    def cmd_resumeBackground(self, a):
        """Откат stopBackground, если команда питания не прошла и лаунчер остаётся на экране."""
        self.collector.paused.clear()
        self.preloader.resume()
        self.collector.kick()
        return {"ok": True}

    def cmd_tipiIpFix(self, a):
        """«Требует внимания» → «Исправить»: поставить в Runtipi текущий адрес сервера (помощник slimhub-tipi-ip, root)."""
        try:
            r = subprocess.run(["sudo", "-n", "/usr/local/sbin/slimhub-tipi-ip", "fix"], capture_output=True, text=True, timeout=240)
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            res = {"ok": False, "error": "helper"}
        self.collector.cache["tipiIp"] = tipiip.summary()
        self.collector.kick("stats")
        return {"ok": bool(res.get("ok")), "error": res.get("error"), "new": res.get("addr") or res.get("new")}

    def cmd_vpn(self, a):
        loc = a.get("location")
        res = vpn.switch(self.cfg["vpn"], bool(a.get("on")), loc if isinstance(loc, str) else None)
        self.collector.kick("vpn", "internet", "stats")
        return res

    def cmd_vpnLocations(self, a):
        return vpn.locations(self.cfg["vpn"])

    def cmd_vpnExclusions(self, a):
        """Сайты без VPN (исключения AdGuard VPN): action = get | add | remove | mode; items — строки как ввёл человек."""
        action = a.get("action")
        if action == "get":
            return vpn.exclusions(self.cfg["vpn"])
        if action == "mode" and a.get("mode") in ("general", "selective"):
            return vpn.change_exclusions(self.cfg["vpn"], "mode", mode=a["mode"])
        if action in ("add", "remove") and isinstance(a.get("items"), list):
            items = [vpn.site(x) for x in a["items"] if isinstance(x, str)][:20]
            if not items or None in items:
                return {"ok": False, "code": "bad_site"}
            res = vpn.change_exclusions(self.cfg["vpn"], action, items=items)
            self.collector.kick("internet")
            return res
        return {"ok": False, "error": i18n.t("error.bad_args")}

    def cmd_vpnLogin(self, a):
        """Вход в AdGuard VPN по QR-коду и коду устройства: action = start | cancel | status."""
        res = vpn.login(self.cfg["vpn"], a.get("action") if isinstance(a.get("action"), str) else "status")
        if res.get("state") == "success":
            self.collector.kick("vpn", "internet", "stats")
        return res

    # ---- Wi-Fi (окно «Сети Wi-Fi»): NetworkManager через nmcli, только адаптер Wi-Fi ----
    def cmd_wifiList(self, a):
        """Сети рядом. rescan — искать заново (несколько секунд), иначе последний результат NetworkManager."""
        return wifi.scan(bool(a.get("rescan")))

    def cmd_wifiConnect(self, a):
        """Подключиться: {ssid, password?}. Пароль не нужен для открытой или сохранённой сети."""
        ssid, pw = a.get("ssid"), a.get("password")
        if not isinstance(ssid, str) or (pw is not None and not isinstance(pw, str)):
            return {"ok": False, "code": "bad_args", "error": i18n.t("error.bad_args")}
        res = wifi.connect(ssid, pw if pw else None)
        self.collector.kick("wifi", "internet", "stats")
        return res

    def cmd_wifiCancel(self, a):
        return wifi.cancel()

    def cmd_wifiForget(self, a):
        res = wifi.forget(a.get("ssid") if isinstance(a.get("ssid"), str) else "")
        self.collector.kick("wifi", "internet", "stats")
        return res

    def cmd_wifiRadio(self, a):
        res = wifi.set_radio(bool(a.get("on")))
        self.collector.kick("wifi", "stats")
        return res

    # ---- Bluetooth (окно «Bluetooth»): BlueZ через bluetoothctl ----
    def cmd_btList(self, a):
        """Сопряжённые и найденные рядом устройства. scan — искать заново (~8 с)."""
        return bluetooth.devices(bool(a.get("scan")))

    def cmd_btConnect(self, a):
        """Подключение в фоне: action = start {mac} | status | cancel. Сопряжение с кодом — через status (state passkey)."""
        act = a.get("action") if isinstance(a.get("action"), str) else "status"
        if act == "start":
            return bluetooth.connect_start(a.get("mac"))
        if act == "cancel":
            res = bluetooth.connect_cancel()
        else:
            res = bluetooth.connect_status()
        if res.get("state") in ("done", "cancelled", "failed"):
            self.collector.kick("bt", "stats")
            if getattr(self, "bt_agent", None):   # сопряжение шло через агента bluetoothctl — вернуть свой
                GLib.idle_add(self.bt_agent.reclaim)
        return res

    def cmd_btAnswer(self, a):
        """Ответ на запрос устройства (окно «Разрешить / Отклонить»): {id, accept}."""
        agent = getattr(self, "bt_agent", None)
        if agent is None:
            return {"ok": False, "error": i18n.t("bt.err_agent")}
        GLib.idle_add(agent.answer, a.get("id"), bool(a.get("accept")))
        return {"ok": True}

    def cmd_btVisible(self, a):
        """Пока открыто окно «Bluetooth», сервер виден другим устройствам и принимает сопряжение: {on}."""
        agent = getattr(self, "bt_agent", None)
        if agent is None:
            return {"ok": False, "error": i18n.t("bt.err_agent")}
        return agent.set_visible(bool(a.get("on")))

    def cmd_btDisconnect(self, a):
        res = bluetooth.disconnect(a.get("mac"))
        self.collector.kick("bt", "stats")
        return res

    def cmd_btForget(self, a):
        res = bluetooth.forget(a.get("mac"))
        self.collector.kick("bt", "stats")
        return res

    def cmd_btPower(self, a):
        res = bluetooth.set_power(bool(a.get("on")))
        self.collector.kick("bt", "stats")
        return res

    # ---- дата, время и часовой пояс (Настройки → Система): systemd-timedated через timedatectl ----
    def cmd_clockState(self, a):
        return sysclock.state()

    def cmd_clockZones(self, a):
        return sysclock.zones()

    def cmd_clockSet(self, a):
        """{tz} — часовой пояс | {ntp: bool} — синхронизация по сети | {time: 'ГГГГ-ММ-ДД ЧЧ:ММ:СС'} — вручную."""
        if "tz" in a:
            res = sysclock.set_timezone(a.get("tz"))
        elif "ntp" in a:
            res = sysclock.set_ntp(bool(a.get("ntp")))
        elif "time" in a:
            res = sysclock.set_time(a.get("time"))
        else:
            return {"ok": False, "error": i18n.t("error.bad_args")}
        self.collector.kick("stats")
        return res

    # ---- раскладки физической клавиатуры (Настройки → Пульт и ввод): XKB в sway ----
    def cmd_kbCatalog(self, a):
        return xkb.catalog(i18n.normalize(a.get("lang")) or i18n.get_language())

    def cmd_kbState(self, a):
        return xkb.state()

    def cmd_kbApply(self, a):
        """{layouts: [{layout, variant}], switch: 'grp:…'} — применить сразу и сохранить."""
        return xkb.apply(a.get("layouts"), a.get("switch"))

    # ---- мастер RAID: состояние читается без прав root, изменения делает только помощник slimhub-raid ----
    def cmd_raidInfo(self, a):
        return raid.info(self.cfg["raid"])

    def cmd_raidPlan(self, a):
        disks = a.get("disks")
        if not isinstance(disks, list) or not all(isinstance(x, str) for x in disks):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        return raid.plan(disks)

    def cmd_raidCreate(self, a):
        disks, level = a.get("disks"), a.get("level")
        if not isinstance(disks, list) or not all(isinstance(x, str) for x in disks) or not isinstance(level, str):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        if files.busy():                       # мастер переносит медиатеку на массив: дописанное в это время потерялось бы
            return {"ok": False, "error": files.message({"error": "busy"})}
        res = raid.create(self.cfg["raid"], level, disks, extra=bool(a.get("extra")), in_media=bool(a.get("inMedia")))
        if res.get("ok") and a.get("extra") and a.get("inMedia"):
            storages.LINKS.start(None, True)
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidAdd(self, a):
        array, disk = a.get("array"), a.get("disk")
        if not isinstance(array, str) or not isinstance(disk, str):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = raid.add(self.cfg["raid"], array, disk, bool(a.get("ignoreSmart")))
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidMedia(self, a):
        name, show = a.get("name"), bool(a.get("show"))
        if not isinstance(name, str) or not raidctl.EXTRA_RE.match(name):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        if files.busy():
            return {"ok": False, "error": files.message({"error": "busy"})}
        if not show:                                     # сначала Jellyfin забывает папки: иначе он искал бы их в пустом месте
            storages.LINKS.apply(name, False)
        res = raid.media(self.cfg["raid"], name, show)
        if res.get("ok") and show:
            storages.LINKS.start(name, True)
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidStart(self, a):
        res = raid.start(self.cfg["raid"])
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidJob(self, a):
        self.collector.kick("raid", "storage")
        return {"ok": True, "job": raid.job()}

    # ---- резервное копирование: всё делает помощник slimhub-backup (slimhub/backupctl.py) ----
    def cmd_backup(self, a):
        action, data = a.get("action"), a.get("data")
        if not isinstance(action, str) or (data is not None and not isinstance(data, dict)):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = backup.call(self.cfg.get("backup") or {}, action, data)
        if action in ("run", "restore", "vpn-retry"):
            self.collector.kick("stats", "containers", "vpn")
        return res

    # ---- хранилища (облака и диски для Фильмотеки и копий): помощник slimhub-storage (slimhub/storagectl.py) ----
    def cmd_storage(self, a):
        action, data = a.get("action"), a.get("data")
        if not isinstance(action, str) or (data is not None and not isinstance(data, dict)):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = storages.call({}, action, data)
        if action in ("disk-add", "remove", "lib-add", "lib-retry", "lib-remove", "rename"):
            self.collector.kick("stats")
        return res

    # ---- сетевые папки (SMB): всё, что требует прав, делает помощник slimhub-shares (slimhub/sharesctl.py) ----
    def cmd_shares(self, a):
        action, data = a.get("action"), a.get("data")
        if not isinstance(action, str) or (data is not None and not isinstance(data, dict)):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = shares.call(self.cfg.get("shares") or {}, action, data)
        if action in ("setup", "share-save", "share-del", "power"):
            self.collector.kick("stats")
        return res

    # ---- голосовой поиск (slimhub/voice) ----
    def cmd_voice(self, a):
        action, data = a.get("action"), a.get("data")
        if not isinstance(action, str) or (data is not None and not isinstance(data, dict)):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        return self.voice.call(action, data or {})

    def cmd_settingsCatalog(self, a):
        return {"ok": True, "items": voice_catalog.searchable()}

    def voice_web_key(self) -> str:
        """Имя привязанной кнопки «Голосовой поиск» для окон «Проверка кнопок» и назначения."""
        keys = keymap.normalize((config.load_settings() or {}).get("keys"))["voice"]
        return next((k for k in keys if k and quitkey.keysym(k)), "")

    def wake_screen(self):
        """Кнопка микрофона пульта — не событие ввода: погасший экран swayidle сам не включит."""
        if outputs.sway_ok():
            try:
                outputs.idle_on()
            except Exception:  # noqa: BLE001
                log.exception("включение экрана")

    # ---- USB-диски и окно «Файлы»: всё, что требует прав, делает помощник slimhub-files (slimhub/filesctl.py) ----
    def cmd_files(self, a):
        action, data = a.get("action"), a.get("data")
        if not isinstance(action, str) or (data is not None and not isinstance(data, dict)):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = files.call(self.cfg.get("files") or {}, action, data)
        if action in ("eject", "close"):
            self.collector.kick("usb", "stats")
        return res

    def cmd_weather(self, a):
        city = (a.get("city") or "").strip()
        if not city:
            return {"ok": False, "error": i18n.t("error.city_not_set")}
        # Результат придёт событием weather от WeatherFeed; тот же город повторно не запрашивается.
        self.weather_feed.set_target(city, "F" if a.get("units") == "F" else "C")
        return {"ok": True}

    def cmd_weatherForecast(self, a):
        """Прогноз на неделю для экрана голосового помощника («какая погода завтра»): {city, units}."""
        city = (a.get("city") or "").strip()
        if not city:
            return {"ok": False, "error": i18n.t("error.city_not_set")}
        return weather.forecast(city, "F" if a.get("units") == "F" else "C")

    def cmd_setIdle(self, a):
        res = {}
        GLib.idle_add(lambda: (res.update(self.idle.set(int(a.get("screenOff") or 0), bool(a.get("restart")))), False)[1])
        return {"ok": True}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub", description="Slimhub — ТВ-лаунчер для медиасервера")
    p.add_argument("--windowed", action="store_true", help="обычное окно вместо полноэкранного")
    p.add_argument("--dev", action="store_true", help="инструменты разработчика WebKit (правый клик → Inspect)")
    p.add_argument("--debug", action="store_true", help="подробный журнал")
    p.add_argument("--version", action="version", version="slimhub " + __version__)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    voice_setup_log()   # журнал голосового поиска (~/.local/state/slimhub/voice.log, хранится 3 дня)
    # Сторожок (watchdog.py): зависший главный цикл — выход с кодом 70, systemd перезапустит лаунчер; пульс systemd
    # (WatchdogSec) и наблюдение за остальными программами Slimhub. С --dev (отладчик останавливает программу) не завершает.
    watchdog.start("launcher", enabled=not args.dev, systemd=True, supervise=True)
    # app_id окна на Wayland = prgname. Нужен для правил sway (assign … workspace 1).
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Slimhub")
    app = SlimhubApp(args)
    try:   # привязка кнопки пульта «Закрыть приложение» могла разойтись с настройкой (файл удалён, sway перезапущен)
        quitkey.sync(config.load_settings())
    except Exception:  # noqa: BLE001
        log.exception("кнопка «Закрыть приложение»")
    try:   # служба HDMI-CEC читает свой файл: после установки или обновления его ещё может не быть
        cecprefs.sync(config.load_settings())
    except Exception:  # noqa: BLE001
        log.exception("настройки HDMI-CEC")
    try:   # то же для удержания «Выкл. звук»
        menukey.sync(config.load_settings())
    except Exception:  # noqa: BLE001
        log.exception("удержание «Выкл. звук»")
    try:   # то же для кнопки «Голосовой поиск»
        voicekey.sync(config.load_settings() if voiceservice.installed() else {"voice": False})
    except Exception:  # noqa: BLE001
        log.exception("кнопка «Голосовой поиск»")
    try:   # отключённые указатели: после перезапуска sway настройки ввода сбрасываются
        pointers.sync(config.load_settings())
    except Exception:  # noqa: BLE001
        log.exception("отключение указателей")
    try:   # громкость по устройствам: память у каждого, шаг 5 %, при смене устройства не больше 60 %
        sinkvol.start()
    except Exception:  # noqa: BLE001
        log.exception("громкость по устройствам")
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    # Кнопка Home: sway сам переключает на стол 1 и не передаёт клавишу окну, поэтому о нажатии лаунчер узнаёт
    # от sway через действие D-Bus «home» (system/sway.conf) и ставит фокус на ярлыки главного экрана.
    home = Gio.SimpleAction.new("home", None)
    home.connect("activate", lambda *_: app.push("home", {}))
    app.add_action(home)
    # Фильмотека открывает окно «Хранилища» (кнопка «Добавить хранилище»): переключает стол и сообщает сюда
    stores_act = Gio.SimpleAction.new("storages", None)
    stores_act.connect("activate", lambda *_: app.push("storages", {}))
    app.add_action(stores_act)
    # Кнопка питания (XF86PowerOff): logind её не обрабатывает (system/logind-slimhub.conf), sway переключает на стол 1
    # и сообщает сюда; что делать — окно «Питание», выключение или ничего — решает лаунчер по настройке «Управление».
    power_act = Gio.SimpleAction.new("power", None)
    power_act.connect("activate", lambda *_: app.push("power", {}))
    app.add_action(power_act)
    # Кнопка питания на пульте телевизора (HDMI-CEC): только меню питания, не зависит от кнопки на корпусе
    tv_act = Gio.SimpleAction.new("tvpower", None)
    tv_act.connect("activate", lambda *_: app.push("tvPower", {}))
    app.add_action(tv_act)
    # Экранная клавиатура (slimhub-osk) сообщает свою высоту: доля высоты экрана, 0 — клавиатура скрыта. Окна с полями
    # ввода поднимаются над ней и опускаются обратно (web/app.js, liftModals).
    # Удержание «Выкл. звук»: sway сообщает о нажатии и отпускании кнопки (outputs/menukey.py, ~/.config/slimhub/sway-menu.conf)
    # Без параметров: привязка, поставленная на лету через swaymsg, теряет кавычки вокруг параметра (menukey.bind_lines)
    for nm in ("muteDown", "muteUp"):
        act = Gio.SimpleAction.new(nm, None)
        act.connect("activate", lambda a, _v: (app.menu_hold.down if a.get_name() == "muteDown" else app.menu_hold.up)())
        app.add_action(act)
    # Кнопка пульта «Закрыть приложение»: то же — нажатие и отпускание, удержание закрывает программу (quitkey.py)
    for nm, fn in (("quitDown", app.quit_hold.down), ("quitUp", app.quit_hold.up)):
        act = Gio.SimpleAction.new(nm, None)
        act.connect("activate", lambda _a, _v, fn=fn: fn())
        app.add_action(act)
    # Долгое «Меню» в киоске (webapp.py) и плеере Фильмотеки (mpv, slimhub-osc.lua): быстрое меню избранных мест VPN
    # поверх программы (vpnpick.py); повторное — закрывает его
    vpn_act = Gio.SimpleAction.new("vpnPicker", None)
    vpn_act.connect("activate", lambda *_: menukey.VpnPicker.toggle())
    app.add_action(vpn_act)
    toggle_act = Gio.SimpleAction.new("muteToggle", None)
    toggle_act.connect("activate", lambda *_: volume.change_async("mute"))
    app.add_action(toggle_act)
    # Кнопки громкости (XF86Audio*): sway меняет громкость через лаунчер, чтобы показать плашку поверх любой программы
    vol_act = Gio.SimpleAction.new("volume", GLib.VariantType.new("s"))
    vol_act.connect("activate", lambda _a, v: volume.change_async(v.get_string()) if v.get_string() in ("up", "down", "mute") else None)
    app.add_action(vol_act)
    # Кнопка «Голосовой поиск» в любой программе (voice/key.py): решает страница — это может быть и проверка кнопок
    voice_act = Gio.SimpleAction.new("voice", None)
    voice_act.connect("activate", lambda *_: (logging.getLogger("slimhub.voice.key").info("кнопка из sway (привязка)"),
                                              app.push_event("voiceKey", {"key": app.voice_web_key()})))
    app.add_action(voice_act)
    osk_act = Gio.SimpleAction.new("osk", GLib.VariantType.new("d"))
    osk_act.connect("activate", lambda _a, v: app.push("osk", {"h": max(0.0, min(0.9, float(v.get_double())))}))
    app.add_action(osk_act)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
