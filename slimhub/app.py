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
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__  # noqa: E402
from slimhub import actions, apps, config, docker, i18n, raid, stats, storage, vpn, weather  # noqa: E402
from slimhub import diag  # noqa: E402  DIAG: вырезать перед релизом (docs/09-diagnostics.md)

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
        self.next = {}
        self.cache = {"inet": False, "vpn": vpn.unknown_state(), "raid": {}, "storage": {"kind": "none"}}

    def due(self, key: str, every: float, now: float) -> bool:
        if now >= self.next.get(key, 0):
            self.next[key] = now + every
            return True
        return False

    def kick(self, *keys: str):
        """Обновить указанные источники немедленно (например, после переключения VPN)."""
        for k in keys or ("stats", "containers", "vpn", "internet", "storage", "raid"):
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
                if self.due("raid", iv["raid"], now):
                    self.cache["raid"] = raid.hint(self.cfg["raid"])
                if self.due("storage", max(iv["stats"], 15), now):
                    self.cache["storage"] = storage.storage_info(self.cfg["storage"])
                if self.due("stats", iv["stats"], now):
                    st = self.cache["storage"]
                    self.app.push("stats", {
                        "cpu": self.cpu.percent(),
                        "cpuTemp": stats.cpu_temp(),
                        "ram": stats.memory(),
                        "sys": stats.disk("/"),
                        "storage": {k: v for k, v in st.items() if k != "describe"},
                        "lan": stats.lan(),
                        "inet": self.cache["inet"],
                        "vpn": self.cache["vpn"],
                        "raid": self.cache["raid"],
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
        self.idle = actions.IdleManager(self.cfg["idle"])
        self.collector = Collector(self)
        self.window = None
        # Последние значения живых данных: страница, загрузившаяся позже (или перезагрузившаяся после сбоя WebKit),
        # получает их сразу, а не ждёт следующего опроса.
        self.last: dict = {}
        # Погода грузится в своём потоке с самого старта приложения, раньше окна и страницы.
        self.weather_feed = weather.WeatherFeed(lambda d: self.push("weather", d), config.cache_dir() / "weather.json")
        st = config.load_settings() or {}
        if isinstance(st.get("city"), str) and st["city"].strip():
            self.weather_feed.set_target(st["city"], st.get("units") or "C")
        # DIAG: диагностика отрисовки на время разработки (docs/09-diagnostics.md). Вырезать перед релизом.
        dcfg = self.cfg.get("diag") or {}
        self.diag = diag.Session(dcfg, config.state_dir() / "sway.log") if dcfg.get("enabled") else None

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
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="Slimhub")
        win.set_default_size(1280, 720)
        win.set_child(view)
        if not self.args.windowed:
            win.fullscreen()
        self.window = win
        if self.diag:  # DIAG
            self.diag.attach(self, win, view)
        view.load_uri("slimhub://app/index.html")
        win.present()
        view.grab_focus()
        self.collector.start()

    def do_shutdown(self):
        self.collector.stop_ev.set()
        self.weather_feed.stop()
        if self.diag:  # DIAG
            self.diag.stop()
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
            "restarted": actions.consume_restart(),
            "diag": bool(self.diag),  # DIAG: включает diag.js  # перезапуск из лаунчера: приветствие скажет об этом
            "settings": config.load_settings(),
            "wallpapers": config.list_wallpapers(),
            "sysinfo": {"host": socket.gethostname(), "os": stats.os_name(), "ip": stats.local_ip(),
                        "storage": st.get("describe") if st.get("kind") != "none" else None},
            "config": {"browserWorkspace": int(self.cfg["browser"]["workspace"])},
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
        if self.diag:  # DIAG
            self.diag.event("webkit.load", event=event.value_nick)
        if event == WebKit.LoadEvent.FINISHED:
            self.ready = True
            # Всё, что пришло, пока страница грузилась (погода, а при перезагрузке и остальное), отдаём сразу.
            for kind, data in list(self.last.items()):
                self.js("window.slimhub&&window.slimhub.push(" + _json(kind) + "," + _json(data) + ")")
            self.collector.kick()

    def on_crash(self, view, reason):
        log.error("Процесс WebKit завершился (%s), перезагружаю страницу", reason)
        if self.diag:  # DIAG
            self.diag.event("webkit.crash", reason=getattr(reason, "value_nick", str(reason)))
        self.ready = False
        GLib.timeout_add_seconds(1, lambda: (view.reload(), False)[1])

    # ---------- DIAG: отладка (вырезать перед релизом, docs/09-diagnostics.md) ----------
    def gtk_state(self) -> dict:
        win, view = self.window, self.view
        if win is None:
            return {}
        st = {"visible": win.get_visible(), "mapped": win.get_mapped(), "active": win.is_active(),
              "fullscreen": win.is_fullscreen(), "size": [win.get_width(), win.get_height()], "ready": self.ready}
        if hasattr(win, "is_suspended"):  # GTK 4.12+: окно скрыто композитором (другой рабочий стол)
            st["suspended"] = win.is_suspended()
        if view is not None:
            st["view"] = {"size": [view.get_width(), view.get_height()], "scale": view.get_scale_factor(),
                          "opacity": view.get_opacity(), "loading": view.is_loading()}
            st["window_opacity"] = win.get_opacity()
        renderer = win.get_renderer() if win.get_realized() else None
        st["renderer"] = type(renderer).__name__ if renderer else None
        return st

    def dump_debug(self, incident: str | None = None):
        """Действие debug-dump: состояние окна GTK и интерфейса (window.slimhubDebug) в журнал или в папку инцидента."""
        log.warning("DEBUG gtk=%s", _json(self.gtk_state()))
        # Ответ приходит обычным сообщением моста (cmd_debugDump). Читать результат через
        # evaluate_javascript_finish нельзя: в WebKitGTK 6 это роняет процесс (segfault в libjavascriptcoregtk).
        self.js("window.slimhubDebug && window.Slimhub && window.Slimhub.call('debugDump', {ui: window.slimhubDebug(), incident: "
                + _json(incident) + "})")

    def cmd_debugDump(self, a):
        text = str(a.get("ui"))
        if self.diag and a.get("incident") and self.diag.ui_dump(a.get("incident"), text):
            return {"ok": True}
        log.warning("DEBUG ui=%s", text[:6000])
        return {"ok": True}

    def cmd_diagEvent(self, a):
        """События интерфейса (diag.js) в журнал диагностики."""
        if self.diag:
            data = a.get("data") if isinstance(a.get("data"), dict) else {}
            # ключ "kind" из данных конфликтует с именем параметра event(); переименовываем
            fields = {("data_kind" if str(k) in ("kind", "self") else str(k)[:40]): v for k, v in data.items()}
            self.diag.event("ui." + str(a.get("kind") or "?")[:40], **fields)
        return {"ok": True}

    def cmd_diagSnapshot(self, a):
        """Ручной инцидент из интерфейса (F9)."""
        if not self.diag:
            return {"ok": False, "error": i18n.t("error.diag_disabled")}
        GLib.idle_add(lambda: (self.diag.snapshot(str(a.get("reason") or "manual")), False)[1])
        return {"ok": True}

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
        return actions.open_tile(tile, self.cfg["browser"], self.cfg["kiosk"])

    def cmd_listApps(self, a):
        return {"ok": True, "apps": apps.installed_apps()}

    def cmd_power(self, a):
        action = a.get("action")
        if action == "relaunch":
            GLib.idle_add(lambda: (actions.power("relaunch", self.cfg["power"]), False)[1])
            return {"ok": True}
        return actions.power(action, self.cfg["power"])

    # --- экран завершения: этапы подготовки (JS вызывает их перед командой power) ---
    def cmd_closeApps(self, a):
        """Закрыть окна программ (кроме лаунчера), чтобы они сохранили данные до выключения."""
        return actions.close_app_windows((APP_ID,))

    def cmd_stopBackground(self, a):
        """Остановить фоновые опросы и таймер выключения экрана."""
        self.collector.paused.set()
        self.idle.stop()
        return {"ok": True}

    def cmd_resumeBackground(self, a):
        """Откат stopBackground, если команда питания не прошла и лаунчер остаётся на экране."""
        self.collector.paused.clear()
        self.collector.kick()
        return {"ok": True}

    def cmd_vpn(self, a):
        loc = a.get("location")
        res = vpn.switch(self.cfg["vpn"], bool(a.get("on")), loc if isinstance(loc, str) else None)
        self.collector.kick("vpn", "internet", "stats")
        return res

    def cmd_vpnLocations(self, a):
        return vpn.locations(self.cfg["vpn"])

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
        res = raid.create(self.cfg["raid"], level, disks)
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidAdd(self, a):
        array, disk = a.get("array"), a.get("disk")
        if not isinstance(array, str) or not isinstance(disk, str):
            return {"ok": False, "error": i18n.t("error.bad_args")}
        res = raid.add(self.cfg["raid"], array, disk, bool(a.get("ignoreSmart")))
        self.collector.kick("raid", "storage", "stats")
        return res

    def cmd_raidJob(self, a):
        self.collector.kick("raid", "storage")
        return {"ok": True, "job": raid.job()}

    def cmd_weather(self, a):
        city = (a.get("city") or "").strip()
        if not city:
            return {"ok": False, "error": i18n.t("error.city_not_set")}
        # Результат придёт событием weather от WeatherFeed; тот же город повторно не запрашивается.
        self.weather_feed.set_target(city, "F" if a.get("units") == "F" else "C")
        return {"ok": True}

    def cmd_setIdle(self, a):
        res = {}
        GLib.idle_add(lambda: (res.update(self.idle.set(int(a.get("screenOff") or 0))), False)[1])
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
    # app_id окна на Wayland = prgname. Нужен для правил sway (assign … workspace 1).
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Slimhub")
    app = SlimhubApp(args)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    # Кнопка Home: sway сам переключает на стол 1 и не передаёт клавишу окну, поэтому о нажатии лаунчер узнаёт
    # от sway через действие D-Bus «home» (system/sway.conf) и ставит фокус на ярлыки главного экрана.
    home = Gio.SimpleAction.new("home", None)
    home.connect("activate", lambda *_: app.push("home", {}))
    app.add_action(home)
    # Снимок состояния окна и интерфейса в журнал — действие D-Bus «debug-dump» (docs/08-troubleshooting.md).
    # Не сигнал: SIGUSR1 занят сборщиком мусора JavaScriptCore, перехват роняет процесс.
    act = Gio.SimpleAction.new("debug-dump", None)  # DIAG
    act.connect("activate", lambda *_: app.dump_debug())
    app.add_action(act)
    # DIAG: ручной инцидент снаружи: gdbus … ActivateAction diag-snapshot [] {}
    snap = Gio.SimpleAction.new("diag-snapshot", None)
    snap.connect("activate", lambda *_: app.diag.snapshot("dbus") if app.diag else log.warning("DIAG выключена"))
    app.add_action(snap)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
