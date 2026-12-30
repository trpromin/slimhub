"""«ТВ»: окно GTK4 + WebKitGTK 6.0, как у «Музыки»; видео — отдельным окном mpv поверх него (player.py).

    python3 -m slimhub.tv [--windowed] [--dev] [--debug]

Интерфейс (tv/web) отдаётся по схеме slimhub-tv://app/…, общие файлы лаунчера — slimhub-tv://app/web/…, общий стиль
«Музыки» — slimhub-tv://app/music/…, логотипы — slimhub-tv://logo/<страна>/<канал> (Python скачивает и хранит на диске).
Мост: JS → Python webkit.messageHandlers.tv.postMessage({id, cmd, args}); Python → JS window.tv.reply / window.tv.push.
Голосовая команда лаунчера — действие D-Bus voiceText (или --voice): {"action": …, "channel": …} (voice/intent.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlparse

from slimhub import webkitenv  # noqa: E402

# Те же меры против замерзания окна WebKit, что в «Музыке» (webkitenv.py)
webkitenv.apply(render=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, __version__, config, i18n, preload, watchdog, webshow  # noqa: E402
from slimhub.cinema import themes  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.imgcache import ImageCache  # noqa: E402
from slimhub.music import remote as music_remote  # noqa: E402

from . import check, countries  # noqa: E402
from .catalog import fetch  # noqa: E402
from .playback import Playback  # noqa: E402
from .player import MpvPlayer  # noqa: E402
from .service import Library  # noqa: E402
from .store import EVERY  # noqa: E402

log = logging.getLogger("slimhub.tv")

TV_ID = APP_ID + ".tv"
VOICE_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")     # голосовой поиск установлен
SCHEME = "slimhub-tv"
WEB_DIR = config.PKG_DIR / "tv" / "web"
MUSIC_WEB = config.PKG_DIR / "music" / "web"
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


def parse_voice(text) -> dict | None:
    """--voice / действие voiceText: {"action": "open" | "next" | …, "channel": "…", "digit": 3}."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("action"), str):
        return None
    out = {"action": d["action"], "play": bool(d.get("play"))}
    for k in ("channel", "digit", "tab", "category"):
        if isinstance(d.get(k), (str, int)):
            out[k] = " ".join(str(d[k]).split())[:120]
    return out


class TvApp(Gtk.Application):
    def __init__(self, args):
        super().__init__(application_id=TV_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.args = args
        cfg = config.load_config()
        self.settings = config.load_settings() or {}
        i18n.set_language(os.environ.get("SLIMHUB_LANG") or self.settings.get("language") or cfg.get("language"))
        self.theme = self.settings.get("theme") if self.settings.get("theme") in themes.THEMES else themes.DEFAULT
        self.settings_mtime = self._settings_mtime()
        self.view = self.window = self.hidden = self.watch = None
        self.ready = False
        self.voice_pending = None
        self.asked: dict = {}       # id запроса страницы → (команда, время): сколько думали и сколько байт ответили
        self.tick_at = time.monotonic()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tv-cmd")
        self.img_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tv-img")      # было 8: меньше одновременных ответов WebKit
        self.lib = Library()
        self.player = MpvPlayer(lambda e, a: self.playback.on_player(e, a), settings=lambda: self.settings,
                                before=lambda: music_remote.send("yield"))      # музыка не играет поверх канала
        self.playback = Playback(self.lib, self.player, self.push)
        self.images = ImageCache(config.cache_dir() / "tv" / "img", limit_mb=100)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        act = Gio.SimpleAction.new("voiceText", GLib.VariantType.new("s"))
        act.connect("activate", lambda _a, v: self.voice_text(v.get_string()))
        self.add_action(act)

    # ---------- голос ----------
    def voice_text(self, text: str):
        d = parse_voice(text)
        if d is None:
            return
        log.info("голосовая команда: %s", d["action"])
        if self.ready:
            self.pool.submit(self.run_voice, d)
        else:
            self.voice_pending = d

    def run_voice(self, cmd: dict):
        try:
            res = self.lib.voice(cmd, self.playback.current)
            do = res["do"]
            if do == "play":
                ids = [(c["cc"], c["id"]) for c in self.lib.favorites()] if res.get("favorites") else None
                self.playback.start(res["cc"], res["id"], ids=ids, ask=False)
            elif do in ("open", "show"):
                self.playback.stop()
                self.push("view", {"tab": res.get("tab") or "all", "cat": res.get("cat") or "", "q": res.get("q") or ""})
            elif do == "step":
                self.playback.voice_step(res["by"])
            elif do == "stop":
                self.playback.stop()
            elif do == "none" and self.playback.state in ("loading", "playing"):
                self.playback.player.resume()       # пока слушали голос, эфир стоял на паузе
            if res.get("changed"):
                self.push("changed", {})
            if res.get("toast"):
                key, params = res["toast"]
                self.playback.toast(i18n.t(key, **params))
        except Exception:  # noqa: BLE001
            log.exception("голосовая команда")

    # ---------- команды страницы ----------
    def state_data(self) -> dict:
        d = self.lib.store.data
        lang = i18n.get_language()
        return {"country": d["country"], "countryName": countries.name(d["country"], lang), "auto": d["auto"],
                "listsInfo": self.lib.brief(), "countries": self.lib.country_list(lang)}

    def cmd_list(self, a):
        """Каналы выбранной страны и избранное. force — скачать списки заново."""
        self.lib.refresh_own()
        self.lib.reload_check()
        channels = self.lib.channels(self.lib.cc, force=bool(a.get("force")))
        # Страница присылает etag прошлого списка: не изменился — сам список не отправляем (сотни КБ через IPC WebKit)
        etag = hashlib.md5(_json(channels).encode(), usedforsecurity=False).hexdigest()
        res = {"ok": True, "etag": etag, "favorites": self.lib.favorites(), **self.state_data()}
        if a.get("etag") == etag and not a.get("force"):
            res["same"] = True
        else:
            res["channels"] = channels
        return res

    def cmd_country(self, a):
        cc = a.get("cc")
        if cc not in countries.CODES and cc != countries.OTHER:
            return {"ok": False, "code": "bad_args"}
        self.lib.store.set("country", cc)
        return self.cmd_list({})

    def cmd_play(self, a):
        stream = a.get("stream")
        return self.playback.start(str(a.get("cc")), str(a.get("id")), stream=stream if isinstance(stream, int) else None,
                                   ids=a.get("ids") or None, ask=not a.get("direct"))

    def cmd_resume(self, a):
        self.playback.resume()
        return {"ok": True}

    def cmd_stop(self, a):
        self.playback.stop()
        return {"ok": True}

    def cmd_fav(self, a):
        what, was = self.lib.put_favorite(str(a.get("cc")), str(a.get("id")), str(a.get("digit")))
        if what == "missing":
            return {"ok": False, "code": "bad_args"}
        ch = self.lib.get(str(a.get("cc")), str(a.get("id")))
        if what == "removed":
            text = i18n.t("tv.fav_removed", name=ch["name"])
        else:
            text = i18n.t("tv.fav_moved" if was else "tv.fav_added", digit=a.get("digit"), name=ch["name"],
                          was=was["name"] if was else "")
        return {"ok": True, "favorites": self.lib.favorites(), "toast": text}

    def cmd_auto(self, a):
        self.lib.store.set("auto", bool(a.get("on")))
        return {"ok": True, **self.state_data()}

    # ---------- «Списки каналов»: встроенные, свои ссылки, папка «Загрузки → tv-playlist» ----------
    def lists_data(self, **extra) -> dict:
        return {"ok": True, "lists": self.lib.lists(i18n.get_language(), refresh=bool(extra.pop("refresh", False))),
                "listsInfo": self.lib.brief(), "check": self.check_data(), **extra}

    def cmd_lists(self, a):
        """Открыли окно: сверить папку и показать все списки."""
        self.lib.scan()
        return self.lists_data()

    def cmd_scan(self, a):
        added, gone = self.lib.scan()
        return self.lists_data(added=added, removed=gone)

    def cmd_seen(self, a):
        self.lib.mark_seen()
        return {"ok": True}

    def cmd_builtin(self, a):
        self.lib.set_builtin(bool(a.get("on")))
        return self.lists_data()

    def cmd_cc(self, a):
        if not self.lib.set_country(str(a.get("cc")), bool(a.get("on"))):
            return {"ok": False, "code": "bad_args"}
        return self.lists_data()

    def cmd_link_add(self, a):
        err, cid = self.lib.add_link(str(a.get("url") or ""))
        if err:
            return {"ok": False, "code": err}
        return self.lists_data(refresh=True, id=cid)

    def cmd_link_edit(self, a):
        err = self.lib.edit_link(str(a.get("id")), str(a.get("url") or ""))
        return {"ok": False, "code": err} if err else self.lists_data(refresh=True)

    def cmd_link_del(self, a):
        return self.lists_data() if self.lib.del_link(str(a.get("id"))) else {"ok": False, "code": "bad_args"}

    def cmd_link_on(self, a):
        return self.lists_data() if self.lib.set_link(str(a.get("id")), bool(a.get("on"))) else {"ok": False, "code": "bad_args"}

    def cmd_file_on(self, a):
        return self.lists_data() if self.lib.set_file(str(a.get("name")), bool(a.get("on"))) else {"ok": False, "code": "bad_args"}

    # ---------- проверка потоков (check.py): идёт отдельным процессом ----------
    def check_data(self) -> dict:
        res = check.read_json(self.lib.check_path)
        run = check.running()
        return {**self.lib.store.data["check"], "running": run is not None, "i": run["i"] if run else 0,
                "total": run["total"] if run else 0, "backup": check.backup_config() is not None,
                **{k: res.get(k) or 0 for k in ("at", "tried", "removed", "hidden", "returned")},
                "error": res.get("error") or ""}

    def cmd_check_state(self, a):
        self.lib.reload_check()
        return {"ok": True, "check": self.check_data()}

    def cmd_check_set(self, a):
        with self.lib.store.lock:
            cfg = dict(self.lib.store.data["check"])
            if isinstance(a.get("auto"), bool):
                cfg["auto"] = a["auto"]
            if a.get("every") in EVERY:
                cfg.update(every=a["every"], auto=True)
            self.lib.store.set("check", cfg)
        return self.cmd_check_state({})

    def cmd_check_run(self, a):
        if not check.running():
            check.start()
            for _ in range(30):         # дождаться, пока процесс возьмёт замок
                time.sleep(0.1)
                if check.running():
                    break
        return self.cmd_check_state({})

    def cmd_check_stop(self, a):
        check.stop()
        time.sleep(0.3)
        return self.cmd_check_state({})

    def cmd_voice(self, a):
        """Кнопка микрофона: слушает лаунчер, фраза вернётся сюда (контекст tv в slimhub/voice/service.py)."""
        if not shutil.which("gdbus"):
            return {"ok": False, "code": "internal"}
        subprocess.Popen(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path", "/" + APP_ID.replace(".", "/"),
                          "--method", "org.freedesktop.Application.ActivateAction", "voice", "[]", "{}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"ok": True}

    def cmd_launcher(self, a):
        """Back на первом экране: к лаунчеру, приложение остаётся в фоне (как Home)."""
        if shutil.which("swaymsg"):
            subprocess.run(["swaymsg", "workspace", "number", "1"], capture_output=True, timeout=5)
        if shutil.which("gdbus"):
            subprocess.run(["gdbus", "call", "--session", "--dest", APP_ID, "--object-path",
                            "/" + APP_ID.replace(".", "/"), "--method", "org.freedesktop.Application.ActivateAction",
                            "home", "[]", "{}"], capture_output=True, timeout=5)
        return {"ok": True}

    # ---------- логотипы ----------
    def logo(self, cc: str, cid: str):
        """Из кэша или по адресу из списка: (данные, тип) или None. Вызывать не из главного потока."""
        ch = self.lib.get(cc, cid)
        if not ch or not ch["logo"]:
            return None
        k = self.images.key("logo", ch["logo"])
        res = self.images.get(k)
        if res:
            return res
        try:
            data = fetch(ch["logo"], timeout=10)
        except (OSError, ValueError) as e:
            log.debug("логотип %s: %s", cid, e)
            return None
        mime = image_type(data)
        if not mime or len(data) > 2 ** 20:
            return None
        self.images.put(k, data, mime)
        return data, mime

    def load_logo(self, req, cc: str, cid: str):
        try:
            res = self.logo(cc, cid)
        except Exception:  # noqa: BLE001 — вместо логотипа останутся буквы
            log.exception("логотип")
            res = None
        GLib.idle_add(lambda: (self.finish(req, *res) if res else self.fail(req), False)[1])

    # ---------- окно ----------
    def do_activate(self):
        if self.window:
            first = self.hidden is not None
            if first:
                self.hidden.done()
                self.hidden = None
            self.window.present()
            if first:
                self.view.grab_focus()
            self.watch.shown()
            self.push("activated", {})
            return
        webshow.dark_background()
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
        ucm.register_script_message_handler("tv", None)
        ucm.connect("script-message-received::tv", self.on_message)
        self.ucm = ucm
        self.add_boot_script()
        view.connect("load-changed", self.on_load_changed)
        view.connect("decide-policy", self.on_decide_policy)
        view.connect("web-process-terminated", self.on_crash)
        self.page_guard = watchdog.page_guard(view, "ТВ")
        if not self.args.dev:
            view.connect("context-menu", lambda *a: True)

        win = Gtk.ApplicationWindow(application=self, title="ТВ")
        prepare_text_input(win)
        win.set_default_size(1280, 720)
        win.set_child(view)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_capture)
        win.add_controller(keys)
        if not self.args.windowed:
            win.fullscreen()
        self.window = win
        self.watch = webshow.ShowWatch(view, win, "ТВ")
        win.connect("notify::is-active", self.on_active)
        GLib.timeout_add(500, self.tick)
        GLib.timeout_add_seconds(2, self.poll_settings)
        view.load_uri(SCHEME + "://app/index.html")
        if self.args.preload:
            self.hidden = preload.HiddenStart(self.args.preload, self.activate)
            self.hidden.arm()
            return
        win.present()
        view.grab_focus()

    def on_active(self, w, _p):
        log.info("окно %s", "активно" if w.is_active() else "неактивно")
        if w.is_active():
            self.poll_settings()
            self.push("activated", {})
            self.watch.shown()

    def tick(self):
        """Главный цикл жив: опоздание больше 1,5 с пишем в журнал, по нему видно, когда он начал вставать."""
        now = time.monotonic()
        if now - self.tick_at > 1.5:
            log.warning("главный цикл опоздал на %.1f с", now - self.tick_at - 0.5)
        self.tick_at = now
        return True

    def on_key_capture(self, _c, kv, _kc, st):
        # Menu пульта в веб-страницу не доходит — передаём событием «menu»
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
            "window.TV_BOOT = " + _json(self.boot_data()) + ";",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

    def boot_data(self) -> dict:
        return {"native": True, "version": __version__, "language": i18n.get_language(),
                "scaleMode": self.settings.get("scaleMode") or "adaptive", "theme": self.theme,
                "themeVars": themes.css_vars(self.theme), "voice": VOICE_UNIT.exists()}

    def poll_settings(self) -> bool:
        """Тема и язык из настроек лаунчера применяются на лету."""
        mt = self._settings_mtime()
        if mt == self.settings_mtime:
            return True
        self.settings_mtime = mt
        st = config.load_settings()
        if st is None:
            self.settings_mtime = 0
            return True
        self.settings = st
        lang = i18n.normalize(st.get("language"))
        if lang and lang != i18n.get_language() and not os.environ.get("SLIMHUB_LANG"):
            i18n.set_language(lang)
            self.add_boot_script()
            if self.view:
                self.view.reload()
        theme = st.get("theme") if st.get("theme") in themes.THEMES else themes.DEFAULT
        if theme != self.theme:
            self.theme = theme
            self.push("look", {"theme": theme, "themeVars": themes.css_vars(theme)})
        return True

    def do_shutdown(self):
        self.player.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.img_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    # ---------- схема ----------
    def on_scheme(self, req):
        u = urlparse(req.get_uri())
        if u.netloc == "logo":
            cc, _, cid = u.path.lstrip("/").partition("/")
            self.img_pool.submit(self.load_logo, req, unquote(cc), unquote(cid))
            return
        try:
            rel = unquote(u.path).lstrip("/")
            if u.netloc != "app":
                raise FileNotFoundError(u.netloc)
            base = WEB_DIR
            # «../../web/…» и «../../music/web/…» из tv/web/index.html: общие файлы лаунчера и стиль «Музыки»
            for prefix, root in (("web/", config.WEB_DIR), ("music/web/", MUSIC_WEB)):
                if rel.startswith(prefix):
                    base, rel = root, rel[len(prefix):]
                    break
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
            if self.voice_pending:
                self.pool.submit(self.run_voice, self.voice_pending)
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
                code = "window.tv&&window.tv.push(" + _json(kind) + "," + _json(data) + ")"
                log.info("Python → страница: %s, %d Б", kind, len(code))
                self.js(code)
            return False
        GLib.idle_add(do)

    def reply(self, mid, result):
        code = "window.tv&&window.tv.reply(" + _json(mid) + "," + _json(result) + ")"
        cmd, t0 = self.asked.pop(mid, ("?", time.monotonic()))
        log.info("ответ странице: %s, %d Б, %.2f с", cmd, len(code), time.monotonic() - t0)
        self.js(code)
        return False

    def on_message(self, ucm, value):
        try:
            msg = json.loads(value.to_json(0))
            mid, cmd, args = msg.get("id"), msg.get("cmd"), msg.get("args") or {}
        except (ValueError, AttributeError):
            return
        log.info("страница → Python: %s", cmd)
        self.asked[mid] = (str(cmd), time.monotonic())
        if len(self.asked) > 200:
            self.asked.clear()
        handler = getattr(self, "cmd_" + str(cmd), None)
        if handler is None:
            GLib.idle_add(self.reply, mid, {"ok": False, "code": "unknown_command"})
            return

        def run():
            try:
                res = handler(args if isinstance(args, dict) else {})
            except Exception as e:  # noqa: BLE001
                log.exception("Команда %s", cmd)
                res = {"ok": False, "code": "internal", "error": str(e)[:200]}
            GLib.idle_add(self.reply, mid, res)

        self.pool.submit(run)


def image_type(data: bytes) -> str:
    """Тип картинки по содержимому: что прислал сервер, не важно. Не картинка — пусто."""
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:600].lstrip()
    if head.startswith((b"<svg", b"<?xml")) and b"<svg" in data[:2000]:
        return "image/svg+xml"
    return ""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-tv", description="ТВ Slimhub — телеканалы из открытых списков")
    p.add_argument("--windowed", action="store_true", help="обычное окно вместо полноэкранного")
    p.add_argument("--dev", action="store_true", help="инструменты разработчика WebKit")
    p.add_argument("--debug", action="store_true", help="подробный журнал")
    p.add_argument("--version", action="version", version="slimhub-tv " + __version__)
    p.add_argument("--preload", metavar="KEY", help="скрытый старт для быстрого открытия (лаунчер, slimhub/preload.py)")
    p.add_argument("--voice", metavar="JSON", help="голосовая команда лаунчера: {\"action\": …, \"channel\": …}")
    args = p.parse_args(argv)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format=fmt)
    try:
        from logging.handlers import RotatingFileHandler
        config.state_dir().mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(config.state_dir() / "tv.log", maxBytes=2 ** 20, backupCount=1, encoding="utf-8")
        fh.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(fh)
    except OSError:
        pass
    GLib.set_prgname(TV_ID)
    GLib.set_application_name("ТВ")
    app = TvApp(args)
    if args.preload:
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
    watchdog.start("tv", enabled=not args.dev)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
